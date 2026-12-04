#!/usr/bin/env python3
"""Integration test for bundled P20 v2.1 verifier inside cross-review skill + p9 round-trip."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[4]
VERIFY = SKILL_ROOT / "scripts" / "p20_v2_verify.py"
P9_PATH = REPO_ROOT / "skills" / "orchestration" / "p9" / "scripts" / "p9.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_cross_review_v21_doctor_and_p9_roundtrip():
    proc = subprocess.run(
        [sys.executable, "-I", "-B", str(VERIFY), "doctor"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["passed"] is True and data["total"] == 10

    verify = _load("cr_p20_v2_verify", VERIFY)
    p9 = _load("p9_roundtrip", P9_PATH)
    pkt = "sha256:" + "a" * 64
    head = "1" * 40
    decision = {
        "verdict": "APPROVE",
        "policy": "majority",
        "quorum": 2,
        "panel_vendors": ["anthropic", "google", "openai"],
        "quality_profile": {
            "min_total_15": 15,
            "min_axes": {ax: 3 for ax in ("correctness", "evidence", "minimality", "consistency", "safety")},
            "per_stratum": [{"stratum": "A"}, {"stratum": "B"}, {"stratum": "C"}],
        },
        "blocking_reasons": [],
        "advisory_single_vendor_findings": [],
    }
    comment = verify.format_pr_comment(
        decision,
        meta={"commit_sha": head, "domain_tier": "code", "artifact_ref": "PR#1", "packet_sha256": pkt, "truncated": False},
        prompt_sha256="sha256:" + "b" * 64,
    )
    m = p9.latest_p20_marker(
        [{"author": {"login": "owner"}, "authorAssociation": "OWNER", "createdAt": "2026-12-04T12:00:00Z", "body": comment}],
        (),
    )
    assert m is not None and m.version == "2" and m.verdict == "APPROVE" and m.score == 15 and m.strata == ("A", "B", "C") and m.packet == pkt


if __name__ == "__main__":
    test_cross_review_v21_doctor_and_p9_roundtrip()
    print("OK (cross-review v2.1 doctor + p9 roundtrip)")
