#!/usr/bin/env python3
"""Turnkey live P20 v2.1 autonomous-agent verification CLI, observe-mode ledger, and adversarial doctor.

Gives every autonomous agent and CI workflow a single, deterministic entry point to:
  1. `packet`         — build + self-verify a Neutral Review Packet from git (--base ... --head)
                        with automatic domain-tier classification and tier-scoped Block 2 constraints.
  2. `decide`         — replay 1..N raw cross-vendor review outputs, verify packet_sha256 binding
                        (and optionally re-verify packet bytes from git when --packet/--repo are supplied),
                        record the SHA-256 of --prompt, evaluate under policy (majority / majority_repro / union),
                        render a PR verdict comment, and append to an observe-mode JSONL ledger.
  3. `ledger-summary` — compute live rolling observe-mode metrics (days observed vs 14-day window,
                        distinct PR count, validity rate, cross-vendor MAD, block rates by policy).
  4. `doctor`         — run 10 adversarial positive/negative/tamper self-tests proving the verifier
                        catches bugs, lets lone reproduced BLOCKERs bypass quorum, suppresses single-hawk
                        MAJOR noise under majority, and fails closed on every malformed or spoofed input.

Zero external dependencies (Python 3.12+ stdlib only). Does NOT mutate any live merge gate.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def _load(name: str, filename: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_GATE = _load("p20_v2_gate", "p20_v2_gate.py")
_PACKET = _load("p20_packet", "p20_packet.py")
_RUNNER = _load("p20_calibration_runner", "p20_calibration_runner.py")
_TIERS = _load("p20_tier_constraints", "p20_tier_constraints.py")

DEFAULT_V21_PROMPT = (HERE / "p20_review_prompt.v2.1.md") if (HERE / "p20_review_prompt.v2.1.md").is_file() else (HERE.parent / "references" / "p20-review-prompt.v2.1.md")
DEFAULT_POLICY = "majority"
V1_VERDICTS = frozenset({"PASS", "FAIL", "MISSING", "UNPARSEABLE"})


class VerifyError(Exception):
    """Fail-closed error raised by p20_v2_verify operations."""


def build_verified_packet(
    *,
    repo: Path,
    base: str | None,
    head: str,
    out_dir: Path,
    stem: str = "review-packet",
    domain_tier: str | None = None,
    intent: str | None = None,
    intent_source: str = "exogenous_pr_body",
    choices: str | None = None,
    receipts: str | None = None,
    unverified: str | None = None,
    artifact_ref: str | None = None,
    max_bytes: int = 120000,
) -> dict[str, Any]:
    """Build a Neutral Review Packet with auto tier classification + tier-scoped constraints and verify it."""
    head_sha = _PACKET.resolve_commit_sha(repo, head)
    base_sha = _PACKET.resolve_commit_sha(repo, base) if base else None
    changed_files = _PACKET.read_changed_files(repo, head_sha, base_sha=base_sha)
    resolved_tier = domain_tier if domain_tier else _TIERS.classify_domain_tier(changed_files)
    constraints = (
        _TIERS.constraints_for_tier(domain_tier)
        if domain_tier
        else _TIERS.constraints_for_files(changed_files)
    )

    resolved_intent_source = intent_source if (intent and intent.strip()) else "commit_subject"
    raw_bytes, meta = _PACKET.build_packet_bytes(
        repo=repo,
        commit=None if base_sha else head_sha,
        base=base_sha,
        head=head_sha if base_sha else None,
        domain_tier=resolved_tier,
        mode="framed",
        artifact_ref=artifact_ref,
        intent=intent if (intent and intent.strip()) else None,
        intent_source=resolved_intent_source,
        constraints=constraints,
        choices=choices,
        receipts=receipts,
        unverified=unverified,
        max_bytes=max_bytes,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    pkt_path = out_dir / f"{stem}.txt"
    meta_path = out_dir / f"{stem}.meta.json"
    pkt_path.write_bytes(raw_bytes)
    meta_path.write_text(json.dumps(meta, indent=2) + chr(10), encoding="utf-8")

    # Round-trip verify from git before returning (fail-closed)
    _PACKET.verify_packet_against_meta(repo=repo, meta_path=meta_path, packet_path=pkt_path)
    return {
        "packet_path": str(pkt_path),
        "meta_path": str(meta_path),
        "artifact_ref": meta["artifact_ref"],
        "domain_tier": resolved_tier,
        "packet_sha256": meta["packet_sha256"],
        "head_sha": meta["commit_sha"],
        "base_sha": meta.get("base_sha"),
        "changed_files": meta["changed_files"],
        "truncated": meta["truncated"],
    }


def _parse_raw_spec(spec: str) -> tuple[str, str, str, Path]:
    """Parse 'vendor:model:stratum:path' raw review spec."""
    parts = spec.split(":", 3)
    if len(parts) != 4 or any(not p.strip() for p in parts):
        raise VerifyError(
            f"invalid --raw spec {spec!r}; expected 'vendor:model:stratum:path'"
        )
    vendor, model, stratum, path_str = (p.strip() for p in parts)
    if stratum not in _GATE.STRATA:
        raise VerifyError(f"invalid stratum {stratum!r} in --raw {spec!r}")
    p = Path(path_str)
    if not p.is_file():
        raise VerifyError(f"raw review file not found: {p}")
    return vendor, model, stratum, p


def format_pr_comment(
    decision: dict[str, Any],
    *,
    meta: dict[str, Any],
    prompt_sha256: str,
    mode_tag: str = "P20-VERDICT",
) -> str:
    """Format a deterministic, machine-parseable PR comment for live P20 v2.1 (or observe mode)."""
    verdict = decision["verdict"]
    policy = decision.get("policy", "union")
    head_sha = meta.get("commit_sha", "unknown")
    tier = meta.get("domain_tier", "unknown")
    packet_sha = meta.get("packet_sha256", "unknown")
    qp = decision.get("quality_profile", {})
    min_tot = qp.get("min_total_15")
    min_ax = qp.get("min_axes", {})
    strata_set = sorted({s.get("stratum", "") for s in qp.get("per_stratum", []) if s.get("stratum")})
    if not strata_set:
        raise VerifyError("cannot format PR comment: decision carries no panel strata")
    strata_csv = ",".join(strata_set)
    vendors = ",".join(decision.get("panel_vendors", []))

    if mode_tag == "P20-VERDICT":
        header_line = (
            f"P20-VERDICT: {verdict} score={min_tot}/15 strata={strata_csv} "
            f"sha={head_sha} v=2.1 policy={policy} packet={packet_sha}"
        )
    else:
        header_line = f"{mode_tag}: {verdict} policy={policy} score={min_tot}/15 head={head_sha} tier={tier} vendors={vendors}"

    lines = [
        header_line,
        "",
        "### P20 v2.1 Verification Receipt",
        f"- **Artifact:** `{meta.get('artifact_ref')}` (`{tier}`)",
        f"- **Packet SHA-256:** `{packet_sha}` (`truncated={meta.get('truncated')}`)",
        f"- **Prompt SHA-256:** `{prompt_sha256}`",
        f"- **Panel:** `{vendors}` (strata `{strata_csv}`) · **policy:** `{policy}` (quorum `{decision.get('quorum', 1)}` of `{len(decision.get('panel_vendors', []))}` distinct vendors)",
        f"- **Derived quality profile (min across panel):** `{min_tot}/15` — "
        + ", ".join(f"{ax}={min_ax.get(ax)}" for ax in _GATE.AXES),
    ]

    blocking = decision.get("blocking_reasons", [])
    if blocking:
        lines.append("")
        lines.append(f"#### Blocking Findings ({len(blocking)})")
        for b in blocking:
            loc = b.get("location", {}).get("path", "?")
            rc = f" | `resolution_check`: {b['resolution_check']}" if b.get("resolution_check") else ""
            lines.append(
                f"- **[{b['severity']}/{b['axis']}]** ({b['vendor']}/{b['model']}, `reproduced={b['reproduced']}`) `{loc}`: {b['claim']}{rc}"
            )

    advisory = decision.get("advisory_single_vendor_findings", [])
    if advisory:
        lines.append("")
        lines.append(f"#### Advisory Single-Vendor Findings (Below Quorum — {len(advisory)})")
        for a in advisory:
            loc = a.get("location", {}).get("path", "?")
            lines.append(
                f"- [{a['severity']}/{a['axis']}] ({a['vendor']}/{a['model']}, `reproduced={a['reproduced']}`) `{loc}`: {a['claim']}"
            )

    non_blk = decision.get("non_blocking_findings", [])
    if non_blk:
        lines.append("")
        lines.append(f"#### Non-Blocking Notes (`MINOR` / `pre_existing` — {len(non_blk)})")
        for n in non_blk[:8]:
            loc = n.get("location", {}).get("path", "?")
            lines.append(f"- [{n['severity']}/{n['axis']}] ({n['vendor']}) `{loc}`: {n['claim']}")
        if len(non_blk) > 8:
            lines.append(f"- … and {len(non_blk) - 8} more in JSON receipt.")

    return chr(10).join(lines) + chr(10)


def _load_and_validate_meta(meta_path: Path) -> dict[str, Any]:
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise VerifyError(f"invalid packet meta JSON {meta_path}: {exc}") from exc
    if not isinstance(meta, dict):
        raise VerifyError(f"packet meta {meta_path} must be a JSON object")
    for req_key in ("packet_sha256", "artifact_ref", "domain_tier", "commit_sha"):
        val = meta.get(req_key)
        if not isinstance(val, str) or not val.strip():
            raise VerifyError(f"packet meta {meta_path} missing required non-empty string {req_key!r}")
    return meta


def decide_from_raw(
    *,
    meta_path: Path,
    raw_specs: list[str],
    prompt_path: Path = DEFAULT_V21_PROMPT,
    policy: str = DEFAULT_POLICY,
    ledger_path: Path | None = None,
    pr_number: int | None = None,
    mode_tag: str = "P20-VERDICT",
    packet_path: Path | None = None,
    repo: Path | None = None,
    v1_verdict: str | None = None,
    v1_score: int | None = None,
) -> dict[str, Any]:
    """Replay raw vendor outputs, evaluate panel under `policy`, and optionally append to JSONL ledger."""
    if not meta_path.is_file():
        raise VerifyError(f"packet meta file not found: {meta_path}")
    if policy not in _GATE.PANEL_POLICIES:
        raise VerifyError(f"unknown policy {policy!r}")
    if not raw_specs:
        raise VerifyError("at least one --raw vendor:model:stratum:path review is required")
    if v1_verdict is not None and v1_verdict not in V1_VERDICTS:
        raise VerifyError(f"invalid --v1-verdict {v1_verdict!r} (expected one of {sorted(V1_VERDICTS)})")
    if v1_score is not None and v1_verdict is None:
        raise VerifyError("--v1-score requires --v1-verdict")
    if v1_score is not None and (isinstance(v1_score, bool) or not isinstance(v1_score, int) or not (0 <= v1_score <= 10)):
        raise VerifyError(f"invalid --v1-score {v1_score!r} (expected int 0..10)")

    meta = _load_and_validate_meta(meta_path)
    if packet_path is not None:
        if repo is None:
            raise VerifyError("--packet verification requires --repo")
        _PACKET.verify_packet_against_meta(repo=repo, meta_path=meta_path, packet_path=packet_path)
    prompt_sha = _RUNNER.compute_prompt_sha256(prompt_path)

    parsed_reviews: list[dict[str, Any]] = []
    attempt_records: list[dict[str, Any]] = []
    errors: list[str] = []

    for spec in raw_specs:
        vendor, model, stratum, raw_path = _parse_raw_spec(spec)
        raw_text = raw_path.read_text(encoding="utf-8")
        ev = _RUNNER.evaluate_raw_attempt(
            raw_output=raw_text,
            expected_packet_sha256=meta["packet_sha256"],
            expected_artifact_ref=meta["artifact_ref"],
            expected_domain_tier=meta["domain_tier"],
            attempt=1,
            prompt_sha256=prompt_sha,
            expected_vendor=vendor,
            expected_model=model,
            expected_stratum=stratum,
        )
        attempt_records.append(
            {
                "vendor": vendor,
                "model": model,
                "stratum": stratum,
                "valid": ev["valid"],
                "errors": ev["errors"],
            }
        )
        if ev["valid"] and isinstance(ev["parsed"], dict):
            parsed_reviews.append(ev["parsed"])
        else:
            errors.append(f"{vendor}/{model} (stratum {stratum}): {'; '.join(ev['errors'])}")

    if errors:
        decision: dict[str, Any] = {
            "verdict": "INVALID",
            "policy": policy,
            "errors": errors,
            "attempt_records": attempt_records,
        }
        return {"decision": decision, "comment": None, "ledger_entry": None}

    decision = _GATE.evaluate_panel(parsed_reviews, policy=policy)
    decision["attempt_records"] = attempt_records
    if decision["verdict"] == "INVALID":
        return {"decision": decision, "comment": None, "ledger_entry": None}

    # Compute shadow verdicts under all 3 policies for observe-mode telemetry
    shadow_verdicts = {
        pol: _GATE.evaluate_panel(parsed_reviews, policy=pol)["verdict"]
        for pol in sorted(_GATE.PANEL_POLICIES)
    }

    # Cross-vendor derived-axis MAD on this PR
    per_s = decision["quality_profile"]["per_stratum"]
    diffs: list[int] = []
    for i in range(len(per_s)):
        for j in range(i + 1, len(per_s)):
            if per_s[i]["vendor"].strip().lower() == per_s[j]["vendor"].strip().lower():
                continue
            for ax in _GATE.AXES:
                diffs.append(abs(per_s[i]["derived_axes"][ax] - per_s[j]["derived_axes"][ax]))
    pr_mad = round(sum(diffs) / len(diffs), 4) if diffs else None

    comment = format_pr_comment(decision, meta=meta, prompt_sha256=prompt_sha, mode_tag=mode_tag)

    ledger_entry = {
        "schema_version": 2,
        "recorded_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pr_number": pr_number,
        "artifact_ref": meta["artifact_ref"],
        "head_sha": meta["commit_sha"],
        "domain_tier": meta["domain_tier"],
        "packet_sha256": meta["packet_sha256"],
        "prompt_sha256": prompt_sha,
        "policy": policy,
        "verdict": decision["verdict"],
        "shadow_verdicts": shadow_verdicts,
        "vendors": decision["panel_vendors"],
        "attempt1_total": len(attempt_records),
        "attempt1_valid": sum(1 for a in attempt_records if a["valid"]),
        "min_total_15": decision["quality_profile"]["min_total_15"],
        "cross_vendor_mad": pr_mad,
        "blocking_count": len(decision["blocking_reasons"]),
        "advisory_count": len(decision["advisory_single_vendor_findings"]),
        "v1_verdict": v1_verdict,
        "v1_score": v1_score,
    }

    if ledger_path is not None:
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with ledger_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(ledger_entry, sort_keys=True) + chr(10))

    return {"decision": decision, "comment": comment, "ledger_entry": ledger_entry}


VALID_LEDGER_VERDICTS = frozenset({"APPROVE", "REVISE", "STRUCTURAL"})


def _load_ledger_rows(ledger_path: Path) -> list[dict[str, Any]]:
    if not ledger_path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for lineno, line in enumerate(ledger_path.read_text(encoding="utf-8").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise VerifyError(f"{ledger_path}:{lineno}: invalid JSONL record: {exc}") from exc
        if not isinstance(row, dict) or row.get("schema_version") != 2:
            raise VerifyError(f"{ledger_path}:{lineno}: unsupported record shape")
        rec_at = row.get("recorded_at")
        if not isinstance(rec_at, str) or not rec_at.strip():
            raise VerifyError(f"{ledger_path}:{lineno}: missing or invalid 'recorded_at'")
        try:
            datetime.fromisoformat(rec_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise VerifyError(f"{ledger_path}:{lineno}: invalid ISO-8601 'recorded_at': {rec_at!r}") from exc
        v1v = row.get("v1_verdict")
        if v1v is not None and v1v not in V1_VERDICTS:
            raise VerifyError(f"{ledger_path}:{lineno}: invalid 'v1_verdict': {v1v!r}")
        v1s = row.get("v1_score")
        if v1s is not None and (isinstance(v1s, bool) or not isinstance(v1s, int) or not (0 <= v1s <= 10)):
            raise VerifyError(f"{ledger_path}:{lineno}: invalid 'v1_score': {v1s!r}")
        v2v = row.get("verdict")
        if v2v is not None and v2v not in VALID_LEDGER_VERDICTS:
            raise VerifyError(f"{ledger_path}:{lineno}: invalid 'verdict': {v2v!r}")
        if "advisory_count" in row:
            ac = row["advisory_count"]
            if isinstance(ac, bool) or not isinstance(ac, int) or ac < 0:
                raise VerifyError(f"{ledger_path}:{lineno}: invalid 'advisory_count': {ac!r}")
        rows.append(row)
    return rows


def summarize_ledger(
    ledger_path: Path,
    *,
    since_days: float | None = None,
    min_prs: int = 10,
    min_days: float = 1.0,
) -> dict[str, Any]:
    """Compute live rolling observe-mode health, paired v1-vs-v2.1 deltas, and iteration readiness."""
    if since_days is not None and since_days <= 0:
        raise VerifyError(f"invalid --since-days {since_days!r} (must be > 0)")
    if isinstance(min_prs, bool) or not isinstance(min_prs, int) or min_prs < 1:
        raise VerifyError(f"invalid --min-prs {min_prs!r} (must be integer >= 1)")
    if isinstance(min_days, bool) or not isinstance(min_days, (int, float)) or min_days < 0:
        raise VerifyError(f"invalid --min-days {min_days!r} (must be >= 0)")

    empty_paired = {
        "paired_records": 0,
        "agree_both_pass": 0,
        "agree_both_block": 0,
        "v2_caught_v1_pass": 0,
        "v1_blocked_v2_pass": 0,
        "v1_missing_or_broken": 0,
    }
    empty_res = {
        "ledger": str(ledger_path),
        "total_records": 0,
        "distinct_prs": 0,
        "distinct_artifacts": 0,
        "tiers_observed": [],
        "days_observed": 0.0,
        "min_prs_threshold": min_prs,
        "min_days_threshold": float(min_days),
        "observe_window_met": False,
        "observe_window_14d_met": False,
        "attempt1_validity_rate": None,
        "mean_cross_vendor_mad": None,
        "block_rate_by_policy": {},
        "paired_v1_comparison": empty_paired,
        "advisory_records": 0,
    }
    rows = _load_ledger_rows(ledger_path)
    if not rows:
        return empty_res

    if since_days is not None:
        cutoff = datetime.now(timezone.utc).timestamp() - (since_days * 86400.0)
        rows = [
            r for r in rows
            if datetime.fromisoformat(r["recorded_at"].replace("Z", "+00:00")).timestamp() >= cutoff
        ]
        if not rows:
            return empty_res

    timestamps = sorted(
        datetime.fromisoformat(r["recorded_at"].replace("Z", "+00:00"))
        for r in rows
    )
    days_observed = round((timestamps[-1] - timestamps[0]).total_seconds() / 86400.0, 2) if len(timestamps) >= 2 else 0.0
    a1_tot = sum(int(r.get("attempt1_total", 0)) for r in rows)
    a1_val = sum(int(r.get("attempt1_valid", 0)) for r in rows)
    mads = [float(r["cross_vendor_mad"]) for r in rows if r.get("cross_vendor_mad") is not None]

    block_by_policy: dict[str, float] = {}
    for pol in sorted(_GATE.PANEL_POLICIES):
        pol_rows = [r for r in rows if isinstance(r.get("shadow_verdicts"), dict) and pol in r["shadow_verdicts"]]
        if pol_rows:
            blocked = sum(1 for r in pol_rows if r["shadow_verdicts"][pol] in ("REVISE", "STRUCTURAL"))
            block_by_policy[pol] = round(blocked / len(pol_rows), 4)

    paired = dict(empty_paired)
    for r in rows:
        v1v = r.get("v1_verdict")
        if v1v is None:
            continue
        paired["paired_records"] += 1
        v2_blk = r.get("verdict") in ("REVISE", "STRUCTURAL")
        if v1v in ("MISSING", "UNPARSEABLE"):
            paired["v1_missing_or_broken"] += 1
        elif v1v == "PASS" and not v2_blk:
            paired["agree_both_pass"] += 1
        elif v1v == "FAIL" and v2_blk:
            paired["agree_both_block"] += 1
        elif v1v == "PASS" and v2_blk:
            paired["v2_caught_v1_pass"] += 1
        elif v1v == "FAIL" and not v2_blk:
            paired["v1_blocked_v2_pass"] += 1

    distinct_artifacts = len({r.get("artifact_ref") for r in rows})
    distinct_prs = len(
        {
            f"pr:{r['pr_number']}" if isinstance(r.get("pr_number"), int) else f"ref:{r.get('artifact_ref')}"
            for r in rows
        }
    )
    advisory_records = sum(1 for r in rows if int(r.get("advisory_count", 0)) > 0)
    return {
        "ledger": str(ledger_path),
        "total_records": len(rows),
        "distinct_prs": distinct_prs,
        "distinct_artifacts": distinct_artifacts,
        "tiers_observed": sorted({str(r.get("domain_tier")) for r in rows}),
        "days_observed": days_observed,
        "min_prs_threshold": min_prs,
        "min_days_threshold": float(min_days),
        "observe_window_met": days_observed >= min_days and distinct_prs >= min_prs,
        "observe_window_14d_met": days_observed >= 14.0 and distinct_prs >= 15,
        "attempt1_validity_rate": round(a1_val / a1_tot, 4) if a1_tot else None,
        "mean_cross_vendor_mad": round(sum(mads) / len(mads), 4) if mads else None,
        "block_rate_by_policy": block_by_policy,
        "paired_v1_comparison": paired,
        "advisory_records": advisory_records,
    }


def format_daily_digest(
    ledger_path: Path,
    *,
    since_days: float = 1.0,
    min_prs: int = 10,
    min_days: float = 1.0,
) -> str:
    """Render a concise Markdown daily review-and-iterate digest from the observe-mode ledger."""
    if since_days < 0:
        raise VerifyError(f"invalid --days {since_days!r} (must be >= 0; use 0 for all-time)")
    eff_days = since_days if since_days > 0 else None
    s = summarize_ledger(ledger_path, since_days=eff_days, min_prs=min_prs, min_days=min_days)
    all_time = s if eff_days is None else summarize_ledger(ledger_path, since_days=None, min_prs=min_prs, min_days=min_days)
    window_label = f"last {since_days:g}d" if eff_days else "all-time"
    p = s["paired_v1_comparison"]
    lines = [
        f"## P20 v2.1 Daily Iteration Digest ({window_label})",
        f"- **Ledger:** `{s['ledger']}`",
        f"- **Volume ({window_label}):** `{s['total_records']}` reviews across `{s['distinct_prs']}` distinct PRs (`{s['days_observed']}` days span; tiers: {', '.join(s['tiers_observed']) or 'none'})",
        f"- **Reliability:** attempt-1 validity `{s['attempt1_validity_rate']}` · mean cross-vendor MAD `{s['mean_cross_vendor_mad']}` · advisory reviews `{s['advisory_records']}`",
        f"- **Block rate by policy:** `{json.dumps(s['block_rate_by_policy'], sort_keys=True)}`",
        f"- **Paired live v1 vs v2.1 (`{p['paired_records']}` paired):** both-pass `{p['agree_both_pass']}` · both-block `{p['agree_both_block']}` · **v2.1 caught v1-pass `{p['v2_caught_v1_pass']}`** · v1-blocked v2.1-pass `{p['v1_blocked_v2_pass']}` · v1 missing/broken `{p['v1_missing_or_broken']}`",
        f"- **Cumulative continuous-iteration bar (all-time `>= {min_prs} PRs`, `>= {min_days:g}d`):** `observe_window_met={all_time['observe_window_met']}` (`{all_time['distinct_prs']}` PRs over `{all_time['days_observed']}`d)",
    ]
    return chr(10).join(lines) + chr(10)


def _make_review(
    *,
    meta: dict[str, Any],
    vendor: str,
    model: str,
    stratum: str,
    findings: list[dict[str, Any]],
    inspected: list[str] | None = None,
    packet_sha256: str | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": 2,
        "artifact_ref": meta["artifact_ref"],
        "domain_tier": meta["domain_tier"],
        "packet_sha256": packet_sha256 or meta["packet_sha256"],
        "reviewer": {
            "stratum": stratum,
            "vendor": vendor,
            "model": model,
            "reviewed_at": "2026-12-03T18:00:00Z",
        },
        "coverage": {
            "inspected": inspected if inspected is not None else list(meta["changed_files"]),
            "skipped": [],
        },
        "findings": findings,
    }


def run_doctor() -> dict[str, Any]:
    """Adversarial self-test proving positive controls, negative controls, policy separation, and fail-closed guards."""
    checks: list[dict[str, Any]] = []

    def record(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        repo = root / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.email", "doctor@broomva.tech"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.name", "Doctor"], cwd=repo, check=True)
        (repo / "scripts").mkdir()
        nl = chr(10)
        (repo / "scripts" / "gate.py").write_text(f"def check(x):{nl}    return bool(x){nl}", encoding="utf-8")
        subprocess.run(["git", "add", "scripts/gate.py"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)
        base_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()

        (repo / "scripts" / "gate.py").write_text(
            f"def check(x):{nl}    return x is not None and bool(x){nl}",
            encoding="utf-8",
        )
        subprocess.run(["git", "add", "scripts/gate.py"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "feat(gate): guard None explicitly"], cwd=repo, check=True)
        head_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()

        pkt_info = build_verified_packet(
            repo=repo,
            base=base_sha,
            head=head_sha,
            out_dir=root / "pkt",
            intent="Guard None explicitly in check().",
        )
        meta_path = Path(pkt_info["meta_path"])
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        record(
            "packet_build_and_git_verify",
            pkt_info["domain_tier"] == "code" and not pkt_info["truncated"],
            f"tier={pkt_info['domain_tier']} sha={pkt_info['packet_sha256'][:18]}",
        )

        # Helper to write raw review files
        def wraw(fname: str, obj: Any) -> Path:
            p = root / fname
            p.write_text(json.dumps(obj) if not isinstance(obj, str) else obj, encoding="utf-8")
            return p

        clean_o = wraw("clean_o.txt", _make_review(meta=meta, vendor="openai", model="gpt-6.2-sol", stratum="A", findings=[]))
        clean_a = wraw("clean_a.txt", _make_review(meta=meta, vendor="anthropic", model="claude-sonnet-5-5", stratum="B", findings=[]))
        clean_g = wraw("clean_g.txt", _make_review(meta=meta, vendor="google", model="gemini-4-neon", stratum="C", findings=[]))

        major_finding = {
            "id": "real-bug",
            "axis": "failure_modes",
            "severity": "MAJOR",
            "scope": "in_change",
            "structural": False,
            "location": {"path": "scripts/gate.py", "line_start": 2},
            "claim": "Gate fails open on malformed dict input.",
            "evidence": {"kind": "counterexample", "detail": "Passing empty dict returns False without raising error.", "reproduced": True},
        }
        hawk_o = wraw("hawk_o.txt", _make_review(meta=meta, vendor="openai", model="gpt-6.2-sol", stratum="A", findings=[major_finding]))
        bug_a = wraw("bug_a.txt", _make_review(meta=meta, vendor="anthropic", model="claude-sonnet-5-5", stratum="B", findings=[major_finding]))

        # 1. Positive control: 3/3 clean -> APPROVE 15/15
        ledger = root / "observe.jsonl"
        r_clean = decide_from_raw(
            meta_path=meta_path,
            raw_specs=[
                f"openai:gpt-6.2-sol:A:{clean_o}",
                f"anthropic:claude-sonnet-5-5:B:{clean_a}",
                f"google:gemini-4-neon:C:{clean_g}",
            ],
            policy="majority",
            ledger_path=ledger,
            pr_number=1,
        )
        record(
            "positive_control_clean_approves",
            r_clean["decision"]["verdict"] == "APPROVE" and r_clean["decision"]["quality_profile"]["min_total_15"] == 15,
            f"verdict={r_clean['decision']['verdict']} score={r_clean['decision']['quality_profile']['min_total_15']}/15",
        )

        # 2. Single-hawk noise control: 1/3 MAJOR -> APPROVE + advisory under majority, REVISE under union
        r_hawk_maj = decide_from_raw(
            meta_path=meta_path,
            raw_specs=[
                f"openai:gpt-6.2-sol:A:{hawk_o}",
                f"anthropic:claude-sonnet-5-5:B:{clean_a}",
                f"google:gemini-4-neon:C:{clean_g}",
            ],
            policy="majority",
            ledger_path=ledger,
            pr_number=2,
        )
        r_hawk_uni = decide_from_raw(
            meta_path=meta_path,
            raw_specs=[
                f"openai:gpt-6.2-sol:A:{hawk_o}",
                f"anthropic:claude-sonnet-5-5:B:{clean_a}",
                f"google:gemini-4-neon:C:{clean_g}",
            ],
            policy="union",
        )
        record(
            "single_hawk_advisory_under_majority",
            r_hawk_maj["decision"]["verdict"] == "APPROVE"
            and len(r_hawk_maj["decision"]["advisory_single_vendor_findings"]) == 1
            and r_hawk_uni["decision"]["verdict"] == "REVISE",
            f"majority={r_hawk_maj['decision']['verdict']}(advisory={len(r_hawk_maj['decision']['advisory_single_vendor_findings'])}) union={r_hawk_uni['decision']['verdict']}",
        )

        # 3. Negative control: 2/3 vendors find bug -> REVISE under majority
        r_bug = decide_from_raw(
            meta_path=meta_path,
            raw_specs=[
                f"openai:gpt-6.2-sol:A:{hawk_o}",
                f"anthropic:claude-sonnet-5-5:B:{bug_a}",
                f"google:gemini-4-neon:C:{clean_g}",
            ],
            policy="majority",
            ledger_path=ledger,
            pr_number=3,
        )
        record(
            "negative_control_2of3_blocks",
            r_bug["decision"]["verdict"] == "REVISE" and len(r_bug["decision"]["blocking_reasons"]) == 2,
            f"verdict={r_bug['decision']['verdict']} blocking={len(r_bug['decision']['blocking_reasons'])}",
        )

        # 4. Finding #1 control: lone reproduced non-structural BLOCKER (secret leak) MUST bypass majority quorum
        secret_blocker = {
            "id": "leaked-token",
            "axis": "boundaries",
            "severity": "BLOCKER",
            "scope": "in_change",
            "structural": False,
            "location": {"path": "scripts/gate.py", "line_start": 1},
            "claim": "Tracked file embeds a live API credential.",
            "evidence": {"kind": "code_quote", "detail": "Diff adds literal hardcoded credential token in tracked code.", "reproduced": True},
        }
        sec_o = wraw("sec_o.txt", _make_review(meta=meta, vendor="openai", model="gpt-6.2-sol", stratum="A", findings=[secret_blocker]))
        r_sec = decide_from_raw(
            meta_path=meta_path,
            raw_specs=[
                f"openai:gpt-6.2-sol:A:{sec_o}",
                f"anthropic:claude-sonnet-5-5:B:{clean_a}",
                f"google:gemini-4-neon:C:{clean_g}",
            ],
            policy="majority",
        )
        record(
            "lone_reproduced_blocker_bypasses_majority_quorum",
            r_sec["decision"]["verdict"] == "REVISE" and len(r_sec["decision"]["blocking_reasons"]) == 1,
            f"verdict={r_sec['decision']['verdict']} blocking={len(r_sec['decision']['blocking_reasons'])}",
        )

        # 5. Tamper control: spoofed packet_sha256 -> INVALID
        bad_hash = wraw(
            "bad_hash.txt",
            _make_review(meta=meta, vendor="openai", model="gpt-6.2-sol", stratum="A", findings=[], packet_sha256="sha256:" + "0" * 64),
        )
        r_bad_hash = decide_from_raw(meta_path=meta_path, raw_specs=[f"openai:gpt-6.2-sol:A:{bad_hash}"], policy="majority")
        record("tamper_spoofed_packet_sha256_refused", r_bad_hash["decision"]["verdict"] == "INVALID", f"verdict={r_bad_hash['decision']['verdict']}")

        # 5. Tamper control: empty coverage.inspected -> INVALID
        empty_cov = wraw("empty_cov.txt", _make_review(meta=meta, vendor="openai", model="gpt-6.2-sol", stratum="A", findings=[], inspected=[]))
        r_empty_cov = decide_from_raw(meta_path=meta_path, raw_specs=[f"openai:gpt-6.2-sol:A:{empty_cov}"], policy="majority")
        record("tamper_empty_coverage_refused", r_empty_cov["decision"]["verdict"] == "INVALID", f"verdict={r_empty_cov['decision']['verdict']}")

        # 6. Tamper control: unreproduced MAJOR missing resolution_check -> INVALID
        unrepro_no_rc = {
            "id": "missing-rc",
            "axis": "evidence",
            "severity": "MAJOR",
            "scope": "in_change",
            "structural": False,
            "location": {"path": "scripts/gate.py"},
            "claim": "Unreproduced defect without resolution check.",
            "evidence": {"kind": "missing_check", "detail": "Requires live check to verify behavior.", "reproduced": False},
        }
        bad_rc = wraw("bad_rc.txt", _make_review(meta=meta, vendor="openai", model="gpt-6.2-sol", stratum="A", findings=[unrepro_no_rc]))
        r_bad_rc = decide_from_raw(meta_path=meta_path, raw_specs=[f"openai:gpt-6.2-sol:A:{bad_rc}"], policy="majority")
        record("tamper_missing_resolution_check_refused", r_bad_rc["decision"]["verdict"] == "INVALID", f"verdict={r_bad_rc['decision']['verdict']}")

        # 7. Tamper control: malformed non-JSON raw output -> INVALID
        malformed = wraw("malformed.txt", "APPROVE — looks good to me!")
        r_mal = decide_from_raw(meta_path=meta_path, raw_specs=[f"openai:gpt-6.2-sol:A:{malformed}"], policy="majority")
        record("tamper_malformed_prose_refused", r_mal["decision"]["verdict"] == "INVALID", f"verdict={r_mal['decision']['verdict']}")

        # 8. Ledger summary round-trip
        summary = summarize_ledger(ledger)
        record(
            "ledger_summary_roundtrip",
            summary["total_records"] == 3 and summary["attempt1_validity_rate"] == 1.0,
            f"records={summary['total_records']} validity={summary['attempt1_validity_rate']}",
        )

    passed = all(c["ok"] for c in checks)
    return {"passed": passed, "total": len(checks), "checks": checks}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="P20 v2.1 live autonomous-agent verification CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pkt = sub.add_parser("packet", help="Build + verify a tier-scoped Neutral Review Packet from git")
    p_pkt.add_argument("--repo", default=".")
    p_pkt.add_argument("--base", default="origin/main")
    p_pkt.add_argument("--head", default="HEAD")
    p_pkt.add_argument("--out-dir", required=True)
    p_pkt.add_argument("--stem", default="review-packet")
    p_pkt.add_argument("--domain-tier", default=None, choices=list(_TIERS.DOMAIN_TIERS))
    p_pkt.add_argument("--intent", default=None)
    p_pkt.add_argument("--intent-file", default=None)
    p_pkt.add_argument("--intent-source", default="exogenous_pr_body", choices=sorted(_PACKET.INTENT_SOURCES))
    p_pkt.add_argument("--choices", default=None)
    p_pkt.add_argument("--receipts", default=None)
    p_pkt.add_argument("--unverified", default=None)
    p_pkt.add_argument("--artifact-ref", default=None)
    p_pkt.add_argument("--max-bytes", type=int, default=120000)

    p_dec = sub.add_parser("decide", help="Replay raw vendor outputs, compute panel verdict, and append observe ledger")
    p_dec.add_argument("--meta", required=True, help="Path to packet .meta.json sidecar")
    p_dec.add_argument("--packet", default=None, help="Optional packet .txt path to re-verify against git before deciding")
    p_dec.add_argument("--repo", default=".", help="Git repo path for --packet verification (default: .)")
    p_dec.add_argument("--raw", action="append", required=True, help="vendor:model:stratum:path (repeatable)")
    p_dec.add_argument("--prompt", default=str(DEFAULT_V21_PROMPT))
    p_dec.add_argument("--policy", default=DEFAULT_POLICY, choices=sorted(_GATE.PANEL_POLICIES))
    p_dec.add_argument("--ledger", default=None, help="Optional JSONL observe-mode ledger path")
    p_dec.add_argument("--pr", type=int, default=None)
    p_dec.add_argument("--v1-verdict", default=None, choices=sorted(V1_VERDICTS), help="Optional paired live P20 v1 verdict")
    p_dec.add_argument("--v1-score", type=int, default=None, help="Optional paired live P20 v1 score (0..10)")
    p_dec.add_argument("--mode-tag", default="P20-VERDICT")
    p_dec.add_argument("--comment-out", default=None, help="Optional file path to write rendered PR comment Markdown")

    p_sum = sub.add_parser("ledger-summary", help="Summarize rolling observe-mode metrics from JSONL ledger")
    p_sum.add_argument("--ledger", required=True)
    p_sum.add_argument("--since-days", type=float, default=None, help="Restrict summary to records within the last N days")
    p_sum.add_argument("--min-prs", type=int, default=10, help="Distinct PR threshold for observe_window_met (default: 10)")
    p_sum.add_argument("--min-days", type=float, default=1.0, help="Day-span threshold for observe_window_met (default: 1.0)")

    p_dig = sub.add_parser("daily-digest", help="Print Markdown daily paired-iteration digest from observe-mode ledger")
    p_dig.add_argument("--ledger", default="docs/specs/data/p20-v2-observe.jsonl")
    p_dig.add_argument("--days", type=float, default=1.0, help="Window in days (default: 1.0; pass 0 for all-time)")
    p_dig.add_argument("--min-prs", type=int, default=10, help="Cumulative distinct PR bar (default: 10)")
    p_dig.add_argument("--min-days", type=float, default=1.0, help="Cumulative day-span bar (default: 1.0)")

    sub.add_parser("doctor", help="Run adversarial self-tests proving positive, negative, and tamper controls")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "packet":
            intent_text = Path(args.intent_file).read_text(encoding="utf-8") if args.intent_file else args.intent
            res = build_verified_packet(
                repo=Path(args.repo).resolve(),
                base=args.base if args.base != "NONE" else None,
                head=args.head,
                out_dir=Path(args.out_dir),
                stem=args.stem,
                domain_tier=args.domain_tier,
                intent=intent_text,
                intent_source=args.intent_source,
                choices=args.choices,
                receipts=args.receipts,
                unverified=args.unverified,
                artifact_ref=args.artifact_ref,
                max_bytes=args.max_bytes,
            )
            print(json.dumps(res, indent=2))
            return 0

        if args.cmd == "decide":
            res = decide_from_raw(
                meta_path=Path(args.meta),
                raw_specs=args.raw,
                prompt_path=Path(args.prompt),
                policy=args.policy,
                ledger_path=Path(args.ledger) if args.ledger else None,
                pr_number=args.pr,
                mode_tag=args.mode_tag,
                packet_path=Path(args.packet) if args.packet else None,
                repo=Path(args.repo).resolve() if args.packet else None,
                v1_verdict=args.v1_verdict,
                v1_score=args.v1_score,
            )
            if args.comment_out and res["comment"]:
                Path(args.comment_out).write_text(res["comment"], encoding="utf-8")
            print(json.dumps(res["decision"], indent=2))
            verdict = res["decision"]["verdict"]
            if verdict == "INVALID":
                return 2
            return 0 if verdict == "APPROVE" else 1

        if args.cmd == "ledger-summary":
            res = summarize_ledger(
                Path(args.ledger),
                since_days=args.since_days,
                min_prs=args.min_prs,
                min_days=args.min_days,
            )
            print(json.dumps(res, indent=2))
            return 0

        if args.cmd == "daily-digest":
            print(
                format_daily_digest(
                    Path(args.ledger),
                    since_days=args.days,
                    min_prs=args.min_prs,
                    min_days=args.min_days,
                ),
                end="",
            )
            return 0

        if args.cmd == "doctor":
            res = run_doctor()
            print(json.dumps(res, indent=2))
            return 0 if res["passed"] else 1
    except (VerifyError, _PACKET.PacketError, _RUNNER.RunnerError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, indent=2), file=sys.stderr)
        return 2

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
