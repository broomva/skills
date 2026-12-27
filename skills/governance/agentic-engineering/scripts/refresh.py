"""One host-driven read cycle. No shell, network, scheduler, journal or write authority."""

from copy import deepcopy
import hashlib
import os
import time

from adapters import ADAPTERS
from contracts import decode, digest, envelope, fields, message, raw, require, safe_path, strings, token
import planning


def sha(value):
    return isinstance(value, str) and len(value) == 64 and all(x in "0123456789abcdef" for x in value)


def requests(report, sources):
    """Validate the entire allowlist before the first read. Order is the host's priority."""
    message(sources, "sources", "budget bindings")
    budget = sources["budget"]
    require(type(budget) is int and 0 <= budget <= 100 and isinstance(sources["bindings"], list),
            "invalid read budget or bindings")
    rows = {row["id"]: row for row in report["findings"]}
    result = {}
    for b in sources["bindings"]:
        fields(b, "finding probe adapter host source path context ttl")
        key = b["finding"]
        require(isinstance(key, str) and key in rows and key not in result, "unknown or duplicate binding")
        row = rows[key]
        require(token(b["adapter"]) and b["adapter"] in ADAPTERS
                and row["capability"] in ADAPTERS[b["adapter"]][1]
                and token(b["host"]) and token(b["source"]) and safe_path(b["path"])
                and sha(b["probe"]) and sha(b["context"]) and type(b["ttl"]) is int and 0 < b["ttl"] <= 86400,
                "invalid adapter, scope or lifetime")
        result[key] = dict(b, request=digest(["refresh/1", b, row["probe"]["request"]]))
    return result


def inspect(entry, request, row, now):
    """A rejected response contributes no facts and no executable text."""
    if entry is None:
        return "missing", None
    try:
        fields(entry, "request collected_at expires_at status evidence data")
        if entry["request"] != request["request"]:
            return "mismatch", None
        start, end = entry["collected_at"], entry["expires_at"]
        require(type(start) is int and type(end) is int and 0 < start < end <= start + request["ttl"],
                "invalid evidence lifetime")
        if now < start:
            return "future", None
        if now >= end:
            return "expired", None
        if entry["status"] in ("denied", "partial", "unavailable", "unsupported"):
            return entry["status"], None
        require(entry["status"] == "ok" and strings(entry["evidence"], sha), "unverified evidence")
        adapter = ADAPTERS[request["adapter"]][0]
        return "verified", adapter(entry["data"], row, start)
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        return "invalid", None


def refresh(collect, sources, readers, cache=None, *, clock=time.time):
    """Trusted host API. Bind readers by finding. Recollect after all calls before issuing facts."""
    inventory = collect()
    baseline = planning.assess(inventory)
    policy = sources if callable(sources) else lambda: sources
    approved = deepcopy(policy())
    bindings = requests(baseline, approved)
    unknown = {r["id"]: r for r in baseline["findings"] if r["level"] == "unknown"}
    require(cache is None or isinstance(cache, dict), "invalid cache")
    cache = cache or {}
    decisions, pending, requested = {}, {}, []
    used = 0
    last = 0

    def tick():
        nonlocal last
        now = int(clock())
        require(now >= last and now > 0, "invalid or regressing clock")
        last = now
        return now

    for key in dict.fromkeys([*bindings, *unknown]):
        if key not in unknown:
            continue
        row = unknown[key]
        item = decisions[key] = dict(status="unbound", next=row["probe"]["read"], read=False)
        request = bindings.get(key)
        if request is None:
            continue
        if request["probe"] != row["probe"]["request"]:
            item.update(status="scope_changed", next="Review the new snapshot and rebind the source.")
            continue
        item["challenge"] = request
        entry = deepcopy(cache.get(key))
        status, result = inspect(entry, request, row, tick())
        item["cache"] = status
        if result is None:
            if used + len(requested) >= approved["budget"]:
                item.update(status="budget", next="Defer this read until the host renews its budget.")
                continue
            if key not in readers:
                requested.append(request)
                item.update(status="requested", next="Return this challenge to the approved reader.")
                continue
            used += 1
            item["read"] = True
            try:
                entry = deepcopy(readers[key](deepcopy(request)))
            except PermissionError:
                item["status"] = "denied"
                continue
            except OSError:
                item["status"] = "unavailable"
                continue
            except ValueError:
                item["status"] = "invalid"
                continue
            status, result = inspect(entry, request, row, tick())
            if result is None:
                item["status"] = status
                continue
        pending[key] = entry

    require(planning.assess(collect()) == baseline, "inventory changed during refresh")
    require(policy() == approved, "source policy changed during refresh")
    now = tick()
    facts, accepted = [], {}
    for key, entry in pending.items():
        row, request, item = unknown[key], bindings[key], decisions[key]
        status, result = inspect(entry, request, row, now)
        item["status"] = status
        if result is None:
            continue
        observation, follow_up = result
        accepted[key] = entry
        item.update(next=follow_up, collected_at=entry["collected_at"], expires_at=entry["expires_at"])
        facts.append(dict(repo=row["target"]["repo"], fingerprint=row["fingerprint"],
                          capability=row["capability"], host=request["host"], source=request["source"],
                          path=request["path"], level="M2", disposition="investigate",
                          observation=observation + " " + follow_up,
                          evidence=["reading:" + digest(entry)] + ["sha256:" + e for e in entry["evidence"]],
                          collected_at=entry["collected_at"], expires_at=entry["expires_at"]))
    report = planning.assess(inventory, envelope("facts", as_of=now, records=facts))
    expiry = min((e["expires_at"] for e in accepted.values()), default=None)
    if expiry:
        report["limitations"].append(f"Host evidence as of {now}. Refresh before use at or after {expiry}.")
    return envelope("refresh", as_of=now, reads=used, requests=requested, decisions=decisions, cache=accepted,
                    next_expiry=expiry, assessment=report)


def receipt_reader(path, pin, artifacts):
    """Bind an independently pinned response and ordered local proof files in a trusted host."""
    require(sha(pin) and artifacts and len(artifacts) <= 100, "expected a pin and bounded proof files")

    def read(challenge):
        data = raw(path)
        require(hashlib.sha256(data).hexdigest() == pin, "receipt changed")
        entry = decode(data)
        require(entry.get("request") == challenge["request"], "wrong receipt")
        if entry.get("status") == "ok":
            observed = [hashlib.sha256(raw(file)).hexdigest() for file in artifacts]
            require(entry.get("evidence") == observed, "changed proof files")
        return entry

    return read


def imported(collect, path):
    """Accept only a separately pinned, private host export. Never take a clock from it."""
    data = raw(path)
    require(hashlib.sha256(data).hexdigest() == os.environ.get("AE_REFRESH_SHA256"),
            "missing or mismatched host export pin")
    packet = decode(data)
    message(packet, "refresh-input", "sources cache readings")
    inbox = packet["readings"]
    require(isinstance(inbox, dict) and isinstance(packet["cache"], dict), "invalid host export")
    readers = {key: (lambda challenge, value=value: value) for key, value in inbox.items()}
    return refresh(collect, packet["sources"], readers, packet["cache"])
