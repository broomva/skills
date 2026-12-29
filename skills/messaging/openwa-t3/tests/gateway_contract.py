"""Opt-in contract test. Run with a trusted, built OpenWA checkout as the only argument."""
import base64
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bridge
import media
import relay
import setup

PIN = "07bb1d3ff128b58a0329aa6c81de58e1db34c4e4"
CHAT = "1234567890@g.us"
SESSION = "fixture-session"
PDF = b"%PDF-1.4\n%%EOF\n"


def exercise(root):
    admin = (root / "data/.api-key").read_text().strip()

    def operator(name, denied):
        status, _, body = bridge.post(admin, "/api/auth/api-keys", dict(
            name=name, role="operator", allowedSessions=[SESSION],
            allowedChats=[CHAT], deniedPermissions=denied))
        assert status == 201, status
        key = json.loads(body)
        assert key["allowedChats"] == [CHAT] and key["allowedSessions"] == [SESSION]
        return key["apiKey"]

    denied = operator("restricted", ["messages:delete"])
    try:
        bridge.initialize(denied)
    except bridge.SetupError as exc:
        assert "blocked capabilities" in str(exc), str(exc)
    else:
        raise AssertionError("MCP accepted a blocked-capability key")
    key = operator("pilot", [])
    settings = dict(key=key, chat=CHAT, session=SESSION)
    assert setup.verify(settings) == []
    for kind in ("inbox", "outbox"):
        (root / kind).mkdir(mode=0o700)
        settings[kind] = str(root / kind)
    tools = bridge.tools(key, settings)["tools"]
    assert {"MessageSendDocument", "MessageSendImage"} <= {t["name"] for t in tools}

    # Synthetic persisted rows only in this process's disposable, unpaired database.
    db = root / "data/openwa.sqlite"
    assert db.is_file()
    blob = dict(mimetype="application/pdf", data=base64.b64encode(PDF).decode())
    with sqlite3.connect(db) as con:
        con.execute('INSERT INTO messages (id,sessionId,waMessageId,chatId,"from","to",body,type,'
                    'direction,timestamp,metadata) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                    ("row", SESSION, "fixture", CHAT, CHAT, "test", "", "document",
                     "incoming", int(time.time()), json.dumps(dict(media=blob))))
    row, = setup.verify(settings)
    assert row["metadata"]["media"]["omitted"] is True
    data = bridge.call(settings, "MessageList", dict(
        sessionId=SESSION, chatId=CHAT, limit=1, inlineMedia=True, messageId="fixture"))
    exact, = relay.tool_payload(data, "MessageList")["messages"]
    assert exact["waMessageId"] == "fixture"
    assert base64.b64decode(exact["metadata"]["media"]["data"]) == PDF
    def transport(c, method, **args):
        result = bridge.call(c, method, dict(sessionId=SESSION, chatId=CHAT, **args))
        return relay.tool_payload(result, method)

    evidence = media.evidence(settings, row, root, root / "inbox", 0, transport)
    assert evidence["available"] and (root / evidence["file"]).read_bytes() == PDF
    print("Pinned gateway passed. Checked key refusal, scopes, tools, media omission and inline lookup.")


def main():
    os.umask(0o077)
    source = Path(sys.argv[1]).resolve(strict=True)
    if subprocess.check_output(["git", "-C", source, "rev-parse", "HEAD"], text=True).strip() != PIN:
        sys.exit("Expected the pinned OpenWA release.")
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            bridge.PORT = sock.getsockname()[1]
        env = dict(PATH=os.environ["PATH"], HOME=scratch, PORT=str(bridge.PORT),
                   BIND_HOST="127.0.0.1", NODE_ENV="production", MCP_ENABLED="true",
                   MCP_READONLY="false", MCP_MAX_RESULT_BYTES="4194304", AUTO_START_SESSIONS="false")
        proc = subprocess.Popen(["node", source / "dist/main.js"], cwd=root, env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(150):
                if proc.poll() is not None:
                    sys.exit("Gateway exited. Check the build and Node version.")
                if (root / "data/.api-key").is_file():
                    try:
                        setup.doctor()
                        break
                    except (OSError, bridge.SetupError):
                        pass
                time.sleep(0.2)
            else:
                sys.exit("Temporary gateway did not become ready.")
            exercise(root)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    main()
