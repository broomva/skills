import asyncio
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

CFG = dict(session="demo", chat="studio", keyword="Orbit", owner=False,
           since=1, bridge=[sys.executable])


def message(**changes):
    row = dict(sessionId="demo", chatId="studio", type="text", body="orbit, ideas?",
               direction="incoming", timestamp=int(time.time()), waMessageId="sample")
    return {**row, **changes}


class Integration(unittest.TestCase):
    def test_failed_initialization_stops_before_tool_call(self):
        import relay
        for response in (
            {"error": {"code": -32603, "message": "unavailable"}},
            {"result": {"protocolVersion": "other", "capabilities": {"tools": {}}}},
            {"result": {"protocolVersion": "2025-03-26", "capabilities": {}}},
            {"result": {"protocolVersion": "2025-03-26", "capabilities": None}},
        ):
            with self.subTest(response=response):
                proc = Mock()
                proc.stdin.drain = AsyncMock()
                line = json.dumps({"jsonrpc": "2.0", "id": 1, **response})
                proc.stdout = self.lines([line])
                with self.assertRaises(RuntimeError):
                    asyncio.run(relay.exchange(proc, [b"init", b"ready", b"call"], "2025-03-26"))
                proc.stdin.write.assert_called_once_with(b"init")
                proc.stdin.writelines.assert_not_called()

    @staticmethod
    async def lines(lines):
        for line in lines:
            yield line.encode()

    def read_result(self, lines, request_id):
        import relay
        return asyncio.run(relay.read_result(self.lines(lines), request_id))

    def test_response_envelopes(self):
        for request_id in (1, 2):
            good = {"jsonrpc": "2.0", "id": request_id, "result": {}}
            for change in ({"method": "tools/call"}, {"params": {}}, {"error": {}},
                           {"id": True}, {"id": 3}, {"result": []}):
                with self.subTest(change=change, request_id=request_id), self.assertRaises(RuntimeError):
                    self.read_result([json.dumps({**good, **change}), json.dumps(good)], request_id)
            note = {"jsonrpc": "2.0", "method": "notifications/progress", "params": {}}
            self.assertEqual(self.read_result([json.dumps(note), json.dumps(good)], request_id), {})

    def test_invalid_response_version(self):
        for version in (None, "1.0"):
            reply = {"id": 1, "result": {}}
            if version:
                reply["jsonrpc"] = version
            with self.subTest(version=version), self.assertRaises(RuntimeError):
                self.read_result([json.dumps(reply)], 1)

    def test_tool_payload_contract(self):
        import relay
        receipt = {"type": "text", "text": json.dumps({"messageId": "ack"})}
        note = {"type": "text", "text": "Delivery accepted"}
        result = relay.tool_payload({"content": [note, receipt]}, "MessageReply")
        self.assertEqual(result, {"messageId": "ack"})
        for extra in (None, receipt, {}, {"text": 1}, {"resource": None},
                      {"type": "image", "text": "ignored"}, {"text": "ok", "resource": {}}):
            with self.subTest(extra=extra), self.assertRaises(RuntimeError):
                relay.tool_payload({"content": [receipt, extra]}, "MessageReply")

    def test_invalid_tool_status_keeps_send_pending(self):
        import relay
        with tempfile.TemporaryDirectory() as d:
            bridge = Path(d) / "status.py"
            bridge.write_text("""import json, sys
input()
print(json.dumps({"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-03-26","capabilities":{"tools":{}}}}), flush=True)
input()
input()
print(sys.argv[1], flush=True)
""")
            db = sqlite3.connect(":memory:")
            self.addCleanup(db.close)
            for idx, (error, success) in enumerate(((None, 0), (None, True), (0, True),
                                                    (False, 0), (False, None), (False, "true"),
                                                    (False, True))):
                with self.subTest(error=error, success=success):
                    mid = str(idx)
                    receipt = {"text": json.dumps({"success": success, "messageId": "ack"})}
                    result = {"isError": error, "content": [receipt]}
                    if success is True and error is False:
                        result["content"].append(None)
                    response = json.dumps({"jsonrpc": "2.0", "id": 2, "result": result})
                    config = dict(CFG, bridge=[sys.executable, str(bridge), response])
                    row = message(waMessageId=mid)
                    item = {"message_id": mid, "version": relay.question_version(config, row), "text": "Hello"}

                    def transport(c, name, **args):
                        if name == "MessageList":
                            return {"messages": [row]}
                        return relay.call(c, name, **args)

                    with self.assertRaises(RuntimeError):
                        relay.run(config, db, "reply", item, transport)
                    self.assertEqual(db.execute("SELECT state FROM ledger WHERE k=?",
                                                (relay.digest(config, mid),)).fetchone(), ("pending",))
                    self.assertEqual(relay.run(config, db, "reply", item, transport), "duplicate")

    def test_shutdown_timeout_is_not_success(self):
        import relay
        with tempfile.TemporaryDirectory() as d:
            bridge = Path(d) / "hang.py"
            bridge.write_text("""import json, sys, time
input()
print(json.dumps({"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-03-26","capabilities":{"tools":{}}}}), flush=True)
input()
input()
receipt = {"text":json.dumps({"messageId":"ack"})}
print(json.dumps({"jsonrpc":"2.0","id":2,"result":{"content":[receipt]}}), flush=True)
sys.stdin.read()
if sys.argv[1] == "inherited":
    import subprocess
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(4)"], stdin=subprocess.DEVNULL)
else:
    time.sleep(10)
""")
            for mode in ("direct", "inherited"):
                config = dict(CFG, bridge=[sys.executable, str(bridge), mode])
                with self.subTest(mode=mode), self.assertRaises(TimeoutError):
                    relay.call(config, "MessageReply", quotedMessageId="sample", text="Hello")

    def test_cli_existing_stdio_bridge(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            bridge = folder / "fake.py"
            bridge.write_text('''import json, sys, base64
a = json.loads(input())
print(json.dumps({"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-03-26","capabilities":{"tools":{}}}}), flush=True)
b,c = json.loads(input()), json.loads(input())
if sys.platform != "win32":
    import select
    assert not select.select([sys.stdin], [], [], 0.05)[0], "early EOF"
print(json.dumps({"jsonrpc":"2.0","method":"notifications/progress"}), flush=True)
assert a["method"]=="initialize" and b["method"]=="notifications/initialized"
args=c["params"]["arguments"]
assert args["sessionId"]=="demo" and args["chatId"]=="studio"
if c["params"]["name"]=="MessageList":
    data={"messages":[ROW]}
else:
    assert c["params"]["name"]=="MessageReply" and args["quotedMessageId"]=="sample"
    data={"messageId":"ack"}
blob=base64.b64encode(json.dumps(data).encode()).decode()
print(json.dumps({"jsonrpc":"2.0","id":2,"result":{"content":[{"resource":{"blob":blob}}]}}), flush=True)
assert sys.stdin.read() == ""
'''.replace("[ROW]", repr([message()])))
            config = folder / "config.json"
            config.write_text(json.dumps(dict(CFG, bridge=[sys.executable, str(bridge)])))
            config.chmod(0o600)
            item = {"message_id": "sample", "text": "Hello"}
            def invoke(action):
                return subprocess.check_output([sys.executable, str(ROOT / "scripts/relay.py"),
                                               action, str(config)], input=json.dumps(item), text=True)
            bad = subprocess.run([sys.executable, str(ROOT / "scripts/relay.py"), "unknown", str(config)],
                                 capture_output=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertFalse((folder / "ledger.sqlite").exists())
            for payload in ("{", "null", "{}", json.dumps(item)):
                invalid = subprocess.run([sys.executable, str(ROOT / "scripts/relay.py"), "reply", str(config)],
                                         input=payload, text=True, capture_output=True)
                self.assertNotEqual(invalid.returncode, 0)
                self.assertFalse((folder / "ledger.sqlite").exists())
            self.assertNotIn("studio", invoke("plan"))
            self.assertTrue(json.loads(invoke("check"))["scopeObserved"])
            self.assertFalse((folder / "ledger.sqlite").exists())
            pending = json.loads(invoke("pending"))[0]
            self.assertEqual(pending["message_id"], "sample")
            item["version"] = pending["version"]
            self.assertEqual(json.loads(invoke("reply")), "sent")
            self.assertEqual(json.loads(invoke("reply")), "duplicate")
            self.assertEqual(json.loads(invoke("pending")), [])

            # A fresh deployment with an invalid receipt must signal uncertainty.
            private = folder / "uncertain"
            private.mkdir(mode=0o700)
            bridge.write_text(bridge.read_text().replace('"messageId":"ack"', '"messageId":42'))
            config = config.rename(private / "config.json")
            with self.assertRaises(subprocess.CalledProcessError) as failure:
                invoke("reply")
            self.assertEqual(json.loads(failure.exception.output), "unconfirmed")
            self.assertEqual(json.loads(invoke("reply")), "duplicate")
            with sqlite3.connect(private / "ledger.sqlite") as db:
                self.addCleanup(db.close)
                self.assertEqual(db.execute("SELECT state FROM ledger").fetchall(), [("pending",)])


if __name__ == "__main__":
    unittest.main()
