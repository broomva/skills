"""No commands reach a service manager, network or user's home."""
from contextlib import ExitStack
import io
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import service


class ManagerFailures(unittest.TestCase):
    @patch.object(service.subprocess, "run")
    def test_unknown_service_is_distinct_from_failed_query(self, run):
        run.return_value = MagicMock(returncode=113, stderr=f'Could not find service "{service.LABEL}"'.encode())
        self.assertIsNone(service._run("launchctl", "print", "target", allow_missing_service=True))
        for code in (1, 113):
            run.return_value = MagicMock(returncode=code, stderr=b"Cannot access domain")
            with self.assertRaises(service.bridge.SetupError):
                service._run("launchctl", "print", "target", allow_missing_service=True)


class ServiceTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.home = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.gateway = self.home / ".local/state/openwa-t3/gateway"
        self.gateway.mkdir(mode=0o700, parents=True)
        (self.gateway / "data").mkdir(mode=0o700)
        (self.gateway / "dist").mkdir()
        (self.gateway / "dist/main.js").touch()
        self.node = self.home / "Node runtime"
        self.node.touch()
        self.out = stack.enter_context(patch("sys.stdout", new_callable=io.StringIO))
        stack.enter_context(patch.object(Path, "home", return_value=self.home))
        stack.enter_context(patch.object(service.shutil, "which", return_value=str(self.node)))
        self.probe = stack.enter_context(patch.object(service.socket, "socket"))
        self.run = stack.enter_context(patch.object(service, "_run", return_value=service.PIN.encode()))
        self.http = stack.enter_context(patch.object(service.http.client, "HTTPConnection"))
        self.plist = self.home / "Library/LaunchAgents" / (service.LABEL + ".plist")
        self.unit = self.home / ".config/systemd/user" / service.UNIT

    @patch.object(sys, "platform", "darwin")
    def test_mac(self):
        service.main(["install"])
        data = plistlib.loads(self.plist.read_bytes())
        self.assertEqual(self.plist.stat().st_mode & 0o777, 0o600)
        self.assertEqual(data["Umask"], 0o077)
        self.assertTrue(data["KeepAlive"])
        self.assertEqual(data["WorkingDirectory"], str(self.gateway))
        args = data["ProgramArguments"]
        self.assertEqual(args[:2], ["/usr/bin/env", "-i"])
        self.assertIn("BIND_HOST=127.0.0.1", args)
        self.assertIn("AUTO_START_SESSIONS=false", args)
        self.assertNotIn(service.LOCAL, args)
        self.assertEqual(args[-2:], [str(self.node), "dist/main"])
        service.main(["start"])
        self.assertEqual(self.run.call_args.args[1], "bootstrap")
        service.main(["stop"])
        self.assertEqual(self.run.call_args.args[1], "bootout")
        self.run.side_effect = service.bridge.SetupError("Cannot access domain")
        for action in ("stop", "uninstall"):
            with self.assertRaises(service.bridge.SetupError):
                service.main([action])
            self.assertTrue(self.plist.exists())
        self.run.side_effect = None
        self.run.return_value = None
        service.main(["uninstall"])
        self.assertFalse(self.plist.exists())
        self.assertTrue(self.gateway.is_dir())

    @patch.object(sys, "platform", "linux")
    def test_linux(self):
        service.main(["install", "--local-hook"])
        body = self.unit.read_text()
        self.assertIn('"' + str(self.node) + '"', body)
        self.assertIn("Restart=on-failure", body)
        self.assertIn("UMask=0077", body)
        self.assertIn(service.LOCAL, body)
        service.main(["start"])
        self.assertEqual(self.run.call_args.args[1:], ("--user", "enable", "--now", service.UNIT))
        service.main(["stop"])
        self.assertEqual(self.run.call_args.args[1:], ("--user", "disable", "--now", service.UNIT))
        service.main(["uninstall"])
        self.assertFalse(self.unit.exists())

    @patch.object(sys, "platform", "linux")
    def test_refuse_clobber_or_unmanaged_cleanup(self):
        service.main(["install"])
        with self.assertRaises(service.bridge.SetupError):
            service.main(["install"])
        self.unit.write_text("other service")
        with self.assertRaises(service.bridge.SetupError):
            service.main(["uninstall"])
        self.assertEqual(self.unit.read_text(), "other service")

    @patch.object(sys, "platform", "darwin")
    def test_refuse_linked_log_modified_pin_and_busy_port(self):
        log = self.gateway / "data/service.log"
        log.symlink_to(self.node)
        with self.assertRaises(service.bridge.SetupError):
            service.main(["install"])
        log.unlink()
        self.run.return_value = b"unverified"
        with self.assertRaises(service.bridge.SetupError):
            service.main(["install"])
        self.run.return_value = service.PIN.encode()
        self.probe.return_value.__enter__.return_value.bind.side_effect = OSError
        with self.assertRaises(service.bridge.SetupError):
            service.main(["install"])
        self.assertFalse(self.plist.exists())

    @patch.object(sys, "platform", "darwin")
    def test_scoped_ready_check(self):
        service.main(["install"])
        self.run.return_value = b"\tpid = 71\n"
        ready = MagicMock(status=200)
        ready.read.return_value = b'{"id":"example","status":"ready","engineLoaded":true}'
        self.http.return_value.getresponse.return_value = ready
        settings = dict(key="test-value", session="example", chat="12345@g.us")
        with patch.object(service.bridge, "load", return_value=settings), patch.object(service.bridge, "check_scope"):
            service.main(["status", "--state", str(self.home)])
            self.assertEqual(self.http.return_value.request.call_args.args, ("GET", "/api/sessions/example"))
            ready.read.return_value = b'{"id":"example","status":"ready","engineLoaded":false}'
            with self.assertRaises(service.bridge.SetupError):
                service.main(["status", "--state", str(self.home)])
            settings["session"] = "../../admin"
            with self.assertRaises(service.bridge.SetupError):
                service.main(["status", "--state", str(self.home)])
        self.assertNotIn("test-value", self.out.getvalue())
        self.assertNotIn("example", self.out.getvalue())
