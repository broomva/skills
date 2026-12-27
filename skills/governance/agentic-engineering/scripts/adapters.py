"""Reduce normalized host exports to narrow, reproducible mechanism observations."""

from contracts import fields, require, revision, strings, text, token
from investigation import _summarize


def count(n):
    return type(n) is int and 0 <= n < 2**53


def array(rows):
    require(isinstance(rows, list) and 0 < len(rows) <= 1000, "expected a bounded, nonempty sample")
    return rows


def controls(data):
    """Two different challenges, both exercised. A test count alone cannot pass."""
    fields(data, "negative rejected neighbor accepted")
    require(token(data["negative"]) and token(data["neighbor"]) and data["negative"] != data["neighbor"]
            and data["rejected"] is True and data["accepted"] is True, "unverified controls")


def bstack(data, row, at):
    fields(data, "executed failed controls")
    controls(data["controls"])
    require(count(data["executed"]) and data["executed"] and count(data["failed"])
            and not data["failed"], "empty or failing harness")
    return f"Control replay passed {data['executed']} checks.", "Verify adoption and escapes on live changes."


def environment(data, row, at):
    fields(data, "platform versions isolated adjusted controls")
    controls(data["controls"])
    require(token(data["platform"]) and strings(data["versions"]) and data["isolated"] is True
            and type(data["adjusted"]) is bool, "invalid environment")
    scope = "adjusted" if data["adjusted"] else "original"
    return (f"Isolated {scope} fixture on {data['platform']} passed both controls.",
            "Repeat the unmodified case across supported hosts and upgrade paths.")


def maestro(data, row, at):
    fields(data, "claims history controls")
    controls(data["controls"])
    summary = _summarize("claims", array(data["claims"]), row["target"]["base"], at)
    owners = {c["owner"] for c in data["claims"]}
    require(len(owners) > 1 and not summary["shared_contracts"], "unresolved writer collision")
    seen = set()
    for event in array(data["history"]):
        fields(event, "id owner event")
        require(token(event["id"]) and event["id"] not in seen and event["owner"] in owners
                and event["event"] in ("claimed", "submitted", "cancelled", "expired", "recovered"),
                "invalid execution history")
        seen.add(event["id"])
    recovered = sum(e["event"] == "recovered" for e in data["history"])
    return (f"Assignment replay sampled {len(owners)} owners and {recovered} recovery events.",
            "Compare all eligible writers with broker claims and replay expired-owner recovery.")


def github(data, row, at):
    code = row["capability"]
    if code == "10":
        fields(data, "releases controls")
        controls(data["controls"])
        stats = _summarize("releases", array(data["releases"]), row["target"]["base"], at)
        require(stats["comparisons"] and not stats.get("older_promotions"), "unverified promotion order")
        return "Observed ordered promotions within a destination.", "Replay competing promotions and rollback."
    if code == "06":
        fields(data, "head reviewed controls")
        controls(data["controls"])
        require(data["head"] == data["reviewed"] == row["target"]["base"], "stale review")
        return "Matched review to the candidate.", "Check material resolutions and escaped defects."
    fields(data, "head base candidate parents landed tested_tree landed_tree required jobs")
    require(all(revision(data[k]) for k in ("head", "base", "candidate", "landed", "tested_tree", "landed_tree"))
            and data["landed"] == row["target"]["base"] and data["tested_tree"] == data["landed_tree"]
            and data["parents"] == [data["base"], data["head"]]
            and len({data["base"], data["head"], data["candidate"]}) == 3,
            "unverified integration identity")
    require(strings(data["required"], text), "missing required checks")
    names = set()
    bound = 0
    for job in array(data["jobs"]):
        fields(job, "name status tested")
        require(text(job["name"]) and job["name"] not in names and job["status"] == "success"
                and job["tested"] in (None, data["candidate"]), "failed, conflicting or duplicate job")
        names.add(job["name"])
        bound += int(job["tested"] is not None)
    require(names == set(data["required"]) and bound, "insufficient check coverage")
    return (f"Candidate parents and landed tree matched. {bound} of {len(names)} required jobs bound.",
            "Bind every missing job and replay a competing push." if bound < len(names)
            else "Replay a competing push to test stale-result rejection.")


def outcomes(data, row, at):
    fields(data, "cutoff eligible adopted retained reverted regressed unknown supervision_seconds controls")
    controls(data["controls"])
    require(count(data["cutoff"]) and 0 < data["cutoff"] <= at
            and all(count(data[k]) for k in ("eligible", "retained", "reverted", "regressed", "unknown"))
            and 0 < data["eligible"] == sum(data[k] for k in ("retained", "reverted", "regressed", "unknown"))
            and (data["adopted"] is None or count(data["adopted"]) and data["adopted"] <= data["eligible"])
            and (data["supervision_seconds"] is None or count(data["supervision_seconds"])),
            "invalid cohort or denominator")
    seconds = data["supervision_seconds"]
    rate = "unknown"
    if seconds and data["unknown"] == 0 and data["adopted"] is not None:
        rate = f"{3600 * data['retained'] / seconds:.3g}"
    return (f"Reader replay at cutoff {data['cutoff']} kept {data['unknown']} of {data['eligible']} "
            f"outcomes unknown. Retained per supervision hour in sample = {rate}.",
            "Collect comparable live cohorts including bypasses, pending items and supervision. Hold capacity.")


ADAPTERS = {
    "maestro": (maestro, {"03"}),
    "bstack": (bstack, {"01", "02", "04", "05", "06", "07", "09", "10", "11"}),
    "github": (github, {"06", "07", "08", "10"}),
    "environment": (environment, {"09"}),
    "outcomes": (outcomes, {"12"}),
}
