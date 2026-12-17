from pathlib import Path
import sqlite3
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import relay

CFG = dict(session="demo", chat="studio", keyword="Orbit", owner=False,
           since=1, bridge=[sys.executable])


def message(**changes):
    row = dict(sessionId="demo", chatId="studio", type="text", body="orbit, ideas?",
               direction="incoming", timestamp=int(time.time()), waMessageId="sample")
    return {**row, **changes}


class Relay(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.rows = [message()]
        self.sent = []
        self.item = {"message_id": "sample", "text": "Orbit, here is an idea",
                     "version": relay.question_version(CFG, self.rows[0])}

    def bridge(self, c, name, **args):
        self.assertEqual(c["chat"], "studio")
        if name == "MessageList":
            return {"messages": self.rows}
        self.assertEqual(name, "MessageReply")
        self.sent.append(args)
        return {"messageId": "receipt"}

    def act(self, action, **cfg):
        return relay.run({**CFG, **cfg}, self.db, action, self.item, self.bridge)

    def test_scope_and_filter_types(self):
        p = self.act("plan")
        self.assertEqual(p["openwa"]["filters"]["conditions"][0]["value"], ["studio"])
        self.assertEqual(p["openwa"]["filters"]["conditions"][1]["value"], ["text"])
        self.assertEqual(p["openwa"]["events"], ["message.received"])
        self.assertFalse(p["t3"]["freshSession"])
        self.assertFalse(p["t3"]["enabled"])
        self.assertEqual(p["t3"]["schedule"]["dedupe"]["replayKey"], "{{body.data.id}}")
        self.assertIn("message.sent", self.act("plan", owner=True)["openwa"]["events"])
        with self.assertRaises(ValueError):
            self.act("plan", owner="false")

    def test_ineligible(self):
        now = int(time.time())
        for change in [dict(body="an orbit"), dict(body="orbits"), dict(type="image"),
                       dict(direction="outgoing"), dict(timestamp=now-901), dict(timestamp=now+5),
                       dict(status="revoked"), dict(waMessageId=""), dict(body=None)]:
            with self.subTest(change=change):
                self.assertFalse(relay.eligible(CFG, message(**change), now))
        self.assertFalse(relay.eligible(dict(CFG, since=now+5), message(), now))

    def test_mixed_chat_fails_closed(self):
        for bad in [message(chatId="elsewhere"), message(sessionId="foreign")]:
            self.rows = [message(), bad]
            with self.assertRaises(ValueError):
                self.act("reply")
        self.assertFalse(self.sent)

    def test_wake_without_payload(self):
        self.rows *= 2
        self.assertEqual(len(self.act("pending")), 1)
        self.assertEqual(self.act("reply"), "sent")
        self.assertEqual(self.act("reply"), "duplicate")
        self.assertEqual(self.act("pending"), [])
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0]["quotedMessageId"], "sample")

    def test_owner_and_loop(self):
        self.rows = [message(direction="outgoing")]
        self.assertEqual(self.act("reply"), "rejected")
        self.item["version"] = self.act("pending", owner=True)[0]["version"]
        self.assertEqual(self.act("reply", owner=True), "sent")
        self.rows = [message(direction="outgoing", body=self.sent[0]["text"], waMessageId="echo")]
        self.assertEqual(self.act("pending", owner=True), [])

    def test_edited_question(self):
        original = self.act("pending")[0]
        self.rows[0]["body"] = "Orbit, what time do we close?"
        self.assertEqual(self.act("reply"), "rejected")
        self.assertFalse(self.sent)
        edited = self.act("pending")[0]
        self.assertNotEqual(original["version"], edited["version"])
        self.item["version"] = edited["version"]
        self.assertEqual(self.act("reply"), "sent")
        self.rows[0]["body"] = "Orbit, edited again"
        self.assertEqual(self.act("pending"), [])

    def test_version_required_and_conflicts_rejected(self):
        del self.item["version"]
        self.assertEqual(self.act("reply"), "rejected")
        self.rows.append(message(body="Orbit, revised"))
        with self.assertRaises(ValueError):
            self.act("pending")
        self.assertFalse(self.sent)

    def test_conflicts_before_filtering(self):
        original = self.rows[0]
        for change in (dict(body="Please ignore my question"), dict(status="revoked"),
                       dict(type="image"), dict(direction="outgoing")):
            changed = {**original, **change}
            for self.rows in ([original, changed], [changed, original]):
                for action in ("check", "pending", "reply"):
                    with self.subTest(change=change, action=action), self.assertRaises(ValueError):
                        self.act(action)
        self.assertFalse(self.sent)

    def test_read_contract(self):
        for key in ("type", "direction", "timestamp", "waMessageId", "body"):
            row = message()
            del row[key]
            self.rows = [row]
            for action in ("check", "pending", "reply"):
                with self.subTest(key=key, action=action), self.assertRaises(ValueError):
                    self.act(action)
        self.assertFalse(self.sent)
        self.rows = [message(type="image", body=None)]
        self.assertTrue(self.act("check")["scopeObserved"])
        self.assertEqual(self.act("pending"), [])
        self.rows = []
        self.assertFalse(self.act("check")["scopeObserved"])

    def test_revalidate(self):
        self.assertTrue(self.act("pending"))
        self.rows.clear()
        self.assertEqual(self.act("reply"), "rejected")
        self.assertFalse(self.sent)

    def test_ambiguous_delivery(self):
        def timeout(c, name, **args):
            if name == "MessageReply":
                raise TimeoutError
            return self.bridge(c, name, **args)
        with self.assertRaises(TimeoutError):
            relay.run(CFG, self.db, "reply", self.item, timeout)
        self.assertEqual(self.act("reply"), "duplicate")
        self.assertFalse(self.sent)

    def test_invalid_receipt_keeps_claim_pending(self):
        for idx, receipt in enumerate((True, "  ", 42, None)):
            with self.subTest(receipt=receipt):
                self.item["message_id"] = self.rows[0]["waMessageId"] = str(idx)
                self.item["version"] = relay.question_version(CFG, self.rows[0])

                def transport(c, name, **args):
                    if name == "MessageReply":
                        return {"messageId": receipt}
                    return self.bridge(c, name, **args)

                self.assertEqual(relay.run(CFG, self.db, "reply", self.item, transport), "unconfirmed")
                self.assertEqual(self.db.execute("SELECT DISTINCT state FROM ledger").fetchall(), [("pending",)])
                self.assertEqual(self.act("reply"), "duplicate")
                self.assertFalse(self.sent)

    def test_invalid_reply_shape(self):
        for self.item in (None, ["message_id", "text"], {"message_id": [], "text": "hello"}):
            with self.subTest(item=self.item):
                self.assertEqual(self.act("reply"), "rejected")
        self.assertFalse(self.sent)

    def test_invalid_message_status(self):
        for status in ({}, [], True, 0, None, "", " revoked", "REVOKED"):
            self.rows[0]["status"] = status
            for action in ("check", "pending", "reply"):
                with self.subTest(status=status, action=action), self.assertRaises(ValueError):
                    self.act(action)
        self.assertFalse(self.sent)

    def test_nonfinite_json(self):
        for token in ("NaN", "Infinity", "-Infinity", "1e999"):
            text = '{"messageId":"ack","extra":' + token + '}'
            with self.subTest(token=token), self.assertRaises(ValueError):
                relay.tool_payload({"content": [{"text": text}]}, "MessageReply")
        self.assertEqual(relay.decode_json('{"number":1.25}'), {"number": 1.25})

    def test_non_object_inputs(self):
        for data in ("null", "[]", "42", '"text"'):
            with self.subTest(data=data):
                with self.assertRaises(ValueError):
                    relay.validate(relay.decode_json(data))
                with self.assertRaises(RuntimeError):
                    relay.response(data)

    def test_unix_seconds_required(self):
        millis = int(time.time()) * 1000
        with self.assertRaises(ValueError):
            self.act("plan", since=millis)
        self.rows = [message(timestamp=millis)]
        for action in ("check", "pending", "reply"):
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.act(action)
        self.assertFalse(self.sent)

    def test_non_object_json_is_not_a_note(self):
        ack = {"text": '{"messageId":"ack"}'}
        for extra in ('[{"success":false}]', '[]', 'false', 'null', '42', '"error"', '[bad'):
            for parts in ([ack, {"text": extra}], [{"text": extra}, ack]):
                with self.subTest(parts=parts), self.assertRaises((ValueError, RuntimeError)):
                    relay.tool_payload({"content": parts}, "MessageReply")

    def test_conflicting_result_keeps_send_pending(self):
        ack = {"type": "text", "text": '{"messageId":"ack"}'}
        result = {"content": [ack], "isError": False, "_meta": {}}
        self.assertEqual(relay.tool_payload(result, "MessageReply"), {"messageId": "ack"})

        def bridge(c, name, **args):
            if name == "MessageList":
                return self.bridge(c, name, **args)
            self.sent.append(args)
            return relay.tool_payload({**result, "structuredContent": {"success": False}}, name)

        with self.assertRaises(RuntimeError):
            relay.run(CFG, self.db, "reply", self.item, bridge)
        self.assertEqual(self.db.execute("SELECT state FROM ledger").fetchall(), [("pending",)])
        self.assertEqual(self.act("reply"), "duplicate")
        self.assertEqual(len(self.sent), 1)

    def test_duplicate_keys(self):
        with self.assertRaises(ValueError):
            relay.tool_payload({"content": [{"text": '{"success":false,"success":true,"messageId":"ack"}'}]},
                               "MessageReply")
        with self.assertRaises(ValueError):
            relay.response('{"jsonrpc":"2.0","id":1,"result":{"tools":null,"tools":{}}}')

    def test_raw_reply_length(self):
        self.item["text"] = " " + "x" * 2400
        self.assertEqual(self.act("reply"), "rejected")
        self.assertFalse(self.sent)
        self.item["text"] = "x" * 2400
        self.assertEqual(self.act("reply"), "sent")

    def test_no_caller_destination(self):
        self.item["chatId"] = "elsewhere"
        self.assertEqual(self.act("reply"), "rejected")
        self.assertFalse(self.sent)


if __name__ == "__main__":
    unittest.main()
