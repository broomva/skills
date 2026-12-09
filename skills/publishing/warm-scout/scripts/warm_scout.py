#!/usr/bin/env python3
"""Deterministic gate, telemetry, and compounding CLI for the warm-scout skill.

Pure Python standard library. Exit codes follow content-flow gate conventions:
  0 = pass / allowed / completed
  1 = policy or quality refusal (fail closed)
  2 = usage, schema, or I/O error
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import pathlib
import random
import re
import secrets
import sys
import tempfile
import urllib.parse
from typing import Any, Iterator

DEFAULT_STATE_DIR = pathlib.Path.home() / ".local/share/content-flow/warming"
DEFAULT_PLATFORMS = ("youtube", "instagram", "tiktok")
PLATFORM_HOSTS: dict[str, tuple[str, ...]] = {
    "youtube": ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"),
    "instagram": ("instagram.com", "www.instagram.com", "m.instagram.com"),
    "tiktok": ("tiktok.com", "www.tiktok.com", "m.tiktok.com"),
}
FORBIDDEN_ACTIONS = frozenset({"upload", "post", "publish", "dm", "message", "edit_profile", "edit_bio"})
ACTIVE_REACTIONS = frozenset({"like", "follow", "save", "comment"})
ALLOWED_EVENTS = frozenset(
    {
        "account_verified",
        "account_skipped",
        "search",
        "watch_passive",
        "watch_active",
        "like",
        "follow",
        "save",
        "comment",
        "feed_probe",
        "canary_check",
        "deferred_lock",
        "session_complete",
    }
)
PROTECTED_LEDGER_KEYS = frozenset(
    {
        "ts",
        "session",
        "platform",
        "account",
        "action",
        "url",
        "creator",
        "dwell_s",
        "text",
        "text_sha256",
        "evidence",
        "comment_id",
        "status",
        "query",
        "approval_sha256",
        "reservation_id",
    }
)
RESERVATION_TTL_SECONDS = 600

GENERIC_PRAISE_PATTERNS = (
    r"\bgreat video\b",
    r"\blove this\b",
    r"\bamazing breakdown\b",
    r"\bawesome (video|work|job|stuff)\b",
    r"\bso cool\b",
    r"\bmind[- ]blowing\b",
    r"\bgame[- ]changer\b",
    r"\binsane\b",
    r"\bpure gold\b",
    r"\bthis is why i follow\b",
    r"\bkeep up the (great|good) work\b",
    r"\bneeded this\b",
    r"\b10/10\b",
)

SELF_PROMO_PATTERNS = (
    r"https?://",
    r"\bwww\.",
    r"\b[a-z0-9-]+\.(com|tech|io|ai|org|net|co)\b",
    r"\bcheck out (my|our)\b",
    r"\b(my|our) channel\b",
    r"\bwe make (these|similar|videos)\b",
    r"\bfollow (me|us)\b",
    r"\blink in bio\b",
    r"\bsubscribe to (me|us)\b",
)

AI_SLOP_PATTERNS = (
    r"\u2014",  # em-dash
    r"--",
    r"\bhere['’]s the thing\b",
    r"\bit['’]s not .{1,40}, it['’]s\b",
    r"\bnot just .{1,30}, but\b",
    r"\bin today['’]s world\b",
    r"\blet['’]s dive in\b",
    r"\bunlock(ing|ed)? the\b",
    r"\btapestry\b",
    r"\bdelve\b",
    r"\btestament to\b",
)

PII_TEXT_PATTERNS = (
    r"(?<![\w])@[a-zA-Z0-9._-]{2,}",
    r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b",
    r"\b(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}\b",
    r"https?://",
    r"\bwww\.",
    r"[\"\u201c\u201d\u00ab\u00bb\u300c\u300d]",  # any ASCII/curly/guillemet/CJK double quote
    r"(?:^|[\s(])[\u2018\u2019'][^'\u2018\u2019]{2,}[\u2018\u2019'](?:$|[\s.,!?;:)])",  # single-quoted speech
    r"(?:(?<!\w)[\u2018\u2019]|[\u2018\u2019](?!\w))",  # non-possessive curly single quotes
)

EVIDENCE_FILLER_WORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "into", "some", "details",
        "detail", "stuff", "things", "thing", "video", "clip", "good", "nice", "cool",
        "very", "really", "just", "about", "there", "here", "shown", "shows",
    }
)

EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F6FF"
    "\U0001F900-\U0001FAFF"
    "\U00002600-\U000027BF"
    "]",
    flags=re.UNICODE,
)


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def parse_iso(value: str) -> dt.datetime | None:
    try:
        cleaned = value.replace("Z", "+00:00")
        parsed = dt.datetime.fromisoformat(cleaned)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed
    except (ValueError, TypeError):
        return None


def normalize_url(url: str, platform: str | None = None) -> str:
    """Platform-aware URL canonicalizer preserving case-sensitive video/media IDs.

    Returns empty string when `url` is not a valid http(s) URL (or when a YouTube
    `/watch` URL lacks a `v` video ID).
    """
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return ""
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if scheme not in ("http", "https") or not host:
        return ""
    port = f":{parsed.port}" if parsed.port else ""
    path = parsed.path or ""
    clean_path = re.sub(r"/{2,}", "/", path).rstrip("/")

    is_yt = host in PLATFORM_HOSTS["youtube"] or (platform == "youtube" and "youtu" in host)
    if is_yt:
        if host == "youtu.be":
            vid = clean_path.lstrip("/").split("/", 1)[0]
            if not vid or not re.fullmatch(r"[A-Za-z0-9_-]+", vid):
                return ""
            return f"https://www.youtube.com/watch?v={vid}"
        lower_path = clean_path.lower()
        if lower_path == "/watch":
            vid = next(
                (
                    val.strip()
                    for k, val in urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
                    if k == "v" and val.strip()
                ),
                "",
            )
            if not vid or not re.fullmatch(r"[A-Za-z0-9_-]+", vid):
                return ""
            return f"https://www.youtube.com/watch?v={vid}"
        if lower_path == "/shorts" or lower_path.startswith("/shorts/"):
            seg = clean_path[len("/shorts/"):].split("/", 1)[0] if lower_path.startswith("/shorts/") else ""
            if not seg or not re.fullmatch(r"[A-Za-z0-9_-]+", seg):
                return ""
            return f"https://www.youtube.com/watch?v={seg}"
        return f"https://www.youtube.com{clean_path}" if clean_path else "https://www.youtube.com"

    if host in PLATFORM_HOSTS["instagram"]:
        clean_path = re.sub(r"^((?:/[^/]+)?)/reels/([A-Za-z0-9_-]+)$", r"\1/reel/\2", clean_path)
        return f"https://www.instagram.com{clean_path}" if clean_path else "https://www.instagram.com"

    if host in PLATFORM_HOSTS["tiktok"]:
        return f"https://www.tiktok.com{clean_path}" if clean_path else "https://www.tiktok.com"

    return f"{scheme}://{host}{port}{clean_path}"


def strip_url_handle(canonical_url: str, platform: str) -> str:
    """Strip creator handle segments from media URLs before writing anonymized demand signals."""
    parsed = urllib.parse.urlsplit(canonical_url)
    path = parsed.path.rstrip("/")
    if platform == "tiktok":
        m = re.match(r"^/@[^/]+/video/(\d+)$", path)
        if m:
            return f"https://www.tiktok.com/video/{m.group(1)}"
        m2 = re.match(r"^/video/(\d+)$", path)
        if m2:
            return f"https://www.tiktok.com/video/{m2.group(1)}"
        return ""
    if platform == "instagram":
        m = re.match(r"^(?:/[^/]+)?/(reel|reels|p)/([A-Za-z0-9_-]+)$", path)
        if m:
            kind = "reel" if m.group(1) == "reels" else m.group(1)
            return f"https://www.instagram.com/{kind}/{m.group(2)}"
        return ""
    if platform == "youtube":
        if path == "/watch" and parsed.query.startswith("v="):
            return canonical_url
        m = re.match(r"^/shorts/([A-Za-z0-9_-]+)$", path)
        if m:
            return f"https://www.youtube.com/watch?v={m.group(1)}"
        return ""
    return ""


def normalize_handle(handle: str) -> str:
    h = (handle or "").strip().lower()
    if not h:
        return ""
    return h if h.startswith("@") else f"@{h}"


def url_targets_own_handle(canonical_url: str, own_bare: str) -> bool:
    if not canonical_url or not own_bare:
        return False
    segs = [s.lower() for s in urllib.parse.urlsplit(canonical_url).path.split("/") if s]
    return own_bare in segs or f"@{own_bare}" in segs


def sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def action_digest(
    *,
    account: str,
    platform: str,
    action: str,
    url: str,
    creator: str,
    text: str = "",
) -> str:
    payload: dict[str, Any] = {
        "account": normalize_handle(account),
        "platform": platform.strip().lower(),
        "action": action.strip().lower(),
        "url": normalize_url(url, platform.strip().lower()) if url else "",
        "creator": normalize_handle(creator),
    }
    if payload["action"] == "comment":
        payload["text_sha256"] = sha256_text(text.strip())
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()


@contextlib.contextmanager
def state_guard(state_dir: pathlib.Path) -> Iterator[None]:
    """Serialize lock, reservation, approval, and ledger mutations via a stable flock file."""
    state_dir.mkdir(parents=True, exist_ok=True)
    guard_path = state_dir / ".state.flock"
    fd = os.open(str(guard_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def atomic_write_json(path: pathlib.Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, indent=2) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_json(path: pathlib.Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"missing required file: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"expected JSON object in {path}")
    return data


def read_jsonl(path: pathlib.Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for idx, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        s = line.strip()
        if not s:
            continue
        try:
            row = json.loads(s)
        except json.JSONDecodeError as exc:
            raise ValueError(f"corrupt JSONL in {path}:{idx}: {exc}") from exc
        if isinstance(row, dict):
            rows.append(row)
    return rows


def write_jsonl_atomic(path: pathlib.Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def append_jsonl(path: pathlib.Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        fh.flush()


def resolve_phase(policy: dict[str, Any], state: dict[str, Any], today: dt.date) -> str:
    started = state.get("phase_started_date") or policy.get("owner_approved_at")
    if isinstance(started, str):
        try:
            start_date = dt.date.fromisoformat(started[:10])
            days = (today - start_date).days
            return "week_1" if days < 7 else "week_2_plus"
        except ValueError:
            pass
    return str(state.get("account_age_phase") or "week_1")


def primary_account(policy: dict[str, Any]) -> str:
    if isinstance(policy.get("account"), str) and policy["account"].strip():
        return normalize_handle(policy["account"])
    accts = policy.get("accounts")
    if isinstance(accts, list) and accts:
        return normalize_handle(str(accts[0]))
    return ""


def policy_platforms(policy: dict[str, Any]) -> list[str]:
    raw = policy.get("platforms")
    if raw is None:
        return list(DEFAULT_PLATFORMS)
    if not isinstance(raw, (list, tuple)):
        raise ValueError("policy.platforms must be a list of platform names")
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("policy.platforms entries must be non-empty strings")
        p = item.strip().lower()
        if p not in out:
            out.append(p)
    if not out:
        raise ValueError("policy.platforms must contain at least one platform")
    return out


def phase_caps(policy: dict[str, Any], phase: str) -> dict[str, int]:
    caps_block = policy.get("daily_caps_per_platform")
    if isinstance(caps_block, dict) and phase in caps_block:
        raw = caps_block[phase]
        return {
            "like": int(raw.get("like", 10)),
            "follow": int(raw.get("follow", 3)),
            "save": int(raw.get("save", 2)),
            "comment": int(raw.get("comment", 2)),
        }
    ramp = policy.get("ramp_schedule", {})
    raw = ramp.get(phase, ramp.get("week_1", {}))
    return {
        "like": int(raw.get("max_likes_per_platform_day", 10)),
        "follow": int(raw.get("max_follows_per_platform_day", 3)),
        "save": int(raw.get("max_saves_per_platform_day", 2)),
        "comment": int(raw.get("max_comments_per_platform_day", 2)),
    }


def min_passive_dwell_seconds(policy: dict[str, Any]) -> int:
    dwell = policy.get("dwell_seconds_per_clip")
    if isinstance(dwell, list) and len(dwell) >= 1:
        val = int(dwell[0])
        if val > 0:
            return val
    return 8


def jitter_bounds_seconds(policy: dict[str, Any]) -> tuple[int, int]:
    mins = policy.get("start_jitter_min")
    if isinstance(mins, list) and len(mins) == 2:
        lo, hi = int(mins[0]) * 60, int(mins[1]) * 60
        if 0 <= lo <= hi:
            return lo, hi
    return 120, 480


def validate_evidence(evidence: str) -> bool:
    ev = (evidence or "").strip()
    if len(ev) < 20:
        return False
    tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9]+(?::\d+)?", ev)]
    substantive = {t for t in tokens if len(t) >= 3 and t not in EVIDENCE_FILLER_WORDS}
    return len(substantive) >= 4


def lint_comment(text: str, evidence: str, own_handle: str) -> list[dict[str, str]]:
    failures: list[dict[str, str]] = []
    cleaned = (text or "").strip()

    if not validate_evidence(evidence):
        failures.append(
            {
                "code": "COMMENT_MISSING_EVIDENCE",
                "message": "Provide specific --evidence (>= 20 chars and >= 4 concrete visual/physical tokens observed in the clip).",
            }
        )

    if len(cleaned) < 40 or len(cleaned) > 280:
        failures.append(
            {
                "code": "COMMENT_LENGTH",
                "message": f"Comment must be 40..280 characters (got {len(cleaned)}).",
            }
        )

    # Do not count decimal points (e.g. 1.5s, 0.50) as sentence boundaries.
    sentences = [s.strip() for s in re.split(r"(?<!\d)[.!?]+(?!\d)", cleaned) if s.strip()]
    if len(sentences) > 2:
        failures.append(
            {
                "code": "COMMENT_TOO_MANY_SENTENCES",
                "message": f"Keep comments to 1-2 sentences (got {len(sentences)}).",
            }
        )

    lower = cleaned.lower()
    for pat in GENERIC_PRAISE_PATTERNS:
        if re.search(pat, lower):
            failures.append(
                {
                    "code": "COMMENT_GENERIC_PRAISE",
                    "message": f"Matched generic praise pattern `{pat}`; cite a specific physical/visual detail instead.",
                }
            )
            break

    for pat in SELF_PROMO_PATTERNS:
        if re.search(pat, lower):
            failures.append(
                {
                    "code": "COMMENT_SELF_PROMO",
                    "message": f"Matched self-promotion or URL pattern `{pat}`; never self-promote in comments.",
                }
            )
            break

    bare = own_handle.lstrip("@").lower()
    if bare and bare in lower:
        failures.append(
            {
                "code": "COMMENT_OWN_HANDLE",
                "message": f"Comment mentions own handle `{own_handle}`; remove all self-references.",
            }
        )

    for pat in AI_SLOP_PATTERNS:
        if re.search(pat, lower):
            failures.append(
                {
                    "code": "COMMENT_AI_SLOP",
                    "message": f"Matched humanizer/AI-slop pattern `{pat}`; rewrite in plain concrete language.",
                }
            )
            break

    emoji_count = len(EMOJI_RE.findall(cleaned))
    if emoji_count > 1:
        failures.append(
            {
                "code": "COMMENT_TOO_MANY_EMOJIS",
                "message": f"Too many emojis ({emoji_count}); use 0 or at most 1.",
            }
        )

    return failures


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def cmd_lock(args: argparse.Namespace) -> int:
    state_dir = pathlib.Path(args.state_dir)
    lock_path = state_dir / "interceptor.lock"

    with state_guard(state_dir):
        if args.lock_cmd == "status":
            if not lock_path.exists():
                print(json.dumps({"locked": False, "path": str(lock_path)}))
                return 0
            try:
                payload = json.loads(lock_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                payload = {}
            pid = int(payload.get("pid", 0) or 0)
            alive = pid_alive(pid)
            print(json.dumps({"locked": alive, "stale": not alive, "payload": payload, "path": str(lock_path)}))
            return 1 if alive else 0

        if args.lock_cmd == "release":
            if not lock_path.exists():
                print(json.dumps({"released": False, "already_unlocked": True, "path": str(lock_path)}))
                return 0
            try:
                payload = json.loads(lock_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                payload = {}
            holder_pid = int(payload.get("pid", 0) or 0)
            holder_session = str(payload.get("session", ""))
            holder_token = str(payload.get("token", ""))
            alive = pid_alive(holder_pid)
            owner_matches = (
                (args.token and holder_token and args.token == holder_token)
                or (
                    not args.token
                    and holder_pid == args.pid
                    and (not args.session or args.session == "active" or args.session == holder_session)
                )
            )
            if alive and not owner_matches:
                print(
                    json.dumps(
                        {
                            "ok": False,
                            "released": False,
                            "code": "LOCK_NOT_OWNED",
                            "holder_pid": holder_pid,
                            "holder_session": holder_session,
                            "caller_pid": args.pid,
                        }
                    )
                )
                return 1
            if not alive and not owner_matches and not args.force:
                print(
                    json.dumps(
                        {
                            "ok": False,
                            "released": False,
                            "code": "STALE_LOCK_REQUIRES_FORCE",
                            "holder_pid": holder_pid,
                        }
                    )
                )
                return 1
            lock_path.unlink(missing_ok=True)
            print(json.dumps({"released": True, "path": str(lock_path)}))
            return 0

        # acquire (serialized by state_guard flock + atomic replace)
        if lock_path.exists():
            try:
                payload = json.loads(lock_path.read_text(encoding="utf-8"))
                holder_pid = int(payload.get("pid", 0) or 0)
                holder_session = str(payload.get("session", ""))
            except (OSError, json.JSONDecodeError, ValueError):
                payload = {}
                holder_pid = 0
                holder_session = ""
            if pid_alive(holder_pid) and not (holder_pid == args.pid and holder_session == args.session):
                print(json.dumps({"ok": False, "code": "LOCK_HELD", "holder_pid": holder_pid, "payload": payload}))
                return 1

        record = {
            "pid": args.pid,
            "session": args.session,
            "token": secrets.token_hex(12),
            "acquired_at": utc_now().isoformat(),
        }
        atomic_write_json(lock_path, record)
        print(json.dumps({"ok": True, "lock": record, "path": str(lock_path)}))
        return 0


def find_due_canaries(rows: list[dict[str, Any]], now: dt.datetime) -> list[dict[str, Any]]:
    checked_keys: set[tuple[str, str]] = set()
    for r in rows:
        if r.get("action") == "canary_check":
            plat = str(r.get("platform", "")).lower()
            checked_keys.add((plat, normalize_url(str(r.get("url", "")), plat)))

    due: list[dict[str, Any]] = []
    for r in rows:
        if r.get("action") != "comment":
            continue
        ts = parse_iso(str(r.get("ts", "")))
        if ts is None:
            continue
        age_h = (now - ts).total_seconds() / 3600.0
        plat = str(r.get("platform", "")).lower()
        key = (plat, normalize_url(str(r.get("url", "")), plat))
        if 20.0 <= age_h <= 168.0 and key not in checked_keys:
            due.append(
                {
                    "platform": plat,
                    "url": r.get("url"),
                    "creator": r.get("creator"),
                    "comment_id": r.get("comment_id"),
                    "posted_at": r.get("ts"),
                    "age_hours": round(age_h, 1),
                    "text_preview": str(r.get("text", ""))[:80],
                }
            )
    return due


def load_active_reservations(state_dir: pathlib.Path, now: dt.datetime) -> list[dict[str, Any]]:
    res_path = state_dir / "reservations.jsonl"
    active: list[dict[str, Any]] = []
    for r in read_jsonl(res_path):
        if r.get("consumed"):
            continue
        exp = parse_iso(str(r.get("expires_at", "")))
        if exp is not None and exp > now:
            active.append(r)
    return active


def load_approvals(state_dir: pathlib.Path, approval_file: str = "") -> list[dict[str, Any]]:
    if approval_file:
        p = pathlib.Path(approval_file)
        if not p.exists():
            return []
        text = p.read_text(encoding="utf-8").strip()
        if not text:
            return []
        if text.startswith("{"):
            # Support single JSON object OR JSONL
            try:
                obj = json.loads(text)
                if isinstance(obj, dict):
                    return [obj]
            except json.JSONDecodeError:
                pass
        return read_jsonl(p)
    return read_jsonl(state_dir / "approvals.jsonl")


def find_matching_approval(
    approvals: list[dict[str, Any]],
    expected_digest: str,
    consumed_digests: set[str],
) -> dict[str, Any] | None:
    for rec in approvals:
        if rec.get("schema") != "warm-scout/action-approval@1":
            continue
        if rec.get("action_sha256") != expected_digest:
            continue
        if not str(rec.get("approved_by", "")).strip():
            continue
        if parse_iso(str(rec.get("approved_at", ""))) is None:
            continue
        if expected_digest in consumed_digests:
            continue
        return rec
    return None


def cmd_approve_action(args: argparse.Namespace) -> int:
    state_dir = pathlib.Path(args.state_dir)
    policy = load_json(state_dir / "policy.json")
    platform = args.platform.strip().lower()
    action = args.action.strip().lower()
    if platform not in DEFAULT_PLATFORMS:
        print(json.dumps({"ok": False, "code": "INVALID_PLATFORM", "allowed": list(DEFAULT_PLATFORMS)}))
        return 2
    if action not in ACTIVE_REACTIONS:
        print(json.dumps({"ok": False, "code": "INVALID_ACTION", "allowed": sorted(ACTIVE_REACTIONS)}))
        return 2
    if not args.approved_by.strip():
        print(json.dumps({"ok": False, "code": "MISSING_APPROVED_BY"}))
        return 2
    canon_url = normalize_url(args.url, platform) if args.url else ""
    if action in ("like", "save", "comment") and not canon_url:
        print(json.dumps({"ok": False, "code": "INVALID_TARGET_URL"}))
        return 2
    creator = normalize_handle(args.creator)
    if not creator:
        print(json.dumps({"ok": False, "code": "INVALID_CREATOR"}))
        return 2
    if action == "comment" and not (args.text or "").strip():
        print(json.dumps({"ok": False, "code": "MISSING_COMMENT_TEXT"}))
        return 2

    acct = primary_account(policy)
    digest = action_digest(
        account=acct,
        platform=platform,
        action=action,
        url=canon_url,
        creator=creator,
        text=args.text or "",
    )
    receipt: dict[str, Any] = {
        "schema": "warm-scout/action-approval@1",
        "approved_by": args.approved_by.strip(),
        "approved_at": utc_now().isoformat(),
        "account": acct,
        "platform": platform,
        "action": action,
        "url": canon_url,
        "creator": creator,
        "action_sha256": digest,
    }
    if action == "comment":
        receipt["text_sha256"] = sha256_text((args.text or "").strip())

    out_path = pathlib.Path(args.out) if args.out else state_dir / "approvals.jsonl"
    with state_guard(state_dir):
        append_jsonl(out_path, receipt)
    print(json.dumps({"ok": True, "approval": receipt, "path": str(out_path)}, indent=2))
    return 0


def cmd_plan_session(args: argparse.Namespace) -> int:
    state_dir = pathlib.Path(args.state_dir)
    policy = load_json(state_dir / "policy.json")
    state = load_json(state_dir / "state.json")
    rows = read_jsonl(state_dir / "ledger.jsonl")
    now = utc_now()
    today_str = now.date().isoformat()
    phase = resolve_phase(policy, state, now.date())
    caps = phase_caps(policy, phase)
    platforms = policy_platforms(policy)
    rot_idx = int(state.get("rotation_index", 0)) % len(platforms)
    pair = [platforms[rot_idx], platforms[(rot_idx + 1) % len(platforms)]] if len(platforms) >= 2 else platforms

    used: dict[str, dict[str, int]] = {p: {"like": 0, "follow": 0, "save": 0, "comment": 0} for p in platforms}
    for r in rows:
        if str(r.get("ts", ""))[:10] != today_str:
            continue
        plat = str(r.get("platform", "")).lower()
        act = str(r.get("action", "")).lower()
        if plat in used and act in used[plat]:
            used[plat][act] += 1

    remaining = {
        p: {a: max(0, caps[a] - used[p][a]) for a in ("like", "follow", "save", "comment")}
        for p in platforms
    }
    j_lo, j_hi = jitter_bounds_seconds(policy)
    jitter_s = 0 if args.no_jitter else random.randint(j_lo, j_hi)
    out = {
        "ok": True,
        "account": primary_account(policy),
        "owner_approved_at": policy.get("owner_approved_at"),
        "next_session": int(state.get("session_count", 0)) + 1,
        "phase": phase,
        "recommended_platforms": pair,
        "next_rotation_index": (rot_idx + 1) % len(platforms),
        "jitter_seconds": jitter_s,
        "caps": caps,
        "today_used": used,
        "today_remaining": remaining,
        "due_canaries": find_due_canaries(rows, now),
    }
    print(json.dumps(out, indent=2))
    return 0


def is_qualifying_passive_watch(row: dict[str, Any], platform: str, session_num: int, min_dwell_s: int) -> bool:
    if row.get("session") != session_num:
        return False
    if str(row.get("platform", "")).lower() != platform:
        return False
    if row.get("action") != "watch_passive":
        return False
    if str(row.get("status") or "ok").lower() != "ok":
        return False
    dwell = row.get("dwell_s")
    if isinstance(dwell, bool) or not isinstance(dwell, (int, float)) or dwell < min_dwell_s:
        return False
    return bool(normalize_url(str(row.get("url", "")), platform))


def cmd_check_action(args: argparse.Namespace) -> int:
    state_dir = pathlib.Path(args.state_dir)
    with state_guard(state_dir):
        policy = load_json(state_dir / "policy.json")
        state = load_json(state_dir / "state.json")
        rows = read_jsonl(state_dir / "ledger.jsonl")
        now = utc_now()
        today_str = now.date().isoformat()
        active_res = load_active_reservations(state_dir, now)

        failures: list[dict[str, str]] = []
        action = args.action.strip().lower()
        platform = args.platform.strip().lower()
        own_handle = primary_account(policy)
        allowed_platforms = policy_platforms(policy)
        session_num = args.session if args.session is not None else int(state.get("session_count", 0)) + 1

        if not policy.get("owner_approved_at"):
            failures.append({"code": "POLICY_UNAPPROVED", "message": "policy.json has no owner_approved_at date."})

        if action in FORBIDDEN_ACTIONS:
            failures.append({"code": "FORBIDDEN_ACTION", "message": f"Action `{action}` is strictly forbidden in warm-scout."})

        if action not in ACTIVE_REACTIONS:
            failures.append({"code": "UNKNOWN_ACTION", "message": f"Action `{action}` must be one of {sorted(ACTIVE_REACTIONS)}."})

        if platform not in allowed_platforms:
            failures.append({"code": "PLATFORM_NOT_ALLOWED", "message": f"Platform `{platform}` not in policy.platforms."})

        # Validate non-blank target URL and creator
        target_creator = normalize_handle(args.creator or "")
        target_url = normalize_url(args.url or "", platform)
        if not target_creator:
            failures.append({"code": "INVALID_CREATOR", "message": "Provide a non-empty target --creator handle."})
        if action in ("like", "save", "comment") and not target_url:
            failures.append({"code": "INVALID_TARGET_URL", "message": f"Provide a valid canonical {platform} target --url for `{action}`."})
        if action == "follow" and (args.url or "").strip() and not target_url:
            failures.append({"code": "INVALID_TARGET_URL", "message": "Provided --url is not a valid http(s) URL."})

        # Verify account receipt exists in current session
        verified = any(
            r.get("action") == "account_verified"
            and str(r.get("platform", "")).lower() == platform
            and r.get("session") == session_num
            and normalize_handle(str(r.get("account", ""))) == own_handle
            and r.get("status", "ok") == "ok"
            for r in rows
        )
        if not verified:
            failures.append(
                {
                    "code": "ACCOUNT_NOT_VERIFIED",
                    "message": f"No account_verified receipt for {platform} ({own_handle}) in session {session_num}.",
                }
            )

        # Self-interaction block
        own_bare = own_handle.lstrip("@")
        if own_handle and (target_creator == own_handle or url_targets_own_handle(target_url, own_bare)):
            failures.append(
                {
                    "code": "SELF_INTERACTION",
                    "message": f"Refused {action} targeting own account ({own_handle}).",
                }
            )

        # Exact-item owner approval receipt bound to account + platform + action + canonical_url + creator (+ text_sha256)
        expected_digest = action_digest(
            account=own_handle,
            platform=platform,
            action=action,
            url=target_url,
            creator=target_creator,
            text=args.text or "",
        )
        consumed_digests = {
            str(r.get("approval_sha256", ""))
            for r in rows
            if r.get("approval_sha256")
        } | {
            str(r.get("action_sha256", ""))
            for r in active_res
            if r.get("action_sha256")
        }
        approvals = load_approvals(state_dir, args.approval_file or "")
        matched_approval = find_matching_approval(approvals, expected_digest, consumed_digests)
        if matched_approval is None:
            failures.append(
                {
                    "code": "MISSING_EXACT_ITEM_APPROVAL",
                    "message": f"No unconsumed exact-item owner approval matches action_sha256={expected_digest}. Run approve-action after explicit owner sign-off.",
                }
            )

        # Duplicate target block across committed ledger AND active reservations
        combined_existing = rows + active_res
        if action == "follow" and target_creator:
            if any(
                r.get("action") == "follow"
                and str(r.get("platform", "")).lower() == platform
                and normalize_handle(str(r.get("creator", ""))) == target_creator
                for r in combined_existing
            ):
                failures.append(
                    {
                        "code": "DUPLICATE_TARGET",
                        "message": f"Already followed or reserved follow for {target_creator} on {platform}.",
                    }
                )
        elif target_url:
            if any(
                r.get("action") == action
                and str(r.get("platform", "")).lower() == platform
                and normalize_url(str(r.get("url", "")), platform) == target_url
                for r in combined_existing
            ):
                failures.append(
                    {
                        "code": "DUPLICATE_TARGET",
                        "message": f"Already performed or reserved `{action}` on {target_url}.",
                    }
                )

        # Daily cap check (committed today + active reservations today)
        phase = resolve_phase(policy, state, now.date())
        caps = phase_caps(policy, phase)
        committed_today = sum(
            1
            for r in rows
            if str(r.get("ts", ""))[:10] == today_str
            and str(r.get("platform", "")).lower() == platform
            and str(r.get("action", "")).lower() == action
        )
        reserved_today = sum(
            1
            for r in active_res
            if str(r.get("ts", ""))[:10] == today_str
            and str(r.get("platform", "")).lower() == platform
            and str(r.get("action", "")).lower() == action
        )
        used_today = committed_today + reserved_today
        cap = caps.get(action, 0)
        if action in caps and used_today >= cap:
            failures.append(
                {
                    "code": "DAILY_CAP_REACHED",
                    "message": f"{platform} daily cap for `{action}` reached ({used_today}/{cap} in {phase}).",
                }
            )

        # Passive-watch floor in current session (qualifying watches only!)
        min_passive = int(policy.get("min_passive_before_react", 2))
        min_dwell = min_passive_dwell_seconds(policy)
        session_passive = sum(
            1 for r in rows if is_qualifying_passive_watch(r, platform, session_num, min_dwell)
        )
        if session_passive < min_passive:
            failures.append(
                {
                    "code": "PASSIVE_RATIO_FLOOR",
                    "message": f"Record at least {min_passive} qualifying passive watches (status=ok, dwell_s>={min_dwell}, valid url) on {platform} in session {session_num} before `{action}` (have {session_passive}).",
                }
            )

        # Comment quality + humanizer gate
        if action == "comment":
            failures.extend(lint_comment(args.text or "", args.evidence or "", own_handle))

        reservation_id = None
        if not failures and not args.dry_run:
            reservation_id = f"res_{secrets.token_hex(8)}"
            res_row = {
                "reservation_id": reservation_id,
                "ts": now.isoformat(),
                "expires_at": (now + dt.timedelta(seconds=RESERVATION_TTL_SECONDS)).isoformat(),
                "session": session_num,
                "platform": platform,
                "account": own_handle,
                "action": action,
                "url": target_url,
                "creator": target_creator,
                "action_sha256": expected_digest,
                "consumed": False,
            }
            write_jsonl_atomic(state_dir / "reservations.jsonl", active_res + [res_row])

        result = {
            "ok": len(failures) == 0,
            "platform": platform,
            "action": action,
            "phase": phase,
            "used_today": used_today,
            "cap": cap,
            "session": session_num,
            "session_passive_watches": session_passive,
            "action_sha256": expected_digest,
            "reservation_id": reservation_id,
            "failures": failures,
        }
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1


def cmd_record(args: argparse.Namespace) -> int:
    state_dir = pathlib.Path(args.state_dir)
    action = args.action.strip().lower()
    if action not in ALLOWED_EVENTS:
        print(json.dumps({"ok": False, "code": "UNKNOWN_EVENT", "allowed": sorted(ALLOWED_EVENTS)}))
        return 2

    platform = args.platform.strip().lower()
    allowed_plats = set(DEFAULT_PLATFORMS) | ({"all"} if action in ("session_complete", "deferred_lock") else set())
    if platform not in allowed_plats:
        print(json.dumps({"ok": False, "code": "INVALID_PLATFORM", "allowed": sorted(allowed_plats)}))
        return 2

    if args.dwell_s is not None and args.dwell_s < 0:
        print(json.dumps({"ok": False, "code": "INVALID_DWELL", "message": "dwell_s must be >= 0."}))
        return 2

    extra: dict[str, Any] = {}
    if args.extra_json:
        parsed_extra = json.loads(args.extra_json)
        if not isinstance(parsed_extra, dict):
            raise ValueError("--extra-json must decode to an object")
        bad_keys = sorted(PROTECTED_LEDGER_KEYS.intersection(parsed_extra.keys()))
        if bad_keys:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "code": "RESERVED_EXTRA_KEY",
                        "message": f"--extra-json cannot overwrite protected ledger keys: {bad_keys}",
                    }
                )
            )
            return 2
        extra = parsed_extra

    with state_guard(state_dir):
        policy = load_json(state_dir / "policy.json")
        state_path = state_dir / "state.json"
        state = load_json(state_path)
        now = utc_now()
        session_num = args.session if args.session is not None else int(state.get("session_count", 0)) + 1
        acct = primary_account(policy)

        canon_url = normalize_url(args.url, platform) if args.url else ""
        if args.url and not canon_url:
            print(json.dumps({"ok": False, "code": "INVALID_TARGET_URL", "message": f"Invalid URL: {args.url}"}))
            return 2

        row: dict[str, Any] = {
            "ts": now.isoformat(),
            "session": session_num,
            "platform": platform,
            "account": acct,
            "action": action,
        }
        if canon_url:
            row["url"] = canon_url
        if args.creator:
            row["creator"] = normalize_handle(args.creator)
        if args.dwell_s is not None:
            row["dwell_s"] = args.dwell_s
        if args.text:
            row["text"] = args.text
            row["text_sha256"] = sha256_text(args.text.strip())
        if args.evidence:
            row["evidence"] = args.evidence
        if args.comment_id:
            row["comment_id"] = args.comment_id
        if args.status:
            row["status"] = args.status
        if args.query:
            row["query"] = args.query
        if action in ACTIVE_REACTIONS:
            digest = action_digest(
                account=acct,
                platform=platform,
                action=action,
                url=canon_url,
                creator=args.creator or "",
                text=args.text or "",
            )
            row["approval_sha256"] = digest
            if args.reservation_id:
                row["reservation_id"] = args.reservation_id
            # Mark matching active reservation as consumed
            active_res = load_active_reservations(state_dir, now)
            kept: list[dict[str, Any]] = []
            for r in active_res:
                if (args.reservation_id and r.get("reservation_id") == args.reservation_id) or (
                    r.get("action_sha256") == digest
                ):
                    continue
                kept.append(r)
            if len(kept) != len(active_res):
                write_jsonl_atomic(state_dir / "reservations.jsonl", kept)
        if extra:
            row["extra"] = extra

        append_jsonl(state_dir / "ledger.jsonl", row)

        if action == "session_complete":
            platforms = policy_platforms(policy)
            state["session_count"] = max(int(state.get("session_count", 0)) + 1, session_num)
            state["last_run_at"] = row["ts"]
            if args.warmed_platforms:
                state["last_platforms"] = [p.strip().lower() for p in args.warmed_platforms.split(",") if p.strip()]
            state["rotation_index"] = (int(state.get("rotation_index", 0)) + 1) % max(1, len(platforms))
            atomic_write_json(state_path, state)

    print(json.dumps({"ok": True, "recorded": row}))
    return 0


def parse_niche_tsv_handles(tsv_path: pathlib.Path) -> set[str]:
    """Read creator handles from a TSV using the header column name (falling back to column 0)."""
    lines = [ln for ln in tsv_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not lines:
        return set()
    header = [c.strip().lower() for c in lines[0].split("\t")]
    handle_col = 0
    for idx, col in enumerate(header):
        if col in ("handle", "creator", "account", "channel", "username"):
            handle_col = idx
            break
    handles: set[str] = set()
    for line in lines[1:]:
        parts = line.split("\t")
        if handle_col < len(parts):
            val = parts[handle_col].strip().lower().lstrip("@")
            if val:
                handles.add(val)
    return handles


def cmd_record_probe(args: argparse.Namespace) -> int:
    state_dir = pathlib.Path(args.state_dir)
    platform = args.platform.strip().lower()
    if platform not in DEFAULT_PLATFORMS:
        print(json.dumps({"ok": False, "code": "INVALID_PLATFORM", "allowed": list(DEFAULT_PLATFORMS)}))
        return 2

    policy = load_json(state_dir / "policy.json")
    state = load_json(state_dir / "state.json")
    session_num = args.session if args.session is not None else int(state.get("session_count", 0)) + 1

    has_file = bool((args.items_file or "").strip())
    has_json = bool((args.items_json or "").strip())
    if has_file and has_json:
        print(json.dumps({"ok": False, "code": "AMBIGUOUS_ITEMS", "message": "Provide either --items-file or --items-json, not both."}))
        return 2
    if not has_file and not has_json:
        print(json.dumps({"ok": False, "code": "MISSING_ITEMS", "message": "Provide exactly one of --items-file or --items-json."}))
        return 2
    raw_items = json.loads(pathlib.Path(args.items_file).read_text(encoding="utf-8")) if has_file else json.loads(args.items_json)
    if not isinstance(raw_items, list) or not raw_items:
        print(json.dumps({"ok": False, "code": "EMPTY_PROBE", "message": "Provide a non-empty JSON list of feed items."}))
        return 2
    if not all(isinstance(item, dict) for item in raw_items):
        print(json.dumps({"ok": False, "code": "INVALID_PROBE_ITEMS", "message": "Every feed probe item must be a JSON object."}))
        return 2
    raw_topics = policy.get("niche_topics")
    if raw_topics is not None and not isinstance(raw_topics, list):
        print(json.dumps({"ok": False, "code": "INVALID_POLICY_TOPICS", "message": "policy.niche_topics must be a list of strings."}))
        return 2

    terms: set[str] = set()
    for t in (raw_topics or []) + [x.strip() for x in (args.niche_terms or "").split(",") if x.strip()]:
        for tok in re.findall(r"[a-z0-9]+", str(t).lower()):
            if len(tok) >= 4:
                terms.add(tok)
    if args.niche_tsv and pathlib.Path(args.niche_tsv).exists():
        terms.update(parse_niche_tsv_handles(pathlib.Path(args.niche_tsv)))

    matched = 0
    matched_titles: list[str] = []
    for item in raw_items:
        blob = " ".join(
            str(item.get(k, "")).lower() for k in ("title", "creator", "caption", "url")
        )
        if any(term in blob for term in terms):
            matched += 1
            matched_titles.append(str(item.get("title") or item.get("creator") or item.get("url"))[:80])

    purity = round(matched / len(raw_items), 3)
    row = {
        "ts": utc_now().isoformat(),
        "session": session_num,
        "platform": platform,
        "account": primary_account(policy),
        "action": "feed_probe",
        "surface": args.surface.strip().lower(),
        "sample_size": len(raw_items),
        "niche_matches": matched,
        "feed_purity": purity,
        "matched_samples": matched_titles[:5],
    }
    with state_guard(state_dir):
        append_jsonl(state_dir / "ledger.jsonl", row)
    print(json.dumps({"ok": True, "probe": row}, indent=2))
    return 0


def is_within_dir(target: pathlib.Path, parent: pathlib.Path) -> bool:
    try:
        target.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def has_git_ancestor(path: pathlib.Path) -> bool:
    cur = path.resolve()
    if not cur.is_dir():
        cur = cur.parent
    for candidate in (cur, *cur.parents):
        if (candidate / ".git").exists():
            return True
    return False


def cmd_emit_demand(args: argparse.Namespace) -> int:
    state_dir = pathlib.Path(args.state_dir)
    platform = args.platform.strip().lower()
    if platform not in DEFAULT_PLATFORMS:
        print(
            json.dumps(
                {
                    "ok": False,
                    "code": "INVALID_PLATFORM",
                    "message": f"Platform must be one of {list(DEFAULT_PLATFORMS)}.",
                }
            )
        )
        return 1

    if not args.redaction_reviewed:
        print(
            json.dumps(
                {
                    "ok": False,
                    "code": "REDACTION_REVIEW_REQUIRED",
                    "message": "Pass --redaction-reviewed after verifying theme and angle contain no handles, personal data, or verbatim quotes.",
                }
            )
        )
        return 1

    # Restrict output strictly to external state_dir (never inside a git checkout)
    out_path = pathlib.Path(args.out).expanduser()
    if not is_within_dir(out_path, state_dir) or has_git_ancestor(out_path):
        print(
            json.dumps(
                {
                    "ok": False,
                    "code": "OUT_OF_STATE_DIR",
                    "message": f"Demand output path must reside inside state_dir ({state_dir.resolve()}) and outside any git repository.",
                }
            )
        )
        return 1

    # Validate canonical media URL for the declared platform and strip any creator handle
    canon_url = normalize_url(args.source_url, platform)
    parsed = urllib.parse.urlsplit(canon_url) if canon_url else None
    if not canon_url or parsed is None or (parsed.hostname or "").lower() not in PLATFORM_HOSTS[platform]:
        print(
            json.dumps(
                {
                    "ok": False,
                    "code": "INVALID_SOURCE_URL",
                    "message": f"source_url must be a valid canonical {platform} media URL.",
                }
            )
        )
        return 1
    anonymized_url = strip_url_handle(canon_url, platform)
    if not anonymized_url or "@" in anonymized_url:
        print(
            json.dumps(
                {
                    "ok": False,
                    "code": "HANDLE_IN_SOURCE_URL",
                    "message": f"source_url could not be normalized to a handle-free {platform} media URL.",
                }
            )
        )
        return 1

    theme = args.theme.strip()
    angle = args.angle.strip()
    if not theme or not angle:
        print(json.dumps({"ok": False, "code": "EMPTY_DEMAND_FIELDS", "message": "theme and angle must be non-empty."}))
        return 2

    for field_name, text_val in (("theme", theme), ("angle", angle)):
        for pat in PII_TEXT_PATTERNS:
            if re.search(pat, text_val):
                print(
                    json.dumps(
                        {
                            "ok": False,
                            "code": "PII_DETECTED",
                            "field": field_name,
                            "message": f"Demand `{field_name}` matched PII/quote pattern `{pat}` (content-flow R5). Anonymize handles, emails, URLs, and quotes.",
                        }
                    )
                )
                return 1

    if args.evidence_count < 1:
        print(json.dumps({"ok": False, "code": "INVALID_COUNT", "message": "evidence_count must be >= 1."}))
        return 2

    payload = {
        "schema": "warm-scout/demand-signal@1",
        "captured_at": utc_now().isoformat(),
        "platform": platform,
        "source_url": anonymized_url,
        "kind": args.kind,
        "theme": theme,
        "angle": angle,
        "evidence_count": args.evidence_count,
        "redaction_reviewed": True,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload["sha256"] = "sha256:" + hashlib.sha256(canonical).hexdigest()

    with state_guard(state_dir):
        append_jsonl(out_path, payload)
    print(json.dumps({"ok": True, "signal": payload}, indent=2))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    state_dir = pathlib.Path(args.state_dir)
    policy = load_json(state_dir / "policy.json")
    state = load_json(state_dir / "state.json")
    rows = read_jsonl(state_dir / "ledger.jsonl")
    now = utc_now()
    cutoff = now - dt.timedelta(days=args.days)

    window_rows: list[tuple[dt.datetime, dict[str, Any]]] = []
    for r in rows:
        ts = parse_iso(str(r.get("ts", "")))
        if ts is not None and ts >= cutoff:
            window_rows.append((ts, r))
    window_rows.sort(key=lambda pair: pair[0])

    counts: dict[str, dict[str, int]] = collections.defaultdict(lambda: collections.Counter())
    probes: dict[str, dict[str, list[dict[str, Any]]]] = collections.defaultdict(lambda: collections.defaultdict(list))
    canaries = {"checked": 0, "visible": 0, "hidden_or_missing": 0}
    sessions: set[int] = set()

    for ts, r in window_rows:
        plat = str(r.get("platform", "unknown")).lower()
        act = str(r.get("action", "unknown")).lower()
        counts[plat][act] += 1
        if isinstance(r.get("session"), int):
            sessions.add(r["session"])
        if act == "feed_probe":
            surface = str(r.get("surface") or "unknown").lower()
            probes[plat][surface].append({"ts": ts.isoformat(), "surface": surface, "feed_purity": r.get("feed_purity")})
        if act == "canary_check":
            canaries["checked"] += 1
            if r.get("status") == "visible":
                canaries["visible"] += 1
            else:
                canaries["hidden_or_missing"] += 1

    passive_ratios: dict[str, float | None] = {}
    for plat, c in counts.items():
        if plat == "all":
            continue
        pw = c["watch_passive"]
        aw = c["watch_active"]
        total = pw + aw
        passive_ratios[plat] = round(pw / total, 3) if total > 0 else None

    purity_delta: dict[str, dict[str, dict[str, Any]]] = {}
    for plat, by_surface in probes.items():
        purity_delta[plat] = {}
        for surface, plist in by_surface.items():
            purity_delta[plat][surface] = {
                "samples": len(plist),
                "first": plist[0]["feed_purity"],
                "latest": plist[-1]["feed_purity"],
                "delta": round(float(plist[-1]["feed_purity"]) - float(plist[0]["feed_purity"]), 3),
            }

    report = {
        "schema": "warm-scout/report@1",
        "generated_at": now.isoformat(),
        "window_days": args.days,
        "account": primary_account(policy),
        "phase": resolve_phase(policy, state, now.date()),
        "sessions_in_window": len(sessions),
        "total_sessions": state.get("session_count", 0),
        "counts_by_platform": {k: dict(v) for k, v in counts.items()},
        "passive_watch_ratio": passive_ratios,
        "feed_purity": purity_delta,
        "canaries": canaries,
        "due_canaries": find_due_canaries(rows, now),
        "references_captured": state.get("references_captured", []),
        "checkit_filed": state.get("checkit_filed", []),
    }
    print(json.dumps(report, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="warm_scout.py", description="Deterministic gate and telemetry CLI for warm-scout.")
    p.add_argument("--state-dir", default=str(DEFAULT_STATE_DIR), help="Directory holding policy.json, state.json, ledger.jsonl")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_lock = sub.add_parser("lock", help="Manage atomic interceptor mutex lock")
    p_lock.add_argument("lock_cmd", choices=["acquire", "release", "status"])
    p_lock.add_argument("--pid", type=int, default=os.getppid())
    p_lock.add_argument("--session", default="active")
    p_lock.add_argument("--token", default="")
    p_lock.add_argument("--force", action="store_true", help="Allow releasing a stale lock whose owner PID is dead")
    p_lock.set_defaults(func=cmd_lock)

    p_plan = sub.add_parser("plan-session", help="Compute phase, remaining caps, platform pair, jitter, and due canaries")
    p_plan.add_argument("--no-jitter", action="store_true")
    p_plan.set_defaults(func=cmd_plan_session)

    p_app = sub.add_parser("approve-action", help="Record an owner-signed exact-item approval receipt")
    p_app.add_argument("--platform", required=True)
    p_app.add_argument("--action", required=True)
    p_app.add_argument("--url", default="")
    p_app.add_argument("--creator", required=True)
    p_app.add_argument("--text", default="")
    p_app.add_argument("--approved-by", required=True)
    p_app.add_argument("--out", default="")
    p_app.set_defaults(func=cmd_approve_action)

    p_chk = sub.add_parser("check-action", help="Fail-closed pre-action gate for like/follow/save/comment")
    p_chk.add_argument("--platform", required=True)
    p_chk.add_argument("--action", required=True)
    p_chk.add_argument("--url", default="")
    p_chk.add_argument("--creator", default="")
    p_chk.add_argument("--text", default="")
    p_chk.add_argument("--evidence", default="")
    p_chk.add_argument("--approval-file", default="")
    p_chk.add_argument("--session", type=int, default=None)
    p_chk.add_argument("--dry-run", action="store_true", help="Evaluate without reserving capacity")
    p_chk.set_defaults(func=cmd_check_action)

    p_rec = sub.add_parser("record", help="Append a structured event to ledger.jsonl")
    p_rec.add_argument("--platform", required=True)
    p_rec.add_argument("--action", required=True)
    p_rec.add_argument("--url", default="")
    p_rec.add_argument("--creator", default="")
    p_rec.add_argument("--dwell-s", type=int, default=None)
    p_rec.add_argument("--text", default="")
    p_rec.add_argument("--evidence", default="")
    p_rec.add_argument("--comment-id", default="")
    p_rec.add_argument("--status", default="")
    p_rec.add_argument("--query", default="")
    p_rec.add_argument("--session", type=int, default=None)
    p_rec.add_argument("--warmed-platforms", default="")
    p_rec.add_argument("--reservation-id", default="")
    p_rec.add_argument("--extra-json", default="")
    p_rec.set_defaults(func=cmd_record)

    p_probe = sub.add_parser("record-probe", help="Score and log unsearched feed niche purity")
    p_probe.add_argument("--platform", required=True)
    p_probe.add_argument("--surface", default="home")
    p_probe.add_argument("--items-json", default="")
    p_probe.add_argument("--items-file", default="")
    p_probe.add_argument("--niche-tsv", default="")
    p_probe.add_argument("--niche-terms", default="")
    p_probe.add_argument("--session", type=int, default=None)
    p_probe.set_defaults(func=cmd_record_probe)

    p_dem = sub.add_parser("emit-demand", help="Emit a PII-stripped comment-mined demand signal")
    p_dem.add_argument("--out", required=True)
    p_dem.add_argument("--platform", required=True)
    p_dem.add_argument("--source-url", required=True)
    p_dem.add_argument("--kind", choices=["question", "confusion", "backlash", "request"], required=True)
    p_dem.add_argument("--theme", required=True)
    p_dem.add_argument("--angle", required=True)
    p_dem.add_argument("--evidence-count", type=int, default=1)
    p_dem.add_argument("--redaction-reviewed", action="store_true")
    p_dem.set_defaults(func=cmd_emit_demand)

    p_rep = sub.add_parser("report", help="Generate rolling N-day compounding & health report")
    p_rep.add_argument("--days", type=int, default=7)
    p_rep.set_defaults(func=cmd_report)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "code": "ERROR", "message": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
