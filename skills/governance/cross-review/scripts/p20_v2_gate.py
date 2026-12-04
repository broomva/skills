#!/usr/bin/env python3
"""Deterministic gate core for Cross-Review (P20) v2 (Settled Derived-Axis Contract).

Implements owner-settled decisions BRO-4307 & BRO-4308:

1. ACTUATOR (merge/revise gate — computed strictly from typed findings):
   - Every `in_change` BLOCKER or MAJOR blocks (`REVISE`, or `STRUCTURAL` when
     any blocking finding sets `structural=True`) REGARDLESS of whether
     `evidence.reproduced` is true or false.
   - An unreproduced `in_change` BLOCKER or MAJOR MUST carry a concrete
     `resolution_check` so the writer has an explicit falsification/waiver
     check on the next round rather than letting self-declared `reproduced=False`
     silently fail open to APPROVE.
   - `MINOR` and `pre_existing` findings NEVER block; they are preserved in
     `non_blocking_findings` for ledger and P16 rule mining.
   - Reviewers MUST declare non-empty `coverage.inspected`; an empty inspection
     record fails closed (`INVALID`, exit 2).

2. SENSOR (derived 0-3 quality profile, /15 — computed by code, NEVER emitted by models):
   Five universal above-code axes:
     intent | judgment | evidence | failure_modes | boundaries
   For each axis, `derive_axes(review)` deterministically computes:
   - 0: >=1 `in_change` BLOCKER/MAJOR on that axis with `evidence.reproduced=True`
   - 1: no level-0 trigger, AND (>=1 `in_change` BLOCKER/MAJOR with
        `evidence.reproduced=False` OR a `reasoning_gaps[axis]` entry)
   - 2: clean of BLOCKER/MAJOR/reasoning_gaps, AND (>=1 `in_change` MINOR on
        that axis OR (`axis == "evidence"` and `len(coverage.skipped) > 0`))
   - 3: clean on that axis (no `in_change` findings, no `reasoning_gaps[axis]`,
        and for `evidence`, `coverage.skipped` is empty)

Malformed or invalid reviews fail closed: `verdict="INVALID"` and exit code `2`.

Usage:
  python3 -I scripts/p20_v2_gate.py validate review.json
  python3 -I scripts/p20_v2_gate.py decide review_a.json [review_b.json ...]
  python3 -I scripts/p20_v2_gate.py packet-hash packet.txt
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2
AXES: tuple[str, ...] = (
    "intent",
    "judgment",
    "evidence",
    "failure_modes",
    "boundaries",
)
DOMAIN_TIERS = frozenset({"code", "knowledge", "spec", "ops", "general"})
STRATA = frozenset({"A", "B", "C"})
SEVERITIES = frozenset({"BLOCKER", "MAJOR", "MINOR"})
SCOPES = frozenset({"in_change", "pre_existing"})
PANEL_POLICIES = frozenset({"union", "majority", "majority_repro"})
EVIDENCE_KINDS = frozenset(
    {"command_output", "code_quote", "counterexample", "missing_check", "trace"}
)

SHA256_RE = re.compile(r"\Asha256:[0-9a-f]{64}\Z")
FINDING_ID_RE = re.compile(r"\A[a-z0-9][a-z0-9._-]{1,63}\Z")
ISO_DATETIME_RE = re.compile(
    r"\A\d{4}-\d{2}-\d{2}[Tt](?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,9})?(?:[Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d)\Z"
)

TOP_LEVEL_KEYS = frozenset(
    {
        "schema_version",
        "artifact_ref",
        "domain_tier",
        "packet_sha256",
        "reviewer",
        "coverage",
        "findings",
        "reasoning_gaps",
    }
)
REVIEWER_KEYS = frozenset({"stratum", "vendor", "model", "reviewed_at"})
COVERAGE_KEYS = frozenset({"inspected", "skipped"})
FINDING_KEYS = frozenset(
    {
        "id",
        "axis",
        "severity",
        "scope",
        "structural",
        "location",
        "claim",
        "evidence",
        "resolution_check",
    }
)
LOCATION_KEYS = frozenset({"path", "line_start", "line_end", "section"})
EVIDENCE_KEYS = frozenset({"kind", "detail", "reproduced", "command"})


def _is_strict_int(value: Any) -> bool:
    """True only for exact int (rejecting bool and float)."""
    return type(value) is int


def _is_nonempty_str(value: Any, min_len: int = 1) -> bool:
    return isinstance(value, str) and len(value.strip()) >= min_len


def _in_str_set(value: Any, allowed: frozenset[str] | tuple[str, ...]) -> bool:
    """Safe membership test that rejects unhashable JSON values (list/dict)."""
    return isinstance(value, str) and value in allowed


def _is_valid_iso_datetime(value: Any) -> bool:
    if not isinstance(value, str) or not ISO_DATETIME_RE.match(value):
        return False
    try:
        normalized = value[:-1] + "+00:00" if value[-1] in ("Z", "z") else value
        datetime.fromisoformat(normalized)
    except ValueError:
        return False
    return True


def compute_packet_sha256_bytes(raw: bytes) -> str:
    """Canonical raw-byte sha256 digest of a Review Packet."""
    digest = hashlib.sha256(raw).hexdigest()
    return f"sha256:{digest}"


def compute_packet_sha256(text: str) -> str:
    """Canonical UTF-8 sha256 digest of a Review Packet."""
    return compute_packet_sha256_bytes(text.encode("utf-8"))


def validate_review(review: Any) -> list[str]:
    """Validate review shape, structured location/evidence, and coverage invariants.

    Returns a list of error strings. Empty list means valid.
    """
    errors: list[str] = []
    if not isinstance(review, dict):
        return ["review must be a JSON object"]

    unknown_top = sorted(set(review.keys()) - TOP_LEVEL_KEYS)
    if unknown_top:
        errors.append(f"unknown top-level keys: {', '.join(unknown_top)}")

    if not _is_strict_int(review.get("schema_version")) or review.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must be integer {SCHEMA_VERSION}")

    if not _is_nonempty_str(review.get("artifact_ref")):
        errors.append("artifact_ref must be a non-empty string")

    if not _in_str_set(review.get("domain_tier"), DOMAIN_TIERS):
        errors.append(f"domain_tier must be one of {sorted(DOMAIN_TIERS)}")

    packet_hash = review.get("packet_sha256")
    if not isinstance(packet_hash, str) or not SHA256_RE.match(packet_hash):
        errors.append(r"packet_sha256 must match \Asha256:[0-9a-f]{64}\Z")

    # Reviewer block
    reviewer = review.get("reviewer")
    if not isinstance(reviewer, dict):
        errors.append("reviewer must be an object")
    else:
        unknown_rev = sorted(set(reviewer.keys()) - REVIEWER_KEYS)
        if unknown_rev:
            errors.append(f"unknown reviewer keys: {', '.join(unknown_rev)}")
        if not _in_str_set(reviewer.get("stratum"), STRATA):
            errors.append(f"reviewer.stratum must be one of {sorted(STRATA)}")
        if not _is_nonempty_str(reviewer.get("vendor")):
            errors.append("reviewer.vendor must be a non-empty string")
        if not _is_nonempty_str(reviewer.get("model")):
            errors.append("reviewer.model must be a non-empty string")
        if "reviewed_at" in reviewer and not _is_valid_iso_datetime(reviewer.get("reviewed_at")):
            errors.append("reviewer.reviewed_at must be an RFC 3339 / ISO-8601 date-time with timezone")

    # Required coverage block
    coverage = review.get("coverage")
    if not isinstance(coverage, dict):
        errors.append("coverage must be an object with 'inspected' and 'skipped' lists")
    else:
        unknown_cov = sorted(set(coverage.keys()) - COVERAGE_KEYS)
        if unknown_cov:
            errors.append(f"unknown coverage keys: {', '.join(unknown_cov)}")
        inspected = coverage.get("inspected")
        skipped = coverage.get("skipped")
        if not isinstance(inspected, list) or not inspected or not all(_is_nonempty_str(x) for x in inspected):
            errors.append("coverage.inspected must be a non-empty list of non-empty strings")
        if not isinstance(skipped, list) or not all(_is_nonempty_str(x) for x in skipped):
            errors.append("coverage.skipped must be a list of non-empty strings")

    # Optional reasoning_gaps
    if "reasoning_gaps" in review:
        reasoning_gaps = review["reasoning_gaps"]
        if not isinstance(reasoning_gaps, dict):
            errors.append("reasoning_gaps must be an object")
        else:
            for k, v in reasoning_gaps.items():
                if k not in AXES:
                    errors.append(f"reasoning_gaps has unknown axis '{k}'")
                elif not _is_nonempty_str(v, min_len=8):
                    errors.append(f"reasoning_gaps.{k} must be a string of at least 8 chars")

    # Findings
    findings = review.get("findings")
    if not isinstance(findings, list):
        errors.append("findings must be a list")
    else:
        seen_ids: set[str] = set()
        for idx, item in enumerate(findings):
            prefix = f"findings[{idx}]"
            if not isinstance(item, dict):
                errors.append(f"{prefix} must be an object")
                continue
            unknown_f = sorted(set(item.keys()) - FINDING_KEYS)
            if unknown_f:
                errors.append(f"{prefix} has unknown keys: {', '.join(unknown_f)}")
            fid = item.get("id")
            if not isinstance(fid, str) or not FINDING_ID_RE.match(fid):
                errors.append(f"{prefix}.id must match {FINDING_ID_RE.pattern}")
            elif fid in seen_ids:
                errors.append(f"{prefix}.id '{fid}' is duplicated within the same review")
            else:
                seen_ids.add(fid)

            if not _in_str_set(item.get("axis"), AXES):
                errors.append(f"{prefix}.axis must be one of {list(AXES)}")
            if not _in_str_set(item.get("severity"), SEVERITIES):
                errors.append(f"{prefix}.severity must be one of {sorted(SEVERITIES)}")
            if not _in_str_set(item.get("scope"), SCOPES):
                errors.append(f"{prefix}.scope must be one of {sorted(SCOPES)}")
            if "structural" in item and type(item["structural"]) is not bool:
                errors.append(f"{prefix}.structural must be a boolean")
            if not _is_nonempty_str(item.get("claim"), min_len=8):
                errors.append(f"{prefix}.claim must be a string of at least 8 chars")

            # Structured location
            loc = item.get("location")
            if not isinstance(loc, dict):
                errors.append(f"{prefix}.location must be an object with 'path'")
            else:
                unknown_loc = sorted(set(loc.keys()) - LOCATION_KEYS)
                if unknown_loc:
                    errors.append(f"{prefix}.location has unknown keys: {', '.join(unknown_loc)}")
                if not _is_nonempty_str(loc.get("path")):
                    errors.append(f"{prefix}.location.path must be a non-empty string")
                if "section" in loc and not _is_nonempty_str(loc.get("section")):
                    errors.append(f"{prefix}.location.section must be a non-empty string")
                has_start = "line_start" in loc
                has_end = "line_end" in loc
                if has_start:
                    ls = loc["line_start"]
                    if not _is_strict_int(ls) or ls < 1:
                        errors.append(f"{prefix}.location.line_start must be integer >= 1")
                if has_end:
                    le = loc["line_end"]
                    if not has_start:
                        errors.append(f"{prefix}.location.line_end requires line_start")
                    elif not _is_strict_int(le) or le < 1:
                        errors.append(f"{prefix}.location.line_end must be integer >= 1")
                    elif _is_strict_int(loc.get("line_start")) and le < loc["line_start"]:
                        errors.append(f"{prefix}.location.line_end must be >= line_start")

            # Structured evidence
            ev = item.get("evidence")
            reproduced_val: bool | None = None
            if not isinstance(ev, dict):
                errors.append(f"{prefix}.evidence must be an object")
            else:
                unknown_ev = sorted(set(ev.keys()) - EVIDENCE_KEYS)
                if unknown_ev:
                    errors.append(f"{prefix}.evidence has unknown keys: {', '.join(unknown_ev)}")
                kind = ev.get("kind")
                if not _in_str_set(kind, EVIDENCE_KINDS):
                    errors.append(f"{prefix}.evidence.kind must be one of {sorted(EVIDENCE_KINDS)}")
                if not _is_nonempty_str(ev.get("detail"), min_len=12):
                    errors.append(f"{prefix}.evidence.detail must be a string of at least 12 chars")
                if type(ev.get("reproduced")) is not bool:
                    errors.append(f"{prefix}.evidence.reproduced must be a boolean")
                else:
                    reproduced_val = ev["reproduced"]
                if "command" in ev and not _is_nonempty_str(ev.get("command")):
                    errors.append(f"{prefix}.evidence.command must be a non-empty string")
                if kind == "command_output" and not _is_nonempty_str(ev.get("command")):
                    errors.append(f"{prefix}.evidence.command is required when kind='command_output'")

            # resolution_check validation (required on unreproduced in_change BLOCKER/MAJOR)
            if "resolution_check" in item and not _is_nonempty_str(item.get("resolution_check"), min_len=8):
                errors.append(f"{prefix}.resolution_check must be a string of at least 8 chars")
            if (
                item.get("scope") == "in_change"
                and item.get("severity") in ("BLOCKER", "MAJOR")
                and reproduced_val is False
                and not _is_nonempty_str(item.get("resolution_check"), min_len=8)
            ):
                errors.append(
                    f"{prefix}.resolution_check is required (>=8 chars) on unreproduced in_change BLOCKER/MAJOR"
                )

            # Structural constraint
            if item.get("structural") is True:
                if item.get("severity") == "MINOR":
                    errors.append(f"{prefix}.structural cannot be true on a MINOR finding")
                if item.get("scope") != "in_change":
                    errors.append(f"{prefix}.structural must have scope='in_change'")

    return errors


def derive_axes(review: dict[str, Any]) -> dict[str, int]:
    """Deterministically derive the 0-3 quality profile per axis from typed findings & coverage.

    Assumes `review` passed `validate_review(review)`.
    """
    findings = review["findings"]
    coverage = review["coverage"]
    reasoning_gaps = review.get("reasoning_gaps") or {}
    has_skipped = len(coverage["skipped"]) > 0

    derived: dict[str, int] = {}
    for axis in AXES:
        ax_in_change = [
            f for f in findings if f["axis"] == axis and f["scope"] == "in_change"
        ]
        repro_serious = [
            f
            for f in ax_in_change
            if f["severity"] in ("BLOCKER", "MAJOR") and f["evidence"]["reproduced"] is True
        ]
        unrepro_serious = [
            f
            for f in ax_in_change
            if f["severity"] in ("BLOCKER", "MAJOR") and f["evidence"]["reproduced"] is False
        ]
        minors = [f for f in ax_in_change if f["severity"] == "MINOR"]
        has_gap = axis in reasoning_gaps and _is_nonempty_str(reasoning_gaps.get(axis), min_len=8)

        if repro_serious:
            derived[axis] = 0
        elif unrepro_serious or has_gap:
            derived[axis] = 1
        elif minors or (axis == "evidence" and has_skipped):
            derived[axis] = 2
        else:
            derived[axis] = 3
    return derived


def evaluate_panel(
    reviews: list[dict[str, Any]],
    *,
    policy: str = "union",
) -> dict[str, Any]:
    """Deterministically compute the P20 v2 gate verdict and derived quality profile for a panel.

    Enforces:
    - Valid panel policy (`union`, `majority`, `majority_repro`)
    - Non-empty panel
    - Every review passes validate_review()
    - Every review binds to the SAME artifact_ref, domain_tier, and packet_sha256
    - No duplicate (stratum, vendor, model) entries
    """
    if not _in_str_set(policy, PANEL_POLICIES):
        return {
            "verdict": "INVALID",
            "errors": [f"unknown panel policy {policy!r} (expected one of {sorted(PANEL_POLICIES)})"],
        }
    if not isinstance(reviews, list) or not reviews:
        return {
            "verdict": "INVALID",
            "errors": ["panel must contain at least one review"],
        }

    all_errors: list[str] = []
    for idx, rev in enumerate(reviews):
        errs = validate_review(rev)
        for e in errs:
            all_errors.append(f"review[{idx}]: {e}")

    if all_errors:
        return {
            "verdict": "INVALID",
            "errors": all_errors,
        }

    # Panel-level binding checks
    artifact_refs = {r["artifact_ref"] for r in reviews}
    domain_tiers = {r["domain_tier"] for r in reviews}
    packet_hashes = {r["packet_sha256"] for r in reviews}
    if len(artifact_refs) != 1:
        all_errors.append(f"panel artifact_ref mismatch: {sorted(artifact_refs)}")
    if len(domain_tiers) != 1:
        all_errors.append(f"panel domain_tier mismatch: {sorted(domain_tiers)}")
    if len(packet_hashes) != 1:
        all_errors.append(f"panel packet_sha256 mismatch: {sorted(packet_hashes)}")

    seen_reviewers: set[tuple[str, str, str]] = set()
    for r in reviews:
        rev_key = (
            r["reviewer"]["stratum"],
            r["reviewer"]["vendor"].strip().lower(),
            r["reviewer"]["model"].strip().lower(),
        )
        if rev_key in seen_reviewers:
            all_errors.append(f"duplicate reviewer in panel: {rev_key}")
        seen_reviewers.add(rev_key)

    if all_errors:
        return {
            "verdict": "INVALID",
            "errors": all_errors,
        }

    # Actuator: every in_change BLOCKER or MAJOR blocks regardless of reproduced flag
    blocking_reasons: list[dict[str, Any]] = []
    structural_triggers: list[dict[str, Any]] = []
    ledger_non_blocking: list[dict[str, Any]] = []
    blocking_by_loc: dict[tuple[str, str], set[str]] = {}

    for r in reviews:
        reviewer_meta = r["reviewer"]
        v_norm = reviewer_meta["vendor"].strip().lower()
        for f in r["findings"]:
            repro = bool(f["evidence"]["reproduced"])
            entry: dict[str, Any] = {
                "id": f["id"],
                "axis": f["axis"],
                "severity": f["severity"],
                "reproduced": repro,
                "scope": f["scope"],
                "structural": bool(f.get("structural", False)),
                "location": dict(f["location"]),
                "claim": f["claim"],
                "evidence": dict(f["evidence"]),
                "stratum": reviewer_meta["stratum"],
                "vendor": reviewer_meta["vendor"],
                "model": reviewer_meta["model"],
            }
            if "resolution_check" in f:
                entry["resolution_check"] = f["resolution_check"]

            if f["scope"] == "pre_existing" or f["severity"] == "MINOR":
                ledger_non_blocking.append(entry)
                continue

            rule = (
                "reproduced_blocking_finding"
                if repro
                else "unreproduced_blocking_finding"
            )
            reason = {**entry, "rule": rule}
            blocking_reasons.append(reason)
            if entry["structural"]:
                structural_triggers.append(reason)
            loc_key = (f["axis"], f["location"]["path"].strip())
            blocking_by_loc.setdefault(loc_key, set()).add(v_norm)

    # Diagnostic structural convergence across distinct vendors on (axis, location.path)
    cross_vendor_location_overlaps = [
        {"axis": ax, "path": path, "vendors": sorted(vs)}
        for (ax, path), vs in sorted(blocking_by_loc.items())
        if len(vs) >= 2
    ]

    # Verdict calculation under selected panel policy (precedence: STRUCTURAL > REVISE > APPROVE)
    distinct_panel_vendors = {r["reviewer"]["vendor"].strip().lower() for r in reviews}
    n_distinct_vendors = len(distinct_panel_vendors)
    quorum = 1 if (policy == "union" or n_distinct_vendors < 2) else (n_distinct_vendors // 2) + 1

    blocking_vendors_any = {b["vendor"].strip().lower() for b in blocking_reasons}
    blocking_vendors_repro = {b["vendor"].strip().lower() for b in blocking_reasons if b["reproduced"]}

    advisory_single_vendor: list[dict[str, Any]] = []
    effective_blocking: list[dict[str, Any]] = blocking_reasons
    effective_structural: list[dict[str, Any]] = structural_triggers
    repro_blockers = [
        b for b in blocking_reasons if b["severity"] == "BLOCKER" and b["reproduced"]
    ]

    if policy == "majority" and n_distinct_vendors >= 2:
        if len(blocking_vendors_any) < quorum:
            if repro_blockers:
                effective_blocking = repro_blockers
                advisory_single_vendor = [b for b in blocking_reasons if b not in repro_blockers]
                effective_structural = [b for b in repro_blockers if b["structural"]]
            else:
                advisory_single_vendor = list(blocking_reasons)
                effective_blocking = []
                effective_structural = []
    elif policy == "majority_repro" and n_distinct_vendors >= 2:
        if len(blocking_vendors_repro) < quorum:
            if repro_blockers:
                effective_blocking = repro_blockers
                advisory_single_vendor = [b for b in blocking_reasons if b not in repro_blockers]
                effective_structural = [b for b in repro_blockers if b["structural"]]
            else:
                advisory_single_vendor = list(blocking_reasons)
                effective_blocking = []
                effective_structural = []
        else:
            # Keep reproduced blockers/majors as effective; unreproduced remain advisory
            effective_blocking = [b for b in blocking_reasons if b["reproduced"]]
            advisory_single_vendor = [b for b in blocking_reasons if not b["reproduced"]]
            effective_structural = [b for b in structural_triggers if b["reproduced"]]

    if effective_structural:
        verdict = "STRUCTURAL"
    elif effective_blocking:
        verdict = "REVISE"
    else:
        verdict = "APPROVE"

    # Sensor: derived 0-3 quality profile computed strictly by code
    per_stratum: list[dict[str, Any]] = []
    derived_list: list[dict[str, int]] = []
    for r in reviews:
        ax = derive_axes(r)
        derived_list.append(ax)
        per_stratum.append(
            {
                "stratum": r["reviewer"]["stratum"],
                "vendor": r["reviewer"]["vendor"],
                "model": r["reviewer"]["model"],
                "derived_axes": ax,
                "derived_total_15": sum(ax.values()),
                "finding_count": len(r["findings"]),
                "inspected_count": len(r["coverage"]["inspected"]),
                "skipped_count": len(r["coverage"]["skipped"]),
            }
        )

    min_axes = {axis: min(d[axis] for d in derived_list) for axis in AXES}
    mean_axes = {
        axis: round(sum(d[axis] for d in derived_list) / len(derived_list), 2)
        for axis in AXES
    }
    min_total_15 = sum(min_axes.values())

    return {
        "schema_version": SCHEMA_VERSION,
        "artifact_ref": next(iter(artifact_refs)),
        "domain_tier": next(iter(domain_tiers)),
        "packet_sha256": next(iter(packet_hashes)),
        "policy": policy,
        "quorum": quorum,
        "verdict": verdict,
        "blocking_reasons": effective_blocking,
        "advisory_single_vendor_findings": advisory_single_vendor,
        "structural_triggers": effective_structural,
        "non_blocking_findings": ledger_non_blocking,
        "cross_vendor_location_overlaps": cross_vendor_location_overlaps,
        "quality_profile": {
            "scale": "0-3 per axis (/15), derived by gate",
            "min_axes": min_axes,
            "min_total_15": min_total_15,
            "mean_axes": mean_axes,
            "per_stratum": per_stratum,
        },
        "panel_vendors": sorted(distinct_panel_vendors),
        "panel_strata": sorted({r["reviewer"]["stratum"] for r in reviews}),
        "errors": [],
    }


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"duplicate JSON key: {k!r}")
        obj[k] = v
    return obj


def _load_json(path: str) -> Any:
    raw = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    return json.loads(raw, object_pairs_hook=_no_duplicate_keys)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="P20 v2 deterministic gate core")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_val = sub.add_parser("validate", help="Validate one P20 v2 review JSON file")
    p_val.add_argument("path", help="Path to review JSON (or - for stdin)")

    p_dec = sub.add_parser("decide", help="Compute deterministic verdict for 1..N stratum reviews")
    p_dec.add_argument(
        "--policy",
        default="union",
        choices=sorted(PANEL_POLICIES),
        help="Multi-vendor panel decision policy (default: union)",
    )
    p_dec.add_argument("paths", nargs="+", help="Paths to review JSON files")

    p_hash = sub.add_parser("packet-hash", help="Compute canonical packet_sha256 for a Review Packet")
    p_hash.add_argument("path", help="Path to Review Packet text/markdown file")

    args = parser.parse_args(argv)

    if args.cmd == "packet-hash":
        try:
            raw_bytes = Path(args.path).read_bytes()
        except OSError as exc:
            print(json.dumps({"error": f"{args.path}: {exc}"}, indent=2), file=sys.stderr)
            return 2
        print(compute_packet_sha256_bytes(raw_bytes))
        return 0

    if args.cmd == "validate":
        try:
            doc = _load_json(args.path)
        except Exception as exc:
            print(json.dumps({"valid": False, "errors": [f"JSON parse error: {exc}"]}, indent=2))
            return 2
        errs = validate_review(doc)
        print(json.dumps({"valid": not errs, "errors": errs}, indent=2))
        return 0 if not errs else 2

    if args.cmd == "decide":
        if sum(1 for p in args.paths if p == "-") > 1:
            print(
                json.dumps(
                    {"verdict": "INVALID", "errors": ["stdin ('-') may be passed at most once to decide"]},
                    indent=2,
                )
            )
            return 2
        reviews = []
        for p in args.paths:
            try:
                reviews.append(_load_json(p))
            except Exception as exc:
                print(
                    json.dumps(
                        {"verdict": "INVALID", "errors": [f"{p}: JSON parse error: {exc}"]},
                        indent=2,
                    )
                )
                return 2
        result = evaluate_panel(reviews, policy=args.policy)
        print(json.dumps(result, indent=2))
        if result["verdict"] == "INVALID":
            return 2
        return 0 if result["verdict"] == "APPROVE" else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
