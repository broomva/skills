"""One private deployment per directory. Uses an existing JSON-lines MCP bridge."""
import asyncio
import base64
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

WINDOW = 900
MARKER = "↩ "
ATTACHMENTS = ("image", "video", "audio", "voice", "document", "sticker", "location", "contact")
LIMIT = 100


def decode_json(text):
    def unique_object(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Duplicate JSON key")
        return obj

    def finite_number(token):
        number = float(token)
        if not math.isfinite(number):
            raise ValueError("Non-finite JSON number")
        return number

    return json.loads(text, object_pairs_hook=unique_object,
                      parse_constant=finite_number, parse_float=finite_number)


def unix_seconds(value):
    return type(value) is int and 0 < value < 10**10


def validate(c):
    required = {"session", "chat", "keyword", "owner", "bridge", "since"}
    optional = {"mode", "mentionId", "ownerUpdates", "attachmentRequests"}
    if isinstance(c, dict) and c.get("mode") == "all" and "keyword" not in c:
        required.remove("keyword")
    if not isinstance(c, dict) or not required <= c.keys() <= required | optional or type(c["owner"]) is not bool:
        raise ValueError
    mode = c.get("mode", "keyword")
    if mode not in ("keyword", "mention", "all"):
        raise ValueError
    if any(type(c.get(k, False)) is not bool for k in ("ownerUpdates", "attachmentRequests")):
        raise ValueError
    if c.get("ownerUpdates") and not c["owner"]:
        raise ValueError
    if "mentionId" in c and (mode != "mention" or not isinstance(c["mentionId"], str)
            or not re.fullmatch(r"[0-9]{5,}@(c\.us|lid|s\.whatsapp\.net)", c["mentionId"])):
        raise ValueError
    if not all(isinstance(c[k], str) and c[k].strip() == c[k] and c[k]
               for k in ("chat", "session")):
        raise ValueError
    if "keyword" in c and (not isinstance(c["keyword"], str) or not re.fullmatch(r"[\w-]{2,40}", c["keyword"])):
        raise ValueError
    if not unix_seconds(c["since"]):
        raise ValueError
    if not isinstance(c["bridge"], list) or not c["bridge"] or not all(
            isinstance(v, str) and v for v in c["bridge"]) or not Path(c["bridge"][0]).is_absolute():
        raise ValueError
    return c


def plan(c):
    events = ["message.received"]
    kinds = ["text", *ATTACHMENTS] if c.get("attachmentRequests") else ["text"]
    mode = c.get("mode", "keyword")
    conditions = [
        dict(field="chatId", operator="is", value=[c["chat"]]),
        dict(field="type", operator="is", value=kinds),
    ]
    # OpenWA 0.43 has no prefix operator or OR between different fields.
    if mode != "all" and not c.get("mentionId"):
        conditions.append(dict(field="body", operator="contains", value=c["keyword"], caseSensitive=False))
    if c["owner"]:
        events.append("message.sent")
    else:
        conditions.append(dict(field="fromMe", operator="is", value=False))
    schedule = dict(
        type="webhook", maxDeliveryAgeMinutes=WINDOW // 60,
        signature=dict(header="X-OpenWA-Signature", encoding="hex", prefix="sha256="),
        dedupe=dict(replayKey="{{body.data.id}}"),
        filters=[
            dict(path="body.event", op="in", value=events),
            dict(path="body.sessionId", op="equals", value=c["session"]),
            dict(path="body.data.chatId", op="equals", value=c["chat"]),
            dict(path="body.data.type", op="equals", value="text"),
            dict(path="body.data.id", op="exists"),
        ])
    if len(kinds) > 1:
        schedule["filters"][3] = dict(path="body.data.type", op="in", value=kinds)
    if mode != "keyword":
        schedule["dedupe"].update(coalesceKey="{{body.data.chatId}}", coalesceWindowSeconds=30)
    return dict(openwa=dict(events=events, filters=dict(conditions=conditions)),
                t3=dict(bindToCurrentThread=True, freshSession=False, enabled=False,
                        schedule=schedule))


def response(line):
    reply = decode_json(line.decode("utf-8") if isinstance(line, bytes) else line)
    if not isinstance(reply, dict) or reply.get("jsonrpc") != "2.0":
        raise RuntimeError
    if (set(reply) <= {"jsonrpc", "method", "params"}
            and isinstance(reply.get("method"), str) and reply["method"].strip()
            and isinstance(reply.get("params", {}), dict)):
        return None
    if (set(reply) != {"jsonrpc", "id", "result"} or type(reply["id"]) is not int
            or not isinstance(reply["result"], dict)):
        raise RuntimeError
    return reply


async def read_result(stream, request_id):
    async for line in stream:
        reply = response(line)
        if reply is None:
            continue
        if request_id is None or reply["id"] != request_id:
            raise RuntimeError
        return reply["result"]
    if request_id is not None:
        raise RuntimeError


async def exchange(proc, wire, version):
    proc.stdin.write(wire[0])
    await proc.stdin.drain()
    init = await read_result(proc.stdout, 1)
    if (init.get("protocolVersion") != version
            or not isinstance(init.get("capabilities"), dict)
            or not isinstance(init["capabilities"].get("tools"), dict)):
        raise RuntimeError
    proc.stdin.writelines(wire[1:])
    await proc.stdin.drain()
    data = await read_result(proc.stdout, 2)
    proc.stdin.close()

    async def shutdown():
        await read_result(proc.stdout, None)
        if await proc.wait():
            raise RuntimeError

    await asyncio.wait_for(shutdown(), timeout=2)
    return data


async def bridge_request(command, requests):
    loop = asyncio.get_running_loop()
    # Own the transport so cancellation closes pipes even if the wrapper exited.
    transport, protocol = await loop.subprocess_exec(
        lambda: asyncio.subprocess.SubprocessStreamProtocol(limit=8 * 1024 * 1024, loop=loop),
        *command, stderr=subprocess.DEVNULL)
    proc = asyncio.subprocess.Process(transport, protocol, loop)
    try:
        wire = [(json.dumps(dict(jsonrpc="2.0", **r)) + "\n").encode() for r in requests]
        return await exchange(proc, wire, requests[0]["params"]["protocolVersion"])
    finally:
        transport.close()
        await asyncio.wait_for(proc.wait(), timeout=1)


def call(c, name, **args):
    requests = [
        dict(id=1, method="initialize", params=dict(protocolVersion="2025-03-26",
             capabilities={}, clientInfo=dict(name="openwa-t3", version="1"))),
        dict(method="notifications/initialized", params={}),
        dict(id=2, method="tools/call", params=dict(name=name,
             arguments=dict(sessionId=c["session"], chatId=c["chat"], **args))),
    ]
    try:
        data = asyncio.run(asyncio.wait_for(bridge_request(c["bridge"], requests), timeout=60))
    except asyncio.TimeoutError as exc:
        raise TimeoutError("Bridge deadline exceeded") from exc
    return tool_payload(data, name)


def tool_payload(data, name):
    if (not isinstance(data, dict) or set(data) - {"content", "isError", "_meta"}
            or not isinstance(data.get("_meta", {}), dict)
            or data.get("isError", False) is not False or not isinstance(data.get("content"), list)):
        raise RuntimeError
    payload = None
    for item in data["content"]:
        if not isinstance(item, dict) or ("text" in item) == ("resource" in item):
            raise RuntimeError
        if "text" in item:
            text = item["text"]
            if item.get("type", "text") != "text" or not isinstance(text, str):
                raise RuntimeError
            try:
                obj = decode_json(text)
            except json.JSONDecodeError:
                if text.lstrip().startswith(("{", "[")):
                    raise
                continue
        else:
            resource = item["resource"]
            if item.get("type", "resource") != "resource" or not isinstance(resource, dict):
                raise RuntimeError
            blob = resource.get("blob")
            if not isinstance(blob, str) or "text" in resource:
                raise RuntimeError
            obj = decode_json(base64.b64decode(blob, validate=True).decode())
        if payload is not None or not isinstance(obj, dict) or obj.get("success", True) is not True:
            raise RuntimeError
        payload = obj
    key = "messages" if name == "MessageList" else "messageId"
    if payload is None or key not in payload or ("messages" in payload and "messageId" in payload):
        raise RuntimeError
    return payload


def valid_status(m):
    return "status" not in m or (isinstance(m["status"], str)
                                 and re.fullmatch(r"[a-z][a-z0-9_-]*", m["status"]) is not None)


def addressed(c, body):
    mode = c.get("mode", "keyword")
    if mode == "all":
        return True
    if mode == "mention":
        if c["keyword"].casefold() in body.casefold():
            return True
        # Stored rows omit mentionedIds in 0.43. A visible token is a routing hint only.
        if c.get("mentionId"):
            number = c["mentionId"].split("@")[0]
            return bool(re.search(r"(?<!\w)@" + number + r"(?!\w)", body))
        return False
    return bool(re.match(re.escape(c["keyword"]) + r"(?:[\s,:.!?¿¡]|$)", body, re.I))


def eligible(c, m, now):
    body, mid, stamp = (m.get(k) for k in ("body", "waMessageId", "timestamp"))
    attachment = c.get("attachmentRequests") and m.get("type") in ATTACHMENTS
    if attachment and body is None:
        body = ""
    directions = ("incoming", "outgoing") if c["owner"] and not attachment else ("incoming",)
    return (m.get("chatId") == c["chat"] and m.get("sessionId") == c["session"]
            and (m.get("type") == "text" or bool(attachment)) and m.get("direction") in directions
            and valid_status(m) and m.get("status") != "revoked" and unix_seconds(stamp)
            and max(c["since"], now - WINDOW) <= stamp <= now
            and isinstance(mid, str) and 0 < len(mid) <= 256
            and isinstance(body, str) and not body.startswith(MARKER)
            and (attachment or bool(body.strip())) and addressed(c, body))


def digest(c, mid):
    return hashlib.sha256(json.dumps([c["session"], c["chat"], mid]).encode()).hexdigest()


def question_version(c, m):
    fields = [c["session"], c["chat"], m["waMessageId"], m["direction"], m["timestamp"], m.get("body")]
    if m.get("type") != "text":
        fields.extend([m.get("type"), m.get("mediaPath"), m.get("metadata")])
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def checked_messages(c, rows):
    if not isinstance(rows, list):
        raise ValueError
    messages = {}
    for m in rows:
        if (not isinstance(m, dict) or not valid_status(m) or m.get("sessionId") != c["session"]
                or m.get("chatId") != c["chat"] or m.get("direction") not in ("incoming", "outgoing")
                or not isinstance(m.get("type"), str) or not m["type"].strip()
                or not unix_seconds(m.get("timestamp"))
                or not isinstance(m.get("waMessageId"), str) or not m["waMessageId"].strip()
                or len(m["waMessageId"]) > 256
                or (m["type"] == "text" and m.get("status") != "revoked"
                    and not isinstance(m.get("body"), str))):
            raise ValueError
        mid = m["waMessageId"]
        if mid in messages and messages[mid] != m:
            raise ValueError
        messages[mid] = m
    return messages


def valid_reply(item):
    return (isinstance(item, dict) and set(item) == {"message_id", "version", "text"}
            and isinstance(item["message_id"], str) and item["message_id"].strip()
            and len(item["message_id"]) <= 256
            and isinstance(item["version"], str) and re.fullmatch("[0-9a-f]{64}", item["version"])
            and isinstance(item["text"], str) and item["text"].strip() and len(item["text"]) <= 2400)


def run(c, db, action, item=None, transport=call):
    validate(c)
    if action == "plan":
        return plan(c)
    if action != "check" and (c.get("mode", "keyword") != "keyword" or c.get("attachmentRequests")):
        raise ValueError("Use the project runner for advanced routing")
    if action not in ("check", "pending", "reply"):
        raise ValueError
    rows = transport(c, "MessageList", limit=LIMIT)["messages"]
    messages = checked_messages(c, rows)
    if action == "check":
        return {"read": True, "scopeObserved": bool(rows), "windowFull": len(rows) >= LIMIT}
    now = int(time.time())
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS ledger (k TEXT PRIMARY KEY, state TEXT, stamp INTEGER)")
        db.execute("DELETE FROM ledger WHERE stamp < ?", (now - 86400,))
    valid = {mid: m for mid, m in messages.items() if eligible(c, m, now)}
    if action == "pending":
        seen = {k for k, in db.execute("SELECT k FROM ledger")}
        return [dict(message_id=mid, version=question_version(c, m), question=m["body"][:3000])
                for mid, m in sorted(valid.items(), key=lambda pair: pair[1]["timestamp"])
                if digest(c, mid) not in seen]
    if not valid_reply(item):
        return "rejected"
    mid = item["message_id"]
    if mid not in valid or item["version"] != question_version(c, valid[mid]):
        return "rejected"
    text = item["text"]
    key = digest(c, mid)
    with db:
        if not db.execute("INSERT OR IGNORE INTO ledger VALUES (?, 'pending', ?)",
                          (key, now)).rowcount:
            return "duplicate"
    result = transport(c, "MessageReply", quotedMessageId=mid, text=MARKER + text.strip())
    receipt = result.get("messageId")
    if not isinstance(receipt, str) or not receipt.strip():
        return "unconfirmed"
    with db:
        db.execute("UPDATE ledger SET state='sent' WHERE k=?", (key,))
    return "sent"


def main():
    os.umask(0o077)
    _, action, config = sys.argv
    if action not in ("plan", "check", "pending", "reply"):
        raise ValueError
    path = Path(config).resolve(strict=True)
    if os.name == "posix" and any(p.stat().st_mode & 0o077 for p in (path, path.parent)):
        raise PermissionError
    c = validate(decode_json(path.read_text(encoding="utf-8")))
    if action == "plan":
        with (path.parent / "plan.json").open("x", encoding="utf-8") as f:
            json.dump(plan(c), f, indent=2)
        print("Private plan written next to config")
        return
    item = decode_json(sys.stdin.read()) if action == "reply" else None
    if action == "reply" and not valid_reply(item):
        print(json.dumps("rejected"))
        sys.exit(1)
    db = sqlite3.connect(":memory:" if action == "check" else path.parent / "ledger.sqlite")
    try:
        result = run(c, db, action, item)
        print(json.dumps(result))
        if action == "reply" and result not in ("sent", "duplicate"):
            sys.exit(1)
    finally:
        db.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit("Check private configuration, bridge and ledger. Do not retry an uncertain send. "
                 + type(error).__name__)
