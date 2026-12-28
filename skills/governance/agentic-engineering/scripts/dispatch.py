"""Single-use host requests. No workflow state, credentials or target commands."""

import json
import os
import time
import unicodedata

from contracts import LIVE, decode, digest, fields, raw, require, validate

# A host consumes each request under the *subsequent* work claim.
EFFECTS = {"implementing": ("ready", "reserve_edit"),
           "delivering": ("reviewing", "reserve_publication")}


def conflicts(left, right):
    """Check canonical manifests from the host's locked set of unresolved writers."""
    validate(left)
    validate(right)
    if left["task"] == right["task"]:
        return True
    if left["target"]["repo"].casefold() != right["target"]["repo"].casefold():
        return False
    if left["effects"] == right["effects"] == LIVE:
        return True

    def path(key):
        return unicodedata.normalize("NFC", key).casefold() + "/"
    return any(path(a).startswith(path(b)) or path(b).startswith(path(a))
               for a in left["scope"] for b in right["scope"])


def operation(run, step):
    return digest([EFFECTS[step][1], digest(run)])


def _create(path, payload):
    """Publish once. Missing or torn bytes after interruption require reconciliation."""
    with path.open("xb") as out:
        out.write(payload)
        out.flush()
        os.fsync(out.fileno())
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def request(directory, run, step, create=False):
    """Kernel effect. Reconciliation can only read an existing request."""
    path = directory / (EFFECTS[step][1] + ".request")
    expected = operation(run, step).encode()
    if create:
        _create(path, expected)
    require(raw(path) == expected, "inconsistent effect request")


def _marker(directory, run, step, parent):
    request(directory, run, step)
    require(parent["operation_id"] == operation(run, step), "wrong operation")
    return directory / (EFFECTS[step][1] + ".consumed"), digest(parent)


def consumed(directory, run, step, parent):
    path, expected = _marker(directory, run, step, parent)
    marker = decode(raw(path))
    fields(marker, "parent issued_at")
    issued = marker["issued_at"]
    require(marker["parent"] == expected and type(issued) is int
            and run["started_at"] <= issued < parent["valid_until"], "unmatched dispatch")
    return issued


def perform(directory, pin, step, fence, send, lookup):
    """Trusted host API. The fence context authenticates a current kernel claim,
    holds all resource locks and supplies its accepted predecessor and live facts.
    send and lookup are trusted callbacks accepting an operation ID only.
    """
    run = decode(raw(directory / "run.json"))
    require(digest(run) == pin, "run changed")
    manifest = validate(run["manifest"])
    require(step == "implementing" or (step == "delivering" and manifest["effects"] == LIVE),
            "effect outside manifest")
    predecessor, effect = EFFECTS[step]
    op = operation(run, step)
    with fence(run, step, op) as current:
        fields(current, "owner target candidate inputs granted parent lease_until other_writers")
        inputs = current["inputs"]
        require(set(inputs) == {predecessor, effect}
                and inputs[effect] == "sha256:" + digest(dict(outputs={}, value=None)),
                "missing accepted reservation")
        parent = current["parent"]
        require(inputs[predecessor] == "sha256:" + digest(dict(outputs=parent, value=None)),
                "claim does not bind accepted predecessor")
        require(parent["state"] == step, "wrong step")
        path, expected = _marker(directory, run, step, parent)
        # A new owner, changed policy or expired grant can reconcile but never reissue.
        if path.exists():
            consumed(directory, run, step, parent)
            return lookup(op)
        others = current["other_writers"]
        require(isinstance(others, list) and not any(conflicts(manifest, peer) for peer in others),
                "unknown or conflicting writers")
        require(current["granted"] is True and current["owner"] == run["owner"]
                and current["target"] == manifest["target"] and current["candidate"] == parent["candidate"],
                "stale owner, base, policy, candidate or grant")
        require(type(current["lease_until"]) is int, "invalid claim expiry")
        end = min(parent["valid_until"], current["lease_until"],
                  run["started_at"] + manifest["budget"]["seconds"])
        now = time.time()
        require(max(run["started_at"], parent["checked_at"]) <= now < end, "expired lease, grant or proof")
        try:
            _create(path, json.dumps(dict(parent=expected, issued_at=int(now))).encode())
        except FileExistsError:
            consumed(directory, run, step, parent)
            return lookup(op)
        require(now <= time.time() < end, "expired during reservation, reconcile")
        return send(op)
