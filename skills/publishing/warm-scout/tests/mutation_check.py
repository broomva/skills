#!/usr/bin/env python3
"""Mutation check for warm_scout's gates: delete each gate in a scratch copy and
require the test suite to fail.

A gate whose deletion leaves every test green is not tested, whatever the prose
says. Each mutation names the exact source text it replaces; if that text is no
longer in the script (a rename or refactor), this check FAILS instead of
silently skipping the mutation, so a renamed gate cannot retire its own check.

Run: python3 tests/mutation_check.py      (from skills/publishing/warm-scout)
Not collected by pytest (no test_ prefix): it runs pytest itself.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]

MUTATIONS = [
    ("policy owner approval required",
     'if not policy.get("owner_approved_at"):',
     "if False:"),
    ("forbidden actions blocked",
     "if action in FORBIDDEN_ACTIONS:",
     "if False:"),
    ("platform allowlist enforced",
     "if platform not in allowed_platforms:",
     "if False:"),
    ("account_verified session receipt required",
     "if not verified:",
     "if False:"),
    ("self-interaction creator check",
     "if own_handle and (target_creator == own_handle or url_targets_own_handle(target_url, own_bare)):",
     "if own_handle and url_targets_own_handle(target_url, own_bare):"),
    ("self-interaction URL segment check",
     "if own_handle and (target_creator == own_handle or url_targets_own_handle(target_url, own_bare)):",
     "if own_handle and target_creator == own_handle:"),
    ("exact-item owner approval required",
     "if matched_approval is None:",
     "if False:"),
    ("duplicate follow blocked",
     'if action == "follow" and target_creator:',
     "if False:"),
    ("duplicate target URL blocked",
     "elif target_url:",
     "elif False:"),
    ("passive watch floor enforced",
     "if session_passive < min_passive:",
     "if False:"),
    ("daily action cap enforced",
     "if action in caps and used_today >= cap:",
     "if False:"),
    ("comment length check",
     "if len(cleaned) < 40 or len(cleaned) > 280:",
     "if False:"),
    ("comment sentence count check",
     "if len(sentences) > 2:",
     "if False:"),
    ("comment generic praise check",
     "for pat in GENERIC_PRAISE_PATTERNS:",
     "for pat in ():"),
    ("comment self-promo check",
     "for pat in SELF_PROMO_PATTERNS:",
     "for pat in ():"),
    ("comment own-handle check",
     "if bare and bare in lower:",
     "if False:"),
    ("comment AI-slop check",
     "for pat in AI_SLOP_PATTERNS:",
     "for pat in ():"),
    ("comment emoji cap check",
     "if emoji_count > 1:",
     "if False:"),
    ("comment observed evidence required",
     "if not validate_evidence(evidence):",
     "if False:"),
    ("week_1 to week_2_plus graduation",
     'return "week_1" if days < 7 else "week_2_plus"',
     'return "week_1"'),
    ("reservation TTL expiry enforced",
     "if exp is not None and exp > now:",
     "if exp is not None:"),
    ("canary dedupe enforced",
     "if 20.0 <= age_h <= 168.0 and key not in checked_keys:",
     "if 20.0 <= age_h <= 168.0:"),
    ("demand redaction review required",
     "if not args.redaction_reviewed:",
     "if False:"),
    ("demand git-ancestor privacy guard",
     "if not is_within_dir(out_path, state_dir) or has_git_ancestor(out_path):",
     "if not is_within_dir(out_path, state_dir):"),
    ("demand PII pattern guard",
     "for pat in PII_TEXT_PATTERNS:",
     "for pat in ():"),
    ("probe items dict validation",
     "if not all(isinstance(item, dict) for item in raw_items):",
     "if False:"),
    ("stale lock release requires --force",
     "if not alive and not owner_matches and not args.force:",
     "if False:"),
    ("youtube /watch keeps v param",
     '        if lower_path == "/watch":\n            vid = next(',
     '        if False:\n            vid = next('),
    ("youtube youtu.be normalizes to /watch?v=",
     '        if host == "youtu.be":',
     '        if False:'),
    ("youtube /shorts/ normalizes to /watch?v=",
     '            return f"https://www.youtube.com/watch?v={seg}"',
     '            return f"https://www.youtube.com/shorts/{seg}"'),
]


def main() -> int:
    source = (SKILL / "scripts/warm_scout.py").read_text(encoding="utf-8")
    survived: list[str] = []
    missing: list[str] = []

    with tempfile.TemporaryDirectory(prefix="warm-scout-mutate-") as tmp:
        scratch = Path(tmp) / "warm-scout"
        shutil.copytree(SKILL, scratch, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        script = scratch / "scripts/warm_scout.py"

        # Baseline must pass before mutating.
        base = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(scratch / "tests")],
            cwd=str(scratch),
            capture_output=True,
            text=True,
        )
        if base.returncode != 0:
            print("BASELINE FAILED:\n", base.stdout, base.stderr, file=sys.stderr)
            return 2

        for label, old, new in MUTATIONS:
            if old not in source:
                missing.append(label)
                print(f"MISSING  {label}")
                continue
            mutated = source.replace(old, new, 1)
            assert mutated != source, f"no-op mutation: {label}"
            script.write_text(mutated, encoding="utf-8")
            try:
                res = subprocess.run(
                    [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", str(scratch / "tests")],
                    cwd=str(scratch),
                    capture_output=True,
                    text=True,
                )
            finally:
                script.write_text(source, encoding="utf-8")
            if res.returncode == 0:
                survived.append(label)
                print(f"SURVIVED {label}")
            else:
                print(f"killed   {label}")

    total = len(MUTATIONS)
    killed = total - len(survived) - len(missing)
    print(f"\n{killed}/{total} mutations killed; {len(survived)} survived; {len(missing)} missing")
    return 0 if not survived and not missing else 1


if __name__ == "__main__":
    raise SystemExit(main())
