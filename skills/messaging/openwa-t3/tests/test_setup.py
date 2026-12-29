"""Rehearse first install with fake credentials and no gateway."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
spec = importlib.util.spec_from_file_location("pilot_setup", SCRIPTS / "setup.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)
bridge = setup.bridge

DATA = dict(session="example", chat="12345@lid", key="fictional-operator")


class Wizard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "private pilot"
        self.path = self.root.with_name("input.json")
        self.path.write_text(json.dumps(DATA))
        self.path.chmod(0o600)
        self.rows = []
        self.output = io.StringIO()
        for mock in (patch.object(setup, "doctor"), patch.object(setup, "verify", return_value=self.rows),
                     patch.object(setup.time, "time", return_value=1000)):
            mock.start()
            self.addCleanup(mock.stop)

    def command(self, action="init", *flags):
        argv = ["setup.py", action, str(self.root), *flags]
        if action == "init":
            argv += ["--input", str(self.path)]
        with patch.object(sys, "argv", argv), patch.object(sys, "stdin", io.StringIO()), \
                patch.object(os, "umask"), redirect_stdout(self.output):
            return setup.main()

    def challenge(self):
        self.command()
        self.assertFalse(self.root.exists())
        self.assertNotIn(DATA["key"], self.output.getvalue() + self.path.with_suffix(".json.proof").read_text())
        marker = re.search(r"verify-[0-9a-f]{16}", self.output.getvalue()).group()
        return dict(chatId=DATA["chat"], sessionId=DATA["session"], timestamp=1000, type="text",
                    waMessageId="first", direction="incoming", body=marker)

    def test_verified_state_and_empty_check(self):
        self.path.write_text(json.dumps(dict(DATA, owner=True, inbox=True, outbox=True)))
        self.rows.append(self.challenge())
        self.command()
        config = bridge.load(self.root / "config.json")
        settings = bridge.load(self.root / "bridge.json")
        self.assertEqual(config["since"], 1001)
        self.assertTrue(config["owner"])
        self.assertIn(sys.executable, self.output.getvalue())
        for kind in ("inbox", "outbox"):
            self.assertEqual(settings[kind], config[kind])
            self.assertEqual(stat.S_IMODE((self.root / kind).stat().st_mode), 0o700)
        self.assertFalse(bridge.load(self.root / "plan.json")["t3"]["enabled"])
        self.assertNotIn(DATA["key"], json.dumps(config))
        self.assertIsNone(self.command("check", "--require-scope"))
        self.rows.clear()
        with self.assertRaisesRegex(bridge.SetupError, "scope is unproven"):
            self.command("check", "--require-scope")
        self.assertIsNone(self.command("check"))
        self.assertIn("scope is unproven", self.output.getvalue())
        with self.assertRaisesRegex(bridge.SetupError, "exists"):
            self.command()

    def test_interactive_inbox_consent(self):
        argv = ["setup.py", "init", str(self.root)]
        with patch.object(sys, "argv", argv), patch.object(sys, "stdin") as terminal, patch.object(setup, "configure"), \
                patch.object(os, "umask"), patch.object(setup.getpass, "getpass", return_value="dummy"), \
                patch("builtins.input", side_effect=["example", "12345@lid", "", "", "", "", ""]) as ask:
            terminal.isatty.return_value = True
            setup.main()
        prompt = ask.call_args_list[5].args[0]
        for term in ("history", "unrelated messages", "voice notes", "audio", "video"):
            self.assertIn(term, prompt)

    def test_no_proof_bypass(self):
        message = self.challenge()
        for change in ({"direction": "outgoing"}, {"status": "revoked"}, {"timestamp": 999},
                       {"timestamp": 1001}, {"chatId": "other"}, {"type": "image"}, {"body": "hello"}):
            self.rows[:] = [dict(message, **change)]
            with self.assertRaises((bridge.SetupError, ValueError)):
                self.command()
            self.assertFalse(self.root.exists())
        self.rows[:] = [message]
        with patch.object(setup.time, "time", return_value=1600), self.assertRaisesRegex(bridge.SetupError, "expired"):
            self.command()
        self.path.write_text(json.dumps(dict(DATA, owner=True)))
        with self.assertRaisesRegex(bridge.SetupError, "inputs changed"):
            self.command()
        self.assertFalse(self.root.exists())

    def test_reject_unsafe_input_and_hidden_flags(self):
        self.path.chmod(0o644)
        with self.assertRaisesRegex(bridge.SetupError, "0600"):
            self.command()
        self.path.chmod(0o600)
        for option in ({"owner": "false"}, {"ownerUpdates": True}, {"marker": "guess"},
                       {"source": None}, {"outbox": "outside"}, {"mode": "sometimes"}):
            self.path.write_text(json.dumps(dict(DATA, **option)))
            with self.assertRaises(bridge.SetupError):
                self.command()
        self.assertFalse(self.root.exists())
        self.assertFalse(self.path.with_suffix(".json.proof").exists())

    def test_resolver_skips_incompatible_default(self):
        folder = self.root.parent
        rejected = folder / "python3"
        rejected.write_text("#!/bin/sh\nexit 1\n")
        rejected.chmod(0o700)
        (folder / "python3.14").symlink_to(sys.executable)
        path = subprocess.check_output(["/bin/sh", str(SCRIPTS / "python.sh")], text=True,
                                       env={"PATH": str(folder)}).strip()
        self.assertTrue(Path(path).is_absolute())
        self.assertTrue(Path(path).samefile(sys.executable))
