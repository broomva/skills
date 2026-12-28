"""Closed messages at the host boundary. A content identity confers no authority."""

import hashlib
import json
import math
import os
import re
import time
from pathlib import Path, PurePosixPath

SCHEMA = "agentic-engineering/1"
SANDBOX = ["sandbox-edit", "fixture-replay"]
LIVE = ["scoped-edit", "fixture-replay", "host-delivery"]

LIMIT = 8 * 1024 * 1024


class VerificationError(ValueError):
    """A required claim was not proved."""


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique(pairs):
    pairs = list(pairs)
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def number(text):
    value = float(text)
    require(math.isfinite(value), "non-finite number")
    return value


def raw(path):
    with Path(path).open("rb") as source:
        data = source.read(LIMIT + 1)
    require(0 < len(data) <= LIMIT, "missing or oversized input")
    return data


def decode(data):
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique,
                     parse_constant=number, parse_float=number)
    require(isinstance(obj, dict), "expected a JSON object")
    return obj


def digest(obj):
    data = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def fields(obj, names):
    require(isinstance(obj, dict) and set(obj) == set(names.split()),
            "expected exactly these fields: " + names)


def message(obj, kind, names):
    fields(obj, "schema kind " + names)
    require(obj["schema"] == SCHEMA and obj["kind"] == kind, "expected " + kind + " version 1")


def envelope(kind, **values):
    return {"schema": SCHEMA, "kind": kind, **values}


def token(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}", value)


def revision(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", value)


def text(value):
    return isinstance(value, str) and value.strip() and len(value) <= 2048 and value.isprintable()


def strings(values, check=token):
    return (isinstance(values, list) and values and all(check(item) for item in values)
            and len(values) == len(set(values)))


def safe_path(value):
    if not text(value) or any(ch in value for ch in "\\:*?[]"):
        return False
    path = PurePosixPath(value)
    return (path.parts and not path.is_absolute() and str(path) == value
            and not any(p.casefold() in ("..", ".git") for p in path.parts))


def target(obj):
    fields(obj, "repo base policy")
    require(token(obj["repo"]) and revision(obj["base"]) and revision(obj["policy"]),
            "invalid target identity")


def plan_revision(plan):
    return digest({k: v for k, v in plan.items() if k != "manifest_revision"})


def validate(plan):
    message(plan, "manifest", "task objective manifest_revision finding strategy target scope "
            "effects forbidden requires evidence claims contract budget undo follow_up")
    target(plan["target"])
    for key in ("task", "finding", "strategy", "contract"):
        require(token(plan[key]), "invalid " + key)
    for key in ("objective", "undo", "follow_up"):
        require(text(plan[key]), "invalid " + key)
    for key in ("requires", "evidence", "claims", "forbidden"):
        require(strings(plan[key]), "empty, duplicate or invalid " + key)
    require(all(re.fullmatch(r"[a-z0-9][a-z0-9-]*", key) for key in plan["claims"])
            and not set(plan["claims"]).intersection({"retain-change", "delivery-authorized", "host-delivery"}),
            "expected distinct, non-reserved checkable claim IDs")
    require(strings(plan["scope"], safe_path), "scope must name distinct relative paths")
    require(plan["effects"] in (SANDBOX, LIVE), "unsupported effects")
    forbidden = set(plan["forbidden"])
    require("weaken-protections" in forbidden and not forbidden.intersection(plan["effects"])
            and ("publish" in forbidden) == (plan["effects"] == SANDBOX), "invalid boundaries")
    fields(plan["budget"], "attempts seconds")
    for key in ("attempts", "seconds"):
        count = plan["budget"][key]
        require(type(count) is int and 0 < count <= 2**31 - 1, "invalid budget")
    require(plan["manifest_revision"] == plan_revision(plan), "stale manifest revision")
    return plan


def statement(plan):
    """A draft for the separate checkable tool. Never run strings from a statement."""
    validate(plan)
    checks = [{"id": key, "text": f"Independent replay establishes {key} on the pinned candidate.",
               "rung": "replay", "status": "open",
               "verifier": {"origin": "code", "check": f"host-check {key} candidate",
                            "rejects": f"host-check {key} broken",
                            "accepts": f"host-check {key} neighbor"}}
              for key in plan["claims"]]
    actions = [{"id": "retain-change", "text": "Retain the scoped local change",
                "reversibility": "reversible", "reach": ", ".join(plan["scope"]),
                "undo": plan["undo"], "requires": plan["claims"]}]
    steps = [*plan["claims"], "retain-change"]
    feeds = [{"from": "candidate", "to": "local decision", "check": key} for key in plan["claims"]]
    if plan["effects"] == LIVE:
        checks.append({"id": "delivery-authorized", "rung": "replay", "status": "open",
                       "text": "Current checks, independent approval and host grant cover this candidate.",
                       "verifier": {"origin": "code", "check": "host-check approval candidate",
                                    "rejects": "host-check approval stale",
                                    "accepts": "host-check approval authorized"}})
        actions.append({"id": "host-delivery", "text": "Publish the approved candidate",
                        "reversibility": "irreversible", "reach": plan["target"]["repo"],
                        "gate": "claim:delivery-authorized",
                        "requires": [*plan["claims"], "delivery-authorized"]})
        feeds.append({"from": "local decision", "to": "host-delivery", "check": "delivery-authorized"})
        steps.extend(["delivery-authorized", "host-delivery"])
    return {"checkable": 1, "problem": plan["objective"], "domain": ["code"],
            "performers": ["model:implementer"], "claims": checks,
            "actions": actions, "flow": {"steps": steps}, "feeds": feeds,
            "learning": {"on_correction":
            "Replay the failure and its healthy neighbor at the shared boundary."},
            "unverified": ["right-claims: the host must approve claim selection and bind host-check",
                           plan["follow_up"]]}


STAGE = {"verifying": {"base": "fail", "candidate": "pass", "neighbor": "pass", "mutant": "fail"},
         "reviewing": {"checks": "pass", "review": "approved", "authority": "granted"},
         "delivering": {"destination": "confirmed"},
         "delivered": {"window": "complete", "outcome": "improved", "guardrails": "intact"}}


def verifier(path, pin=None):
    """The parent supplies an independent pin through a protected environment.
    No credential, pin or executable command is accepted in an agent's proof.
    """
    def verify(plan, candidate, proof, stage, owner, *, destinations=None):
        expected = pin if pin is not None else os.environ.get("AE_RECEIPT_SHA256")
        if not path or not expected:
            raise VerificationError("missing independent receipt or trusted host pin")
        try:
            data = raw(path)
            require(hashlib.sha256(data).hexdigest() == expected, "receipt pin mismatch")
            receipt = decode(data)
            fields(proof, "operation_id receipt")
            extra = " destinations" if destinations is not None else ""
            message(receipt, "receipt", "id issuer actor task manifest_revision target candidate "
                    "stage operation_id contract scope checked_at expires_at checks" + extra)
            if destinations is not None:
                require(receipt["destinations"] == {key: candidate for key in destinations},
                        "partial or stale integrated destinations")
            require(token(proof["receipt"]) and proof["receipt"] == receipt["id"]
                    and token(proof["operation_id"]) and receipt["operation_id"] == proof["operation_id"],
                    "wrong operation or receipt")
            require(stage in STAGE and receipt["stage"] == stage, "wrong stage")
            require(revision(candidate) and candidate != plan["target"]["base"]
                    and candidate == receipt["candidate"], "wrong candidate")
            require(token(receipt["issuer"]) and token(owner) and owner == receipt["actor"]
                    and owner.casefold() != receipt["issuer"].casefold(), "issuer is not independent")
            for key in ("task", "manifest_revision", "target", "contract", "scope"):
                require(receipt[key] == plan[key], "mismatched " + key)
            start, end = receipt["checked_at"], receipt["expires_at"]
            require(type(start) is int and type(end) is int and 0 < start <= time.time() < end,
                    "receipt expired or not yet applicable")
            checks = receipt["checks"]
            require(isinstance(checks, dict) and set(checks) == set(plan["claims"]),
                    "receipt has missing or additional claims")
            for result in checks.values():
                require(result == STAGE[stage], "claim or control failed")
        except ValueError as exc:
            raise VerificationError(str(exc)) from exc
        return {"receipt": receipt["id"], "issuer": receipt["issuer"], "stage": stage,
                "candidate": candidate, "pin": expected, "checked_at": start, "expires_at": end, "claims": plan["claims"]}
    return verify


def issue(plan, path):
    """Verifier-side adapter for authenticated replay results only.

    The independent parent supplies the exact bytes and their digest. That parent
    owns the runner, assertion identities and revision mapping, not the worker.
    """
    data = raw(path)
    pin = hashlib.sha256(data).hexdigest()
    if pin != os.environ.get("AE_RESULTS_SHA256"):
        raise VerificationError("missing or mismatched protected replay pin")
    report = decode(data)
    message(report, "replay", "issuer actor manifest_revision operation_id candidate checked_at expires_at runs")
    issuer, actor = report["issuer"], report["actor"]
    start, end = report["checked_at"], report["expires_at"]
    candidate = report["candidate"]
    base = plan["target"]["base"]
    if not (token(issuer) and token(actor) and issuer.casefold() != actor.casefold()
            and token(report["operation_id"]) and report["manifest_revision"] == plan["manifest_revision"]
            and revision(candidate) and candidate != base and type(start) is int and type(end) is int
            and 0 < start <= time.time() < end):
        raise VerificationError("wrong replay identity, scope or clock")
    runs = report["runs"]
    if not isinstance(runs, dict) or set(runs) != set(plan["claims"]):
        raise VerificationError("expected every claim exactly once")
    checks, seen = {}, set()
    for claim, controls in runs.items():
        fields(controls, "base candidate neighbor mutant")
        checks[claim] = {}
        for role, run in controls.items():
            fields(run, "id revision passed failed errors skipped")
            expected = [claim] if role in ("base", "mutant") else []
            rev = run["revision"]
            if not (token(run["id"]) and run["id"] not in seen and revision(rev)
                    and (rev == base if role == "base" else
                         rev not in (candidate, base) if role == "mutant" else rev == candidate)
                    and type(run["errors"]) is int and run["errors"] == 0
                    and type(run["skipped"]) is int and run["skipped"] == 0
                    and run["failed"] == expected and run["passed"] == ([] if expected else [claim])):
                raise VerificationError("missing or inconsistent replay control")
            seen.add(run["id"])
            checks[claim][role] = "fail" if expected else "pass"
    bound = {k: plan[k] for k in ("task", "manifest_revision", "target", "contract", "scope")}
    return envelope("receipt", id="replay:" + pin, issuer=issuer, actor=actor, stage="verifying",
                    operation_id=report["operation_id"], candidate=candidate, checked_at=start,
                    expires_at=end, checks=checks, **bound)
