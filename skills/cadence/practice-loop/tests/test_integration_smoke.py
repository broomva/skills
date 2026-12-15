"""Synthetic reports only. Every invocation reads the run from a temporary home."""

from datetime import date, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import practice


class Experiment(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        env = patch.dict(os.environ, HOME=str(home))
        env.start()
        self.addCleanup(env.stop)
        self.folder = home / ".practice-loop"
        self.path = self.folder / "run.json"

    def call(self, command, day=1):
        return practice.run(command.split(), date(2024, 2, 25) + timedelta(days=day - 1))

    def test_invalid_start_creates_nothing(self):
        for option in ("--focus-goal 0", "--recall-goal 1441"):
            with self.assertRaises(ValueError):
                self.call("start detour " + option)
            self.assertFalse(self.folder.exists())

    def test_failed_save_preserves_only_the_original_report(self):
        self.call("start detour")
        original = self.path.read_bytes()
        files = set(self.folder.iterdir())
        for operation in ("json.dump", "os.replace"):
            with patch(operation, side_effect=OSError("save failed")):
                with self.assertRaisesRegex(OSError, "save failed"):
                    self.call("checkin --pressure 2")
            self.assertEqual(self.path.read_bytes(), original)
            self.assertEqual(set(self.folder.iterdir()), files)

    def test_calendar_smoke(self):
        start = self.call("start detour")
        self.assertEqual((start["focus_goal"], start["recall_goal"]), (45, 30))
        self.assertFalse(start["watching"])
        with self.assertRaisesRegex(ValueError, "off"):
            self.call("observe detour")
        self.call("watch on")
        self.assertIsNone(self.call("observe detour")["suggestion"])
        self.assertIsNone(self.call("observe outsource")["suggestion"])
        cue = self.call("observe detour")
        self.assertEqual((cue["observed"], cue["count"]), ("detour", 2))
        self.assertIn("48 hours", cue["suggestion"])
        self.assertIsNone(self.call("observe detour")["suggestion"])
        self.assertEqual(self.call("review")["reports"], {})
        self.call("checkin --opened 2 --resolved 0 --pressure 4 --explanations 0")
        self.assertFalse(self.call("status", 2)["watching"])
        with self.assertRaisesRegex(ValueError, "off"):
            self.call("observe detour", 2)
        self.call("checkin --pressure 2 --opened 0", 7)
        self.call("watch on", 8)
        self.call("pause", 8)
        for command in ("observe detour", "checkin --opened 1", "watch on"):
            with self.assertRaises(ValueError):
                self.call(command, 9)
        resumed = self.call("resume", 15)
        self.assertEqual(resumed["day"], 15)
        self.assertFalse(resumed["watching"])
        self.call("checkin --pressure 5", 21)
        self.call("checkin --interactions 1 --opened 0 --pressure 1", 22)
        self.call("checkin --explanations 1 --resolved 2 --presented 1", 28)
        self.call("checkin --opened 9", 29)
        self.call("stop", 30)
        result = self.call("review", 30)
        self.assertEqual(result["mode"], "stopped")
        self.assertEqual(set(result["reports"]), {"1", "7", "21", "22", "28", "29"})
        first, last = result["first_1_7"], result["last_22_28"]
        self.assertEqual(first["opened"], {"days": 2, "mean": 1, "total": 2})
        self.assertEqual(first["pressure"], {"days": 2, "mean": 3})
        self.assertIsNone(first["interactions"]["total"])
        self.assertEqual(first["resolved"]["total"], 0)
        self.assertEqual(last["presented"], {"days": 1, "mean": 1, "total": 1})
        self.assertEqual(last["pressure"], {"days": 1, "mean": 1})
        self.assertEqual([last[k]["total"] for k in practice.METRICS[:-1]], [0, 2, 1, 1])

    def test_revoke_and_correct(self):
        self.call("start outsource")
        self.call("watch on")
        self.call("observe outsource")
        self.call("watch off")
        with self.assertRaises(ValueError):
            self.call("observe outsource")
        self.call("watch on")
        self.assertIsNone(self.call("observe outsource")["suggestion"])
        self.assertIn("memory", self.call("observe outsource")["suggestion"])
        self.call("watch off")
        self.call("watch on")
        for _ in range(3):
            self.assertIsNone(self.call("observe outsource")["suggestion"])
        self.call("pause")
        self.assertFalse(self.call("resume")["watching"])

    def test_revisiting_a_local_date_cannot_repeat_a_suggestion(self):
        self.call("start detour")
        for day, expected in [(1, True), (2, True), (1, False), (3, True)]:
            self.call("watch on", day)
            self.assertIsNone(self.call("observe detour", day)["suggestion"])
            self.assertEqual(bool(self.call("observe detour", day)["suggestion"]), expected)

    def test_stop_while_watching(self):
        self.call("start overcommit")
        self.call("watch on")
        self.call("observe overcommit")
        self.assertIn("displace", self.call("observe overcommit")["suggestion"])
        self.assertFalse(self.call("stop")["watching"])
        for command in ("resume", "start detour", "observe overcommit", "watch on",
                        "checkin --pressure 1"):
            with self.assertRaises(ValueError):
                self.call(command)
        self.assertEqual(self.call("review")["reports"], {})

    def test_expiry(self):
        self.call("start detour")
        self.call("watch on", 30)
        self.assertEqual(self.call("status", 31)["mode"], "complete")
        self.assertFalse(self.call("status", 31)["watching"])
        for command in ("watch on", "observe detour", "checkin --focus 30"):
            with self.assertRaises(ValueError):
                self.call(command, 31)

    def test_daily_corrections_and_invalid_reports(self):
        self.assertEqual(self.call("start detour --focus-goal 20")["focus_goal"], 20)
        self.call("checkin --opened 2 --recall 10")
        self.call("checkin --opened 1")
        for args in ("--pressure 0", "--pressure 6", "--resolved -1", "--presented 2",
                     "--away 1441", "--opened 3 --clear opened", ""):
            with self.assertRaises(ValueError):
                self.call("checkin " + args)
        self.assertEqual(self.call("status")["today"], {"opened": 1, "recall": 10})
        self.call("checkin --clear opened")
        self.call("checkin --clear recall")
        self.assertEqual(self.call("review")["reports"], {})

    def test_invalid_saved_data_is_never_evidence(self):
        self.call("start detour")
        state = json.loads(self.path.read_text())
        for bad in ({"days": {"1": {"pressure": False, "opened": -1}}},
                    {"days": {"1": {"interactions": True}}},
                    {"days": {"31": {"focus": 20}}},
                    {"days": {"1": {"unrecognized": 1}}},
                    {"count": 2}, {"mode": "unknown"}):
            original = json.dumps({**state, **bad})
            self.path.write_text(original)
            for command in ("review", "checkin --focus 30", "watch on"):
                with self.assertRaises(ValueError):
                    self.call(command)
                self.assertEqual(self.path.read_text(), original)

    def test_private_home(self):
        with self.assertRaises(ValueError):
            self.call("status")
        self.assertFalse(self.folder.exists())
        (self.folder.parent / ".git").touch()
        with self.assertRaisesRegex(ValueError, "Git"):
            self.call("start detour")
        self.assertFalse(self.folder.exists())

    def test_symlink(self):
        self.folder.symlink_to(self.folder.parent)
        with self.assertRaises(ValueError):
            self.call("start detour")

    def test_existing_and_exposed_files(self):
        self.folder.mkdir(mode=0o700)
        self.path.write_text("{}")
        self.path.chmod(0o600)
        with self.assertRaisesRegex(ValueError, "exists"):
            self.call("start detour")
        self.path.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "private"):
            self.call("status")
        self.assertEqual(self.path.read_text(), "{}")

    def test_fresh_processes(self):
        def cli(*args):
            raw = subprocess.check_output([sys.executable, ROOT / "scripts/practice.py", *args])
            return json.loads(raw)

        cli("start", "detour")
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        cli("checkin", "--pressure", "3")
        self.assertEqual(cli("status")["today"], {"pressure": 3})
        cli("stop")
        self.assertEqual(cli("review")["mode"], "stopped")


if __name__ == "__main__":
    unittest.main()
