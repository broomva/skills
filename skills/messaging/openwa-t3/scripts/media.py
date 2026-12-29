"""Bounded local attachment handling. Treat every byte as untrusted evidence."""
import base64
import hashlib
import os
from pathlib import Path
import re
import stat

import relay

MAX_FILE = 16 * 1024 * 1024
MAX_INLINE = 2 * 1024 * 1024  # Allow for base64 and JSON in the 4 MiB result cap.
KINDS = {"image", "sticker", "document", "video", "audio", "voice"}
TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
    ".pdf": "application/pdf", ".csv": "text/csv", ".txt": "text/plain", ".html": "text/html",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".m4a": "audio/mp4", ".wav": "audio/wav",
    ".mp4": "video/mp4", ".webm": "video/webm",
}
SEND = {"MessageSendImage", "MessageSendDocument", "MessageSendAudio", "MessageSendVideo"}


def method_for(name):
    group = TYPES[Path(name).suffix.lower()].split("/")[0]
    return "MessageSend" + (group.title() if group in ("image", "audio", "video") else "Document")


def artifact(folder, name, *, version=None, staged=False, archive=False):
    plain = name[17:] if staged else name
    if (not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,150}", plain)
            or (staged and not re.fullmatch(r"[0-9a-f]{16}-", name[:17]))
            or (not archive and Path(plain).suffix.lower() not in TYPES)):
        raise ValueError
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    directory = os.open(folder, flags)
    if version is not None:
        parent = directory
        try:
            if not re.fullmatch("[0-9a-f]{64}", version):
                raise ValueError
            directory = os.open(version, flags, dir_fd=parent)
        finally:
            os.close(parent)
    try:
        info = os.fstat(directory)
        if (staged or archive) and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise PermissionError
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(fd, "rb") as source:
        meta = os.fstat(fd)
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_uid != os.getuid():
            raise ValueError
        data = source.read(MAX_FILE + 1)
        if not 0 < len(data) <= MAX_FILE:
            raise ValueError
        return data


def outbound(settings, name, args):
    folder = Path(settings["outbox"])
    file = args.get("file")
    if not folder.is_absolute() or not isinstance(file, str):
        raise ValueError
    data = artifact(folder, file, staged=True)
    if method_for(file) != name:
        raise ValueError
    return dict(sessionId=settings["session"], chatId=settings["chat"], filename=file[17:],
                base64=base64.b64encode(data).decode("ascii"), mimetype=TYPES[Path(file).suffix.lower()])


def fields(row):
    metadata = row.get("metadata")
    value = metadata.get("media") if isinstance(metadata, dict) else None
    return value if isinstance(value, dict) else {}


def read_media(row, inbox):
    m = fields(row)
    if m.get("savedTo"):
        # The legacy bridge supplied a content-addressed local copy.
        source = Path(m["savedTo"])
        if source.parent == inbox and re.fullmatch(r"[a-f0-9]{32}\.(jpg|jpeg|png|webp|pdf)", source.name):
            data = artifact(inbox, source.name)
            if hashlib.sha256(data).hexdigest()[:32] == source.stem:
                return data, source.suffix
        raise ValueError
    mime = (m.get("mimetype") or row.get("mediaMimetype") or "").split(";")[0].strip().lower()
    suffix = next((ext for ext, kind in TYPES.items() if mime == kind and ext != ".html"), None)
    if not suffix:
        raise ValueError
    encoded = m.get("data")
    if encoded:
        if not isinstance(encoded, str) or len(encoded) > 4 * ((MAX_INLINE + 2) // 3):
            raise ValueError
        data = base64.b64decode(encoded, validate=True)
        if not 0 < len(data) <= MAX_INLINE:
            raise ValueError
    else:
        # OpenWA stores archive objects under chat-media/<session>/<random UUID>.<ext>.
        session = row["sessionId"]
        key = row.get("mediaPath")
        if (inbox.name != session or inbox.parent.name != "chat-media" or not isinstance(key, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]+", session)):
            raise ValueError
        name = key.removeprefix(f"chat-media/{session}/")
        if name == key or not re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\.[a-z0-9]+", name):
            raise ValueError
        data = artifact(inbox, name, archive=True)
    if "sizeBytes" in m and m["sizeBytes"] != len(data):
        raise ValueError
    return data, suffix


def evidence(c, row, folder, inbox, offset, transport):
    m = fields(row)
    if not m.get("savedTo") and not m.get("data") and not row.get("mediaPath"):
        mid = row["waMessageId"]
        if m.get("omitted") is True:
            size = m.get("sizeBytes")
            if type(size) is not int or not 0 < size <= MAX_INLINE:
                return dict(available=False)
            query = dict(messageId=mid, inlineMedia=True)
        else:
            query = dict(offset=offset)
        rows = transport(c, "MessageList", limit=1, **query)["messages"]
        again = relay.checked_messages(c, rows).get(mid)
        if (len(rows) != 1 or not again or again.get("status") == "revoked"
                or any(again[k] != row[k] for k in ("timestamp", "type", "direction"))):
            return dict(available=False)
        row = again
    try:
        data, suffix = read_media(row, inbox)
        digest = hashlib.sha256(data).hexdigest()
        dest = folder / (digest[:32] + suffix)
        if not dest.exists():
            with dest.open("xb") as stream:
                stream.write(data)
        if artifact(folder, dest.name) == data:
            return dict(available=True, file=dest.name, sha256=digest)
    except (ValueError, OSError, TypeError, AttributeError):
        pass
    return dict(available=False)
