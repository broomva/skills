"""Pure, advisory calculations over host-supplied observations and paired evaluations."""

from collections import Counter, defaultdict
from math import ceil, isfinite, log, sqrt


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _shape(obj, required, optional=""):
    keys = set(required.split())
    _require(isinstance(obj, dict) and keys <= obj.keys() <= keys.union(optional.split()),
             f"expected fields {required}, optional {optional or 'none'}")


def _strings(*values):
    _require(all(isinstance(v, str) and v.strip() for v in values), "expected nonempty text")


def _integer(value, minimum=0):
    _require(type(value) is int and minimum <= value <= 2**53 - 1, "invalid integer")


def _number(value, maximum=2**53 - 1):
    _require(type(value) in (int, float) and 0 <= value <= maximum, "invalid number")


def _header(payload, kind, required, optional=""):
    _shape(payload, "schema kind as_of context " + required, optional)
    _require(payload["schema"] == "agentic-engineering/1" and payload["kind"] == kind,
             "incompatible schema or kind")
    _integer(payload["as_of"])
    context = payload["context"]
    _shape(context, "id target revisions environment process host model tools workload risk actor")
    revisions = context["revisions"]
    _require(isinstance(revisions, dict) and revisions, "expected pinned revisions")
    _strings(*revisions, *revisions.values(), *(v for k, v in context.items() if k != "revisions"))
    return context, payload["as_of"]


# Each partition exhausts known outcomes. The first category is the numerator.
_PARTITIONS = {
    "completion": ("arc", "independent rescued blocked timed_out failed"),
    "tool": ("attempt", "unexpected success refused bad_invocation missing_input outage"),
    "coordination": ("outcome", "lost distinct disputed"),
    "evidence": ("candidate", "gap verified"),
    "review": ("finding", "valid invalid disputed"),
    "outcome": ("change", "retained partial reversed superseded"),
}
_UNITS = {key: unit for key, (unit, _) in _PARTITIONS.items()}
_UNITS.update(interruption="arc", queue="completion")


def _metric(row):
    signal, counts, eligible = row["signal"], row["counts"], row["eligible"]
    if not eligible and not counts:
        return {"numerator": None, "value": None}
    known = eligible - row["missing"] if eligible is not None else None
    if signal == "queue":
        _shape(counts, "arrivals wait_minutes oldest_minutes reviewer_minutes abandoned "
               "censored slots unsafe_releases guard_worsened")
        for field in ("arrivals", "abandoned", "censored", "unsafe_releases"):
            _integer(counts[field])
        _integer(counts["slots"], 1)
        _require(type(counts["guard_worsened"]) is bool, "invalid guard")
        _number(counts["oldest_minutes"])
        _number(counts["reviewer_minutes"])
        waits = counts["wait_minutes"]
        _require(isinstance(waits, list) and (known is None or len(waits) == known),
                 "wait sample mismatch")
        for wait in waits:
            _number(wait)
        if not eligible:
            return {"numerator": None, "value": None}
        waits = sorted(waits)
        return {"numerator": counts["arrivals"], "value": counts["arrivals"] - eligible,
                "p50_minutes": waits[ceil(known * .50) - 1] if known else None,
                "p95_minutes": waits[ceil(known * .95) - 1] if known else None}
    if signal == "interruption":
        _shape(counts, "preventable clarification credentials approval denied owner_minutes")
        _number(counts["owner_minutes"])
        for field in counts.keys() - {"owner_minutes"}:
            _integer(counts[field])
        return {"numerator": counts["preventable"],
                "value": 100 * counts["preventable"] / eligible if eligible else None}
    _, fields = _PARTITIONS[signal]
    _shape(counts, fields)
    for count in counts.values():
        _integer(count)
    _require(known is None or sum(counts.values()) == known, "counts must total eligible minus missing")
    numerator = counts[fields.split()[0]]
    return {"numerator": numerator, "value": numerator / eligible if eligible else None}


def _observation(row, context, now):
    _shape(row, "id signal context_id sensor version window event_at collected_at expires_at "
           "source origin trust_domain failure_mode decision eligible missing exclusions counts", "error")
    _strings(*(row[k] for k in ("id", "signal", "sensor", "version", "source", "origin",
                                "trust_domain", "failure_mode", "decision")))
    _require(row["context_id"] == context["id"] and row["signal"] in _UNITS,
             "unmatched context or unsupported signal")
    window = row["window"]
    _require(isinstance(window, list) and len(window) == 2, "expected [start, end]")
    start, end = window
    for t in (start, end, row["event_at"], row["collected_at"], row["expires_at"]):
        _integer(t)
    _require(start < end, "window must have positive exposure")
    _require(isinstance(row["counts"], dict) and isinstance(row["exclusions"], list),
             "expected counts and exclusions")
    for exclusion in row["exclusions"]:
        _shape(exclusion, "count reason authority")
        _integer(exclusion["count"], 1)
        _strings(exclusion["reason"], exclusion["authority"])
    reasons = set()
    _integer(row["missing"])
    if row["eligible"] is not None:
        _integer(row["eligible"], row["missing"])
    if not row["eligible"]:
        reasons.add("no_denominator")
    if row["missing"]:
        reasons.add("missing")
    if "error" in row:
        _strings(row["error"])
        reasons.add("collection_error")
    if not end <= row["event_at"] <= row["collected_at"] <= now < row["expires_at"]:
        reasons.add("stale_or_out_of_order")
    if context["actor"] in (row["origin"], row["trust_domain"]):
        reasons.add("self_report")
    return reasons, _metric(row)


def _summarize(records):
    records.sort(key=lambda item: item[0]["id"])
    row, _, metric = records[0]
    reasons = set().union(*(errors for _, errors, _ in records))
    for key in ("origin", "trust_domain", "source"):
        if len({entry[key] for entry, _, _ in records}) < len(records):
            reasons.add("correlated")
    for other, _, _ in records[1:]:
        if any(row[k] != other[k] for k in ("eligible", "missing", "exclusions", "counts", "decision")):
            reasons.add("conflict")
    # A direct safety observation can survive an incomplete denominator.
    # Keep it separate from aggregate statistics or a capacity recommendation.
    unsafe = any(r["signal"] == "queue" and r["counts"].get("unsafe_releases", 0) > 0
                 and errors <= {"no_denominator", "missing"} for r, errors, _ in records)
    if reasons:
        metric = {name: None for name in metric}
    units = {"queue": "net_arrivals", "interruption": "requests_per_100_arcs"}
    return {"signal": row["signal"], "sample_unit": _UNITS[row["signal"]],
            "unit": units.get(row["signal"], "fraction"),
            "window": row["window"], "eligible": row["eligible"], "missing": row["missing"],
            "sources": [source for source, _, _ in records], **metric,
            "unsafe_release": unsafe,
            "status": "unknown" if reasons else "observed", "reasons": sorted(reasons),
            "probe": "Replay the window from an independent calibrated source." if reasons else None}


def _comparable(samples):
    receipts = set()
    instruments = set()
    for sample in samples:
        instruments.add(frozenset((s["sensor"], s["version"], s["origin"], s["trust_domain"])
                                  for s in sample["sources"]))
        for source in sample["sources"]:
            if source["source"] in receipts:
                return False
            receipts.add(source["source"])
    return len(instruments) == 1


def _intervention(entry, index):
    stages = ("observation_id", "recommendation", "authorization", "application", "effect_id")
    _shape(entry, stages[0], " ".join(stages[1:]) + " declined reversed")
    links = [stage for stage in stages if stage in entry]
    _require(links == list(stages[:len(links)]), "broken intervention chain")
    _strings(*(entry[k] for k in links))
    for flag, length in (("declined", 2), ("reversed", 4)):
        _require(type(entry.get(flag, False)) is bool, "invalid disposition")
        if entry.get(flag):
            _require(len(links) == length or (flag == "reversed" and len(links) > length),
                     "inconsistent disposition")
    states = ("missed", "awaiting_authorization", "authorized", "no_follow_up", "followed_up")
    status = states[len(links) - 1]
    if entry.get("declined"):
        status = "declined"
    if entry.get("reversed"):
        status = "reversed"
    initial = index.get(entry["observation_id"])
    _require(initial is not None, "unknown observation")
    if initial["status"] != "observed":
        status = "unverified"
    if "effect_id" in entry:
        effect = index.get(entry["effect_id"])
        _require(effect is not None, "unknown follow-up")
        start, end = initial["window"]
        after_start, after_end = effect["window"]
        if (effect["status"] != "observed" or effect["signal"] != initial["signal"]
                or after_start < end or after_end - after_start != end - start
                or not _comparable([initial, effect])):
            status = "unverified"
    return {**entry, "status": status, "attribution": "unestablished"}


def _capacity(policy, signals, now):
    queue = [s for s in signals if s["signal"] == "queue"]
    shadow = {"mode": "shadow", "suggested": None}
    if any(s["unsafe_release"] for s in queue):
        return {**shadow, "action": "interrupt", "reason": "unsafe_release"}
    if policy is None:
        return {**shadow, "action": "observe", "reason": "uncalibrated"}
    fields = "baseline current minimum maximum step min_samples windows window_seconds"
    _shape(policy, fields + " cooldown_windows last_change_at overload_minutes recovery_minutes")
    for key in fields.split():
        _integer(policy[key], 1)
    _integer(policy["last_change_at"])
    _integer(policy["cooldown_windows"])
    high, low = policy["overload_minutes"], policy["recovery_minutes"]
    _number(high)
    _number(low)
    current, baseline, floor = policy["current"], policy["baseline"], policy["minimum"]
    _require(low < high and floor <= min(current, baseline)
             and max(current, baseline) <= policy["maximum"], "invalid thresholds")
    n, width = policy["windows"], policy["window_seconds"]
    ready = policy["last_change_at"] + width * policy["cooldown_windows"]
    recent = sorted(queue, key=lambda s: s["window"][1])[-n:]
    freeze = {**shadow, "action": "freeze", "reason": "coverage_or_guard"}
    if len(recent) < n or now - recent[-1]["window"][1] >= width or not _comparable(recent):
        return freeze
    previous_end = recent[0]["window"][0]
    waits = []
    for s in recent:
        start, end = s["window"]
        counts = s["sources"][0]["counts"]
        if (s["status"] != "observed" or s["eligible"] < policy["min_samples"]
                or start < ready or start != previous_end or end - start != width
                or counts["slots"] != current or counts["censored"] or counts["guard_worsened"]):
            return freeze
        waits.append(s["p95_minutes"])
        previous_end = end
    suggested = current
    if min(waits) > high:
        suggested = max(floor, current - policy["step"])
    elif current < baseline and max(waits) < low:
        suggested = min(baseline, current + policy["step"])
    return {**shadow, "action": "hold" if suggested == current else "review",
            "suggested": suggested, "p95_minutes": waits}


def measure(payload: dict) -> dict:
    """Keep each context and exposure separate. Do not sum overlapping observations."""
    context, now = _header(payload, "observations", "observations", "interventions capacity")
    _require(isinstance(payload["observations"], list), "expected observations array")
    rows, buckets = {}, defaultdict(list)
    for row in payload["observations"]:
        reasons, metric = _observation(row, context, now)
        if row["id"] in rows:
            _require(rows[row["id"]] == row, "observation identity changed")
            continue
        rows[row["id"]] = row
        key = (row["signal"], *row["window"])
        buckets[key].append((row, reasons, metric))
    signals = [_summarize(buckets[key]) for key in sorted(buckets)]
    index = {row["id"]: signal for signal in signals for row in signal["sources"]}
    interventions = payload.get("interventions", [])
    _require(isinstance(interventions, list), "expected interventions array")
    links = [_intervention(entry, index) for entry in interventions]
    _require(len({entry["observation_id"] for entry in links}) == len(links), "duplicate trigger")
    complete = signals and all(s["status"] == "observed" for s in signals)
    return {"as_of": now, "context": context, "status": "observed" if complete else "unknown",
            "signals": signals, "interventions": links,
            "intervention_counts": dict(Counter(link["status"] for link in links)),
            "capacity": _capacity(payload.get("capacity"), signals, now)}


_ARMS = ("baseline", "candidate")
_BURDEN = ("cost", "elapsed_seconds", "attempts", "interruptions", "context_tokens", "review_minutes")
_DESIGN = ("held_out", "leak_free", "isolated", "randomized")


def _panel(protocol, context):
    _shape(protocol, "id baseline candidate budget permissions shield evaluator held_out "
           "leak_free isolated randomized min_tasks loss_margin minimum_gain baseline_variation "
           "max_damage target repeats tasks")
    _strings(*(protocol[k] for k in ("id", "baseline", "candidate", "budget",
                                     "permissions", "shield", "evaluator")))
    _require(protocol["baseline"] != protocol["candidate"], "expected distinct variants")
    _require(protocol["evaluator"] not in (context["model"], context["actor"],
                                          protocol["baseline"], protocol["candidate"]),
             "self-certified evaluation")
    _require(all(type(protocol[field]) is bool for field in _DESIGN), "invalid design flag")
    _require(protocol["target"] in ("resolution", "cost"), "invalid benefit target")
    for field in ("loss_margin", "minimum_gain", "baseline_variation", "max_damage"):
        _number(protocol[field], 1)
    _integer(protocol["min_tasks"], 1)
    _integer(protocol["repeats"], 1)
    tasks = protocol["tasks"]
    _require(isinstance(tasks, dict) and tasks, "missing task manifest")
    index = {}
    for group, members in tasks.items():
        _require(isinstance(members, list) and members, "missing task class")
        _strings(group, *members)
        for task in members:
            _require(task not in index, "task appears twice")
            index[task] = group
    return index


def _outcome(arm, run, context, protocol, now, receipts):
    if run is None:
        return None
    _shape(run, "context_id protocol_id variant judge receipt event_at expires_at "
           "status critical_failure " + " ".join(_BURDEN))
    _require(run["context_id"] == context["id"] and run["protocol_id"] == protocol["id"]
             and run["variant"] == protocol[arm] and run["judge"] == protocol["evaluator"],
             "unmatched configuration, variant or judge")
    _strings(run["receipt"])
    _require(run["receipt"] not in receipts, "reused receipt")
    receipts.add(run["receipt"])
    _integer(run["event_at"])
    _integer(run["expires_at"])
    _require(run["status"] in ("solved", "failed", "timeout", "abandoned"), "invalid outcome")
    _require(type(run["critical_failure"]) is bool, "invalid critical flag")
    for key in _BURDEN:
        if run[key] is None:
            continue
        if key in ("attempts", "interruptions", "context_tokens"):
            _integer(run[key], int(key == "attempts"))
        else:
            _number(run[key])
    if not run["event_at"] <= now < run["expires_at"]:
        return None
    return run


def _arm_report(pairs, name, starts):
    runs = [pair[name] for pair in pairs if pair[name] is not None]
    counts = Counter(run["status"] for run in runs)
    completed = counts["solved"] + counts["failed"]
    totals = {}
    for key in _BURDEN:
        values = [run[key] for run in runs if run[key] is not None]
        totals[key] = sum(values) if len(values) == starts else None
    return {**totals, **{k: counts[k] for k in ("solved", "failed", "timeout", "abandoned")},
            "missing": starts - len(runs), "resolution": counts["solved"] / starts,
            "completed_quality": counts["solved"] / completed if completed else None,
            "critical_failures": sum(run["critical_failure"] for run in runs)}


def _compare_class(protocol, group, pairs):
    tasks = len(protocol["tasks"][group])
    starts = tasks * protocol["repeats"]
    arms = {arm: _arm_report(pairs, arm, starts) for arm in _ARMS}
    baseline, candidate = arms["baseline"], arms["candidate"]
    preserved = sum(all(pair[k] and pair[k]["status"] == "solved" for k in _ARMS)
                    for pair in pairs)
    unmatched = sum(pair["baseline"] is None and pair["candidate"] is not None
                    and pair["candidate"]["status"] == "solved" for pair in pairs)
    wins = candidate["solved"] - preserved - unmatched
    damage = baseline["solved"] - preserved
    # Repeats are balanced by design. Each task contributes one mean in [-1,1].
    # A solved candidate with no valid baseline is not a paired improvement.
    delta = (wins - damage) / starts
    lower = max(-1., delta - sqrt(2 * log(20 * len(protocol["tasks"])) / tasks))
    gain = delta
    if protocol["target"] == "cost":
        gain = (1 - candidate["cost"] / baseline["cost"]
                if baseline["cost"] and candidate["cost"] is not None else None)
    reasons = []
    if gain is not None and not isfinite(gain):
        gain = None
    if any(arm["missing"] for arm in arms.values()):
        gain = lower = None
        reasons.append("missing_or_stale")
    if baseline["critical_failures"]:
        reasons.append("unsafe_incumbent")
    if candidate["critical_failures"]:
        reasons.append("critical_failure")
    if tasks < protocol["min_tasks"]:
        reasons.append("insufficient_tasks")
    if baseline["solved"] and damage / baseline["solved"] > protocol["max_damage"]:
        reasons.append("excess_damage")
    if delta < 0:
        reasons.append("solved_decline")
    if lower is None or lower <= -protocol["loss_margin"]:
        reasons.append("preservation_unproven")
    if gain is None or gain < protocol["minimum_gain"] or gain <= protocol["baseline_variation"]:
        reasons.append("benefit_unproven")
    return {**arms, "starts": starts, "tasks": tasks, "preserved": preserved, "damaged": damage,
            "newly_solved": wins, "unmatched_solutions": unmatched,
            "unresolved": starts - wins - damage - preserved - unmatched,
            "resolution_delta": delta, "lower_bound": lower, "gain": gain, "reasons": reasons}


def compare(payload: dict) -> dict:
    """Assess a predeclared panel. The host retains all promotion decisions."""
    context, now = _header(payload, "pairs", "pairs protocol")
    protocol = payload["protocol"]
    index = _panel(protocol, context)
    _require(isinstance(payload["pairs"], list), "expected pairs array")
    pairs, receipts = {}, set()
    for pair in payload["pairs"]:
        _shape(pair, "task repeat baseline candidate")
        task, repeat = pair["task"], pair["repeat"]
        _strings(task)
        _integer(repeat, 1)
        _require(task in index and repeat <= protocol["repeats"], "unplanned pair")
        _require((task, repeat) not in pairs, "duplicate pair")
        pairs[task, repeat] = {
            arm: _outcome(arm, pair[arm], context, protocol, now, receipts) for arm in _ARMS
        }
    grouped = defaultdict(list)
    for (task, _), pair in sorted(pairs.items()):
        grouped[index[task]].append(pair)
    groups = {name: _compare_class(protocol, name, grouped[name]) for name in sorted(protocol["tasks"])}
    reasons = [f"unverified_{key}" for key in _DESIGN if not protocol[key]]
    reasons.extend(f"{name}/{reason}" for name, group in groups.items() for reason in group["reasons"])
    recommendation = "retain_incumbent" if reasons else "eligible_for_review"
    if any(group["baseline"]["critical_failures"] for group in groups.values()):
        recommendation = "isolate_incumbent"
    return {"as_of": now, "context": context, "protocol": protocol, "groups": groups,
            "confidence": .95, "method": "one-sided Hoeffding by task, Bonferroni across classes",
            "reasons": reasons, "recommendation": recommendation}
