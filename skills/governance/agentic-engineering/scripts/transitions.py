"""Shared success transitions. Callers own persistence, fences and effect issuance."""

from contracts import SANDBOX, VerificationError, require, revision, token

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


def advance(manifest, state, req, verify, reserve):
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
        state.update(operation_id=reserve(), issued=False)
        if step == "ready":
            require(state["attempts_left"] > 0, "no attempts remaining")
            state.update(attempts_left=state["attempts_left"] - 1, edit_id=state["operation_id"])
    if step == "delivering":
        # Retain the publication ID as the subject of delayed proof only.
        state["observation_only"] = True
    state["state"] = STEPS[step][2]
    if step == "verifying" and manifest["effects"] == SANDBOX:
        state["state"] = "local_complete"
