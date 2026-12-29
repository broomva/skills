"""Owner-run setup for the bundled local gateway. Never sends a message."""
import argparse
import getpass
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time
import warnings

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bridge
import relay


def doctor():
    conn = http.client.HTTPConnection("127.0.0.1", bridge.PORT, timeout=5)
    try:
        conn.request("GET", "/api/health/ready")
        if conn.getresponse().status != 200:
            raise bridge.SetupError("Gateway is not ready. Check the local OpenWA process.")
    finally:
        conn.close()
    status, _, _ = bridge.post("", "/mcp", dict(jsonrpc="2.0", method="tools/list", id=1))
    if status != 401:
        raise bridge.SetupError("Expected an authenticated MCP endpoint. Check the local OpenWA version and MCP settings.")
    print("Gateway ready. Anonymous MCP access refused. Pairing and scoped reads still need verification.")


def verify(settings):
    key = settings["key"]
    bridge.initialize(key)
    bridge.rpc(key, "notifications/initialized", {})
    bridge.tools(key)
    data = bridge.call(settings, "MessageList", dict(sessionId=settings["session"],
                       chatId=settings["chat"], limit=relay.LIMIT, offset=0))
    return relay.tool_payload(data, "MessageList")["messages"]


def new_directory(root):
    if root.exists() or root.is_symlink():
        raise bridge.SetupError("Destination exists. Preserve its ledger and use check instead.")
    if any((parent / ".git").exists() for parent in root.resolve().parents):
        raise bridge.SetupError("Keep private state outside Git repositories.")


def configure(root, settings, keyword):
    new_directory(root)
    if not re.fullmatch(r"[\w-]{2,40}", keyword):
        raise bridge.SetupError("Use 2–40 letters, digits, underscores or hyphens. Omit the slash.")
    if not re.fullmatch(r"[0-9]+(?:-[0-9]+)?@g\.us|[0-9]{5,}@(c\.us|lid|s\.whatsapp\.net)", settings["chat"]):
        raise bridge.SetupError("Copy the exact chat ID from Chats, including the suffix.")
    config = relay.validate(dict(session=settings["session"], chat=settings["chat"], keyword=keyword,
        owner=False, since=int(time.time()), bridge=[sys.executable, "-I", "-B", str(HERE / "bridge.py"),
                                                    str(root / "bridge.json")]))
    verify(settings)
    marker = "verify-" + secrets.token_hex(5)
    input(f"Have a participant send only {marker} in the intended chat, then press Enter. ")
    if not any(row["type"] == "text" and row["direction"] == "incoming" and row.get("body") == marker
               and row.get("status") != "revoked" and row["timestamp"] >= config["since"]
               for row in verify(settings)):
        raise bridge.SetupError("Marker missing. Verify session, chat, clock and incoming participant. No files saved.")
    config["since"] = int(time.time()) + 1
    root.mkdir(mode=0o700, parents=True)
    for name, value in [("plan", relay.plan(config)), ("config", config), ("bridge", settings)]:
        fd = os.open(root / (name + ".json"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(value, out, indent=2)
    print("Private configuration and disabled plan saved. No T3 task or webhook has been created.")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("doctor", help="check the local gateway without a key or phone")
    for name in ("init", "check"):
        sub.add_parser(name).add_argument("directory", type=Path)
    args = parser.parse_args()
    if sys.version_info < (3, 10) or os.name != "posix":
        raise bridge.SetupError("Use Python 3.10+ on macOS, Linux or inside WSL2.")
    if args.action == "doctor":
        return doctor()
    root = args.directory.expanduser().absolute()
    if args.action == "check":
        settings = bridge.load(root / "bridge.json")
        config = relay.validate(bridge.load(root / "config.json"))
        if any(settings[k] != config[k] for k in ("chat", "session")):
            raise bridge.SetupError("Scope mismatch. Keep delivery disabled.")
        if not verify(settings):
            raise bridge.SetupError("No history visible. Verify the session and chat.")
        print("Tool discovery and scoped history read passed. Delivery remains unverified.")
        return
    if not sys.stdin.isatty():
        raise bridge.SetupError("Run init in the owner's interactive terminal.")
    new_directory(root)
    doctor()
    session = input("OpenWA session ID: ").strip()
    chat = input("Exact chat ID: ").strip()
    keyword = input("Distinctive trigger without a slash [MesaViva]: ").strip() or "MesaViva"
    warnings.simplefilter("error", getpass.GetPassWarning)
    key = getpass.getpass("Operator key restricted to this session and chat (hidden): ")
    configure(root, dict(session=session, chat=chat, key=key), keyword)


if __name__ == "__main__":
    try:
        main()
    except bridge.SetupError as exc:
        sys.exit(str(exc))
    except OSError:
        sys.exit("Check the local OpenWA gateway, port 12785 and private directory permissions.")
    except (Exception, KeyboardInterrupt):
        sys.exit("Setup stopped. Check private inputs, OpenWA version, key permissions and response format.")
