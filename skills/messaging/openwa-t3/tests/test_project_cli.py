import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

RUNNER = Path(__file__).resolve().parents[1] / "scripts/project.py"


class ProjectCLI(unittest.TestCase):
    def test_separate_runs_with_documents(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            bridge = root / "fake.py"
            outbox = root / "outbox"
            outbox.mkdir(mode=0o700)
            bridge.write_text('''import json, sys
from pathlib import Path
def send(i, result):
    print(json.dumps(dict(jsonrpc="2.0", id=i, result=result)), flush=True)
assert json.loads(input())["method"] == "initialize"
send(1, dict(protocolVersion="2025-03-26", capabilities={"tools": {}}))
assert json.loads(input())["method"] == "notifications/initialized"
p = json.loads(input())["params"]
a = p["arguments"]
assert a["chatId"] == "demo" and a["sessionId"] == "test"
if p["name"] == "MessageList":
    data = {"messages":[dict(sessionId="test", chatId="demo", direction="outgoing",
        waMessageId="abc", type="text", timestamp=100, body="Orbit " + "x"*4200)]}
else:
    if p["name"] == "MessageSendDocument":
        assert "quotedMessageId" not in a
        assert (Path(__file__).parent / "outbox" / a["file"]).read_text() == "sample"
    else:
        assert p["name"] == "MessageReply" and a["quotedMessageId"] == "abc"
    data = {"messageId":"receipt"}
send(2, {"content":[{"text":json.dumps(data)}]})
''')
            config = root / "config.json"
            config.write_text(json.dumps(dict(chat="demo", session="test", keyword="Orbit",
                since=1, owner=True, bridge=[sys.executable, str(bridge)], outbox=str(outbox))))
            config.chmod(0o600)

            def invoke(action, **item):
                return subprocess.check_output([sys.executable, "-I", "-B", str(RUNNER), action, str(config)],
                                               input=json.dumps(item), text=True).strip()

            job, = json.loads(invoke("pending"))
            self.assertEqual(len(job["question"]), 4206)
            ids = {key: job[key] for key in ("message_id", "version")}
            self.assertEqual(invoke("reply", **ids, stage="progress", text="Reviewing"), "sent")
            self.assertTrue(json.loads(invoke("pending"))[0]["acknowledged"])
            folder = root / "work" / job["version"]
            folder.mkdir(parents=True)
            (folder / "report.csv").write_text("sample")
            self.assertEqual(invoke("reply", **ids, files=["report.csv"], text="Summary"), "sent")
            self.assertEqual(json.loads(invoke("pending")), [])
