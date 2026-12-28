"""Read-only probes. The host resolves identities and reads authorized sources.
A sample is a lead, never a grade, an instruction, or an execution receipt.
"""
from collections import Counter, defaultdict

from contracts import digest, envelope, fields, message, require, revision, strings, token


# One cheap discriminating read per capability. Never construct commands from paths.
PROBES = {
    "01": ("reports", "Read affected user reports and independent reproduction attempts.",
           "Replay a supported failing path and an adjacent healthy path."),
    "02": ("triage", "Read closed duplicate decisions, canonical issues, reopenings and appeal routes.",
           "Audit duplicate correctness and test the appeal path with a maintainer."),
    "03": ("claims", "Read simultaneous active assignments grouped by shared outcome or contract.",
           "Reconcile overlapping owners, including intentional pairs and expired leases."),
    "04": ("runs", "Read dependency checks against the competing implementations.",
           "Trace both producers to the same consumer and replay a forbidden edge."),
    "05": ("runs", "Read test outcomes and execution counts for the affected consumer.",
           "Replay the original failure, healthy neighbor and a seeded regression."),
    "06": ("runs", "Read review checks pinned to the current candidate.",
           "Replay a material finding and confirm its resolution before delivery."),
    "07": ("runs", "Read required and cancelled jobs for overlapping changes.",
           "Compare same-change supersession with cross-change cancellation."),
    "08": ("integration", "Read required check runs for the PR head and both Git tree identities.",
           "Check required coverage and provenance on the actual integrated tree after a competing push."),
    "09": ("runs", "Read clean-install and upgrade checks for the supported environments.",
           "Replay clean and upgraded clients together, including missing dependencies."),
    "10": ("releases", "Identify publication destinations with their owner before sampling promotions.",
           "Compare promoted generations per destination. Confirm intended rollbacks and missing destinations."),
    "11": ("runs", "Read artifact lineage checks for the deployed consumer.",
           "Trace a known regression back to the exact source and artifact."),
    "12": ("queue", "Read arrivals, starts, retries and still-waiting items in one stage and window.",
           "Use measure with comparable queue and outcome windows before considering a limit change."),
}

READINGS = {
    "reports": "id expected actual reproduced",
    "triage": "id duplicate_of reopened appeal",
    "claims": "id owner contract",
    "runs": "id revision status executed",
    "integration": "id head_sha merge_sha head_tree merge_tree checks",
    "releases": "id destination generation published_at",
    "queue": "id stage queued_at started_at attempts",
}


def responses(bundle, repos, facts):
    if bundle is None:
        return {}
    message(bundle, "events", "as_of responses")
    now = bundle["as_of"]
    require(type(now) is int and now > 0 and (facts is None or now == facts["as_of"]),
            "use one observation clock")
    keys = {r["repo"] + "/" + code for r in repos for code in PROBES}
    require(isinstance(bundle["responses"], list), "expected read responses")
    result = {}
    for entry in bundle["responses"]:
        fields(entry, "finding request source host collected_at expires_at status records")
        key = entry["finding"]
        require(key in keys and key not in result and token(entry["source"]) and token(entry["host"])
                and revision(entry["request"]), "unknown, duplicate or invalid probe response")
        start, end = entry["collected_at"], entry["expires_at"]
        require(type(start) is int and type(end) is int and 0 < start < end, "invalid read window")
        require(entry["status"] in ("ok", "denied", "unavailable", "unsupported", "partial")
                and isinstance(entry["records"], list) and len(entry["records"]) <= 1000
                and (entry["status"] in ("ok", "partial") or not entry["records"]), "invalid read status")
        result[key] = entry
    return result


def _count(value):
    return type(value) is int and 0 <= value < 2**53


def _integration(record, base):
    keys = ("head_sha", "merge_sha", "head_tree", "merge_tree")
    require(all(revision(record[k]) for k in keys) and isinstance(record["checks"], list),
            "expected integration identities and check runs")
    required = {}
    seen = set()
    for check in record["checks"]:
        fields(check, "id head_sha required status")
        require(token(check["id"]) and check["id"] not in seen and (check["head_sha"] is None or revision(check["head_sha"]))
                and type(check["required"]) is bool and token(check["status"]), "invalid check run")
        seen.add(check["id"])
        if check["required"]:
            required[check["id"]] = check
    if record["merge_sha"] != base or any(c["head_sha"] and c["head_sha"] != record["head_sha"]
                                         for c in required.values()):
        return "revision_mismatch"
    if not required:
        return "no_required_runs"
    if any(c["head_sha"] is None for c in required.values()):
        return "unbound_checks"
    if any(c["status"] != "success" for c in required.values()):
        return "required_not_successful"
    return "matching_tree" if record["head_tree"] == record["merge_tree"] else "different_tree"


def _summarize(sensor, rows, base, collected):
    counts = Counter(sampled=len(rows))
    groups = defaultdict(list)
    seen = set()
    for row in rows:
        fields(row, READINGS[sensor])
        require(token(row["id"]) and row["id"] not in seen, "duplicate or invalid sample identity")
        seen.add(row["id"])
        if sensor == "integration":
            counts[_integration(row, base)] += 1
            counts["same_tree"] += int(row["head_tree"] == row["merge_tree"])
            counts["required_runs"] += sum(c["required"] for c in row["checks"])
        elif sensor == "runs":
            require(revision(row["revision"]) and token(row["status"]) and _count(row["executed"]),
                    "invalid run")
            if row["revision"] != base:
                counts["revision_mismatch"] += 1
            elif not row["executed"]:
                counts["empty"] += 1
            else:
                counts["success" if row["status"] == "success" else "other"] += 1
        elif sensor == "claims":
            require(token(row["owner"]) and token(row["contract"]), "invalid assignment")
            groups[row["contract"]].append(row["owner"])
        elif sensor == "queue":
            queued, started = row["queued_at"], row["started_at"]
            require(token(row["stage"]) and _count(queued) and 0 < queued <= collected and _count(row["attempts"])
                    and (started is None or (_count(started) and queued <= started <= collected)),
                    "invalid queue timing")
            groups[row["stage"]].append(queued)
            counts["waiting" if started is None else "started"] += 1
            counts["retries"] += max(row["attempts"] - 1, 0)
            name = "oldest_wait_seconds" if started is None else "max_start_delay_seconds"
            counts[name] = max(counts[name], (started or collected) - queued)
        elif sensor == "releases":
            require(token(row["destination"]) and _count(row["generation"]) and _count(row["published_at"])
                    and 0 < row["published_at"] <= collected, "invalid publication")
            groups[row["destination"]].append((row["published_at"], row["generation"]))
        elif sensor == "reports":
            require(all(type(row[k]) is bool for k in ("expected", "actual"))
                    and (row["reproduced"] is None or type(row["reproduced"]) is bool), "invalid report")
            counts["expected_and_actual"] += int(row["expected"] and row["actual"])
            counts["reproduced"] += int(row["reproduced"] is True)
            counts["untested"] += int(row["reproduced"] is None)
        elif sensor == "triage":
            require(token(row["duplicate_of"]) and row["duplicate_of"] != row["id"]
                    and type(row["reopened"]) is bool and type(row["appeal"]) is bool, "invalid duplicate")
            counts["reopened"] += int(row["reopened"])
            counts["no_appeal_observed"] += int(not row["appeal"])
    if sensor == "queue":
        require(len(groups) == 1, "separate queue stages")
    if sensor == "claims":
        counts["shared_contracts"] = sum(len(set(v)) > 1 for v in groups.values())
    if sensor == "releases":
        counts["destinations"] = len(groups)
        counts["comparisons"] = len(rows) - len(groups)
        for samples in groups.values():
            samples.sort()
            for previous, current in zip(samples, samples[1:]):
                require(previous[0] != current[0], "ambiguous publication order")
                counts["older_promotions"] += int(previous[1] > current[1])
    return dict(counts)


def _affected(path, code):
    if path.startswith(".github/ISSUE_TEMPLATE/"):
        return code in ("01", "02")
    if path.startswith(".github/workflows/"):
        return code in ("07", "08", "09", "10")
    return path.split("/")[-1] == "package.json" and code == "05"


def probe(repo, code, row, entry, now, reason=None):
    sensor, read, follow = PROBES[code]
    coverage = repo["coverage"]
    # Bind even a negative response to the precise question, policy and sampled bytes.
    request = digest([repo["repo"], repo["base"], repo["policy"], repo["fingerprint"],
                      code, sensor, READINGS[sensor], read])
    tools = coverage.get("leads", {})
    failed = coverage.get("unparsed", [])
    require(isinstance(tools, dict) and isinstance(failed, list)
            and all(isinstance(p, str) for p in failed), "invalid coverage")
    leads = [path for path, codes in tools.items() if code in codes]
    unparsed = [path for path in failed if _affected(path, code)]
    if reason is None:
        if row["level"] != "unknown":
            reason = "operating_evidence_needed"
        elif unparsed:
            reason = "unparsed_inputs"
        elif coverage.get("skipped"):
            reason = "partial_scan"
        elif leads:
            reason = "inspect_local_leads"
        elif code == "10":
            reason = "applicability_unconfirmed"
        else:
            reason = "no_local_match"
    result = dict(request=request, sensor=sensor, reason=reason, read=read, leads=leads,
                  fields=READINGS[sensor].split(), unparsed=unparsed,
                  status="not_requested", next=read, after_sample=follow)
    mechanisms = [m for m in coverage.get("mechanisms", []) if m["capability"] == code]
    if mechanisms:
        result["mechanisms"] = mechanisms
    if code in ("05", "07"):
        links = coverage.get("links", [])
        if links:
            result["references"] = links
    if entry is None:
        if reason in ("stale_fact", "wrong_snapshot", "conflicting_facts", "incomplete_scope"):
            result["next"] = row["observed"]
        elif coverage.get("empty_sample"):
            result.update(next="No readable inputs. Identify the intended root, parent check or scoped source.")
        elif unparsed and not coverage.get("yaml_available", True) and any(
                p.endswith((".yml", ".yaml")) for p in unparsed):
            result.update(reason="yaml_unavailable", next="Use a trusted PyYAML 6 environment and recollect this scope.")
        elif code in ("07", "08", "09", "10") and any(
                item["path"].startswith(".github/workflows/") for item in coverage.get("omissions", [])):
            result.update(reason="omitted_workflow", next="Review omitted workflow paths and obtain a bounded independent reading.")
        elif any(m["kind"] == "root-refusal" for m in mechanisms):
            result["next"] = "Identify the supported package command and request its executed count before crediting the root script."
        elif any(m["kind"] == "shared-group-review" for m in mechanisms):
            result["next"] = "Check callees and deployment effects before proposing changes to shared cancellation."
        elif reason == "inspect_local_leads":
            result["next"] = "Inspect the candidate tools as text and verify applicability before the host read."
        elif reason == "unparsed_inputs":
            result["next"] = "Check unparsed inventory paths and parser availability before the host read."
        elif reason == "partial_scan":
            result["next"] = "Resolve relevant skipped inputs or use a scoped guide before the host read."
        return result
    result.update(source=entry["source"], host=entry["host"], response=digest(entry),
                  collected_at=entry["collected_at"], expires_at=entry["expires_at"])
    if entry["request"] != request:
        result.update(status="wrong_snapshot", next="Recollect against the current request.")
    elif not entry["collected_at"] <= now < entry["expires_at"]:
        result.update(status="stale", next="Refresh this observation at the current clock.")
    elif entry["status"] != "ok":
        result.update(status=entry["status"], next="Use another authorized source or report the missing coverage.")
    elif not entry["records"]:
        result.update(status="empty", next="Check applicability and sample coverage with the owner.")
    else:
        summary = _summarize(sensor, entry["records"], coverage.get("git_head"), entry["collected_at"])
        if sensor == "queue":
            result["stage"] = entry["records"][0]["stage"]
            follow = "Verify runnable and actual start timestamps for this stage. Workflow start alone cannot measure runner wait."
        if summary.get("revision_mismatch"):
            result.update(status="revision_mismatch", next="Resolve the exact Git revision and repeat the read.")
        elif summary.get("no_required_runs"):
            result.update(status="missing_runs", summary=summary,
                          next="Confirm required checks and obtain retained run records for the reviewed candidate.")
        elif summary.get("unbound_checks"):
            result.update(status="unbound_checks", summary=summary,
                          next="Obtain per-run revision identities from the trusted check provider.")
        else:
            result.update(status="sampled", summary=summary, next=follow)
    return result


def capture(report, selected, reader, as_of):
    """Host API. Only an allowlisted reader supplied by trusted code can perform I/O."""
    message(report, "assessment", "snapshot findings coverage revisions limitations assessment_revision")
    rows = report["findings"]
    require(isinstance(rows, list) and digest(rows) == report["assessment_revision"]
            and strings(selected, lambda key: isinstance(key, str)), "invalid capture selection")
    index = {r["id"]: r for r in rows}
    require(len(index) == len(rows) and all(key in index and "probe" in index[key] for key in selected),
            "select unique investigations from this assessment")
    require(type(as_of) is int and as_of > 0, "use a positive UTC epoch")
    for key in selected:
        row = index[key]
        repo, base = row["target"]["repo"], row["target"]["base"]
        require(key == repo + "/" + row["capability"] and token(repo) and revision(base),
                "invalid read target")
        if PROBES[row["capability"]][0] in ("runs", "integration"):
            coverage = report["coverage"][repo]
            require(coverage.get("base_source") == "git-head" and coverage.get("git_head") == base
                    and row["fingerprint"] != base, "resolve Git HEAD before requesting revision-bound reads")
    events = []
    for key in selected:
        row = index[key]
        sensor = PROBES[row["capability"]][0]
        # Never pass target text, suggested commands, or an arbitrary tool name.
        reply = reader(key, sensor, row["target"]["base"])
        fields(reply, "host source collected_at expires_at status records")
        events.append(dict(reply, finding=key, request=row["probe"]["request"]))
    return envelope("events", as_of=as_of, responses=events)


def merged_pr(pr, merge_sha, head_tree, merge_tree):
    """Project a host PR read, discarding titles, descriptions, URLs and branch names."""
    require(pr["state"] == "merged" and isinstance(pr["checkRuns"], list)
            and type(pr["number"]) is int and pr["number"] > 0, "expected a merged pull request")
    checks = []
    for run in pr["checkRuns"]:
        # A PR-level head is not a per-job revision. Preserve that distinction.
        checks.append(dict(id=digest([run["name"], run.get("url")]), required=run["required"],
                           status=run["status"], head_sha=run.get("headSha")))
    return dict(id="pr:" + str(pr["number"]), head_sha=pr["headSha"], merge_sha=merge_sha,
                head_tree=head_tree, merge_tree=merge_tree, checks=checks)
