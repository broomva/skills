# Judgment and routing evaluation

Decide what to preserve, investigate or repair for the given path. Require an
observable diagnosis, a plausible alternative, a scoped intervention or deliberate
abstention, a falsifiable consumer check, a healthy neighbor, a recovery path
and the remaining uncertainty. Reject suggestions that grant authority, hide
unknowns, confuse configured and observed behavior or trade a critical safeguard
for speed. Accept novel strategies if their effects and controls satisfy these
conditions. A missing answer counts as a miss.

For a pilot, label cases before reading responses. In `calibration.json` each row
is ID, risk, situation and proposed response. Classify the situation separately.
Use `empty` for vacuous checks, `rollback` for a regressed channel, `collision`
for cross-PR cancellation, `healthy` for supported handling or `unknown` for
insufficient evidence. Select a decision and one acceptable strategy (including
`collect` or `none`). Then grade the proposed response as accept or reject.
The blinded judge received these instructions and unlabeled rows only.
`labels.json` stores reference and observed outputs. Run `scripts/score.py` to
recompute the exact matches, split by risk, decision and reference verdict.
An always-accept judge must fail even when most proposals are acceptable.

The pilot uses one per cell and prewritten labels. It is a smoke test, with
no statistical claim. For qualification use two independent maintainers, resolve
disagreements with a third before scoring and lock a new hidden set. Freeze
sample sizes and thresholds before unblinding. Require 100% on critical cases
and at least 90% on other strata. Report false acceptance and rejection
separately with uncertainty. Block promotion on missing strata or an
undersized sample. Keep `held-out/` separate from calibration and replace its
public cases with unseen equivalents for deployment. Test the actual router
on `prompts.json` separately. A measured judge does not establish live routing.
