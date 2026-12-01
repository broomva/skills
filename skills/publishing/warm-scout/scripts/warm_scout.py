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
import datetime as dt
import hashlib
import json
import os
import pathlib
import random
import re
import sys
from typing import Any

DEFAULT_STATE_DIR = pathlib.Path.home() / ".local/share/content-flow/warming"
DEFAULT_PLATFORMS = ("youtube", "instagram", "tiktok")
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
    r"\bwe make (these|videos|content)\b",
    r"\bfollow (me|us)\b",
    r"\blink in bio\b",
    r"\bsubscribe to (me|us|my)\b",
)

AI_TELL_PATTERNS = (
    r"\bnot just [^.,;!?]{1,40},?\s+but\b",
    r"\bit'?s not [^.,;!?]{1,40}[,;—–-]\s*it'?s\b",
    r"\bhere'?s the thing\b",
    r"\bthe real secret\b",
    r"\bunlock(ing|ed)?\b",
    r"\*\*[^*]+\*\*",
    r"\s—\s",
)

PII_PATTERNS = (
    r"(?<!\w)@[a-zA-Z0-9._]{2,}",
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
    r"\"[^\"]{41,}\"",
)

EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F900-\U0001F9FF"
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


def normalize_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    raw = raw.split("?", 1)[0].split("#", 1)[0]
    return raw.rstrip("/").lower()


def normalize_handle(handle: str) -> str:
    h = (handle or "").strip().lower()
    if not h:
        return ""
    return h if h.startswith("@") else f"@{h}"


def load_json(path: pathlib.Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"missing required file: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"expected JSON object in {path}")
    return data


def read_ledger(path: pathlib.Path) -> list[dict[str, Any]]:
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


def append_jsonl(path: pathlib.Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def resolve_phase(policy: dict[str, Any], state: dict[str, Any], today: dt.date) -> str:
    started = state.get("phase_started_date") or policy.get("owner_approved_at")
    if isinstance(started, str):
        try:
            start_date = dt.date.fromisoformat(started[:10])
            if (today - start_date).days >= 7:
                return "week_2_plus"
            return "week_1"
        except ValueError:
            pass
    return str(state.get("account_age_phase") or "week_1")


def primary_account(policy: dict[str, Any]) -> str:
    if policy.get("account"):
        return normalize_handle(str(policy["account"]))
    accts = policy.get("accounts") or []
    if isinstance(accts, list) and accts:
        return normalize_handle(str(accts[0]))
    return ""


def phase_caps(policy: dict[str, Any], phase: str) -> dict[str, int]:
    ramp = policy.get("ramp_schedule") or {}
    caps_root = policy.get("daily_caps_per_platform") or {}
    phase_block = ramp.get(phase) or caps_root.get(phase) or ramp.get("week_1") or caps_root.get("week_1") or {}
    return {
        "like": int(phase_block.get("max_likes_per_platform_day", phase_block.get("likes", 10 if phase == "week_1" else 18))),
        "follow": int(phase_block.get("max_follows_per_platform_day", phase_block.get("follows", 3 if phase == "week_1" else 5))),
        "save": int(phase_block.get("max_saves_per_platform_day", phase_block.get("saves", 2 if phase == "week_1" else 4))),
        "comment": int(phase_block.get("max_comments_per_platform_day", phase_block.get("comments", 2 if phase == "week_1" else 4))),
    }


def jitter_bounds_seconds(policy: dict[str, Any]) -> tuple[int, int]:
    bounds = policy.get("start_jitter_min")
    if isinstance(bounds, list) and len(bounds) == 2:
        lo, hi = int(bounds[0]) * 60, int(bounds[1]) * 60
        if 0 <= lo <= hi:
            return lo, hi
    return 120, 480


def lint_comment(text: str, evidence: str, own_handle: str) -> list[dict[str, str]]:
    failures: list[dict[str, str]] = []
    cleaned = (text or "").strip()
    ev = (evidence or "").strip()

    if len(ev) < 8:
        failures.append(
            {
                "code": "COMMENT_MISSING_EVIDENCE",
                "message": "Provide --evidence (>= 8 chars) naming the exact visual/physical detail observed.",
            }
        )

    if len(cleaned) < 40 or len(cleaned) > 280:
        failures.append(
            {
                "code": "COMMENT_LENGTH",
                "message": f"Comment must be 40..280 characters (got {len(cleaned)}).",
            }
        )

    sentences = [s.strip() for s in re.split(r"[.!?]+", cleaned) if s.strip()]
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

    own_bare = normalize_handle(own_handle).lstrip("@")
    if own_bare and own_bare in lower:
        failures.append(
            {
                "code": "COMMENT_SELF_PROMO",
                "message": f"Comment mentions own handle `{own_bare}`; remove self-reference.",
            }
        )

    for pat in AI_TELL_PATTERNS:
        if re.search(pat, lower):
            failures.append(
                {
                    "code": "COMMENT_AI_TELLS",
                    "message": f"Matched AI writing tell `{pat}` (humanizer rule); rewrite in plain engineer prose.",
                }
            )
            break

    if cleaned.count("—") >= 1 or cleaned.count("--") >= 1:
        if not any(f["code"] == "COMMENT_AI_TELLS" for f in failures):
            failures.append(
                {
                    "code": "COMMENT_AI_TELLS",
                    "message": "Remove em-dashes / double-hyphens; use periods or commas for natural comment cadence.",
                }
            )

    emoji_count = len(EMOJI_RE.findall(cleaned))
    if emoji_count >= 2:
        failures.append(
            {
                "code": "COMMENT_AI_TELLS",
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
    state_dir.mkdir(parents=True, exist_ok=True)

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
        if lock_path.exists():
            lock_path.unlink()
        print(json.dumps({"released": True, "path": str(lock_path)}))
        return 0

    # acquire
    if lock_path.exists():
        try:
            payload = json.loads(lock_path.read_text(encoding="utf-8"))
            holder = int(payload.get("pid", 0) or 0)
        except (OSError, json.JSONDecodeError, ValueError):
            payload = {}
            holder = 0
        if pid_alive(holder) and holder != args.pid:
            print(json.dumps({"ok": False, "code": "LOCK_HELD", "holder_pid": holder, "payload": payload}))
            return 1
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass

    record = {
        "pid": args.pid,
        "session": args.session,
        "acquired_at": utc_now().isoformat(),
    }
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except FileExistsError:
        print(json.dumps({"ok": False, "code": "LOCK_RACE", "path": str(lock_path)}))
        return 1

    print(json.dumps({"ok": True, "lock": record, "path": str(lock_path)}))
    return 0


def find_due_canaries(rows: list[dict[str, Any]], now: dt.datetime) -> list[dict[str, Any]]:
    checked_keys: set[tuple[str, str]] = set()
    for r in rows:
        if r.get("action") == "canary_check":
            checked_keys.add((str(r.get("platform", "")), normalize_url(str(r.get("url", "")))))

    due: list[dict[str, Any]] = []
    for r in rows:
        if r.get("action") != "comment":
            continue
        ts = parse_iso(str(r.get("ts", "")))
        if ts is None:
            continue
        age_h = (now - ts).total_seconds() / 3600.0
        key = (str(r.get("platform", "")), normalize_url(str(r.get("url", ""))))
        if 20.0 <= age_h <= 168.0 and key not in checked_keys:
            due.append(
                {
                    "platform": r.get("platform"),
                    "url": r.get("url"),
                    "creator": r.get("creator"),
                    "comment_id": r.get("comment_id"),
                    "posted_at": r.get("ts"),
                    "age_hours": round(age_h, 1),
                    "text_preview": str(r.get("text", ""))[:80],
                }
            )
    return due


def cmd_plan_session(args: argparse.Namespace) -> int:
    state_dir = pathlib.Path(args.state_dir)
    policy = load_json(state_dir / "policy.json")
    state = load_json(state_dir / "state.json")
    rows = read_ledger(state_dir / "ledger.jsonl")
    now = utc_now()
    today_str = now.date().isoformat()
    phase = resolve_phase(policy, state, now.date())
    caps = phase_caps(policy, phase)
    platforms = list(policy.get("platforms") or DEFAULT_PLATFORMS)
    rot_idx = int(state.get("rotation_index", 0)) % len(platforms)
    pair = [platforms[rot_idx], platforms[(rot_idx + 1) % len(platforms)]] if len(platforms) >= 2 else platforms

    used: dict[str, dict[str, int]] = {p: {"like": 0, "follow": 0, "save": 0, "comment": 0} for p in platforms}
    for r in rows:
        if str(r.get("ts", ""))[:10] != today_str:
            continue
        plat = str(r.get("platform", ""))
        act = str(r.get("action", ""))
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


def cmd_check_action(args: argparse.Namespace) -> int:
    state_dir = pathlib.Path(args.state_dir)
    policy = load_json(state_dir / "policy.json")
    state = load_json(state_dir / "state.json")
    rows = read_ledger(state_dir / "ledger.jsonl")
    now = utc_now()
    today_str = now.date().isoformat()

    failures: list[dict[str, str]] = []
    action = args.action.strip().lower()
    platform = args.platform.strip().lower()
    own_handle = primary_account(policy)
    allowed_platforms = [str(p).lower() for p in (policy.get("platforms") or DEFAULT_PLATFORMS)]
    session_num = args.session if args.session is not None else int(state.get("session_count", 0)) + 1

    if not policy.get("owner_approved_at"):
        failures.append({"code": "POLICY_UNAPPROVED", "message": "policy.json has no owner_approved_at date."})

    if action in FORBIDDEN_ACTIONS:
        failures.append({"code": "FORBIDDEN_ACTION", "message": f"Action `{action}` is strictly forbidden in warm-scout."})

    if action not in ACTIVE_REACTIONS:
        failures.append({"code": "UNKNOWN_ACTION", "message": f"Action `{action}` must be one of {sorted(ACTIVE_REACTIONS)}."})

    if platform not in allowed_platforms:
        failures.append({"code": "PLATFORM_NOT_ALLOWED", "message": f"Platform `{platform}` not in policy.platforms."})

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
    target_creator = normalize_handle(args.creator or "")
    target_url = normalize_url(args.url or "")
    own_bare = own_handle.lstrip("@")
    if own_handle and (target_creator == own_handle or (own_bare and f"/{own_bare}" in target_url)):
        failures.append(
            {
                "code": "SELF_INTERACTION",
                "message": f"Refused {action} targeting own account ({own_handle}).",
            }
        )

    # Duplicate target block
    if action == "follow" and target_creator:
        if any(
            r.get("action") == "follow"
            and str(r.get("platform", "")).lower() == platform
            and normalize_handle(str(r.get("creator", ""))) == target_creator
            for r in rows
        ):
            failures.append(
                {
                    "code": "DUPLICATE_TARGET",
                    "message": f"Already followed {target_creator} on {platform}.",
                }
            )
    elif target_url:
        if any(
            r.get("action") == action
            and str(r.get("platform", "")).lower() == platform
            and normalize_url(str(r.get("url", ""))) == target_url
            for r in rows
        ):
            failures.append(
                {
                    "code": "DUPLICATE_TARGET",
                    "message": f"Already performed `{action}` on {target_url}.",
                }
            )

    # Daily cap check
    phase = resolve_phase(policy, state, now.date())
    caps = phase_caps(policy, phase)
    used_today = sum(
        1
        for r in rows
        if str(r.get("ts", ""))[:10] == today_str
        and str(r.get("platform", "")).lower() == platform
        and str(r.get("action", "")).lower() == action
    )
    cap = caps.get(action, 0)
    if action in caps and used_today >= cap:
        failures.append(
            {
                "code": "DAILY_CAP_REACHED",
                "message": f"{platform} daily cap for `{action}` reached ({used_today}/{cap} in {phase}).",
            }
        )

    # Passive-watch warm-up floor before reacting in this session
    min_passive = int(policy.get("min_passive_before_react", 2))
    session_passive = sum(
        1
        for r in rows
        if r.get("session") == session_num
        and str(r.get("platform", "")).lower() == platform
        and r.get("action") == "watch_passive"
    )
    if session_passive < min_passive:
        failures.append(
            {
                "code": "PASSIVE_RATIO_FLOOR",
                "message": f"Record at least {min_passive} passive watches on {platform} in session {session_num} before `{action}` (have {session_passive}).",
            }
        )

    # Comment quality + humanizer gate
    if action == "comment":
        failures.extend(lint_comment(args.text or "", args.evidence or "", own_handle))

    result = {
        "ok": len(failures) == 0,
        "platform": platform,
        "action": action,
        "phase": phase,
        "used_today": used_today,
        "cap": cap,
        "session": session_num,
        "session_passive_watches": session_passive,
        "failures": failures,
    }
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


def cmd_record(args: argparse.Namespace) -> int:
    state_dir = pathlib.Path(args.state_dir)
    policy = load_json(state_dir / "policy.json")
    state_path = state_dir / "state.json"
    state = load_json(state_path)
    action = args.action.strip().lower()
    if action not in ALLOWED_EVENTS:
        print(json.dumps({"ok": False, "code": "UNKNOWN_EVENT", "allowed": sorted(ALLOWED_EVENTS)}))
        return 2

    session_num = args.session if args.session is not None else int(state.get("session_count", 0)) + 1
    row: dict[str, Any] = {
        "ts": utc_now().isoformat(),
        "session": session_num,
        "platform": args.platform.strip().lower(),
        "account": primary_account(policy),
        "action": action,
    }
    if args.url:
        row["url"] = args.url
    if args.creator:
        row["creator"] = args.creator
    if args.dwell_s is not None:
        row["dwell_s"] = args.dwell_s
    if args.text:
        row["text"] = args.text
    if args.evidence:
        row["evidence"] = args.evidence
    if args.comment_id:
        row["comment_id"] = args.comment_id
    if args.status:
        row["status"] = args.status
    if args.query:
        row["query"] = args.query
    if args.extra_json:
        extra = json.loads(args.extra_json)
        if not isinstance(extra, dict):
            raise ValueError("--extra-json must decode to an object")
        row.update(extra)

    append_jsonl(state_dir / "ledger.jsonl", row)

    if action == "session_complete":
        platforms = list(policy.get("platforms") or DEFAULT_PLATFORMS)
        state["session_count"] = max(int(state.get("session_count", 0)) + 1, session_num)
        state["last_run_at"] = row["ts"]
        if args.warmed_platforms:
            state["last_platforms"] = [p.strip().lower() for p in args.warmed_platforms.split(",") if p.strip()]
        state["rotation_index"] = (int(state.get("rotation_index", 0)) + 1) % max(1, len(platforms))
        state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({"ok": True, "recorded": row}))
    return 0


def cmd_record_probe(args: argparse.Namespace) -> int:
    state_dir = pathlib.Path(args.state_dir)
    policy = load_json(state_dir / "policy.json")
    state = load_json(state_dir / "state.json")
    session_num = args.session if args.session is not None else int(state.get("session_count", 0)) + 1

    raw_items = json.loads(pathlib.Path(args.items_file).read_text(encoding="utf-8")) if args.items_file else json.loads(args.items_json)
    if not isinstance(raw_items, list) or not raw_items:
        print(json.dumps({"ok": False, "code": "EMPTY_PROBE", "message": "Provide a non-empty JSON list of feed items."}))
        return 2

    terms: set[str] = set()
    for t in (policy.get("niche_topics") or []) + [x.strip() for x in (args.niche_terms or "").split(",") if x.strip()]:
        for tok in re.findall(r"[a-z0-9]+", str(t).lower()):
            if len(tok) >= 4:
                terms.add(tok)
    if args.niche_tsv and pathlib.Path(args.niche_tsv).exists():
        for line in pathlib.Path(args.niche_tsv).read_text(encoding="utf-8").splitlines()[1:]:
            parts = line.split("\t")
            if len(parts) >= 2 and parts[1].strip():
                terms.add(parts[1].strip().lower().lstrip("@"))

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
        "platform": args.platform.strip().lower(),
        "account": primary_account(policy),
        "action": "feed_probe",
        "surface": args.surface.strip().lower(),
        "sample_size": len(raw_items),
        "niche_matches": matched,
        "feed_purity": purity,
        "matched_samples": matched_titles[:5],
    }
    append_jsonl(state_dir / "ledger.jsonl", row)
    print(json.dumps({"ok": True, "probe": row}, indent=2))
    return 0


def cmd_emit_demand(args: argparse.Namespace) -> int:
    combined = f"{args.theme}\n{args.angle}"
    for pat in PII_PATTERNS:
        if re.search(pat, combined):
            print(
                json.dumps(
                    {
                        "ok": False,
                        "code": "PII_DETECTED",
                        "message": f"Demand signal matched PII/quote pattern `{pat}` (content-flow R5). Anonymize handles, emails, and verbatim quotes.",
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
        "platform": args.platform.strip().lower(),
        "source_url": normalize_url(args.source_url),
        "kind": args.kind,
        "theme": args.theme.strip(),
        "angle": args.angle.strip(),
        "evidence_count": args.evidence_count,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload["sha256"] = "sha256:" + hashlib.sha256(canonical).hexdigest()

    out_path = pathlib.Path(args.out)
    append_jsonl(out_path, payload)
    print(json.dumps({"ok": True, "signal": payload}, indent=2))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    state_dir = pathlib.Path(args.state_dir)
    policy = load_json(state_dir / "policy.json")
    state = load_json(state_dir / "state.json")
    rows = read_ledger(state_dir / "ledger.jsonl")
    now = utc_now()
    cutoff = now - dt.timedelta(days=args.days)

    window_rows = []
    for r in rows:
        ts = parse_iso(str(r.get("ts", "")))
        if ts is not None and ts >= cutoff:
            window_rows.append(r)

    counts: dict[str, dict[str, int]] = collections.defaultdict(lambda: collections.Counter())
    probes: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    canaries = {"checked": 0, "visible": 0, "hidden_or_missing": 0}
    sessions: set[int] = set()

    for r in window_rows:
        plat = str(r.get("platform", "unknown"))
        act = str(r.get("action", "unknown"))
        counts[plat][act] += 1
        if isinstance(r.get("session"), int):
            sessions.add(r["session"])
        if act == "feed_probe":
            probes[plat].append({"ts": r.get("ts"), "surface": r.get("surface"), "feed_purity": r.get("feed_purity")})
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

    purity_delta: dict[str, dict[str, Any]] = {}
    for plat, plist in probes.items():
        purity_delta[plat] = {
            "samples": len(plist),
            "first": plist[0]["feed_purity"],
            "latest": plist[-1]["feed_purity"],
            "delta": round(plist[-1]["feed_purity"] - plist[0]["feed_purity"], 3),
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
    p_lock.set_defaults(func=cmd_lock)

    p_plan = sub.add_parser("plan-session", help="Compute phase, remaining caps, platform pair, jitter, and due canaries")
    p_plan.add_argument("--no-jitter", action="store_true")
    p_plan.set_defaults(func=cmd_plan_session)

    p_chk = sub.add_parser("check-action", help="Fail-closed pre-action gate for like/follow/save/comment")
    p_chk.add_argument("--platform", required=True)
    p_chk.add_argument("--action", required=True)
    p_chk.add_argument("--url", default="")
    p_chk.add_argument("--creator", default="")
    p_chk.add_argument("--text", default="")
    p_chk.add_argument("--evidence", default="")
    p_chk.add_argument("--session", type=int, default=None)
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
