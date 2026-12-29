"""One group, synthetic history and a real SQLite ledger. Never send to a gateway."""
import io
import json
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bridge
import project
import relay
from test_relay import CFG, message


class Modes(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        clock = patch("time.time", return_value=100000)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.rows = [message(body="Can you check this, Orbit?")]
        self.sent = []
        self.c = dict(CFG)

    def transport(self, c, method, **args):
        if method == "MessageList":
            return dict(messages=self.rows)
        self.assertEqual(method, "MessageReply")
        self.sent.append(args)
        return dict(messageId="receipt")

    def pending(self):
        return project.queue(self.c, self.db, self.transport)

    def send(self, job, **extra):
        return project.deliver(self.c, self.db, dict(message_id=job["message_id"],
            version=job["version"], text=extra.pop("text", "Answer"), **extra), Path("."), transport=self.transport)

    def test_casual_mention_and_silent_decision(self):
        self.assertFalse(self.pending())
        self.c.update(mode="mention")
        job, = self.pending()
        self.assertTrue(job["decide"])
        ids = {k: job[k] for k in ("message_id", "version")}
        self.assertEqual(project.silence(self.c, self.db, ids), "silent")
        self.assertFalse(self.pending())
        self.assertEqual(self.send(job), "rejected")
        log = str(self.db.execute("SELECT * FROM activity").fetchall())
        self.assertIn("silent", log)
        self.assertNotIn("Orbit", log)
        self.assertFalse(self.sent)

    def test_mention_can_quote_mid_sentence(self):
        self.c.update(mode="mention")
        job, = self.pending()
        self.assertEqual(self.send(job), "sent")
        self.assertEqual(self.sent[0]["quotedMessageId"], "sample")
        self.assertEqual(self.send(job), "duplicate")
        self.assertEqual(len(self.sent), 1)

    def test_visible_mention_token(self):
        self.c.update(mode="mention", mentionId="12345@lid")
        self.rows[0].update(body="Hello @123456")
        self.assertFalse(self.pending())
        self.rows[0].update(body="Hello @12345!")
        self.assertEqual(len(self.pending()), 1)
        self.assertNotIn("body", str(relay.plan(self.c)["openwa"]))

    def test_filter_plan_and_scope(self):
        self.c.update(mode="all")
        del self.c["keyword"]
        plan = relay.plan(relay.validate(self.c))
        self.assertNotIn("body", str(plan["openwa"]))
        self.assertEqual(plan["t3"]["schedule"]["dedupe"], dict(
            replayKey="{{body.data.id}}", coalesceKey="{{body.data.chatId}}", coalesceWindowSeconds=30))
        self.assertFalse(plan["t3"]["enabled"])
        self.rows.append(message(chatId="another"))
        with self.assertRaises(ValueError):
            self.pending()
        with self.assertRaises(ValueError):
            relay.run(self.c, self.db, "pending", transport=self.transport)
        for options in (dict(mode="any"), dict(ownerUpdates=True), dict(attachmentRequests=1),
                        dict(mentionId="12345@lid"), dict(mode="mention", mentionId=".*")):
            with self.assertRaises(ValueError):
                relay.validate(dict(CFG, **options))

    def test_all_recent_and_limits(self):
        self.c.update(mode="all", owner=True)
        self.rows = [message(waMessageId=str(i), timestamp=99000+i, body=str(i)) for i in range(12)]
        self.rows.append(message(body="↩ previous", direction="outgoing"))
        jobs = self.pending()
        self.assertEqual(len(jobs), 12)
        self.assertEqual(jobs[-1]["recent"], [str(i) for i in range(3, 11)])
        self.assertEqual(self.send(jobs[0], stage="progress"), "rejected")
        self.assertEqual(self.send(jobs[0], text="x" * 2201), "rejected")
        self.assertEqual(self.send(jobs[0]), "sent")
        self.assertEqual(self.send(jobs[1]), "rate-limited")
        self.clock.return_value += 31
        self.assertEqual(self.send(jobs[2]), "sent")
        self.clock.return_value += 31
        with self.db:
            for i in range(18):
                self.db.execute("INSERT INTO activity VALUES (?,?,?,?)",
                                (relay.digest(self.c, ""), 99900, "attempt", str(i)))
        self.assertEqual(self.send(jobs[3]), "rate-limited")
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(len(self.pending()), 8)

    def test_cutoff_and_brief_permission(self):
        self.rows = [message(direction="outgoing", timestamp=99999), message(waMessageId="in")]
        self.c.update(owner=True, ownerUpdates=True, since=100000)
        job, = self.pending()
        self.assertNotIn("mayUpdateBrief", job)
        self.rows[0].update(timestamp=100000)
        self.assertTrue(self.pending()[0]["mayUpdateBrief"])

    def test_caption_and_voice_require_opt_in(self):
        self.rows[0].update(type="image", body="Orbit, check this")
        self.assertFalse(self.pending())
        self.c.update(attachmentRequests=True)
        plan = relay.plan(self.c)
        self.assertIn("image", plan["t3"]["schedule"]["filters"][3]["value"])
        self.assertEqual(self.pending()[0]["attachment"], "image")
        self.rows = [message(waMessageId="note", type="voice", body=None)]
        self.assertFalse(self.pending())
        self.c.update(mode="all")
        self.assertEqual(self.pending()[0]["attachment"], "voice")
        self.rows[0].update(direction="outgoing")
        self.c.update(owner=True)
        self.assertFalse(self.pending())

    def approve(self):
        with patch.object(sys, "stdin") as inp, patch.object(sys, "stdout") as out, patch("builtins.input", return_value="1"):
            inp.isatty.return_value = out.isatty.return_value = True
            project.promote(self.c, self.db, self.transport)

    def test_promote_requires_owner_and_exact_version(self):
        self.assertFalse(self.pending())
        with patch.object(sys, "stdin", io.StringIO("1")), self.assertRaises(PermissionError):
            project.promote(self.c, self.db, self.transport)
        self.approve()
        job, = self.pending()
        self.rows[0]["body"] += " edited"
        self.assertEqual(self.send(job), "rejected")
        self.assertFalse(self.sent)

    def test_promote_and_quote_once(self):
        self.assertFalse(self.pending())
        self.approve()
        job, = self.pending()
        self.assertEqual(self.send(job), "sent")
        self.assertFalse(self.pending())
        self.assertEqual(len(self.sent), 1)

    def test_expired_promotions(self):
        self.pending()
        self.approve()
        self.clock.return_value += 901
        self.assertFalse(self.pending())

    def test_mcp_refusal_does_not_echo_untrusted_body(self):
        for msg, expected in [
            ("API keys with blocked capabilities are not permitted on MCP; use the REST API", "blocked capabilities"),
            ("untrusted", "HTTP 403")]:
            with patch.object(bridge, "post", return_value=(403, "application/json",
                    json.dumps(dict(error=dict(message=msg), extra="private")))):
                with self.assertRaisesRegex(bridge.SetupError, expected) as caught:
                    bridge.rpc("dummy", "initialize", {}, 1)
            self.assertNotIn("private", str(caught.exception))
