#!/usr/bin/env python3
"""Regression test: casilla 24 (CIIU) is never filled with a guessed code.

The CIIU code in Form 210 must match the filer's RUT registration. Without
`--ciiu` the fill plan must leave casilla 24 untouched and say so.

Run: `python3 scripts/test_fill_form210.py` (stdlib unittest, no network).
"""

# --- Python version guard (PEP 604 union syntax requires >= 3.10) ---
import sys

if sys.version_info < (3, 10):
    raise SystemExit(
        f"finance-substrate requires Python >= 3.10. "
        f"Got {sys.version_info.major}.{sys.version_info.minor}. "
        f"Install via `brew install python@3.11` or `pyenv install 3.11 && pyenv local 3.11`."
    )
# --- end guard ---

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import fill_form210 as ff  # noqa: E402


def casillas(plan: list) -> set:
    return {a["casilla"] for a in plan}


class CiiuHandling(unittest.TestCase):
    def test_no_ciiu_leaves_casilla_24_out(self):
        plan = ff.build_fill_plan({}, genero="X")
        self.assertNotIn(24, casillas(plan))
        self.assertIn(286, casillas(plan))

    def test_explicit_ciiu_is_used_verbatim(self):
        plan = ff.build_fill_plan({}, genero="X", ciiu="1234")
        entry = [a for a in plan if a["casilla"] == 24]
        self.assertEqual(len(entry), 1)
        self.assertEqual(entry[0]["value"], "1234")

    def test_cli_without_ciiu_prints_notice_and_skips(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "projection.json"
            proj.write_text(json.dumps({}))
            res = subprocess.run(
                [sys.executable, str(SCRIPT_DIR / "fill_form210.py"),
                 "--input", str(proj), "--genero", "X", "--json"],
                capture_output=True, text=True, check=True,
            )
        self.assertIn("casilla 24", res.stderr)
        self.assertNotIn("6201", res.stdout)
        self.assertNotIn(24, casillas(json.loads(res.stdout)))


if __name__ == "__main__":
    unittest.main(verbosity=1)
