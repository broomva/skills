#!/usr/bin/env python3
"""Portable contracts for an X social-growth loop.

The account, the voice file and the ledger paths come from a JSON parameter
file. This module does not call the X API and does not drive a browser.
Observations arrive as files. External text is read from those files so it
never becomes a shell string.

Commands:
  check-draft      voice lint (EN and ES)
  check-original   an original is a whole piece: manifest, media, no PR reference
  idea-add         score an idea and reserve /checkit when it qualifies
  idea-set         move an idea through its state machine
  person-page      whether a full read is due
  authors          per-author counts from the interaction ledger
  record-replies   merge reply observations (yes wins; atomic write)
  apply-outcomes   answered / follows; a failed check stays "unknown"
  parse-html       posts from page HTML; fail when articles render and none parse
  verify-publish   exact approval, verified account, duplicate, exact text, then the live post
  erasure-plan     retention inventory; it deletes nothing
  judge-envelope   the one completeness guard for an optional API body
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import datetime as dt
import fcntl
import hashlib
import json
import pathlib
import re
import sys
import tempfile
import unicodedata
from html.parser import HTMLParser

CHECKIT_THRESHOLD = 7
STALE_DAYS = 14
DORMANT_DAYS = 90
REMOVED = "[removed]"
TWITTER_EPOCH_MS = 1288834974657

REPLY_BOX = 'textarea[aria-label="Post your reply"]'
REPLY_BUTTON = 'Reply'
NEW_POST_BOX = 'textarea[aria-label="What\'s happening?"]'
NEW_POST_BUTTON = "Post"
ACCOUNT_MENU = '[aria-label="Account menu"]'

INTERACTION_FIELDS = [
    "reply_id", "reply_url", "replied_at", "author", "author_id", "parent_id", "parent_url",
    "parent_replies_at_sync", "reply_chars", "lang",
    "impressions", "likes", "author_answered", "author_follows", "outcomes_at",
]
IDEA_FIELDS = [
    "added", "idea_id", "source_url", "author", "idea", "novelty", "specificity", "relevance",
    "score", "target", "status", "checkit_ref", "note",
]
IDEA_STATUSES = {"queued", "running", "filed", "dismissed"}
IDEA_TRANSITIONS = {
    "queued": {"running", "dismissed"},
    "running": {"filed", "queued", "dismissed"},
    "filed": set(),
    "dismissed": {"queued"},
}
YES_WINS = ("author_answered", "author_follows")

DRAFT_RULES = [
    (r"\u2014", "em dash: use a comma, semicolon, colon, parentheses or a period (owner rule 2026-11-26)"),
    (r"\b(it'?s|it is|this is|that'?s|that is)\s+not\s+[^.?!]{1,60}?[,;.:]\s*(it'?s|it is|this is|that'?s|that is)\b",
     "'It's not X, it's Y': keep both sides instead (voice move 2)"),
    (r"\bisn'?t just\b[^.?!]{0,60}?\bit'?s\b", "'X isn't just Y, it's Z': keep both sides instead"),
    (r"\b(here'?s why|let that sink in|unpopular (opinion|take)|a thread|game[- ]?changer|stop doing)\b",
     "thread-hook cliche: cut it and start from the concrete point"),
    (r"\b(great point|100% agree|love this)\b", "generic praise: add a concrete observation instead"),
    (r"\b(leverage synergies|unlock(s|ing)? value|excited to announce|delve|seamless|revolutionary)\b",
     "corporate or agent filler: use the owner's words (cool, neat, solid, elegant) or say the thing"),
    (r"\U0001F9F5", "thread emoji: no thread furniture"),
    (r"\bno es\s+(?!(solo|s\u00f3lo|solamente|\u00fanicamente)\b)[^.?!]{1,60}?[,;.:]\s*(es|sino)\b",
     "'No es X, es Y': sostén ambos lados (voice move 2)"),
    (r"\bno se trata de\b[^?!]{1,80}?\bse trata de\b", "'No se trata de X, se trata de Y': sostén ambos lados"),
    (r"\bno es\s+(?!(solo|s\u00f3lo|solamente|\u00fanicamente)\b)[^.?!]{1,60}?\bsino\b",
     "'No es X sino Y': sostén ambos lados (voice move 2)"),
    (r"\b(isn'?t|is not|it'?s not)\s+about\b[^?!]{1,80}?\b(it'?s|it is)\s+about\b",
     "'It's not about X, it's about Y': keep both sides instead"),
    (r"\b(buen punto|totalmente de acuerdo|me encanta esto|gran punto)\b",
     "elogio genérico: agrega una observación concreta"),
    (r"(te explico por qu\u00e9|esto lo cambia todo|un hilo|opini\u00f3n impopular)",
     "gancho de hilo: empieza por el punto concreto"),
]
URL_RE = re.compile(r"(https?://\S+|\bwww\.\S+)", re.I)
HOST_RE = re.compile(r"\b(?:[a-z0-9-]+\.)+([a-z]{2,24})\b(?![a-z0-9-])", re.I)
FILE_EXTENSIONS = {
    "md", "mdx", "js", "jsx", "ts", "tsx", "mjs", "cjs", "py", "rs", "go", "rb", "json",
    "yaml", "yml", "toml", "txt", "lock", "css", "html", "sql", "csv", "pdf", "png",
    "jpg", "jpeg", "gif", "svg", "env", "ini", "cfg", "conf", "log", "zip", "tex",
}
QUOTE_MAP = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})
PRONOUN_RE = re.compile(r"\b(he|she|him|his|her|hers|él|ella)\b", re.I)
STATUS_RE = re.compile(
    r"(?:https?://(?:www\.)?(?:twitter\.com|x\.com))?/([A-Za-z0-9_]{1,15})/status/(\d+)",
    re.I,
)
HANDLE_RE = re.compile(r"@([A-Za-z0-9_]{1,15})")
# A publish gate cannot keep a denylist of refusals: "reject" missed
# "rejected", and the next synonym would miss too. Only these words may
# sit beside a draft id. Anything else approves nothing.
_APPROVAL_ALL = frozenset({"all", "all replies", "all of them", "publish all"})
_APPROVAL_WORDS = frozenset({
    "and", "publish", "approve", "approved", "yes", "ok", "okay",
    "y", "publica", "publicar", "aprueba", "aprobado", "aprobada", "sí", "vale",
})
_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})
# Raw text and templates are not elements on the page. SVG and MathML
# geometry are not HTML either, but foreignObject is HTML embedded in SVG
# and can render a post or the account menu.
_RAW_TAGS = frozenset({
    "script", "style", "textarea", "title", "noscript", "xmp", "noembed", "plaintext",
    "template",
})
_SVG_TAGS = frozenset({"svg", "math"})


class IncompleteResponse(RuntimeError):
    """An optional API body that is an error or only partly filled."""


class ParseError(RuntimeError):
    """Page HTML rendered posts and none of them parsed."""


def judge_envelope(data: dict, allow_partial: bool = False) -> dict:
    """The one place a response is judged complete.

    An error envelope (no data, plus errors/status/title) and a partial body
    (data and errors) both raise. Id lookups pass allow_partial=True because a
    deleted post is reported beside the posts that exist.
    """
    if not isinstance(data, dict):
        raise IncompleteResponse("response is not an object")
    if "data" not in data and any(k in data for k in ("errors", "status", "title")):
        raise IncompleteResponse("error envelope")
    if "errors" in data and not allow_partial:
        raise IncompleteResponse("partial response")
    return data


def check_draft(text: str, kind: str, pronouns: str | None = None, own_projects: tuple[str, ...] = ()) -> list[str]:
    """Voice-rule violations. kind is reply, original, or self-reply.

    pronouns='unset' also flags he/she (and él/ella) so a page or a reply does
    not invent pronouns from a name. Leave pronouns empty for a draft that is
    not about a person.
    """
    if kind not in ("reply", "original", "self-reply"):
        raise ValueError("kind is reply, original, or self-reply")
    text = text.translate(QUOTE_MAP)
    problems = [msg for pat, msg in DRAFT_RULES if re.search(pat, text, re.I)]
    has_host = any(m.group(1).lower() not in FILE_EXTENSIONS for m in HOST_RE.finditer(text))
    if kind in ("reply", "original") and (URL_RE.search(text) or has_host):
        problems.append("link in the main text: move it to a labeled self-reply")
    if kind == "original":
        problems.extend(pr_problems(text, own_projects))
    if pronouns == "unset":
        problems.extend(pronoun_problems(text, ""))
    return problems


# Owner rule 2026-12-02: "i want to stop creating original tweets that
# reference pull requests ... If we want to do original, it needs to be
# providing value end to end, a whole idea, with multimedia, a whole demo, a
# whole guide". An original (and its self-reply) never references a pull
# request or announces a merge or a release.
PR_RULES = [
    (re.compile(r"github\.com/[\w.-]+/[\w.-]+/pull/\d+", re.I), "links a pull request"),
    (re.compile(r"\b[\w.-]+/[\w.-]+#\d+\b"), "cites a pull request or issue as owner/repo#N"),
    (re.compile(r"\bPR\s*#\s*\d+\b|\bPR-?\d+\b", re.I), "names a numbered pull request"),
    (re.compile(r"\bPRs?\b", re.I), "names a pull request"),
    (re.compile(r"\bpull[\s-]+requests?\b", re.I), "names a pull request"),
    # Fail closed: telling "#3 of this list" from "Landed: #1545" took three
    # review rounds and still leaked, so any #<number> is refused. Write
    # "number 3" instead. A hex colour with a letter (#1a2b3c) is not a number.
    (re.compile(r"(?<![\w&])#\d+(?![0-9a-fA-F]*[a-fA-F])\b"), "uses #<number>, which reads as a pull request or issue: write \"number 3\" or drop it"),
    (re.compile(r"\b(?:I|we|just|I've|we've|I have|we have)\s+(?:just\s+)?(?:merged|shipped|released|landed)\b", re.I),
     "announces a merge or a release"),
    (re.compile(r"\bmerged\s+(?:in)?to\s+(?:the\s+)?(?:main|master|trunk|the default branch)\b", re.I),
     "announces a merge"),
    (re.compile(r"\bv?\d+\.\d+(?:\.\d+)?\s+(?:is|are)\s+(?:out|live|released|shipping)\b|\b(?:released|out now|now available)\s*:?\s+v?\d+\.\d+", re.I),
     "announces a release"),
    (re.compile(r"\b(?:acabo de|acabamos de)\s+(?:publicar|mergear|fusionar|lanzar|liberar)\b|\b(?:merge|fusion)(?:é|amos|aron|ó)\b", re.I),
     "anuncia un merge o un lanzamiento"),
]
PR_FIX = (": an original is a whole idea, a demo or a guide that gives value without the PR "
          "(owner rule 2026-12-02); drop the reference and build the piece around what the reader gets")
ORIGINAL_VALUES = ("guide", "demo", "idea")
READER_GETS_MIN = 40
MEDIA_LIMITS = {  # bytes; the desktop composer's limits for images and GIFs, 512 MiB for video
    "png": 5 * 2**20, "jpg": 5 * 2**20, "jpeg": 5 * 2**20, "webp": 5 * 2**20,
    "gif": 15 * 2**20, "mp4": 512 * 2**20, "mov": 512 * 2**20,
}
VIDEO_EXT = {"mp4", "mov", "gif"}


def _release_rule(own_projects: tuple[str, ...]) -> re.Pattern | None:
    names = [re.escape(p) for p in own_projects if p]
    if not names:
        return None
    return re.compile(rf"(?<![\w.-])(?:{'|'.join(names)})(?![\w-])\s+v?\d+\.\d+(?:\.\d+)?\b", re.I)


def pr_problems(text: str, own_projects: tuple[str, ...] = ()) -> list[str]:
    """Pure: every way a text references a pull request or announces a merge or a release.

    ``own_projects`` names the account's own repositories and tools: a version
    attached to one of them ("in bstack 0.56.1") is release news. A version of
    anything else ("In Python 3.12.1, create a venv") is not.
    """
    text = text.translate(QUOTE_MAP)
    rules = list(PR_RULES)
    own = _release_rule(own_projects)
    if own is not None:
        # Our extension of the owner's rule, not his words: a version of one of
        # our own projects reads as release news, also as a prerequisite
        # ("In bstack 0.56.1, start with ..."); write "the current bstack".
        rules.append((own, "names a version of our own project, which reads as release news: write \"the current <project>\""))
    seen: list[str] = []
    for rx, msg in rules:
        if rx.search(text) and msg + PR_FIX not in seen:
            seen.append(msg + PR_FIX)
    return seen


def _media_kind(path: pathlib.Path, ext: str) -> bool:
    """True when the file starts with the signature its extension promises.

    A header heuristic: it reads 16 bytes and proves neither that the file
    decodes nor, for MP4/MOV, that it holds a video stream. Video pieces are
    measured by the content verification loop before they reach the owner.
    """
    with path.open("rb") as f:
        head = f.read(16)
    if ext == "png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in ("jpg", "jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if ext == "gif":
        return head[:6] in (b"GIF87a", b"GIF89a")
    if ext == "webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if ext in ("mp4", "mov"):
        return head[4:8] == b"ftyp"
    return False


# --- Input boundary (P20 round 4 on skills#361: STRUCTURAL) ------------------
# Every file the CLI reads, and every field the original gates use, passes one
# reader and one schema here before anything hashes, compares or gates on it.
# Callers never parse input themselves: a bad file or field is a reported
# problem, never a traceback and never a pass.


class BoundaryError(ValueError):
    """Input that cannot be read or does not have the documented shape."""


def _show(path: object) -> str:
    """A path for an error message that always serializes as valid UTF-8."""
    return str(path).encode("utf-8", "backslashreplace").decode("utf-8")


def draft_text_problems(text: str) -> list[str]:
    """A draft must be real text: not empty, not whitespace, no NUL."""
    if not text.strip():
        return ["the draft is empty"]
    if "\x00" in text:
        return ["the draft contains a NUL byte"]
    return []


def read_text_input(path: str) -> str:
    """UTF-8 text from a file, or from stdin when path is "-"."""
    try:
        raw = sys.stdin.buffer.read() if path == "-" else pathlib.Path(path).read_bytes()
        return raw.decode("utf-8")
    except (OSError, UnicodeDecodeError, RuntimeError) as e:
        raise BoundaryError(f"{'stdin' if path == '-' else _show(path)} cannot be read as UTF-8 text ({e.__class__.__name__})") from None


def read_json_object(path: str | pathlib.Path, label: str) -> dict:
    """A JSON object from a file; any read, decode, parse or shape failure is a BoundaryError."""
    if not str(path).strip():
        raise BoundaryError(f"{_show(label)}: an empty path is not a file")
    try:
        data = json.loads(pathlib.Path(path).read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError, RuntimeError) as e:
        raise BoundaryError(f"{_show(label)} cannot be read as JSON ({e.__class__.__name__})") from None
    if not isinstance(data, dict):
        raise BoundaryError(f"{_show(label)} must be a JSON object")
    return data


def _ascii_id(value: str) -> str | None:
    """A post id: ASCII digits after trimming, or None."""
    v = value.strip()
    return v if re.fullmatch(r"[0-9]+", v) else None


def _clean_str(value: object) -> bool:
    """A non-empty string with no NUL that encodes as UTF-8 (no lone surrogate)."""
    if not isinstance(value, str) or not value or "\x00" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _inside(root: pathlib.Path, name: object) -> pathlib.Path | None:
    """The resolved path of ``name`` when it stays inside ``root`` (symlinks followed)."""
    if not _clean_str(name):
        return None
    try:
        base = root.resolve()
        path = (root / name).resolve()
    except (OSError, ValueError, RuntimeError):  # RuntimeError: a symlink loop before Python 3.13
        return None
    return path if base in path.parents else None


# The self-reply check is an authoring lint, not a security boundary. It catches
# the ordinary mistakes (no link, two links, http://, a bare host, text glued to
# the link). It does not try to agree with X's own link parser, and a crafted
# text can still get past it. What stops a smuggled link is that Carlos approves
# the exact text and a cross-provider review reads every piece first (P20
# continuation verdict on workspace PR 1548, BRO-4301). Gaps in HOST_RE are
# tracked on BRO-4312.
# Split on whitespace. A token is the link when, without surrounding quotes or
# brackets and trailing punctuation, it is a whole https:// URL: ASCII host, an
# optional ASCII port, then "/" or "?" before any path, which uses only letters,
# digits and . _ ~ % / ? # = & + -. Any other token holding "://" or "www.",
# and any bare host or email address in the rest, is refused.
_HTTPS_LINK_RE = re.compile(
    r"https://(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}(?::[0-9]{1,5})?(?:[/?][A-Za-z0-9._~%/?#=&+-]*)?",
    re.I)
_LINK_LEAD = "\"'([{<"
_LINK_TRAIL = ".,;:!?)]}>\"'"
_LINKISH_RE = re.compile(r"://|\bwww\.", re.I)


def self_reply_link_problems(text: str) -> list[str]:
    """Exactly one whole https:// link with a real host; no other URL, bare host or email."""
    links: list[str] = []
    problems: list[str] = []
    rest: list[str] = []
    for token in text.split():
        core = token.lstrip(_LINK_LEAD).rstrip(_LINK_TRAIL)
        if _HTTPS_LINK_RE.fullmatch(core):
            links.append(core)
        elif _LINKISH_RE.search(token):
            problems.append(f"{_show(token)} is not a full https:// link: write the link alone, "
                            "with a space before and after, and nothing glued to it")
        else:
            rest.append(token)
    if any(m.group(1).lower() not in FILE_EXTENSIONS for m in HOST_RE.finditer(" ".join(rest))):
        problems.append("write the link as a full https:// URL; a bare host (or an email address) is not allowed here")
    if len(links) != 1:
        problems.append("exactly one link: the full guide, the demo page or the repo")
    return problems


def own_projects_value(value: object) -> tuple[str, ...]:
    """own_projects must be a list of non-empty strings; anything else is an error, not a silent ()."""
    if value is None:
        return ()
    if not isinstance(value, list) or not all(_clean_str(v) and v.strip() for v in value):
        raise ValueError("own_projects must be a list of non-empty strings")
    return tuple(v.strip() for v in value)


def _read_piece_text(root: pathlib.Path, name: object, field: str, problems: list[str]) -> str | None:
    path = _inside(root, name)
    if path is None:
        problems.append(f"{field}: name a file inside the piece folder")
        return None
    try:
        if not path.is_file():
            problems.append(f"{field}: {name} is missing")
            return None
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:  # PermissionError is an OSError
        problems.append(f"{field}: {name} cannot be read as UTF-8 ({e.__class__.__name__})")
        return None
    if not text.strip():
        problems.append(f"{field}: {name} is empty")
        return None
    if "\x00" in text:
        problems.append(f"{field}: {name} contains a NUL byte")
        return None
    return text


def _media_problems(root: pathlib.Path, media: object, own_projects: tuple[str, ...] = ()) -> list[str]:
    if not isinstance(media, list) or not media:
        return ["no media: an original carries at least one image, GIF or video that shows the idea, the demo or the guide"]
    problems: list[str] = []
    kinds = []
    seen: set[pathlib.Path] = set()
    for i, m in enumerate(media):
        where = f"media[{i}]"
        if not isinstance(m, dict):
            problems.append(f"{where}: needs a path")
            continue
        path = _inside(root, m.get("path"))
        if path is None:
            problems.append(f"{where}: name a file inside the piece folder")
            continue
        if path in seen:
            problems.append(f"{where}: {_show(m['path'])} is attached twice")
            continue
        seen.add(path)
        ext = path.suffix.lower().lstrip(".")
        if ext not in MEDIA_LIMITS:
            problems.append(f"{where}: {_show(path.name)} is not png, jpg, webp, gif, mp4 or mov")
            continue
        try:
            size = path.stat().st_size if path.is_file() else 0
        except OSError:
            size = 0
        if size == 0:
            problems.append(f"{where}: {_show(m['path'])} is missing, unreadable or empty")
            continue
        if size > MEDIA_LIMITS[ext]:
            problems.append(f"{where}: {_show(path.name)} is over the limit for .{ext}")
        try:
            if not _media_kind(path, ext):
                problems.append(f"{where}: {_show(path.name)} does not start with a .{ext} signature")
        except OSError as e:
            problems.append(f"{where}: {_show(m['path'])} cannot be read ({e.__class__.__name__})")
            continue
        alt = m.get("alt")
        if alt is not None and not _clean_str(alt):
            problems.append(f"{where}: alt text must be valid text")
        elif ext not in VIDEO_EXT and not (isinstance(alt, str) and alt.strip()):
            problems.append(f"{where}: an image needs alt text")
        elif isinstance(alt, str):
            problems += [f"{where} alt text: {p}" for p in pr_problems(alt, own_projects)]
        kinds.append("video" if ext in VIDEO_EXT else "image")
    if kinds.count("video") > 1 or ("video" in kinds and "image" in kinds):
        problems.append("media: the desktop composer takes up to 4 images, or one GIF or video, per post")
    if kinds.count("image") > 4:
        problems.append("media: at most 4 images per post")
    return problems


REVIEW_PASS = "PASS"
# A receipt is a real location: an https URL with a dotted host, or a T3 thread
# link. "https://...", "https:///review" and plain http are not receipts.
_HOST_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
_REVIEW_RECORD_RE = re.compile(
    rf"(?i:https)://{_HOST_LABEL}(?:\.{_HOST_LABEL})*\.[A-Za-z]{{2,}}(?::\d+)?"
    r"(?:/[^\s/]\S*|/\S*[^\s/]|[?#]\S+)"  # a resource: a path, a query or a fragment, not a bare site
    r"|(?i:t3-thread)://[A-Za-z0-9][\w%:/.-]*"
)


def piece_digest(piece_dir: pathlib.Path, spec: dict) -> str:
    """sha256 over what would be published: value, reader_gets, the media list
    (paths, order, alt text) and the bytes of the post, the self-reply and
    every media file.

    A review records this digest; any later edit to any of them changes it, so
    the review no longer covers what would be published. Call it only on a
    manifest whose shape passed (check_original does); unreadable files hash
    as missing.
    """
    h = hashlib.sha256()
    media = [m for m in spec.get("media") or [] if isinstance(m, dict)] if isinstance(spec.get("media"), list) else []
    meta = {
        "value": spec.get("value"),
        "reader_gets": spec.get("reader_gets"),
        "media": [{"path": m.get("path"), "alt": m.get("alt")} for m in media],
    }
    # surrogatepass: a lone surrogate is a reported problem elsewhere; here it
    # must hash deterministically instead of raising.
    h.update(json.dumps(meta, sort_keys=True, ensure_ascii=False).encode("utf-8", "surrogatepass") + b"\0")
    for name in [spec.get("post"), spec.get("self_reply")] + [m.get("path") for m in media]:
        path = _inside(piece_dir, name)
        h.update(str(name).encode("utf-8", "surrogatepass") + b"\0")
        try:
            if path is not None and path.is_file():
                with path.open("rb") as f:
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
        except OSError:
            h.update(b"<unreadable>")
        h.update(b"\0")
    return h.hexdigest()


def check_original(piece_dir: pathlib.Path, own_projects: tuple[str, ...] = (), ready: bool = False) -> list[str]:
    """A piece folder passes when its manifest, post, self-reply and media pass.

    piece.json: {"value": "guide|demo|idea", "reader_gets": "...", "post": "post.txt",
    "self_reply": "self-reply.txt" (optional), "media": [{"path": "...", "alt": "..."}],
    "review": {"digest": "<piece_digest>", ...} (required with ready=True)}.
    These are shape checks and the rules a pattern can catch. Whether the piece
    is worth reading on its own is the cross-provider review's call, then the
    owner's. ready=True also requires the review to cover these exact files.
    """
    spec, problems = load_piece(piece_dir)
    if spec is None:
        return problems
    if spec.get("value") not in ORIGINAL_VALUES:
        problems.append("value: say which kind of piece this is: guide, demo or idea")
    reader_gets = spec.get("reader_gets")
    if not isinstance(reader_gets, str) or len(reader_gets.strip()) < READER_GETS_MIN:
        problems.append(f"reader_gets: one sentence on what a reader can do or understand after this piece ({READER_GETS_MIN} characters or more)")
    else:
        problems += [f"reader_gets: {p}" for p in pr_problems(reader_gets, own_projects)]
    post = _read_piece_text(piece_dir, spec.get("post"), "post", problems)
    if post is not None:
        problems += [f"post: {p}" for p in check_draft(post, "original", own_projects=own_projects)]
    if spec.get("self_reply"):
        reply = _read_piece_text(piece_dir, spec.get("self_reply"), "self_reply", problems)
        if reply is not None:
            problems += [f"self_reply: {p}" for p in check_draft(reply, "self-reply")]
            problems += [f"self_reply: {p}" for p in pr_problems(reply, own_projects)]
            problems += [f"self_reply: {p}" for p in self_reply_link_problems(reply)]
    problems += _media_problems(piece_dir, spec.get("media"), own_projects)
    if ready:
        review = spec.get("review")
        review = review if isinstance(review, dict) else {}
        if review.get("verdict") != REVIEW_PASS:
            problems.append(f"review: the cross-provider review of the whole piece has not passed (verdict must be {REVIEW_PASS})")
        by, record = review.get("by"), review.get("record")
        if not (_clean_str(by) and by.strip() and _clean_str(record) and _REVIEW_RECORD_RE.fullmatch(record.strip())):
            problems.append("review: name the reviewer (by) and link the review record (record: an https:// or t3-thread:// link), so the PASS has a receipt")
        if not review.get("digest"):
            problems.append("review: no review digest; record the digest check-original prints for the reviewed piece in review.digest")
        elif review.get("digest") != piece_digest(piece_dir, spec):
            problems.append("review: the piece changed after the review (text, media, alt text, value or reader_gets); review this version again")
    return problems


def piece_schema_problems(spec: dict) -> list[str]:
    """Types and text validity of every manifest field the gates read."""
    problems: list[str] = []

    def text(key: str, required: bool) -> None:
        if key not in spec or (not required and spec[key] is None):
            if required:
                problems.append(f"{key}: required")
            return
        if not _clean_str(spec[key]):
            problems.append(f"{key}: must be non-empty valid text (no NUL, no lone surrogate)")

    text("value", True)
    text("reader_gets", True)
    text("post", True)
    text("self_reply", False)
    media = spec.get("media")
    if not isinstance(media, list):
        problems.append("media: must be a list")
    else:
        for i, m in enumerate(media):
            if not isinstance(m, dict) or not _clean_str(m.get("path")):
                problems.append(f"media[{i}]: needs a path (valid text)")
            elif "alt" in m and m["alt"] is not None and not _clean_str(m["alt"]):
                problems.append(f"media[{i}]: alt text must be valid text")
    review = spec.get("review")
    if review is not None:
        if not isinstance(review, dict):
            problems.append("review: must be an object")
        else:
            for k in ("by", "record", "verdict", "digest"):
                if k in review and review[k] is not None and not _clean_str(review[k]):
                    problems.append(f"review.{k}: must be valid text")
    return problems


def load_piece(piece_dir: pathlib.Path) -> tuple[dict | None, list[str]]:
    """The manifest as a dict whose schema passed, or None and the reasons. Never raises."""
    manifest = piece_dir / "piece.json"
    try:
        if manifest.is_symlink() or (manifest.exists() and _inside(piece_dir, "piece.json") is None):
            return None, ["piece.json must be a file inside the piece folder, not a link"]
        if not manifest.is_file():
            return None, [f"no piece.json in {_show(piece_dir)}: build the piece first (references/originals.md)"]
    except OSError as e:
        return None, [f"piece.json cannot be read ({e.__class__.__name__})"]
    try:
        spec = read_json_object(manifest, "piece.json")
    except BoundaryError as e:
        return None, [str(e)]
    schema = piece_schema_problems(spec)
    return (None, schema) if schema else (spec, [])


def original_publish_problems(piece_dir: pathlib.Path, box_text: str, attachments: int,
                              own_projects: tuple[str, ...] = ()) -> list[str]:
    """Authorize publishing an original: the piece is ready, the composer holds
    exactly its post, and the composer shows one attachment per media file."""
    problems = check_original(piece_dir, own_projects=own_projects, ready=True)
    if not isinstance(box_text, str):
        problems.append("an original needs box_text: the composer text as read back")
        return problems
    if isinstance(attachments, bool) or not isinstance(attachments, int) or attachments < 0:
        problems.append("attachments must be the number of files the composer shows (a whole number)")
        return problems
    spec, _ = load_piece(piece_dir)
    if spec is None:
        return problems
    post = _inside(piece_dir, spec.get("post"))
    try:
        text = post.read_text(encoding="utf-8") if post is not None and post.is_file() else None
    except (OSError, UnicodeDecodeError):
        text = None
    if text is None or box_text.strip() != text.strip():
        problems.append("composer text differs from the piece's post")
    media = spec.get("media") if isinstance(spec.get("media"), list) else []
    if attachments != len(media):
        problems.append(f"composer shows {attachments} attachments, the piece has {len(media)}")
    return problems


def pronoun_problems(text: str, stated: str) -> list[str]:
    """Empty when the profile states pronouns or the text does not infer any."""
    if stated and stated.strip().lower() not in {"unspecified", "unknown", "unset"}:
        return []
    if PRONOUN_RE.search(text):
        return ["pronoun inferred from a name: use the person's name or they/them unless the profile states pronouns"]
    return []


def idea_score(novelty: int, specificity: int, relevance: int) -> int:
    for v in (novelty, specificity, relevance):
        if not isinstance(v, int) or not 0 <= v <= 3:
            raise ValueError("each score is 0 to 3")
    return novelty + specificity + relevance


def checkit_title(idea_id: str) -> str:
    """Idempotency key for the /checkit child. Look up this title before dispatch."""
    return f"checkit {idea_id}"


def should_dispatch(status: str, ref: str) -> bool:
    """True only for a qualifying idea that has no task id yet."""
    return status == "running" and ref == "pending"


def canonical_url(url: str) -> str:
    u = url.strip().split("?")[0].split("#")[0].rstrip("/")
    return re.sub(r"^https?://(www\.)?(twitter\.com|x\.com)/", "https://x.com/", u, flags=re.I)


def next_idea_id(rows: list[dict]) -> str:
    nums = [int(m.group(1)) for r in rows if (m := re.fullmatch(r"I(\d+)", r.get("idea_id", "")))]
    return f"I{(max(nums) + 1) if nums else 1:04d}"


def outcome_answered(previous: str, seen_now: bool, unchecked: bool, covered: bool = True) -> str:
    """A recorded yes is permanent. An unchecked or uncovered row never becomes no."""
    if previous == "yes" or seen_now:
        return "yes"
    if unchecked:
        return "unknown"
    if not covered:
        return previous if previous == "no" else "unknown"
    return "no"


def within_window(replied_at: str, now: dt.datetime, days: int = 7) -> bool:
    try:
        t = dt.datetime.fromisoformat(replied_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.timezone.utc)
    return (now - t) < dt.timedelta(days=days)


def fold(old: dict, new: dict) -> None:
    """Yes wins for answered and follows. Other fields fill gaps only."""
    for k, v in new.items():
        if k in YES_WINS and v == "yes":
            old[k] = "yes"
        elif v and not old.get(k):
            old[k] = v


def merge_new(existing: list[dict], fresh: list[dict]) -> tuple[list[dict], int]:
    by_id: dict[str, dict] = {}
    for r in existing:
        old = by_id.get(r["reply_id"])
        if old is None:
            by_id[r["reply_id"]] = r
        else:
            fold(old, r)
    added = 0
    for r in fresh:
        old = by_id.get(r["reply_id"])
        if old is None:
            by_id[r["reply_id"]] = dict(r)
            added += 1
        else:
            fold(old, r)
    rows = sorted(by_id.values(), key=lambda r: r.get("replied_at", ""))
    return rows, added


def classify_replies(posts: list[dict], me_id: str, me_handle: str) -> tuple[list[dict], list[str]]:
    """Split observed posts into third-party reply rows and unresolved parent ids.

    A missing parent is reported, never dropped and never recorded as a reply.
    A reply to this account is not a relationship row.
    """
    rows, unresolved = [], []
    for t in posts:
        parent = t.get("parent")
        parent_id = t.get("in_reply_to") or (parent or {}).get("id")
        if not parent_id:
            continue
        if not parent or not parent.get("author_id"):
            unresolved.append(t["id"])
            continue
        if parent["author_id"] == me_id:
            continue
        author = parent.get("author") or ""
        text = t.get("text") or ""
        rows.append({
            "reply_id": t["id"],
            "reply_url": f"https://x.com/{me_handle}/status/{t['id']}",
            "replied_at": t.get("created_at", ""),
            "author": author,
            "author_id": parent["author_id"],
            "parent_id": parent_id,
            "parent_url": f"https://x.com/{author}/status/{parent_id}" if author else "",
            "parent_replies_at_sync": str(parent.get("reply_count", "")),
            "reply_chars": str(len(text)),
            "lang": t.get("lang", ""),
        })
    return rows, unresolved


def author_summary(rows: list[dict]) -> list[dict]:
    """Per-author counts. A failed follow check stays unknown; it is not a no.

    yes wins across that author's rows. unknown wins over no, because a missed
    check must not be reported as "does not follow".
    """
    out: dict[str, dict] = {}
    seen: dict[str, set[str]] = {}
    for r in rows:
        a = out.setdefault(r["author"], {
            "author": r["author"], "replies": 0, "last_reply": "", "answered": 0,
        })
        seen.setdefault(r["author"], set()).add(r.get("author_follows") or "unknown")
        a["replies"] += 1
        a["last_reply"] = max(a["last_reply"], r.get("replied_at", ""))
        a["answered"] += r.get("author_answered") == "yes"
    for author, a in out.items():
        flags = seen[author]
        if "yes" in flags:
            a["follows"] = "yes"
        elif "no" in flags and flags <= {"no"}:
            a["follows"] = "no"
        else:
            a["follows"] = "unknown"
    return sorted(out.values(), key=lambda a: (-a["replies"], a["author"]))


def slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")


def dossier_read(text: str) -> str:
    m = re.search(r'^dossier_read:\s*"?(\d{4}-\d{2}-\d{2})', text[:3000], re.M)
    return m.group(1) if m else ""


def needs_full_read(read_on: str, today: dt.date, stale_days: int = STALE_DAYS) -> bool:
    if not read_on:
        return True
    return (today - dt.date.fromisoformat(read_on)).days >= stale_days


def is_dormant(last_reply: str, today: dt.date, days: int = DORMANT_DAYS) -> bool:
    if not last_reply:
        return False
    day = last_reply[:10]
    try:
        return (today - dt.date.fromisoformat(day)).days >= days
    except ValueError:
        return False


def _approval_text(answer: str) -> str:
    """Lowercase, treat a comma as a separator, collapse whitespace.

    No other character is removed. A mark stays on its token, so
    ``publish D1?``, ``publish D1!``, and ``D1.`` fail as one rule.
    """
    s = answer.strip().lower().replace(",", " ")
    return " ".join(s.split())


def approved_drafts(answer: str, draft_ids: list[str]) -> list[str] | None:
    """Ids the owner approved, or None when the answer approves nothing.

    A token is a known draft id (``d`` plus digits) or one allowlisted word.
    Anything else approves nothing. A bare naming approves those ids:
    ``D1``, ``D1 and D3``, ``D1 y D3``, ``publish D1``, ``publica D1``,
    ``approve D1``, ``yes D1``. The exact phrases ``all``, ``all replies``,
    ``all of them``, and ``publish all`` approve every id. A refusal, a
    hedge, a comment, or a token that still carries a mark does not.
    """
    s = _approval_text(answer)
    if not s:
        return None
    if s in _APPROVAL_ALL:
        return list(draft_ids)
    known = {i.lower(): i for i in draft_ids}
    picked: list[str] = []
    seen: set[str] = set()
    for token in s.split():
        if re.fullmatch(r"d\d+", token):
            if token not in known:
                return None
            if token not in seen:
                seen.add(token)
                picked.append(known[token])
        elif token not in _APPROVAL_WORDS:
            return None
    return picked or None


def snowflake_datetime(status_id: str) -> dt.datetime:
    ms = (int(status_id) >> 22) + TWITTER_EPOCH_MS
    return dt.datetime.fromtimestamp(ms / 1000, tz=dt.timezone.utc)


def _digits(text: str) -> str:
    m = re.search(r"\d[\d,]*", text.replace("\xa0", " "))
    return m.group(0).replace(",", "") if m else ""


class _Region:
    """Live HTML versus raw text and SVG geometry.

    ``foreignObject`` is HTML inside SVG, so a post there still counts.
    A ``<path>`` does not, and an unclosed one must not swallow the article.
    """

    def __init__(self) -> None:
        self.raw: list[str] = []
        self.svg: list[str] = []
        self.foreign: list[str] = []

    def skipping(self) -> bool:
        if self.raw:
            return True
        return bool(self.svg) and not self.foreign

    def start(self, tag: str) -> bool:
        if self.raw:
            if tag in _RAW_TAGS:
                self.raw.append(tag)
            return True
        if tag in _RAW_TAGS:
            self.raw.append(tag)
            return True
        if tag == "foreignobject" and self.svg:
            self.foreign.append(tag)
            return True
        if self.svg and not self.foreign:
            if tag in _SVG_TAGS:
                self.svg.append(tag)
            return True
        if tag in _SVG_TAGS:
            self.svg.append(tag)
            return True
        return False

    def end(self, tag: str) -> bool:
        if self.raw:
            if tag == self.raw[-1]:
                self.raw.pop()
            return True
        if self.foreign and tag == "foreignobject":
            self.foreign.pop()
            return True
        if self.svg and not self.foreign:
            if tag == self.svg[-1]:
                self.svg.pop()
            return True
        return False


class _ArticleParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.articles: list[dict] = []
        self._depth = 0
        self._region = _Region()
        self._art_depth: int | None = None
        self._cur: dict | None = None
        self._cap: dict | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        if not self._region.skipping() and tag_l in _RAW_TAGS | _SVG_TAGS and self._cap is not None:
            self._cap["buf"].append(" ")
        if self._region.start(tag_l):
            return
        self._depth += 1
        self._on_open(tag, attrs)
        # HTMLParser does not emit an end tag for <br> or <img>. Leaving the
        # depth raised makes the article's own end tag miss _art_depth, so a
        # rendered post is dropped and the fail-loud check never sees it.
        if tag_l in _VOID_TAGS:
            # A <br> or <img> is a break in the post text, not a missing end tag.
            if self._cap is not None:
                self._cap["buf"].append(" ")
            self.handle_endtag(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in _VOID_TAGS:
            self.handle_starttag(tag, attrs)
            return
        super().handle_startendtag(tag, attrs)

    def _on_open(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ad = {k.lower(): (v or "") for k, v in attrs}
        if tag == "article" and self._cur is None:
            self._cur = {
                "status_id": "", "author": "", "text": "", "lang": "",
                "quoted_href": "", "reply_count": "", "retweet_count": "",
                "like_count": "", "views": "", "created_at": "",
            }
            self._art_depth = self._depth
        if self._cur is None:
            return
        href = ad.get("href", "")
        if tag == "a" and href:
            analytics = href.rstrip("/").endswith("/analytics")
            m = STATUS_RE.search(href.split("?")[0])
            if analytics and m:
                self._cap = {"kind": "views", "end": self._depth, "buf": []}
            elif m and not self._cur["status_id"]:
                self._cur["author"] = m.group(1)
                self._cur["status_id"] = m.group(2)
                self._cur["created_at"] = snowflake_datetime(m.group(2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        quoted = ad.get("data-href", "")
        if quoted and STATUS_RE.search(quoted):
            self._cur["quoted_href"] = quoted
        action = ad.get("data-engagement-action", "")
        if action in {"reply", "retweet", "like"}:
            self._cap = {"kind": action, "end": self._depth, "buf": []}
        if tag == "div" and ad.get("lang") and not self._cap:
            self._cur["lang"] = self._cur["lang"] or ad["lang"]
            self._cap = {"kind": "lang", "end": self._depth, "buf": []}

    def handle_endtag(self, tag: str) -> None:
        if self._region.end(tag.lower()):
            return
        if self._cap and self._depth == self._cap["end"] and self._cur is not None:
            text = " ".join("".join(self._cap["buf"]).split())
            kind = self._cap["kind"]
            if kind == "lang" and not self._cur["text"]:
                self._cur["text"] = text
            elif kind == "views":
                self._cur["views"] = _digits(text)
            elif kind in {"reply", "retweet", "like"}:
                self._cur[f"{kind}_count"] = _digits(text)
            self._cap = None
        if tag == "article" and self._cur is not None and self._depth == self._art_depth:
            self.articles.append(self._cur)
            self._cur = None
            self._art_depth = None
            self._cap = None
        self._depth = max(0, self._depth - 1)

    def handle_data(self, data: str) -> None:
        if self._region.skipping():
            return
        if self._cap is not None:
            self._cap["buf"].append(data)

    def flush_open(self) -> None:
        """Keep an article that never closed.

        A missing ``</article>`` used to drop a post that had already shown
        its status link, and the page then looked like an empty search.
        """
        if self._cap and self._cur is not None:
            text = " ".join("".join(self._cap["buf"]).split())
            kind = self._cap["kind"]
            if kind == "lang" and not self._cur["text"]:
                self._cur["text"] = text
            elif kind == "views":
                self._cur["views"] = _digits(text)
            elif kind in {"reply", "retweet", "like"}:
                self._cur[f"{kind}_count"] = _digits(text)
            self._cap = None
        if self._cur is not None:
            self.articles.append(self._cur)
            self._cur = None
            self._art_depth = None


def parse_articles(html: str) -> dict:
    """Posts from a rendered X page.

    Raises ParseError when article elements are present and none contain a
    status link. A painted timeline that yields zero posts is a broken parser,
    not an empty search. An article that never closes is kept, then judged
    by the same rule. Markup inside script, style, textarea, title, template,
    or a comment is not a rendered post. SVG geometry is not either.
    HTML inside ``foreignObject`` is.
    """
    parser = _ArticleParser()
    parser.feed(html)
    parser.close()
    parser.flush_open()
    parsed = [a for a in parser.articles if a.get("status_id")]
    if parser.articles and not parsed:
        raise ParseError(
            f"posts rendered ({len(parser.articles)} article elements) but none parsed"
        )
    return {"articles": len(parser.articles), "parsed": parsed, "unparsed": len(parser.articles) - len(parsed)}


class _MenuParser(HTMLParser):
    """The account menu is a real element, not a substring or a comment.

    An article is a post, so it is never the menu, and neither is an element
    that contains an article. The label is the exact string ``Account menu``
    (one space). Only that element's own end tag closes it. Raw text,
    templates, comments, and SVG geometry are not the menu. HTML inside
    ``foreignObject`` is.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._depth = 0
        self._region = _Region()
        self._menu_depth: int | None = None
        self._menu_tag: str | None = None
        self._parts: list[str] = []
        self._spoiled = False
        self.closed = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        if self._region.start(tag_l):
            return
        self._depth += 1
        if self._menu_depth is not None and tag_l == "article":
            self._spoiled = True
            self._parts = []
        elif self._menu_depth is None and not self.closed and tag_l != "article":
            ad = {k.lower(): (v or "") for k, v in attrs}
            # Ends may be padded. Internal spaces are the label, so
            # "Account  menu" is not the account menu.
            if (ad.get("aria-label") or "").strip() == "Account menu":
                self._menu_depth = self._depth
                self._menu_tag = tag_l
                self._parts = []
                self._spoiled = False
        if tag_l in _VOID_TAGS:
            self.handle_endtag(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in _VOID_TAGS:
            self.handle_starttag(tag, attrs)
            return
        super().handle_startendtag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if self._region.end(tag_l):
            return
        if (
            self._menu_depth is not None
            and self._depth == self._menu_depth
            and tag_l == self._menu_tag
        ):
            text = "".join(self._parts).strip()
            if text and not self._spoiled:
                self._parts = [text]
                self.closed = True
            else:
                self._parts = []
            self._menu_depth = None
            self._menu_tag = None
            self._spoiled = False
        self._depth = max(0, self._depth - 1)

    def handle_data(self, data: str) -> None:
        if self._region.skipping() or self._menu_depth is None or self._spoiled:
            return
        self._parts.append(data)


def signed_in_handle(fragment: str) -> str:
    """Handle inside the account-menu element.

    A handle in the timeline is not the signed-in account. ``data-aria-label``,
    an article, an HTML comment, raw text, a template, and SVG geometry are
    not the menu. The label is exactly ``Account menu``. A different end tag
    does not close the menu. No menu, or a menu that does not close, means
    the account is unknown.

    This is a reader. It does not authorize a click. ``preclick_gate`` does,
    and it does not call this function.
    """
    parser = _MenuParser()
    parser.feed(fragment)
    parser.close()
    if not parser.closed:
        return ""
    found = HANDLE_RE.search("".join(parser._parts))
    return found.group(1) if found else ""


def profile_signals(html: str) -> dict:
    """Best-effort reads. ``signed_in`` here is not ``account_verified``."""
    return {
        "follows_you": "Follows you" in html,
        "has_following_link": bool(re.search(r'href="[^"]*/following(?:["/?])', html)),
        "has_verified_followers_link": "/verified_followers" in html,
        "signed_in": signed_in_handle(html),
    }


def normalize_handle(value: str) -> str:
    return value.strip().lstrip("@").lower()


def preclick_gate(
    signed_in: str,
    expected_handle: str,
    parent_id: str,
    prior_parent_ids: set[str],
    approved_text: str,
    box_text: str,
    *,
    owner_answer: str,
    draft_id: str,
    draft_ids: list[str],
    account_verified: bool,
) -> list[str]:
    """Authorize a click from an exact approval and a verified account.

    ``owner_answer`` must match the approval grammar for ``draft_id``.
    ``account_verified`` must be True, and ``signed_in`` must be the account.
    This function does not read page HTML. ``signed_in_handle`` and
    ``parse_articles`` are readers. A handle either one returns does not
    satisfy ``account_verified``.
    """
    problems = []
    if account_verified is not True:
        problems.append("signed-in account is not verified")
    if normalize_handle(signed_in) != normalize_handle(expected_handle) or not normalize_handle(signed_in):
        problems.append(f"signed-in account is @{normalize_handle(signed_in) or '?'}, expected @{normalize_handle(expected_handle)}")
    approved = approved_drafts(owner_answer, list(draft_ids))
    if approved is None or draft_id not in approved:
        problems.append("owner answer does not approve this draft")
    if parent_id and parent_id in prior_parent_ids:
        problems.append(f"duplicate reply: this account already replied to {parent_id}")
    if box_text != approved_text:
        problems.append("reply box text differs from the approved text")
    return problems


def verify_live(expected_handle: str, expected_text: str, expected_parent: str, live: dict) -> list[str]:
    """The live post must be this account, the approved parent, and the approved text.

    This checks a post that is already live. It does not authorize the click
    and it does not parse HTML. The click gate is ``preclick_gate``.
    """
    problems = []
    if normalize_handle(live.get("author", "")) != normalize_handle(expected_handle):
        problems.append("live author is not the account")
    if (live.get("parent_id") or "") != (expected_parent or ""):
        problems.append("live post is not a reply to the approved parent")
    if live.get("text", "") != expected_text:
        problems.append("live text differs from the approved text")
    return problems


def original_cap_reached(original_days: list[str], day: str, cap: int = 1) -> bool:
    return sum(1 for d in original_days if d == day) >= cap


def read_csv(path: pathlib.Path, fields: list[str]) -> list[dict]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open(newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != fields:
            sys.exit(f"{path.name}: header is {reader.fieldnames}, expected {fields}")
        rows = list(reader)
    for n, r in enumerate(rows, start=2):
        if None in r:
            sys.exit(f"{path.name}: line {n} has more cells than the header")
        if any(v is None for v in r.values()):
            sys.exit(f"{path.name}: line {n} has fewer cells than the header")
    return rows


@contextlib.contextmanager
def ledger_lock(path: pathlib.Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:16]
    with open(pathlib.Path(tempfile.gettempdir()) / f"x-growth-{key}.lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def write_csv(path: pathlib.Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    with open(fd, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows({k: r.get(k, "") for k in fields} for r in rows)
    pathlib.Path(tmp).replace(path)


def idea_add(
    path: pathlib.Path, *, source_url: str, author: str, idea: str,
    novelty: int, specificity: int, relevance: int, target: str, note: str = "",
    threshold: int = CHECKIT_THRESHOLD, today: dt.date | None = None,
) -> dict:
    score = idea_score(novelty, specificity, relevance)
    with ledger_lock(path):
        rows = read_csv(path, IDEA_FIELDS)
        src = canonical_url(source_url)
        norm = " ".join(idea.lower().split())
        dup = next((r for r in rows if " ".join(r["idea"].lower().split()) == norm), None)
        if dup:
            sys.exit(f"duplicate idea (already {dup['idea_id']}, status {dup['status']})")
        idea_id = next_idea_id(rows)
        qualifies = score >= threshold
        row = {
            "added": (today or dt.date.today()).isoformat(),
            "idea_id": idea_id,
            "source_url": src,
            "author": author.lstrip("@"),
            "idea": idea,
            "novelty": novelty,
            "specificity": specificity,
            "relevance": relevance,
            "score": score,
            "target": target,
            "status": "running" if qualifies else "queued",
            "checkit_ref": "pending" if qualifies else "",
            "note": note,
        }
        rows.append(row)
        write_csv(path, IDEA_FIELDS, rows)
    return {
        "idea_id": idea_id,
        "score": score,
        "run_checkit": qualifies,
        "status": row["status"],
        "dispatch_title": checkit_title(idea_id) if qualifies else "",
    }


def idea_set(path: pathlib.Path, idea_id: str, status: str, ref: str = "", note: str = "") -> dict:
    if status not in IDEA_STATUSES:
        sys.exit(f"status must be one of {sorted(IDEA_STATUSES)}")
    with ledger_lock(path):
        rows = read_csv(path, IDEA_FIELDS)
        hit = [r for r in rows if r["idea_id"] == idea_id]
        if not hit:
            sys.exit(f"no idea {idea_id}")
        cur = hit[0]
        if status == cur["status"] == "running" and cur["checkit_ref"] == "pending" and ref:
            cur["checkit_ref"] = ref
            if note:
                cur["note"] = note
            write_csv(path, IDEA_FIELDS, rows)
            return dict(cur)
        if status not in IDEA_TRANSITIONS[cur["status"]]:
            allowed = sorted(IDEA_TRANSITIONS[cur["status"]]) or ["none"]
            sys.exit(f"{idea_id} is {cur['status']}; allowed next: {allowed}")
        if status == "dismissed" and not note:
            sys.exit("a dismissal needs --note with the reason")
        cur["status"] = status
        if ref:
            cur["checkit_ref"] = ref
        if note:
            cur["note"] = note
        write_csv(path, IDEA_FIELDS, rows)
        return dict(cur)


def find_person_page(person_dir: pathlib.Path, handle: str) -> pathlib.Path | None:
    if not person_dir.exists():
        return None
    pat = re.compile(rf'^x_handle:\s*"?@?{re.escape(handle)}"?\s*$', re.I | re.M)
    for p in person_dir.glob("*.md"):
        if pat.search(p.read_text(errors="ignore")[:3000]):
            return p
    return None


def person_page_status(person_dir: pathlib.Path, handle: str, today: dt.date, stale_days: int) -> dict:
    h = handle.lstrip("@")
    page = find_person_page(person_dir, h)
    read_on = dossier_read(page.read_text(errors="ignore")) if page else ""
    return {
        "handle": h,
        "page": str(page) if page else "",
        "dossier_read": read_on,
        "needs_full_read": page is None or needs_full_read(read_on, today, stale_days),
    }


def apply_outcomes(rows: list[dict], obs: dict, now: dt.datetime) -> list[dict]:
    """Fold one outcome observation. Failed checks stay unknown, never no."""
    answered = set(obs.get("answered_ids") or [])
    unchecked = set(obs.get("unchecked_ids") or [])
    followers = set(obs.get("follower_ids") or [])
    complete = bool(obs.get("followers_complete"))
    metrics = obs.get("metrics") or {}
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    for r in rows:
        m = metrics.get(r["reply_id"]) or {}
        if m:
            if "impressions" in m:
                r["impressions"] = str(m["impressions"])
            if "likes" in m:
                r["likes"] = str(m["likes"])
        r["author_answered"] = outcome_answered(
            r.get("author_answered", ""),
            r["reply_id"] in answered,
            r["reply_id"] in unchecked,
            within_window(r.get("replied_at", ""), now),
        )
        if r.get("author_id") in followers:
            r["author_follows"] = "yes"
        elif complete:
            r["author_follows"] = "no"
        else:
            r["author_follows"] = "unknown"
        r["outcomes_at"] = stamp
    return rows


def erasure_plan(
    *, handle: str, slug_name: str, user_id: str, person_dir: str, dossier_dir: str,
    interactions: str, ideas: str, digests: str, extra_names: list[str] | None = None,
    domains: list[str] | None = None,
) -> dict:
    """Locations an erasure must cover. This function deletes nothing."""
    h = handle.lstrip("@")
    identifiers = [h, f"@{h}", user_id, slug_name, *(extra_names or []), *(domains or [])]
    return {
        "delete_paths": [f"{person_dir}/{slug_name}.md", f"{dossier_dir}/{h.lower()}/"],
        "drop_rows": interactions,
        "redact_author_to": {"ledger": ideas, "digests": digests, "token": REMOVED},
        "unlink": "every link to the person page",
        "never_link": ["crm", "persona", "finance", "health"],
        "identifiers": [i for i in identifiers if i],
        "scan": "fixed-string scan of file contents and of file names; both must find nothing",
        "history": "git history stays until the owner decides to rewrite the shared branch",
        "public_posts": "posts on X stay; the ledger stops tying them to the person",
    }


def load_parameters(path: pathlib.Path) -> dict:
    data = json.loads(path.read_text())
    if "handle" not in data:
        sys.exit("parameter file needs handle")
    root = pathlib.Path(data.get("root") or path.parent)
    if not root.is_absolute():
        root = (path.parent / root).resolve()
    data["root"] = str(root)
    for key in ("interactions", "ideas", "person_dir", "dossier_dir"):
        if key not in data:
            sys.exit(f"parameter file needs {key}")
        p = pathlib.Path(data[key])
        data[key] = str(p if p.is_absolute() else root / p)
    data["stale_days"] = int(data.get("stale_days", STALE_DAYS))
    data["checkit_threshold"] = int(data.get("checkit_threshold", CHECKIT_THRESHOLD))
    return data


def _read_text(value: str | None, file: str | None, name: str) -> str:
    if file:
        return (sys.stdin.read() if file == "-" else pathlib.Path(file).read_text()).strip()
    if value is None:
        sys.exit(f"give --{name} or --{name}-file")
    return value


def _print(payload: dict) -> None:
    # Safety net: a lone surrogate from an undecodable name must never crash the
    # output or emit invalid UTF-8; it is written as its \\uXXXX escape.
    text = json.dumps(payload, ensure_ascii=False)
    sys.stdout.write(text.encode("utf-8", "backslashreplace").decode("utf-8") + "\n")


def _own_projects(config: str | None) -> tuple[str, ...]:
    if config is None:
        return ()
    try:
        data = read_json_object(config, f"parameter file {config}")
    except BoundaryError as e:
        sys.exit(str(e))
    try:
        return own_projects_value(data.get("own_projects"))
    except ValueError as e:
        sys.exit(f"parameter file: {e}")


def _cmd_check_draft(args: argparse.Namespace) -> None:
    try:
        text = read_text_input(args.file)
    except BoundaryError as e:
        _print({"ok": False, "problems": [str(e)]})
        sys.exit(1)
    if draft_text_problems(text):
        _print({"ok": False, "problems": draft_text_problems(text)})
        sys.exit(1)
    problems = check_draft(text, args.kind, pronouns=args.pronouns, own_projects=_own_projects(args.config))
    _print({"ok": not problems, "problems": problems})
    sys.exit(1 if problems else 0)


def _cmd_check_original(args: argparse.Namespace) -> None:
    if not args.piece.strip():
        _print({"ok": False, "problems": ["give the piece folder: an empty path is not a piece"], "digest": ""})
        sys.exit(1)
    piece = pathlib.Path(args.piece)
    problems = check_original(piece, own_projects=_own_projects(args.config), ready=args.ready)
    spec, _ = load_piece(piece)
    digest = piece_digest(piece, spec) if spec is not None else ""
    _print({"ok": not problems, "problems": problems, "digest": digest})
    sys.exit(1 if problems else 0)


def _cmd_idea_add(args: argparse.Namespace) -> None:
    cfg = load_parameters(pathlib.Path(args.config))
    idea = _read_text(args.idea, args.idea_file, "idea")
    _print(idea_add(
        pathlib.Path(cfg["ideas"]), source_url=args.source_url, author=args.author, idea=idea,
        novelty=args.novelty, specificity=args.specificity, relevance=args.relevance,
        target=args.target, note=args.note, threshold=cfg["checkit_threshold"],
    ))


def _cmd_idea_set(args: argparse.Namespace) -> None:
    cfg = load_parameters(pathlib.Path(args.config))
    _print(idea_set(pathlib.Path(cfg["ideas"]), args.idea_id, args.status, args.ref, args.note))


def _cmd_person_page(args: argparse.Namespace) -> None:
    cfg = load_parameters(pathlib.Path(args.config))
    _print(person_page_status(
        pathlib.Path(cfg["person_dir"]), args.handle, dt.date.today(), cfg["stale_days"],
    ))


def _cmd_authors(args: argparse.Namespace) -> None:
    cfg = load_parameters(pathlib.Path(args.config))
    rows = read_csv(pathlib.Path(cfg["interactions"]), INTERACTION_FIELDS)
    today = dt.date.today()
    out = []
    for a in author_summary(rows):
        status = person_page_status(pathlib.Path(cfg["person_dir"]), a["author"], today, cfg["stale_days"])
        a.update(status)
        a["dormant"] = is_dormant(a["last_reply"], today, int(cfg.get("dormant_days", DORMANT_DAYS)))
        out.append(a)
    print(json.dumps(out, ensure_ascii=False, indent=1))


def _cmd_record(args: argparse.Namespace) -> None:
    cfg = load_parameters(pathlib.Path(args.config))
    fresh = json.loads(pathlib.Path(args.file).read_text())
    path = pathlib.Path(cfg["interactions"])
    with ledger_lock(path):
        rows, added = merge_new(read_csv(path, INTERACTION_FIELDS), fresh)
        write_csv(path, INTERACTION_FIELDS, rows)
    _print({"added": added, "total": len(rows)})


def _cmd_outcomes(args: argparse.Namespace) -> None:
    cfg = load_parameters(pathlib.Path(args.config))
    obs = json.loads(pathlib.Path(args.file).read_text())
    now = dt.datetime.fromisoformat(obs["now"].replace("Z", "+00:00")) if obs.get("now") else dt.datetime.now(dt.timezone.utc)
    path = pathlib.Path(cfg["interactions"])
    with ledger_lock(path):
        rows = apply_outcomes(read_csv(path, INTERACTION_FIELDS), obs, now)
        write_csv(path, INTERACTION_FIELDS, rows)
    _print({
        "rows": len(rows),
        "answered": sum(r["author_answered"] == "yes" for r in rows),
        "unknown": sum(r["author_answered"] == "unknown" for r in rows),
    })


def _cmd_parse(args: argparse.Namespace) -> None:
    html = pathlib.Path(args.file).read_text()
    try:
        _print(parse_articles(html))
    except ParseError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)


def validate_expected(e: dict) -> tuple[dict, list[str]]:
    """The expected file's fields, typed and normalized, or the problems.

    One normalized parent id serves both the duplicate check and the choice
    between the reply gate and the original gate.
    """
    problems: list[str] = []
    out: dict = {}

    def text(key: str, required: bool, default: str | None = "") -> None:
        v = e.get(key)
        if v is None:
            if required:
                problems.append(f"expected file {key}: required")
            out[key] = default
        elif not isinstance(v, str) or (v and not _clean_str(v)):
            problems.append(f"expected file {key}: must be valid text")
            out[key] = default
        else:
            out[key] = v

    text("handle", True)
    text("text", True)
    for key in ("handle", "text"):
        if isinstance(out.get(key), str) and not out[key].strip():
            problems.append(f"expected file {key}: required (not blank)")
    text("signed_in", False)
    text("owner_answer", False)
    text("draft_id", False)
    if isinstance(out.get("draft_id"), str) and out["draft_id"] and not out["draft_id"].strip():
        problems.append("expected file draft_id: not blank")
    text("box_text", False, None)
    text("piece", False, None)
    if "piece" in e and e["piece"] is not None and not (isinstance(out.get("piece"), str) and out["piece"].strip()):
        if not any(p.startswith("expected file piece") for p in problems):
            problems.append("expected file piece: a piece folder path (not blank)")
    parent = e.get("parent_id")
    if parent is None or parent == "":
        out["parent_id"] = ""
    elif isinstance(parent, str) and _ascii_id(parent) is not None:
        out["parent_id"] = _ascii_id(parent)
    else:
        problems.append("expected file parent_id: a post id (ASCII digits) for a reply, or empty for an original")
        out["parent_id"] = ""
    if out["parent_id"] and e.get("piece") is not None:
        problems.append("expected file piece: a reply carries no piece (only an original publishes a piece)")
    prior = e.get("prior_parent_ids")
    out["prior_parent_ids"] = set()
    if prior is not None:
        if not isinstance(prior, list) or not all(isinstance(x, str) and _ascii_id(x) is not None for x in prior):
            problems.append("expected file prior_parent_ids: a list of post ids (ASCII digits)")
        else:
            out["prior_parent_ids"] = {_ascii_id(x) for x in prior}
    ids = e.get("draft_ids")
    if ids is None:
        out["draft_ids"] = []
    elif not isinstance(ids, list) or not all(_clean_str(x) and x.strip() for x in ids):
        problems.append("expected file draft_ids: a list of draft ids (valid text)")
        out["draft_ids"] = []
    else:
        out["draft_ids"] = ids
    out["account_verified"] = e.get("account_verified") is True
    att = e.get("attachments")
    if att is not None and (isinstance(att, bool) or not isinstance(att, int) or att < 0):
        problems.append("expected file attachments: a whole number of files")
    out["attachments"] = att
    try:
        out["own_projects"] = own_projects_value(e.get("own_projects"))
    except ValueError as err:
        problems.append(f"expected file {err}")
        out["own_projects"] = ()
    return out, problems


def validate_live(live: dict) -> tuple[dict, list[str]]:
    """The live observation's fields, typed and normalized, or the problems."""
    problems: list[str] = []
    out: dict = {}
    for key in ("author", "text"):
        v = live.get(key)
        if not isinstance(v, str) or (v and not _clean_str(v)):
            problems.append(f"live file {key}: must be text (a missing field is a failed check)")
            out[key] = None
        else:
            out[key] = v
    parent = live.get("parent_id")
    if parent is None or parent == "":
        out["parent_id"] = ""
    elif isinstance(parent, str) and _ascii_id(parent) is not None:
        out["parent_id"] = _ascii_id(parent)
    else:
        problems.append("live file parent_id: a post id (ASCII digits) or empty")
        out["parent_id"] = None
    return out, problems


def _cmd_verify(args: argparse.Namespace) -> None:
    def fail(problems: list[str]) -> None:
        _print({"ok": False, "problems": problems})
        sys.exit(1)

    try:
        raw = read_json_object(args.expected, "expected file")
        # A supplied live file is checked even when the object is empty: `{}`
        # is a miss. Omit the live argument only for the pre-click gate.
        raw_live = read_json_object(args.live, "live file") if args.live is not None else None
    except BoundaryError as e:
        fail([str(e)])
    expected, problems = validate_expected(raw)
    live = None
    if raw_live is not None:
        live, live_problems = validate_live(raw_live)
        problems += live_problems
    if problems:
        fail(problems)
    problems = preclick_gate(
        expected["signed_in"],
        expected["handle"],
        expected["parent_id"],
        expected["prior_parent_ids"],
        expected["text"],
        expected["box_text"] if expected["box_text"] is not None else expected["text"],
        owner_answer=expected["owner_answer"],
        draft_id=expected["draft_id"],
        draft_ids=expected["draft_ids"],
        account_verified=expected["account_verified"],
    )
    if not expected["parent_id"]:
        # An original. The reply gate above cannot see a piece, so it cannot
        # authorize one: the piece must be ready, and the composer, read back
        # explicitly, must hold its post and one attachment per media file.
        if not expected["piece"]:
            problems.append("an original needs piece: the piece folder it publishes")
        else:
            problems.extend(original_publish_problems(pathlib.Path(expected["piece"]), expected["box_text"],
                                                      expected["attachments"], expected["own_projects"]))
    if live is not None:
        problems.extend(verify_live(expected["handle"], expected["text"], expected["parent_id"], live))
    _print({"ok": not problems, "problems": problems})
    sys.exit(1 if problems else 0)


def _cmd_erasure(args: argparse.Namespace) -> None:
    cfg = load_parameters(pathlib.Path(args.config)) if args.config else {}
    _print(erasure_plan(
        handle=args.handle,
        slug_name=args.slug,
        user_id=args.user_id,
        person_dir=cfg.get("person_dir", "person"),
        dossier_dir=cfg.get("dossier_dir", "dossiers"),
        interactions=cfg.get("interactions", "interactions.csv"),
        ideas=cfg.get("ideas", "ideas.csv"),
        digests=cfg.get("digests", "digests"),
    ))


def _cmd_judge(args: argparse.Namespace) -> None:
    data = json.loads(pathlib.Path(args.file).read_text())
    try:
        judge_envelope(data, allow_partial=args.allow_partial)
    except IncompleteResponse as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    _print({"ok": True})


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check-draft")
    c.add_argument("--kind", choices=["reply", "original", "self-reply"], required=True)
    c.add_argument("--pronouns", default=None, help="pass unset to flag inferred he/she")
    c.add_argument("--config", default=None, help="parameter file; its own_projects make 'in <project> 1.2.3' release news")
    c.add_argument("file", nargs="?", default="-")
    c.set_defaults(fn=_cmd_check_draft)

    o2 = sub.add_parser("check-original")
    o2.add_argument("piece", help="piece folder holding piece.json, the post, the self-reply and the media")
    o2.add_argument("--config", default=None, help="parameter file (own_projects)")
    o2.add_argument("--ready", action="store_true", help="also require review.digest to match these exact files")
    o2.set_defaults(fn=_cmd_check_original)

    i = sub.add_parser("idea-add")
    i.add_argument("--config", required=True)
    i.add_argument("--source-url", required=True)
    i.add_argument("--author", required=True)
    i.add_argument("--idea")
    i.add_argument("--idea-file")
    i.add_argument("--novelty", type=int, required=True)
    i.add_argument("--specificity", type=int, required=True)
    i.add_argument("--relevance", type=int, required=True)
    i.add_argument("--target", required=True)
    i.add_argument("--note", default="")
    i.set_defaults(fn=_cmd_idea_add)

    s = sub.add_parser("idea-set")
    s.add_argument("--config", required=True)
    s.add_argument("idea_id")
    s.add_argument("status")
    s.add_argument("--ref", default="")
    s.add_argument("--note", default="")
    s.set_defaults(fn=_cmd_idea_set)

    p = sub.add_parser("person-page")
    p.add_argument("--config", required=True)
    p.add_argument("handle")
    p.set_defaults(fn=_cmd_person_page)

    a = sub.add_parser("authors")
    a.add_argument("--config", required=True)
    a.set_defaults(fn=_cmd_authors)

    r = sub.add_parser("record-replies")
    r.add_argument("--config", required=True)
    r.add_argument("file")
    r.set_defaults(fn=_cmd_record)

    o = sub.add_parser("apply-outcomes")
    o.add_argument("--config", required=True)
    o.add_argument("file")
    o.set_defaults(fn=_cmd_outcomes)

    h = sub.add_parser("parse-html")
    h.add_argument("file")
    h.set_defaults(fn=_cmd_parse)

    v = sub.add_parser("verify-publish")
    v.add_argument("expected")
    v.add_argument("live", nargs="?", default=None)
    v.set_defaults(fn=_cmd_verify)

    e = sub.add_parser("erasure-plan")
    e.add_argument("--config", default="")
    e.add_argument("--handle", required=True)
    e.add_argument("--slug", required=True)
    e.add_argument("--user-id", required=True)
    e.set_defaults(fn=_cmd_erasure)

    j = sub.add_parser("judge-envelope")
    j.add_argument("file")
    j.add_argument("--allow-partial", action="store_true")
    j.set_defaults(fn=_cmd_judge)

    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
