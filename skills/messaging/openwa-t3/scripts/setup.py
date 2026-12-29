"""Owner-run setup for the bundled local gateway. Never sends a message."""
import argparse
import getpass
import hashlib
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
    if "inbox" in settings or "outbox" in settings:
        bridge.tools(key, settings)
    else:
        bridge.tools(key)
    data = bridge.call(settings, "MessageList", dict(sessionId=settings["session"],
                       chatId=settings["chat"], limit=relay.LIMIT, offset=0))
    return relay.tool_payload(data, "MessageList")["messages"]


def new_directory(root):
    if root.exists() or root.is_symlink():
        raise bridge.SetupError("Destination exists. Preserve its ledger and use check instead.")
    if any((parent / ".git").exists() for parent in root.resolve().parents):
        raise bridge.SetupError("Keep private state outside Git repositories.")


def _write(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump(value, out, indent=2)


def _proof(source, settings, config):
    # Bind a two-turn rehearsal to one destination, exact options and credentials.
    # No secret or chat identifier is copied into the challenge file.
    now = int(time.time())
    if source is None:
        marker = "verify-" + secrets.token_hex(8)
        input(f"Have a participant send only {marker} in the intended chat, then press Enter. ")
        return marker, now

    proof = source.with_name(source.name + ".proof")
    params = [settings, {k: v for k, v in config.items() if k != "since"}]
    fingerprint = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()
    if not proof.exists():
        marker = "verify-" + secrets.token_hex(8)
        _write(proof, dict(marker=marker, issued=now, fingerprint=fingerprint))
        print(f"Waiting for proof. Have a participant send only {marker} in the intended chat. "
              "Repeat the same init command within 10 minutes. Nothing is connected yet.")
        return None
    saved = bridge.load(proof)
    if (saved.get("fingerprint") != fingerprint or not relay.unix_seconds(saved.get("issued"))
            or not 0 <= now - saved["issued"] < 600
            or not re.fullmatch(r"verify-[0-9a-f]{16}", saved["marker"])):
        raise bridge.SetupError("Proof expired or inputs changed. Start with a new private input filename.")
    return saved["marker"], saved["issued"]


def configure(root, settings, keyword, *, owner=False, ownerUpdates=False, mode="keyword",
              mentionId=None, inbox=False, outbox=False, attachmentRequests=False, source=None):
    new_directory(root)
    if not all(type(flag) is bool for flag in (owner, ownerUpdates, inbox, outbox, attachmentRequests)):
        raise bridge.SetupError("Answer the setup switches with true or false.")
    if ownerUpdates and not owner:
        raise bridge.SetupError("Owner updates require owner messages.")
    if mode not in ("keyword", "mention", "all") or (mentionId is not None and mode != "mention"):
        raise bridge.SetupError("Choose keyword, mention or all. Only mention may include mentionId.")
    if not re.fullmatch(r"[\w-]{2,40}", keyword):
        raise bridge.SetupError("Use 2–40 letters, digits, underscores or hyphens. Omit the slash.")
    if not re.fullmatch(r"[0-9]+(?:-[0-9]+)?@g\.us|[0-9]{5,}@(c\.us|lid|s\.whatsapp\.net)", settings["chat"]):
        raise bridge.SetupError("Copy the exact chat ID from Chats, including the suffix.")
    config = dict(session=settings["session"], chat=settings["chat"], keyword=keyword,
                  owner=owner, since=int(time.time()), bridge=[sys.executable, "-I", "-B",
                  str(HERE / "bridge.py"), str(root / "bridge.json")])
    if mode != "keyword":
        config["mode"] = mode
    if mode == "all":
        config.pop("keyword")
    if mentionId is not None:
        config["mentionId"] = mentionId
    if ownerUpdates:
        config["ownerUpdates"] = True
    if attachmentRequests:
        if not inbox:
            raise bridge.SetupError("Attachment requests require inbox access.")
        config["attachmentRequests"] = True
    relay.validate(config)
    folders = {name: str(root / name) for name, enabled in (("inbox", inbox), ("outbox", outbox)) if enabled}
    settings = dict(settings, **folders)
    verify(settings)
    challenge = _proof(source, settings, config)
    if challenge is None:
        return
    marker, issued = challenge
    rows = verify(settings)
    now = int(time.time())
    if (not 0 <= now - issued < 600 or not any(
            row["type"] == "text" and row["direction"] == "incoming" and row.get("body") == marker
            and row.get("status") != "revoked" and issued <= row["timestamp"] <= now
            for row in relay.checked_messages(config, rows).values())):
        raise bridge.SetupError("Marker missing. Verify session, chat, clock and incoming participant. No installation saved.")
    config["since"] = now + 1
    plan = relay.plan(config)
    root.mkdir(mode=0o700, parents=True)
    for folder in folders.values():
        Path(folder).mkdir(mode=0o700)
    _write(root / "plan.json", plan)
    _write(root / "config.json", dict(config, **folders))
    _write(root / "bridge.json", settings)
    print("Private configuration and disabled plan saved. No T3 task or webhook has been created.")
    print("Scheduled task Python:", sys.executable)


def _from_file(root, source):
    if any((parent / ".git").exists() for parent in source.resolve().parents):
        raise bridge.SetupError("Keep private input outside Git repositories.")
    if source.lstat().st_mode & 0o777 != 0o600 or source.parent.lstat().st_mode & 0o777 != 0o700:
        raise bridge.SetupError("Use a private input file (0600) in a private directory (0700).")
    data = bridge.load(source)
    required = {"session", "chat", "key"}
    allowed = required | {"keyword", "owner", "ownerUpdates", "mode", "mentionId", "inbox", "outbox", "attachmentRequests"}
    if not isinstance(data, dict) or not required <= data.keys() <= allowed:
        raise bridge.SetupError("Expected session, chat, key and only documented optional fields.")
    settings = {k: data.pop(k) for k in required}
    configure(root, settings, data.pop("keyword", "MesaViva"), source=source, **data)


def _yes(question):
    answer = input(question + " [y/N] ").strip().lower()
    if answer not in ("", "n", "no", "y", "yes"):
        raise bridge.SetupError("Expected yes or no. No installation saved.")
    return answer in ("y", "yes")


def main():
    os.umask(0o077)
    if sys.version_info < (3, 10) or os.name != "posix":
        raise bridge.SetupError("Use Python 3.10+ on macOS, Linux or WSL2. Run sh scripts/python.sh to find it.")
    if sys.argv[1:2] == ["service"]:
        import service
        return service.main(sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("doctor", help="check the local gateway without a key or phone")
    sub.add_parser("service", help="manage the optional gateway service")
    check = sub.add_parser("check")
    check.add_argument("directory", type=Path)
    check.add_argument("--require-scope", action="store_true",
                       help="fail on an empty read before activation or recovery")
    init = sub.add_parser("init")
    init.add_argument("directory", type=Path)
    init.add_argument("--input", type=Path, help="private JSON file for two-step participant verification")
    args = parser.parse_args()
    if args.action == "doctor":
        return doctor()
    root = args.directory.expanduser().absolute()
    if args.action == "check":
        settings = bridge.load(root / "bridge.json")
        config = bridge.load(root / "config.json")
        for field in ("inbox", "outbox"):
            if config.pop(field, None) != settings.get(field):
                raise bridge.SetupError("File permissions differ between config and bridge. Keep delivery disabled.")
        config.pop("history_since", None)
        relay.validate(config)
        if any(settings[k] != config[k] for k in ("chat", "session")):
            raise bridge.SetupError("Scope mismatch. Keep delivery disabled.")
        if not verify(settings):
            warning = ("History is empty. Read succeeded but scope is unproven. "
                       "Keep delivery disabled until a participant sends a message and both checks pass.")
            if args.require_scope:
                raise bridge.SetupError(warning)
            print("Warning:", warning)
            return
        print("Tool discovery and scoped history read passed. Delivery remains unverified.")
        return
    if not args.input and not sys.stdin.isatty():
        raise bridge.SetupError("Run init in a private terminal or use --input with a private JSON file.")
    new_directory(root)
    doctor()
    if args.input:
        return _from_file(root, args.input.expanduser().absolute())
    session = input("OpenWA session ID: ").strip()
    chat = input("Exact chat ID: ").strip()
    owner = _yes("Answer your own WhatsApp messages too?")
    updates = owner and _yes("Let your linked phone change the thread brief?")
    mode = input("Reply mode: keyword, mention or all (agent decides for every text) [keyword] ").strip() or "keyword"
    keyword = "MesaViva"
    if mode != "all":
        keyword = input("Distinctive trigger without a slash [MesaViva]: ").strip() or "MesaViva"
    mention = None
    if mode == "mention":
        mention = input("Linked account ID for @mentions (leave blank for keyword anywhere): ").strip() or None
    inbox = _yes("Read this chat's history since activation, including unrelated messages, "
                 "photos, documents, stickers, voice notes, audio and video, for each question?")
    requests = inbox and _yes("Consider incoming attachments as requests too? In all mode this includes uncaptioned files.")
    outbox = _yes("Allow sending approved attachments to this chat?")
    warnings.simplefilter("error", getpass.GetPassWarning)
    key = getpass.getpass("Operator key restricted to this session and chat (hidden): ")
    configure(root, dict(session=session, chat=chat, key=key), keyword, owner=owner, ownerUpdates=updates,
              mode=mode, mentionId=mention, inbox=inbox, outbox=outbox, attachmentRequests=requests)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except bridge.SetupError as exc:
        sys.exit(str(exc))
    except OSError:
        sys.exit("Check the local OpenWA gateway, port 12785 and private directory permissions.")
    except (Exception, KeyboardInterrupt):
        sys.exit("Setup stopped. Check private inputs, OpenWA version, key permissions and response format.")
