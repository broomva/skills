#!/usr/bin/env python3
"""Regression test: Gmail attachment names cannot escape the output directory.

Attachment filenames are chosen by whoever sent the email, so a name such as
`../../.bashrc` must never be written outside the download directory.

Run: `python3 scripts/test_gmail_collector.py` (stdlib unittest, no network).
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

import base64
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gmail_collector as gc  # noqa: E402


class SafeAttachmentPath(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.out = self.root / "out"
        self.out.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def test_plain_name_stays_inside(self):
        p = gc.safe_attachment_path(self.out, "extracto.pdf")
        self.assertEqual(p, (self.out / "extracto.pdf").resolve())

    def test_traversal_is_reduced_to_basename(self):
        for evil in ("../../evil.pdf", "/etc/passwd", "..\\..\\evil.pdf", "sub/dir/x.pdf"):
            p = gc.safe_attachment_path(self.out, evil)
            self.assertIsNotNone(p, evil)
            self.assertEqual(p.parent, self.out.resolve(), evil)

    def test_dot_names_are_refused(self):
        for bad in ("", ".", "..", "../", "/"):
            self.assertIsNone(gc.safe_attachment_path(self.out, bad), repr(bad))

    def test_symlink_pointing_outside_is_refused(self):
        outside = self.root / "outside.pdf"
        outside.write_bytes(b"")
        os.symlink(outside, self.out / "link.pdf")
        self.assertIsNone(gc.safe_attachment_path(self.out, "link.pdf"))

    def test_download_never_writes_outside(self):
        payload = {"data": base64.urlsafe_b64encode(b"pdf").decode()}
        with mock.patch.object(gc, "gws_cmd", return_value=payload):
            gc.download_attachment("m1", "a1", "../../escaped.pdf", self.out)
        self.assertTrue((self.out / "escaped.pdf").is_file())
        self.assertFalse((self.root / "escaped.pdf").exists())
        self.assertFalse((self.root.parent / "escaped.pdf").exists())


class DocsDir(unittest.TestCase):
    def test_env_var_overrides_default(self):
        import importlib

        with mock.patch.dict(os.environ, {"FINANCE_SUBSTRATE_DOCS": "/tmp/fs-docs"}):
            mod = importlib.reload(gc)
            self.assertEqual(mod.DECL_DIR, Path("/tmp/fs-docs"))
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("FINANCE_SUBSTRATE_DOCS", None)
            mod = importlib.reload(gc)
            self.assertEqual(mod.DECL_DIR, Path.home() / "finance-substrate" / "docs")


if __name__ == "__main__":
    unittest.main(verbosity=1)
