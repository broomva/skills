"""Optional native flow definitions. Never start a flow, issue an edit or open a journal here."""

import sys
import time
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from contracts import (LIMIT, SANDBOX, decode, digest, fields, message,
                       raw, require, revision, strings, token, validate, verifier)
from transitions import advance

TRIAL = ("discovered", "diagnosed", "planned", "ready", "implementing", "verifying")


def shadow(plan):
    """Compile topology only. Even an accidental start cannot accept a node."""
    nodes, ids = {}, {}
    for row in plan["work"]:
        name = row["decision"] + "_" + digest(row["id"])[:16]
        require(name not in nodes, "duplicate finding")
        nodes[name] = {"class": "work", "needs": [ids[key] for key in row["depends_on"]],
                       "verify": ["/usr/bin/false"]}
        ids[row["id"]] = name
    return {"flow": "ae_shadow_" + digest(plan)[:16], "version": 1, "workdir": "/", "nodes": nodes}


def check_run(run):
    message(run, "flow-run", "manifest owner run_id started_at")
    m = validate(run["manifest"])
    require(m["effects"] == SANDBOX, "kernel trials are sandbox only")
    require(token(run["owner"]) and token(run["run_id"]), "expected host actor and unique run ID")
    start = run["started_at"]
    require(type(start) is int and 0 < start <= time.time() < start + m["budget"]["seconds"],
            "trial outside authorized window")
    return m


def definition(run, path):
    """Run from an immutable install with a separate, private host evidence directory."""
    check_run(run)
    require(path.name == "run.json" and not path.is_symlink(), "use the host's run.json")
    directory = str(path.resolve(strict=True).parent)
    script = str(Path(__file__).resolve())
    require(not any(c in directory + script + sys.executable for c in "{}\n\r"), "unsafe template path")
    nodes = {}
    for i, step in enumerate(TRIAL):
        nodes[step] = {"class": "work", "needs": list(TRIAL[max(0, i - 1):i]),
                       "verify": [sys.executable, "-I", "-B", script, digest(run), step]}
    return {"flow": "ae_trial_" + digest(run)[:16], "version": 1, "workdir": directory,
            "receipt_stdin": True, "nodes": nodes}


def operation(run):
    return digest(["sandbox-edit", digest(run)])


def milestone(directory, pin, step, previous):
    """Only the kernel supplies predecessor outputs. Only the host writes evidence files."""
    require(step in TRIAL, "unknown phase")
    run = decode(raw(directory / "run.json"))
    require(digest(run) == pin, "run changed")
    m = check_run(run)
    i = TRIAL.index(step)
    require(set(previous) == set(TRIAL[max(0, i - 1):i]), "missing or extra dependency")
    parent = previous[TRIAL[i - 1]]["outputs"] if i else None
    if i:
        fields(parent, "state candidate operation_id packet")
        require(parent["state"] == step and revision(parent["packet"]) and len(parent["packet"]) == 64,
                "wrong predecessor")
        if step != "verifying":
            require(parent["candidate"] == m["target"]["base"], "candidate changed before edit")
        if step not in ("implementing", "verifying"):
            require(parent["operation_id"] is None, "unexpected operation before reservation")
    packet = decode(raw(directory / (step + ".json")))
    extra = {"implementing": " new_candidate", "verifying": " proof receipt_sha256"}.get(step, "")
    message(packet, "milestone", "run step predecessor evidence" + extra)
    require(packet["run"] == pin and packet["step"] == step and strings(packet["evidence"])
            and packet["predecessor"] == digest(parent), "wrong run, step, evidence or predecessor")
    owner = run["owner"]
    state = dict(state=step, owner=owner, operator=owner, editor=owner,
                 candidate=parent["candidate"] if i else m["target"]["base"],
                 operation_id=parent["operation_id"] if i else None,
                 attempts_left=m["budget"]["attempts"], issued=step == "implementing")
    if step in ("implementing", "verifying"):
        require(state["operation_id"] == operation(run), "wrong sandbox allocation")
    verify = verifier(directory / "receipt.json", packet.get("receipt_sha256"))
    if step == "verifying":
        require(isinstance(packet["receipt_sha256"], str) and len(packet["receipt_sha256"]) == 64,
                "missing trusted receipt pin")
    advance(m, state, packet, verify, lambda: operation(run))
    result = {k: state[k] for k in ("state", "candidate", "operation_id")}
    result["packet"] = digest(packet)
    check_run(run)
    if step == "verifying":
        require(time.time() < state["proof_expires"], "expired proof")
    return result


def verify_node(directory, pin, step, stdin):
    result = milestone(directory, pin, step, stdin["inputs"]["nodes"])
    require(stdin["outputs"] == result, "outputs differ from approved milestone")


if __name__ == "__main__":
    try:
        buf = sys.stdin.buffer.read(LIMIT + 1)
        require(len(buf) <= LIMIT, "oversized kernel envelope")
        verify_node(Path.cwd(), sys.argv[1], sys.argv[2], decode(buf))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, RecursionError):
        sys.exit("milestone unverified")
