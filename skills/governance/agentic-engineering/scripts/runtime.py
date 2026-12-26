"""Single-host journal. Only the trusted caller can authorize or perform an effect."""

import json
import sqlite3
import time
import unicodedata
import uuid
from contextlib import closing
from pathlib import Path
from typing import Callable

from contracts import LIVE, SANDBOX, SCHEMA, VerificationError, message, require, revision, strings, text, token

TERMINALS = {"local_complete", "validated", "stopped"}
PROOFS = {"verifying", "reviewing", "delivering", "delivered"}
WRITES = {"implementing", "delivering"}
# Each entry names the host operation, accepted outcome label and successor.
STEPS = {
    "discovered": ("reproduce", "record-diagnosis", "diagnosed"),
    "diagnosed": ("validate-plan", "record-plan", "planned"),
    "planned": ("confirm-prerequisites", "record-readiness", "ready"),
    "ready": ("reserve-edit", "reserve-edit", "implementing"),
    "implementing": (None, "pin-candidate", "verifying"),
    "verifying": ("fixture-replay", "record-local-proof", "reviewing"),
    "reviewing": ("independent-review", "reserve-publication", "delivering"),
    "delivering": ("host-delivery", "confirm-destination", "delivered"),
    "delivered": ("observe-benefit", "confirm-benefit", "validated"),
}


def _encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def _validate(op, manifest, req):
    require(op in ("start", "record", "status", "next") and isinstance(req, dict), "invalid runtime request")
    fields = ""
    if op != "status":
        target = manifest["target"]
        for key, expected in (("task", manifest["task"]), ("manifest_revision", manifest["manifest_revision"]),
                              ("expected_policy", target["policy"]), ("base", target["base"])):
            require(req.get(key) == expected, f"missing or stale {key}")
        require(token(req.get("owner")), "invalid lease owner")
        fields = "task manifest_revision expected_policy base owner"
    if op in ("start", "record"):
        require(token(req.get("event_id")), "invalid event_id")
        fields += " event_id"
    if op == "start":
        seconds = req.get("lease_seconds")
        require(type(seconds) is int and 1 <= seconds <= 86400, "invalid lease_seconds")
        fields += " lease_seconds"
    if op == "record":
        fields += " event_seq lease_generation candidate operation_id outcome evidence"
        for key in ("event_seq", "lease_generation"):
            require(type(req.get(key)) is int and req[key] > 0, f"invalid {key}")
        require(strings(req.get("evidence")), "supply distinct evidence references")
        outcome = req.get("outcome")
        require(outcome in ("pass", "stop", "defer", "resume", "diagnose", "resolve"), "unknown outcome")
        if outcome == "defer":
            require(text(req.get("wake")), "missing wake condition")
            fields += " wake"
        if outcome == "pass":
            for key in ("new_candidate", "proof"):
                if key in req:
                    fields += " " + key
        if outcome == "diagnose" and req.get("operation_id") is not None:
            require(token(req.get("recovery")), "reconcile and recover the reserved effect first")
            fields += " recovery"
    message(req, op, fields)


def _overlap(left, right):
    def paths(plan):
        for path in plan["scope"]:
            yield unicodedata.normalize("NFC", path).casefold().rstrip("/") + "/"

    if left["target"]["repo"].casefold() != right["target"]["repo"].casefold():
        return False
    if left["effects"] == right["effects"] == LIVE:
        return True  # A shared publication destination is a resource too.
    return any(a.startswith(b) or b.startswith(a) for a in paths(left) for b in paths(right))


def _start(db, manifest, req, now):
    current = db.execute("""
        SELECT p.manifest, e.result FROM plans p JOIN events e USING(task)
        WHERE e.seq = (SELECT MAX(seq) FROM events WHERE task = p.task)
    """)
    for plan, result in current:
        other = json.loads(result)
        if other["state"] not in TERMINALS or other["recovery_required"]:
            require(not _overlap(json.loads(plan), manifest), "scope held by another task")
    db.execute("INSERT INTO plans VALUES (?, ?)", (manifest["task"], _encode(manifest)))
    return dict(schema=SCHEMA, kind="status", task=manifest["task"],
                manifest_revision=manifest["manifest_revision"], expected_policy=req["expected_policy"],
                state="discovered", event_seq=0, candidate=req["base"], operation_id=None,
                operator=None, issued=False, edit_id=None, recovery_required=False,
                owner=req["owner"], lease_seconds=req["lease_seconds"], lease_generation=1,
                lease_expires=now + req["lease_seconds"], started_at=now,
                deadline=now + manifest["budget"]["seconds"], attempts_left=manifest["budget"]["attempts"],
                follow_up=manifest["follow_up"])


def _append(db, state, request, cause, now):
    state.update(event_seq=state["event_seq"] + 1, recorded_at=now, cause=cause)
    db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?)",
               (state["task"], state["event_seq"], request.get("event_id"), _encode(request), _encode(state)))
    return state


def _stop(state, reason):
    state.update(state="stopped", reason=reason, recovery_owner=state["owner"],
                 recovery_required=state["operation_id"] is not None)


def _next(db, manifest, state, req, now):
    cause = None
    if state["state"] not in TERMINALS and now >= state["deadline"]:
        _stop(state, "deadline")
        cause = "deadline"
    if state["state"] not in TERMINALS or state["recovery_required"]:
        if now >= state["lease_expires"]:
            state.update(owner=req["owner"], lease_generation=state["lease_generation"] + 1,
                         lease_expires=now + state["lease_seconds"])
            cause = "reacquire"
        require(req["owner"] == state["owner"], "lease held by another owner")
    if state["state"] == "delivering" and not state["issued"]:
        if now >= state["proof_expires"]:
            _stop(state, "approval-expired")
            cause = "approval-expired"
        elif state["owner"] != state["operator"]:
            # Retire the unissued reservation. A replacement must obtain its own
            # approval on the original edit. Issued effects always reconcile.
            state["verified"].pop("reviewing")
            state.update(state="reviewing", operation_id=state["edit_id"], operator=state["editor"],
                         proof_expires=state["verified"]["verifying"]["expires_at"])
            cause = "renew-approval"
    step = state["state"]
    answer = {"kind": "next_action", "next": None}
    if step not in TERMINALS:
        if step == "waiting":
            action, label = "reconcile", "resume"
        else:
            action, label, _ = STEPS[step]
            if step in WRITES:
                if state["issued"]:
                    action = "reconcile"
                else:
                    action = action or manifest["effects"][0]
                    state.update(issued=True, operator=req["owner"])
                    cause = "issue"
        answer.update(next={"action": action, "checks": manifest["claims"] if step in PROOFS else []},
                      on_pass=label, on_missing="wait" if step == "waiting" else "defer", on_failure="diagnose")
    if cause:
        _append(db, state, req, cause, now)
    return {**state, **answer}


def _advance(manifest, state, req, verify):
    step = state["state"]
    require(step in STEPS, "cannot pass in this state")
    require(("new_candidate" in req) == (step == "implementing") and
             ("proof" in req) == (step in PROOFS), "wrong fields for this step")
    if step in WRITES:
        require(state["issued"], "obtain the operation from next first")
    if step == "implementing":
        candidate = req["new_candidate"]
        require(revision(candidate) and candidate != state["candidate"], "expected a new immutable candidate")
        state.update(candidate=candidate, editor=state["operator"])
    if step in PROOFS:
        proof = req["proof"]
        require(isinstance(proof, dict) and proof.get("operation_id") == state["operation_id"],
                 "proof does not match the reserved operation")
        # A review authorizes the current publisher, which can differ from the editor.
        actor = state["owner"] if step == "reviewing" else state["operator"]
        verification = verify(manifest, state["candidate"], proof, step, actor)
        require(isinstance(verification, dict) and token(verification.get("issuer"))
                and type(verification.get("expires_at")) is int, "invalid verifier result")
        if verification["issuer"].casefold() in {state[k].casefold() for k in ("owner", "editor", "operator")}:
            raise VerificationError("a worker cannot certify its own step")
        if step == "reviewing":
            state["operator"] = actor
        state["proof_expires"] = verification["expires_at"]
        state["verified"] = {**state.get("verified", {}), step: verification}
    if step in ("ready", "reviewing"):
        state.update(operation_id=uuid.uuid4().hex, issued=False)
        if step == "ready":
            require(state["attempts_left"] > 0, "no attempts remaining")
            state.update(attempts_left=state["attempts_left"] - 1, edit_id=state["operation_id"])
    state["state"] = STEPS[step][2]
    if step == "verifying" and manifest["effects"] == SANDBOX:
        state["state"] = "local_complete"


def _transition(db, manifest, state, req, verify):
    outcome, step = req["outcome"], state["state"]
    if step in TERMINALS:
        require(outcome == "resolve" and state["recovery_required"], "terminal state")
        state["recovery_required"] = False
    elif outcome == "stop":
        _stop(state, "host-stop")
    elif outcome == "defer":
        require(step != "waiting", "already waiting")
        state.update(state="waiting", resume_state=step, wake=req["wake"])
    elif outcome == "resume":
        require(step == "waiting", "task is not waiting")
        state["state"] = state.pop("resume_state")
        del state["wake"]
    elif outcome == "diagnose":
        previous = db.execute("SELECT request FROM events WHERE task = ?", (state["task"],))
        seen = {ref for (raw,) in previous if (event := json.loads(raw)).get("outcome") == "diagnose"
                for ref in event["evidence"]}
        if state["operation_id"] is None:
            state["attempts_left"] -= 1  # Count a failed cycle before edit reservation too.
        state.update(state="discovered", candidate=req["base"], operation_id=None,
                     edit_id=None, issued=False, operator=None)
        state.pop("resume_state", None)
        state.pop("wake", None)
        state.pop("proof_expires", None)
        state.pop("verified", None)
        state.pop("editor", None)
        if seen.issuperset(req["evidence"]):
            _stop(state, "unchanged-failure")
        elif state["attempts_left"] <= 0:
            _stop(state, "attempts-exhausted")
    else:
        require(outcome == "pass", "resolve requires a stopped task with unresolved effects")
        _advance(manifest, state, req, verify)


def _record(db, manifest, state, req, verify, now):
    require(state["state"] not in TERMINALS or state["recovery_required"], "terminal state")
    for key in ("owner", "event_seq", "lease_generation", "candidate", "operation_id"):
        require(state[key] == req[key], f"stale {key}")
    require(now < state["lease_expires"], "lease expired, call next to reacquire")
    updated = state.copy()
    if state["state"] in TERMINALS or now < state["deadline"]:
        _transition(db, manifest, updated, req, verify)
    # A trusted verifier may take time. Fence the actual append, too.
    now = time.time()
    require(state["recorded_at"] <= now < state["lease_expires"], "clock changed or lease expired")
    if state["state"] not in TERMINALS and now >= state["deadline"]:
        _stop(state, "deadline")
        return _append(db, state, req, "deadline", now)
    if req["outcome"] == "pass" and state["state"] in PROOFS and now >= updated["proof_expires"]:
        raise VerificationError("receipt expired before append")
    return _append(db, updated, req, req["outcome"], now)


def run(operation: str, store: Path, manifest: dict, request: dict, verify: Callable) -> dict:
    """Call after strict JSON parsing and manifest validation. The host owns the database."""
    _validate(operation, manifest, request)
    require(manifest["effects"] in (SANDBOX, LIVE), "unsupported action set")
    mode = {"start": "rwc", "status": "ro"}.get(operation, "rw")
    uri = store.resolve().as_uri() + "?mode=" + mode
    task = manifest["task"]
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db, db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN" if operation == "status" else "BEGIN IMMEDIATE")
        if operation == "start":
            db.execute("CREATE TABLE IF NOT EXISTS plans(task TEXT PRIMARY KEY, manifest TEXT NOT NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS events(
                task TEXT NOT NULL, seq INTEGER NOT NULL, event_id TEXT,
                request TEXT NOT NULL, result TEXT NOT NULL,
                PRIMARY KEY(task, seq), UNIQUE(task, event_id))""")
        plan = db.execute("SELECT manifest FROM plans WHERE task=?", (task,)).fetchone()
        if not plan:
            require(operation == "start", "unknown task")
            now = time.time()
            return _append(db, _start(db, manifest, request, now), request, "start", now)
        require(plan[0] == _encode(manifest), "task is bound to a different immutable manifest")
        if "event_id" in request:
            row = db.execute("SELECT request, result FROM events WHERE task=? AND event_id=?",
                             (task, request["event_id"])).fetchone()
            if row:
                require(row[0] == _encode(request), "event_id reused with a different request")
                return json.loads(row[1])
        require(operation != "start", "task already started")
        row = db.execute("SELECT result FROM events WHERE task=? ORDER BY seq DESC LIMIT 1", (task,)).fetchone()
        require(row is not None, "missing journal")
        state = json.loads(row[0])
        if operation == "status":
            return state
        now = time.time()
        require(now >= state["recorded_at"], "host clock moved backwards")
        if operation == "next":
            return _next(db, manifest, state, request, now)
        return _record(db, manifest, state, request, verify, now)
