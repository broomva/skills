"""Compile native definitions and verify work. Only the kernel owns progress."""

import sys
import time
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import planning
from contracts import (LIMIT, LIVE, decode, digest, message, raw, require,
                       strings, token, validate)
from dispatch import EFFECTS, operation, request
from transitions import DELIVERY, LOCAL, prove

PROBE = ("question", "reading")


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


def question(run, events=None):
    report = planning.assess(run["inventory"], events=events)
    item, = planning.plan(report, run["finding"])["work"]
    require(item["decision"] == "investigate", "select an investigation")
    return item["probe"]


def check_run(run):
    if run["kind"] == "probe-run":
        message(run, "probe-run", "inventory finding owner run_id started_at deadline")
        question(run)
        require(type(run["deadline"]) is int and run["deadline"] > run["started_at"], "invalid read deadline")
        steps = PROBE
    else:
        live = validate(run["manifest"])["effects"] == LIVE
        extra = " destinations observe_until" if live else ""
        message(run, "flow-run", "manifest owner run_id started_at" + extra)
        if live:
            require(strings(run["destinations"]) and type(run["observe_until"]) is int
                    and run["observe_until"] > deadline(run), "invalid destinations or observation window")
        steps = LOCAL + DELIVERY if live else LOCAL
    require(token(run["owner"]) and token(run["run_id"]), "expected host actor and unique run ID")
    require(type(run["started_at"]) is int and run["started_at"] > 0, "invalid start time")
    return steps


def deadline(run):
    if run["kind"] == "probe-run":
        return run["deadline"]
    return run["started_at"] + run["manifest"]["budget"]["seconds"]


def window(run, step):
    end = run["observe_until"] if step == "delivered" else deadline(run)
    require(run["started_at"] <= time.time() < end, "outside authorized window")


def definition(run, path):
    steps = check_run(run)
    window(run, steps[0])
    require(path.name == "run.json" and not path.is_symlink(), "use the host's run.json")
    directory = str(path.resolve(strict=True).parent)
    script = str(Path(__file__).resolve())
    require(not any(c in directory + script + sys.executable for c in "{}\n\r"), "unsafe template path")
    pin = digest(run)
    command = [sys.executable, "-I", "-B", script, pin]
    nodes = {}
    for i, step in enumerate(steps):
        needs = [steps[i-1]] if i else []
        if step in EFFECTS:
            predecessor, effect = EFFECTS[step]
            guard = f'.nodes.{predecessor}.outputs.operation_id == "{operation(run, step)}"'
            nodes[effect] = {"class": "effect", "needs": [predecessor], "preconditions": [guard],
                             "run": command + [step, "reserve"], "reconcile": command + [step, "reconcile"]}
            needs.append(effect)
        nodes[step] = {"class": "work", "needs": needs, "verify": command + [step]}
    return {"flow": "ae_" + pin[:20], "version": 1, "workdir": directory,
            "receipt_stdin": True, "nodes": nodes}


def recover(opened, name, ir_hash):
    """Identify an interrupted start in the host's authenticated flow open reply."""
    require(opened["ok"] is True and opened["open"]["unread"] == [], "incomplete kernel inventory")
    matches = [item for item in opened["open"]["instances"] if item["flow"] == name + "@1"]
    require(len(matches) == 1 and matches[0]["ir_hash"] == ir_hash, "unresolved start")
    return matches[0]["instance"]


def load(directory, pin, step):
    run = decode(raw(directory / "run.json"))
    require(digest(run) == pin, "run changed")
    steps = check_run(run)
    require(step in steps, "unknown phase")
    return run, steps


def probe_result(directory, run, step, parent):
    probe = question(run)
    if step == "question":
        return dict(state="reading", request=probe["request"], run=digest(run))
    require(parent == probe_result(directory, run, "question", None), "wrong probe predecessor")
    events = decode(raw(directory / "events.json"))
    entry, = events["responses"]
    require(entry["finding"] == run["finding"] and entry["request"] == probe["request"]
            and run["started_at"] <= entry["collected_at"] <= events["as_of"]
            <= time.time() < entry["expires_at"], "unbound or expired reading")
    result = question(run, events)
    require(result["status"] not in ("wrong_snapshot", "stale", "not_requested"), "invalid reading")
    return dict(state="investigated", status=result["status"], request=probe["request"],
                packet=digest(events), observation=digest(result))


def milestone(directory, pin, step, previous):
    """The CLI previews this result. Maestro rechecks it against the actual inputs."""
    run, steps = load(directory, pin, step)
    window(run, step)
    index = steps.index(step)
    needs = [steps[index-1]] if index else []
    if step in EFFECTS:
        needs.append(EFFECTS[step][1])
    require(set(previous) == set(needs), "missing or extra dependency")
    parent = previous[needs[0]]["outputs"] if needs else None
    if steps == PROBE:
        result = probe_result(directory, run, step, parent)
    else:
        packet = decode(raw(directory / (step + ".json")))
        result = prove(directory, run, steps, step, parent, packet)
        require(time.time() < result["valid_until"], "expired evidence")
    window(run, step)
    return result


def verify_node(directory, pin, step, stdin):
    result = milestone(directory, pin, step, stdin["inputs"]["nodes"])
    require(digest(stdin["outputs"]) == digest(result), "outputs differ from approved milestone")


def reserve(directory, pin, step, mode):
    run, _ = load(directory, pin, step)
    require(step in EFFECTS and mode in ("reserve", "reconcile"), "unknown effect")
    if mode == "reserve":
        window(run, step)
    request(directory, run, step, create=mode == "reserve")


if __name__ == "__main__":
    try:
        if len(sys.argv) == 4:
            reserve(Path.cwd(), *sys.argv[1:])
        else:
            buf = sys.stdin.buffer.read(LIMIT + 1)
            require(len(buf) <= LIMIT, "oversized kernel envelope")
            verify_node(Path.cwd(), sys.argv[1], sys.argv[2], decode(buf))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, RecursionError):
        sys.exit("milestone unverified")
