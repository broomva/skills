import sqlite3
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import project
from test_relay import CFG, message


class Project(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rows = [message(body="Orbit " + "a" * 9000)]
        self.sent = []
        self.job = project.queue(CFG, self.db, self.bridge)[0]
        self.item = dict(message_id=self.job["message_id"], version=self.job["version"], text="OK")

    def bridge(self, c, method, **args):
        if method == "MessageList":
            i = args["offset"]
            return dict(messages=self.rows[i:i+args["limit"]])
        self.sent.append((method, args))
        return {"messageId": "confirmed"}

    def send(self, **args):
        return project.deliver(CFG, self.db, dict(self.item, **args), self.root,
                               self.root, self.bridge, lambda _: None)

    def test_long_running_and_paginated(self):
        self.assertEqual(len(self.job["question"]), 9006)
        self.assertEqual(self.send(stage="progress"), "sent")
        self.assertEqual(self.send(stage="progress"), "duplicate")
        self.rows[:0] = [message(waMessageId=str(i), body="hi") for i in range(120)]
        with patch("time.time", return_value=self.rows[-1]["timestamp"] + 172800):
            self.assertTrue(project.queue(CFG, self.db, self.bridge)[0]["acknowledged"])
            text = "research " * 1400 + "summary"
            self.assertEqual(self.send(text=text), "sent")
            self.assertEqual(self.send(), "duplicate")
            self.assertEqual(project.queue(CFG, self.db, self.bridge), [])
        self.assertEqual("".join(a["text"].split("] ", 1)[1] for _, a in self.sent[1:]), text)
        self.assertTrue(all(a["quotedMessageId"] == "sample" for _, a in self.sent))

    def test_optional_updates(self):
        self.assertEqual(self.send(stage="progress"), "sent")
        self.assertEqual(self.send(stage="progress", text="new finding"), "sent")
        self.assertEqual(self.send(stage="progress"), "duplicate")
        self.assertEqual(self.send(text="report"), "sent")
        self.assertEqual(self.send(stage="progress", text="late"), "duplicate")
        self.assertEqual(len(self.sent), 3)

    def test_changed_or_revoked(self):
        self.rows[0]["body"] += "edited"
        self.assertEqual(self.send(), "rejected")
        self.assertFalse(self.sent)

        edited, = project.queue(CFG, self.db, self.bridge)
        self.assertNotEqual(edited["version"], self.item["version"])
        self.assertEqual(self.send(version=edited["version"]), "sent")

    def test_history_before_activation_is_evidence_only(self):
        config = dict(CFG, since=300)
        self.rows.append(message(waMessageId="old", timestamp=200))
        self.rows.append(message(waMessageId="excluded", timestamp=99))
        with sqlite3.connect(":memory:") as db:
            job, = project.queue(config, db, self.bridge)
            evidence = project.context(config, db, job["version"], self.root, self.root,
                                       self.bridge, history_since=100)
            self.assertEqual([item["stamp"] for item in evidence[:-1]], [200])
            self.assertEqual(project.queue(config, db, self.bridge), [job])

    def test_invalid_media_settings(self):
        for key in ("inbox", "outbox"):
            self.assertIsNone(project.private_directory({}, key))
            for value in ("", [], False, None):
                with self.assertRaises((TypeError, PermissionError)):
                    project.private_directory({key: value}, key)

    def test_revoked_during_work(self):
        self.rows[0]["status"] = "revoked"
        self.assertEqual(self.send(), "rejected")
        self.assertFalse(self.sent)

    def test_attachments_require_real_work_directory(self):
        folder = self.root / self.job["version"]
        folder.mkdir()
        (folder / "report.csv").write_bytes(b"sample")
        link = self.root / "work"
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError):
            project.deliver(CFG, self.db, dict(self.item, files=["report.csv"]),
                            link, self.root, self.bridge, lambda _: None)
        self.assertFalse(self.sent)
        self.assertEqual(self.send(files=["report.csv"]), "sent")

    def test_media_scope(self):
        folder = self.root / self.job["version"]
        folder.mkdir()
        (folder / "chart.png").write_bytes(b"demo")
        (folder / "table.csv").write_text("item,price")
        (folder / "alias.csv").symlink_to(folder / "table.csv")
        for name in ["alias.csv", "../table.csv", "script.py"]:
            with self.assertRaises((ValueError, OSError)):
                self.send(files=[name])
        self.assertEqual(self.send(chatId="other"), "rejected")
        self.assertFalse(self.sent)
        self.assertEqual(self.send(files=["chart.png", "table.csv"]), "sent")
        for _, args in self.sent[:2]:
            self.assertEqual(set(args), {"file"})
        self.assertEqual(self.sent[2][1]["quotedMessageId"], "sample")
        self.assertEqual([k for k, _ in self.sent], ["MessageSendImage", "MessageSendDocument", "MessageReply"])
        self.assertEqual(self.send(), "duplicate")

    def test_interrupt(self):
        original = self.bridge
        def interrupt(c, name, **args):
            if name == "MessageReply" and self.sent:
                raise TimeoutError
            return original(c, name, **args)
        self.bridge = interrupt
        with self.assertRaises(TimeoutError):
            self.send(text="word " * 1000)
        self.assertEqual(self.send(), "unconfirmed")
        self.assertEqual(len(self.sent), 1)

    def test_edited_request_moves_evidence_cutoff(self):
        self.rows[0]["timestamp"] = 100
        with sqlite3.connect(":memory:") as db:
            project.queue(CFG, db, self.bridge)
            self.rows[0].update(timestamp=200, body="Orbit updated")
            self.rows.append(message(waMessageId="note", timestamp=150, body="new evidence"))
            job, = project.queue(CFG, db, self.bridge)
            evidence = project.context(CFG, db, job["version"], self.root, self.root, self.bridge)
            self.assertEqual([row["stamp"] for row in evidence], [150, 200])

    def test_cutoff(self):
        self.rows = [message(waMessageId="old", timestamp=15)]
        self.assertEqual(project.queue(dict(CFG, since=16), self.db, self.bridge), [])

    def test_context_is_not_keyword_dependent(self):
        self.rows[0]["body"] = "Orbit reconcile our accounts using yesterday’s payments and refunds"
        job, = project.queue(CFG, self.db, self.bridge)
        item = dict(self.item, version=job["version"])
        self.assertEqual(project.deliver(CFG, self.db, item, self.root, transport=self.bridge,
                                         inbox=self.root), "context-required")
        self.assertFalse(self.sent)

    def test_interrupted_context_output_preserves_gate(self):
        def interrupted(rows):
            raise BrokenPipeError
        with self.assertRaises(BrokenPipeError):
            project.context(CFG, self.db, self.job["version"], self.root, self.root,
                            self.bridge, emit=interrupted)
        self.assertEqual(project.deliver(CFG, self.db, self.item, self.root, transport=self.bridge,
                                         inbox=self.root), "context-required")
        self.assertFalse(self.sent)

    def test_history_is_required_and_scoped(self):
        import hashlib
        self.rows[0]["body"] = "Orbit registra los gastos del grupo"
        inbox = self.root / "inbox"
        inbox.mkdir()
        data = b"example"
        file = inbox / (hashlib.sha256(data).hexdigest()[:32] + ".jpg")
        file.write_bytes(data)
        self.rows.extend([message(type="image", waMessageId="pic", body="receipt",
                                  metadata={"media": {"savedTo":str(file)}}),
                          message(waMessageId="context", body="return confirmed"),
                          message(waMessageId="bad", type="image", metadata={"media":{"savedTo":"/other.jpg"}})])
        job, = project.queue(CFG, self.db, self.bridge)
        self.item["version"] = job["version"]
        def finish():
            return project.deliver(CFG, self.db, self.item, self.root, self.root, self.bridge, inbox=inbox)
        self.assertEqual(finish(), "context-required")
        self.assertFalse(self.sent)
        with self.assertRaises(PermissionError):
            project.context(CFG, self.db, "0"*64, self.root, inbox, self.bridge)
        result = project.context(CFG, self.db, job["version"], self.root, inbox, self.bridge)
        self.assertEqual(sum(x.get("available", False) for x in result), 1)
        self.assertIn("return confirmed", [x["text"] for x in result])
        self.assertEqual(finish(), "sent")
        with self.assertRaises(PermissionError):
            project.context(CFG, self.db, job["version"], self.root, inbox, self.bridge)
