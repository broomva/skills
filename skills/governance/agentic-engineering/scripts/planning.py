"""Freeze advisory evidence, identify gaps and propose one bounded change per task."""

from pathlib import Path

import investigation

from contracts import (LIVE, SANDBOX, decode, digest, envelope, fields, message, plan_revision,
                       raw, require, revision, safe_path, strings, target, text, token, validate)

BOOK = decode(raw(Path(__file__).resolve().parents[1] / "references/strategies.json"))
LEVELS = {"unknown", "M0", "M1", "M2", "M3", "M4", "out-of-scope"}


def freeze(roots, guides=(), *, leads=True, inspect=()):
    from inventory import collect
    require(not guides or len(roots) == 1, "scope custom guides to one root")
    require(not inspect or len(roots) == 1, "scope inspected sources to one root")
    repos = []
    absolute = [root.absolute() for root in roots]
    for root in absolute:
        children = [str(p.relative_to(root)) for p in absolute if root in p.parents]
        repos.append(collect(root, guides, leads=leads, inspect=inspect, consumers=sorted(children)))
    by_root = dict(zip(absolute, repos))
    for root, repo in by_root.items():
        for edge in repo["coverage"]["links"]:
            if edge["status"] == "consumer-reference":
                child = by_root[root / edge["target"]]
                edge.update(consumer=child["repo"], fingerprint=child["fingerprint"])
                child["coverage"]["links"].append(dict(status="parent-reference", parent=repo["repo"],
                                                       fingerprint=repo["fingerprint"], caller=edge["caller"]))
    require(len({r["repo"] for r in repos}) == len(repos), "use distinct repository names")
    return envelope("inventory", repos=repos, snapshot=digest(repos))


def checked_inventory(data):
    message(data, "inventory", "repos snapshot")
    repos = data["repos"]
    require(isinstance(repos, list) and repos and digest(repos) == data["snapshot"],
            "empty or modified snapshot")
    seen = set()
    for r in repos:
        fields(r, "repo base policy fingerprint coverage signals sources")
        target({k: r[k] for k in ("repo", "base", "policy")})
        require(r["repo"] not in seen and revision(r["fingerprint"]), "invalid repository identity")
        seen.add(r["repo"])
        require(isinstance(r["signals"], dict) and set(r["signals"]) == set(BOOK),
                "expected all twelve capabilities")
        require(isinstance(r["sources"], list) and isinstance(r["coverage"], dict), "invalid inventory")
        links = {(s["path"], s["id"]) for s in r["sources"]}
        for row in r["signals"].values():
            fields(row, "level observed gap paths evidence")
            require(row["level"] in ("unknown", "M1", "M2") and text(row["observed"])
                    and (row["gap"] is None or token(row["gap"])), "invalid local signal")
            require(isinstance(row["paths"], list) and isinstance(row["evidence"], list)
                    and len(row["paths"]) == len(row["evidence"])
                    and all((p, e) in links for p, e in zip(row["paths"], row["evidence"])),
                    "unlinked evidence")
    return repos


def fact_index(bundle, repos):
    """Optional operator observations are scoped, replayable inputs, never execution proofs."""
    if bundle is None:
        return {}
    message(bundle, "facts", "as_of records")
    now = bundle["as_of"]
    require(type(now) is int and now > 0 and isinstance(bundle["records"], list), "invalid facts")
    by_repo = {r["repo"]: r for r in repos}
    index, original = {}, {}
    for f in bundle["records"]:
        fields(f, "repo fingerprint capability host path level disposition observation "
               "evidence source collected_at expires_at")
        require(f["repo"] in by_repo and f["capability"] in BOOK and revision(f["fingerprint"])
                and token(f["host"]) and token(f["source"]) and safe_path(f["path"])
                and strings(f["evidence"]) and text(f["observation"]), "invalid observation")
        require(f["level"] in LEVELS and f["disposition"] in ("preserve", "investigate", "repair", "exclude"),
                "invalid evidence level or decision")
        require((f["level"] == "out-of-scope") == (f["disposition"] == "exclude")
                and (f["level"] != "unknown" or f["disposition"] == "investigate"), "unsupported decision")
        require(type(f["collected_at"]) is int and type(f["expires_at"]) is int
                and 0 < f["collected_at"] < f["expires_at"], "invalid observation window")
        key = f["repo"], f["capability"]
        fresh = (f["fingerprint"] == by_repo[f["repo"]]["fingerprint"]
                 and f["collected_at"] <= now < f["expires_at"])
        # Never combine hosts, paths or multiple origins into a stronger single rating.
        if original.setdefault(key, f) != f or index.get(key) == "conflicting_facts":
            index[key] = "conflicting_facts"
        elif not fresh:
            index[key] = "stale_fact" if f["fingerprint"] == by_repo[f["repo"]]["fingerprint"] else "wrong_snapshot"
        else:
            index[key] = f
    return index


def assess(data, facts=None, events=None):
    repos = checked_inventory(data)
    extra = fact_index(facts, repos)
    readings = investigation.responses(events, repos, facts)
    findings = []
    for repo in repos:
        for code, recipe in BOOK.items():
            signal = repo["signals"][code]
            key = repo["repo"], code
            row = dict(signal, disposition="investigate", host="local", source="static",
                       confidence="inferred" if signal["gap"] else "unknown")
            reason = None
            if key in extra:
                f = extra[key]
                if isinstance(f, str):
                    reason = f
                    row.update(level="unknown", confidence="unknown",
                               observed={"stale_fact": "Refresh the expired or future observation.",
                                         "wrong_snapshot": "Recollect the fact on this inventory.",
                                         "conflicting_facts": "Reconcile conflicting observations."}[reason])
                elif (signal["gap"] and f["disposition"] == "preserve"
                      and set(signal["paths"]) != {f["path"]}):
                    reason = "incomplete_scope"
                    row.update(level="unknown", confidence="unknown",
                               observed="The preserve observation does not cover all flagged paths.")
                else:
                    row.update(level=f["level"], disposition=f["disposition"], observed=f["observation"],
                               host=f["host"], source=f["source"], confidence="reported",
                               paths=[f["path"]], evidence=f["evidence"])
                    if f["level"] == "unknown":
                        reason = "reported_unknown"
            finding = "/".join(key)
            if row["disposition"] == "investigate":
                row["probe"] = investigation.probe(repo, code, row, readings.get(finding),
                                                    events["as_of"] if events else None, reason)
            else:
                require(finding not in readings, "separate observations from a disposition")
            findings.append(dict(row, id=finding, capability=code, recipe=recipe,
                                 owner="maintainer", dependencies=["current-inputs", "independent-proof"],
                                 target={k: repo[k] for k in ("repo", "base", "policy")},
                                 fingerprint=repo["fingerprint"]))
    findings.sort(key=lambda f: (f["disposition"] != "repair", not f["gap"],
                                  f["disposition"] != "investigate", f["id"]))
    return envelope("assessment", snapshot=data["snapshot"], findings=findings,
                    coverage={r["repo"]: r["coverage"] for r in repos},
                    revisions={r["repo"]: r["base"] for r in repos},
                    limitations=["Local configuration cannot establish enforcement or benefit.",
                                 "Resolve unverified hosts, paths and competing explanations independently."],
                    assessment_revision=digest(findings))


def plan(report, selected=None, scope=None, live=False, owner=None):
    message(report, "assessment", "snapshot findings coverage revisions limitations assessment_revision")
    rows = report["findings"]
    require(isinstance(rows, list) and rows and digest(rows) == report["assessment_revision"],
            "empty or modified assessment")
    require(not (live or scope) or selected, "scope and delivery require one selected finding")
    owner = owner or "maintainer"
    require(token(owner), "invalid owner")
    work = []
    for row in rows:
        if selected and row["id"] != selected:
            continue
        recipe = BOOK[row["capability"]]
        require(row["recipe"] == recipe, "strategy library changed, reassess")
        action = row["disposition"]
        require(action in ("preserve", "investigate", "repair", "exclude"), "invalid disposition")
        candidate = action == "repair" or (row["gap"] and row["confidence"] == "inferred")
        item = {"id": row["id"], "owner": owner, "decision": action, "observed": row["observed"],
                "diagnostic": recipe["question"], "alternative": recipe["alternative"],
                "strategy": recipe["strategy"], "repair": recipe["repair"], "expand": recipe["expand"],
                "retire": recipe["retire"], "acceptance": recipe["acceptance"], "undo": recipe["undo"],
                "evidence": row["evidence"], "scope": scope or row["paths"], "depends_on": []}
        if "probe" in row:
            item["probe"] = row["probe"]
        if candidate and not item["scope"]:
            item["blocker"] = "confirm a bounded write scope"
        elif candidate:
            require(not live or action == "repair", "live planning requires a confirmed repair")
            item["manifest"] = manifest(row, recipe, item["scope"], live)
            # Earlier conflicts are prerequisites, so edges cannot form a cycle.
            for previous in work:
                if "manifest" not in previous:
                    continue
                left = previous["manifest"]
                same_repo = left["target"]["repo"] == row["target"]["repo"]
                overlap = any((p + "/").casefold().startswith((q + "/").casefold())
                              or (q + "/").casefold().startswith((p + "/").casefold())
                              for p in item["scope"] for q in previous["scope"])
                if same_repo and overlap:
                    item["depends_on"].append(previous["id"])
        elif action == "investigate":
            item["blocker"] = row.get("probe", {}).get("next", "obtain applicable evidence before proposing a write")
        work.append(item)
    require(work and (not selected or len(work) == 1), "unknown or ambiguous finding")
    return envelope("plan", work=work, revisions=report["revisions"],
                    stop=["stale inputs", "uncertain effect", "unavailable authority", "exhausted budget"])


def manifest(row, recipe, scope, live):
    code = row["capability"]
    task = f'ae-{code}-{digest([row, scope, live])[:16]}'
    plan = envelope("manifest", task=task, finding=row["gap"] or "capability-" + code,
                    strategy=recipe["strategy"], target=row["target"], scope=scope,
                    objective=recipe["acceptance"], claims=recipe["claims"], undo=recipe["undo"],
                    effects=LIVE if live else SANDBOX,
                    forbidden=["weaken-protections"] + ([] if live else ["publish"]),
                    requires=["reproduced-gap", "approved-scope", "independent-contract"],
                    evidence=list(dict.fromkeys([*row["evidence"], "snapshot:" + row["fingerprint"]])),
                    contract="contract:" + task, budget={"attempts": 3, "seconds": 900},
                    follow_up="Confirm exposure and retained benefit independently after delivery.")
    plan["manifest_revision"] = plan_revision(plan)
    return validate(plan)
