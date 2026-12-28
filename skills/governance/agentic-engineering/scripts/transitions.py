"""Domain evidence rules for immutable Maestro work receipts."""

from contracts import STAGE, digest, message, require, revision, strings, verifier
from dispatch import EFFECTS, consumed, operation

LOCAL = ("discovered", "diagnosed", "planned", "ready", "implementing", "verifying")
DELIVERY = ("reviewing", "delivering", "delivered")


def prove(directory, run, steps, step, parent, packet):
    manifest = run["manifest"]
    extra = " new_candidate" if step == "implementing" else ""
    if step in STAGE:
        extra = " proof receipt_sha256"
    message(packet, "milestone", "run step predecessor evidence" + extra)
    require(packet["run"] == digest(run) and packet["step"] == step and strings(packet["evidence"])
            and packet["predecessor"] == digest(parent), "wrong run, step, evidence or predecessor")
    index = steps.index(step)
    end = run["started_at"] + manifest["budget"]["seconds"]
    candidate = manifest["target"]["base"]
    op = None
    if index:
        require(parent["state"] == step, "wrong predecessor state")
        candidate = parent["candidate"]
        op = parent["operation_id"]
        if index <= steps.index("implementing"):
            require(candidate == manifest["target"]["base"], "candidate changed before edit")
        if index <= steps.index("ready"):
            require(op is None, "unexpected operation before reservation")
        else:
            subject = "delivering" if step in ("delivering", "delivered") else "implementing"
            require(op == operation(run, subject), "operation subject mismatch")
    checked = parent["checked_at"] if index else run["started_at"]
    if step in EFFECTS:
        checked = max(checked, consumed(directory, run, step, parent))
    if step == "implementing":
        candidate = packet["new_candidate"]
        require(revision(candidate) and candidate != manifest["target"]["base"], "expected a changed candidate")
    if step in STAGE:
        proof = packet["proof"]
        require(isinstance(proof, dict) and proof.get("operation_id") == op, "wrong proof operation")
        pin = packet["receipt_sha256"]
        require(revision(pin) and len(pin) == 64, "missing trusted receipt pin")
        verify = verifier(directory / (step + ".receipt.json"), pin)
        targets = run["destinations"] if step in DELIVERY else None
        result = verify(manifest, candidate, proof, step, run["owner"], destinations=targets)
        require(result["checked_at"] >= checked, "out-of-order proof")
        checked = result["checked_at"]
        if step in ("reviewing", "verifying"):
            end = min(end, result["expires_at"], parent["valid_until"])
        if step == "delivered":
            end = run["observe_until"]
    next_state = steps[index+1] if index+1 < len(steps) else (
        "validated" if step == "delivered" else "local_complete")
    if next_state in EFFECTS:
        op = operation(run, next_state)
    return dict(state=next_state, candidate=candidate, operation_id=op, packet=digest(packet),
                valid_until=end, checked_at=checked)
