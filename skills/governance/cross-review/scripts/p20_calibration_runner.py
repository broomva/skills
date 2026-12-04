#!/usr/bin/env python3
"""Committed calibration & shadow runner harness for Cross-Review (P20) v2 (BRO-4306).

Measures first-pass validity empirically instead of asserting it in prose:
- Computes canonical `prompt_sha256` from `scripts/p20_review_prompt.md`.
- Renders a blinded reviewer prompt from the versioned template + raw packet bytes
  + structured `.meta.json` sidecar (never exposing ground-truth labels or filenames).
- Parses raw model output text, validates it against `scripts/p20_v2_gate.py`,
  and records every attempt (`attempt >= 1`, `raw_output`, `first_pass_valid`,
  `validation_errors`, `latency_ms`, `prompt_sha256`, `packet_sha256`) into a
  structured run artifact JSON file.

Usage:
  python3 -I scripts/p20_calibration_runner.py prompt-hash
  python3 -I scripts/p20_calibration_runner.py render --meta pkt.meta.json --packet pkt.txt --stratum A --vendor openai --model gpt-6.2-sol
  python3 -I scripts/p20_calibration_runner.py record --run-file run.json --case-id case1 --meta pkt.meta.json --packet pkt.txt --attempt 1 --raw-file raw.txt --latency-ms 4200
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DEFAULT_PROMPT_PATH = HERE / "p20_review_prompt.md"
JSON_FENCE_RE = re.compile(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", re.DOTALL | re.IGNORECASE)


def _load_gate() -> Any:
    spec = importlib.util.spec_from_file_location("p20_v2_gate", HERE / "p20_v2_gate.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gate = _load_gate()


class RunnerError(Exception):
    """Structured fail-closed error for the calibration runner."""


def compute_prompt_sha256(prompt_path: Path = DEFAULT_PROMPT_PATH) -> str:
    if not prompt_path.is_file():
        raise RunnerError(f"prompt file not found: {prompt_path}")
    return gate.compute_packet_sha256_bytes(prompt_path.read_bytes())


def render_blinded_prompt(
    *,
    meta_path: Path,
    packet_path: Path,
    stratum: str,
    vendor: str,
    model: str,
    prompt_path: Path = DEFAULT_PROMPT_PATH,
) -> dict[str, Any]:
    """Assemble the exact blinded reviewer prompt bound by prompt_sha256 & packet_sha256."""
    if not prompt_path.is_file():
        raise RunnerError(f"prompt file not found: {prompt_path}")
    if not meta_path.is_file():
        raise RunnerError(f"packet meta file not found: {meta_path}")
    if not packet_path.is_file():
        raise RunnerError(f"packet file not found: {packet_path}")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    raw_pkt = packet_path.read_bytes()
    disk_sha = gate.compute_packet_sha256_bytes(raw_pkt)
    if disk_sha != meta.get("packet_sha256"):
        raise RunnerError(
            f"packet_sha256 mismatch: disk ({disk_sha}) != meta ({meta.get('packet_sha256')})"
        )

    template = prompt_path.read_text(encoding="utf-8")
    prompt_sha = gate.compute_packet_sha256_bytes(prompt_path.read_bytes())
    nl = chr(10)
    rendered = (
        template.rstrip(nl)
        + nl + nl
        + "## Bound Session Metadata" + nl
        + f"- `artifact_ref`: `{meta['artifact_ref']}`" + nl
        + f"- `domain_tier`: `{meta['domain_tier']}`" + nl
        + f"- `packet_sha256`: `{disk_sha}`" + nl
        + f"- `reviewer.stratum`: `{stratum}`" + nl
        + f"- `reviewer.vendor`: `{vendor}`" + nl
        + f"- `reviewer.model`: `{model}`" + nl + nl
        + "## Review Packet" + nl
        + raw_pkt.decode("utf-8", errors="replace")
    )
    return {
        "prompt_sha256": prompt_sha,
        "packet_sha256": disk_sha,
        "artifact_ref": meta["artifact_ref"],
        "domain_tier": meta["domain_tier"],
        "prompt_text": rendered,
    }


def extract_json_payload(raw_text: str) -> tuple[Any | None, str | None]:
    """Parse raw model text as JSON (accepting either raw JSON or a single ```json fence)."""
    stripped = raw_text.strip()
    if not stripped:
        return None, "empty model output"
    candidate = stripped
    m = JSON_FENCE_RE.search(stripped)
    if m:
        candidate = m.group(1).strip()
    try:
        parsed = json.loads(candidate, object_pairs_hook=gate._no_duplicate_keys)
    except Exception as exc:
        return None, f"JSON parse error: {exc}"
    return parsed, None


def evaluate_raw_attempt(
    *,
    raw_output: str,
    expected_packet_sha256: str,
    expected_artifact_ref: str,
    expected_domain_tier: str,
    attempt: int,
    prompt_sha256: str,
    expected_vendor: str | None = None,
    expected_model: str | None = None,
    expected_stratum: str | None = None,
    latency_ms: int | None = None,
) -> dict[str, Any]:
    """Validate one raw model output attempt and produce a structured attempt record."""
    if type(attempt) is not int or attempt < 1:
        raise RunnerError(f"attempt must be integer >= 1 (got {attempt!r})")

    parsed, parse_err = extract_json_payload(raw_output)
    errors: list[str] = []
    if parse_err is not None:
        errors.append(parse_err)
    else:
        errors.extend(gate.validate_review(parsed))
        if isinstance(parsed, dict):
            if parsed.get("packet_sha256") != expected_packet_sha256:
                errors.append(
                    f"packet_sha256 mismatch ({parsed.get('packet_sha256')} != {expected_packet_sha256})"
                )
            if parsed.get("artifact_ref") != expected_artifact_ref:
                errors.append(
                    f"artifact_ref mismatch ({parsed.get('artifact_ref')} != {expected_artifact_ref})"
                )
            if parsed.get("domain_tier") != expected_domain_tier:
                errors.append(
                    f"domain_tier mismatch ({parsed.get('domain_tier')} != {expected_domain_tier})"
                )
            rev = parsed.get("reviewer")
            if isinstance(rev, dict):
                if expected_vendor is not None and str(rev.get("vendor", "")).strip().lower() != expected_vendor.strip().lower():
                    errors.append(
                        f"reviewer.vendor mismatch ({rev.get('vendor')!r} != {expected_vendor!r})"
                    )
                if expected_model is not None and str(rev.get("model", "")).strip().lower() != expected_model.strip().lower():
                    errors.append(
                        f"reviewer.model mismatch ({rev.get('model')!r} != {expected_model!r})"
                    )
                if expected_stratum is not None and rev.get("stratum") != expected_stratum:
                    errors.append(
                        f"reviewer.stratum mismatch ({rev.get('stratum')!r} != {expected_stratum!r})"
                    )

    valid = len(errors) == 0
    record: dict[str, Any] = {
        "attempt": attempt,
        "valid": valid,
        "errors": errors,
        "prompt_sha256": prompt_sha256,
        "packet_sha256": expected_packet_sha256,
        "raw_output": raw_output,
        "parsed": parsed if valid else None,
    }
    if latency_ms is not None:
        record["latency_ms"] = latency_ms
    return record


def record_attempt_to_run_file(
    *,
    run_file: Path,
    case_id: str,
    meta_path: Path,
    packet_path: Path,
    attempt: int,
    raw_output: str,
    vendor: str,
    model: str,
    stratum: str,
    latency_ms: int | None = None,
    prompt_path: Path = DEFAULT_PROMPT_PATH,
) -> dict[str, Any]:
    """Append a validated attempt record to a run JSON file, preserving attempt-1 history."""
    if not meta_path.is_file():
        raise RunnerError(f"meta file not found: {meta_path}")
    if not packet_path.is_file():
        raise RunnerError(f"packet file not found: {packet_path}")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    disk_sha = gate.compute_packet_sha256_bytes(packet_path.read_bytes())
    if disk_sha != meta.get("packet_sha256"):
        raise RunnerError("packet bytes do not match meta.packet_sha256")
    prompt_sha = compute_prompt_sha256(prompt_path)

    rec = evaluate_raw_attempt(
        raw_output=raw_output,
        expected_packet_sha256=disk_sha,
        expected_artifact_ref=str(meta["artifact_ref"]),
        expected_domain_tier=str(meta["domain_tier"]),
        attempt=attempt,
        prompt_sha256=prompt_sha,
        expected_vendor=vendor,
        expected_model=model,
        expected_stratum=stratum,
        latency_ms=latency_ms,
    )

    if run_file.is_file():
        run_doc = json.loads(run_file.read_text(encoding="utf-8"))
    else:
        run_doc = {
            "schema_version": 2,
            "prompt_sha256": prompt_sha,
            "vendor": vendor,
            "model": model,
            "stratum": stratum,
            "cases": {},
            "attempts": {},
        }

    if run_doc.get("prompt_sha256") != prompt_sha:
        raise RunnerError(
            f"run file prompt_sha256 ({run_doc.get('prompt_sha256')}) != current prompt ({prompt_sha})"
        )
    if str(run_doc.get("vendor", "")).strip().lower() != vendor.strip().lower():
        raise RunnerError(f"run file vendor ({run_doc.get('vendor')!r}) != {vendor!r}")
    if str(run_doc.get("model", "")).strip().lower() != model.strip().lower():
        raise RunnerError(f"run file model ({run_doc.get('model')!r}) != {model!r}")
    if run_doc.get("stratum") != stratum:
        raise RunnerError(f"run file stratum ({run_doc.get('stratum')!r}) != {stratum!r}")

    attempts_map = run_doc.setdefault("attempts", {})
    case_attempts = attempts_map.setdefault(case_id, [])
    if any(a.get("attempt") == attempt for a in case_attempts):
        raise RunnerError(f"case {case_id} already recorded attempt {attempt} in {run_file}")
    case_attempts.append(
        {
            "attempt": rec["attempt"],
            "valid": rec["valid"],
            "errors": rec["errors"],
            "latency_ms": rec.get("latency_ms"),
            "raw_output": rec["raw_output"],
        }
    )

    if rec["valid"] and rec["parsed"] is not None:
        run_doc.setdefault("cases", {})[case_id] = {"v2": rec["parsed"]}

    run_file.parent.mkdir(parents=True, exist_ok=True)
    run_file.write_text(json.dumps(run_doc, indent=2) + chr(10), encoding="utf-8")
    return rec


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="P20 v2 committed calibration runner & attempt logger")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ph = sub.add_parser("prompt-hash", help="Print canonical prompt_sha256")
    p_ph.add_argument("--prompt", default=str(DEFAULT_PROMPT_PATH))

    p_ren = sub.add_parser("render", help="Render blinded reviewer prompt for one packet")
    p_ren.add_argument("--prompt", default=str(DEFAULT_PROMPT_PATH))
    p_ren.add_argument("--meta", required=True)
    p_ren.add_argument("--packet", required=True)
    p_ren.add_argument("--stratum", required=True, choices=["A", "B", "C"])
    p_ren.add_argument("--vendor", required=True)
    p_ren.add_argument("--model", required=True)
    p_ren.add_argument("--json", action="store_true", help="Emit JSON envelope instead of plain prompt text")

    p_rec = sub.add_parser("record", help="Validate raw model output and record attempt into run JSON")
    p_rec.add_argument("--prompt", default=str(DEFAULT_PROMPT_PATH))
    p_rec.add_argument("--run-file", required=True)
    p_rec.add_argument("--case-id", required=True)
    p_rec.add_argument("--meta", required=True)
    p_rec.add_argument("--packet", required=True)
    p_rec.add_argument("--attempt", type=int, required=True)
    p_rec.add_argument("--raw-file", required=True, help="Raw model output text file (or - for stdin)")
    p_rec.add_argument("--vendor", required=True)
    p_rec.add_argument("--model", required=True)
    p_rec.add_argument("--stratum", required=True, choices=["A", "B", "C"])
    p_rec.add_argument("--latency-ms", type=int, default=None)

    args = parser.parse_args(argv)

    try:
        if args.cmd == "prompt-hash":
            print(compute_prompt_sha256(Path(args.prompt)))
            return 0

        if args.cmd == "render":
            out = render_blinded_prompt(
                meta_path=Path(args.meta),
                packet_path=Path(args.packet),
                stratum=args.stratum,
                vendor=args.vendor,
                model=args.model,
                prompt_path=Path(args.prompt),
            )
            if args.json:
                print(json.dumps(out, indent=2))
            else:
                sys.stdout.write(out["prompt_text"])
            return 0

        if args.cmd == "record":
            raw_text = sys.stdin.read() if args.raw_file == "-" else Path(args.raw_file).read_text(encoding="utf-8")
            rec = record_attempt_to_run_file(
                run_file=Path(args.run_file),
                case_id=args.case_id,
                meta_path=Path(args.meta),
                packet_path=Path(args.packet),
                attempt=args.attempt,
                raw_output=raw_text,
                vendor=args.vendor,
                model=args.model,
                stratum=args.stratum,
                latency_ms=args.latency_ms,
                prompt_path=Path(args.prompt),
            )
            summary = {k: v for k, v in rec.items() if k not in ("raw_output", "parsed")}
            print(json.dumps(summary, indent=2))
            return 0 if rec["valid"] else 2
    except RunnerError as exc:
        print(json.dumps({"error": str(exc)}, indent=2), file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
