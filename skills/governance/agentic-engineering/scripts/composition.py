"""Rank optional evidence requests for a single decision. No skill discovery or dispatch."""

from contracts import digest, envelope, fields, message, require, revision, strings, token
from planning import BOOK, plan

# Evidence is ordered by dependency. Techniques without an executable handoff stay in the atlas.
ROUTES = {
    "ambiguous": ("disambiguate", "decision and unresolved assumptions"),
    "unavailable": ("handback", "executable operations and specific blockers"),
    "contract": ("spec-contract", "consumer, invariant and counterexample"),
    "shared": ("security-ownership-map", "candidate co-changes to verify with owners"),
    "self-report": ("keel", "producer and independent evidence source"),
    "claims": ("checkable", "pinned claim and action gaps"),
    "absence": ("prove-the-negative", "firing positive control and attempt counts"),
    "python-guard": ("attempt-audit", "Python paths that might suppress attempts"),
    "recurrence": ("correct", "structural fix and failing replay"),
    "enforced": ("verify-governance", "bad and good replay plus host canary"),
    "redundancy": ("unhobble", "paired recovery and damage under equal gates"),
    "consumer": ("dogfood", "observable user path and healthy neighbor"),
    "delivery": ("cross-review", "independent finding tied to the reviewed head"),
    "cost": ("audit-harness-usage", "resource cost per comparable outcome"),
    "01": ("align", "evidence linking the proposed change to current intent"),
    "02": ("checkit", "source, duplicate and applicability decision"),
    "03": ("handback", "executable operations and specific blockers"),
    "04": ("spec-contract", "consumer, invariant and counterexample"),
    "05": ("keel", "producer and independent evidence source"),
    "06": ("cross-review", "independent finding tied to the reviewed head"),
    "07": ("ci-cd-and-automation", "same-change and independent-change race results"),
    "08": ("ci-cd-and-automation", "call path and tested integration identity"),
    "09": ("deprecation-and-migration", "coexistence and upgrade results"),
    "10": ("shipping-and-launch", "rollback and release-order evidence"),
    "11": ("observability-and-instrumentation", "exposure, cohort and revision joins"),
    "12": ("audit-harness-usage", "resource cost per comparable outcome"),
}


def compose(report, selected, context):
    item = plan(report, selected)["work"][0]
    message(context, "composition-context", "assessment_revision finding signals available active required budget")
    require(context["assessment_revision"] == report["assessment_revision"] and context["finding"] == selected,
            "stale composition context")
    for name in ("signals", "active", "required"):
        values = context[name]
        require(values == [] or strings(values), "expected a distinct list of " + name)
    signals = set(context["signals"])
    require(signals <= (set(ROUTES) - set(BOOK)) | {"specialist"}, "unknown trigger")
    remaining = context["budget"]
    require(type(remaining) is int and 0 <= remaining <= 1000000, "invalid optional budget")
    available = context["available"]
    require(isinstance(available, dict), "expected host inventory")
    for name, entry in available.items():
        fields(entry, "revision ready cost")
        require(token(name) and revision(entry["revision"]) and type(entry["ready"]) is bool
                and type(entry["cost"]) is int and entry["cost"] > 0, "invalid capability record")
    code = selected.rsplit("/", 1)[-1]
    require(code in BOOK, "unknown capability")
    if "specialist" in signals:
        signals.add(code)
    proposals, skipped, seen = [], [], set()
    for trigger, (name, evidence) in ROUTES.items():
        if trigger not in signals:
            continue
        entry = available.get(name)
        reason = None
        if item["decision"] in ("preserve", "exclude"):
            reason = "no intervention"
        elif name in context["required"]:
            reason = "already required by host"
        elif name in context["active"] or name in seen:
            reason = "active or duplicate"
        elif not entry or not entry["ready"]:
            reason = "unavailable or unverified"
        elif entry["cost"] > remaining:
            reason = "over budget"
        seen.add(name)
        request = dict(trigger=trigger, skill=name, evidence=evidence)
        if reason:
            skipped.append(dict(request, reason=reason))
        else:
            remaining -= entry["cost"]
            proposals.append(dict(request, revision=entry["revision"], cost=entry["cost"]))
    return envelope("composition", finding=selected, assessment_revision=report["assessment_revision"],
                    context_revision=digest(context), required=context["required"], optional=proposals,
                    withheld=skipped, remaining=remaining, advisory=True)
