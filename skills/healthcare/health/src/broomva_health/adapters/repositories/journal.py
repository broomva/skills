"""The check-in journal: one JSON object per date in an owner-only JSONL file (BRO-3751).

The journal holds the most sensitive data the skill touches (mood, symptoms, the user's
own words), so the rules the CheckIn workflow states live here as code, not prose:

- **One object per date.** Recording a date preserves earlier answers unless updated.
  A changed answer clears its old score unless the update supplies a replacement.
- **Single writer.** Every write takes an exclusive ``flock`` on ``journal.lock`` (bounded
  wait), reads every line, merges, writes a temp file in the same directory, fsyncs it and
  ``os.replace``s it over the journal. A scheduled check-in and an on-demand one cannot
  interleave, duplicate a date or leave half a line.
- **Nothing is dropped.** A line that does not parse is kept verbatim, in place, and reported.
- **Owner-only.** The directory is 0700 and the file 0600. A user-chosen location is
  accepted only if :func:`private_dir_problems` finds nothing wrong with it.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import tempfile
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

__all__ = ["JournalLockTimeout", "JsonlJournal", "parse_value", "private_dir_problems"]

# Path fragments of folders that sync to a cloud (macOS iCloud Drive, File Provider mounts,
# the usual desktop sync clients). A journal must not live under one.
_CLOUD_MARKERS = (
    "/nextcloud/",
    "/owncloud/",
    "/pcloud drive/",
    "/megasync/",
    "/sync.com/",
    "/syncthing/",
    "/seafile/",
    "/library/mobile documents/",
    "/library/cloudstorage/",
    "/icloud drive/",
    "/dropbox/",
    "/google drive/",
    "/onedrive/",
    "/box sync/",
)


_ISO_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_LOCK_NAME = "journal.lock"


def _is_iso_day(day: object) -> bool:
    """A real calendar date written YYYY-MM-DD (``2026-02-30`` is not)."""
    if not isinstance(day, str) or not _ISO_DAY.fullmatch(day) or not day.isascii():
        return False
    try:
        date.fromisoformat(day)
    except ValueError:
        return False
    return True


class JournalLockTimeout(TimeoutError):
    """Another writer held the journal lock past the timeout. Nothing was written."""


def parse_value(key: str, raw: Any) -> Any:
    """Validate a JSON field without echoing its name or value.

    A label such as "Yes" or a note such as "No" stays text: the journal keeps the user's
    words. A score must be a finite number.
    """
    if key.endswith("_score"):
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not 0 <= raw <= 10:
            raise ValueError("scores must be JSON numbers from 0 to 10")
    elif key == "safety_stop":
        if raw is not True:
            raise ValueError("safety_stop must be true")
    elif key == "estimated":
        if not isinstance(raw, bool):
            raise ValueError("estimated must be a JSON boolean")
    elif not isinstance(raw, str):
        raise ValueError("answers must be JSON strings")
    return raw


def private_dir_problems(path: Path) -> list[str]:
    """Why ``path`` is not a safe home for the journal (empty list: it is).

    Checks the three things a sensitive file must not be: readable by others, inside a git
    work tree (one ``git add -A`` from a commit), or inside a cloud-synced folder.
    """
    problems: list[str] = []
    if path.expanduser().is_symlink():
        problems.append(f"{path} is a symlink; give the real folder")
    p = path.expanduser().resolve()
    if p.exists() and p.stat().st_mode & 0o077:
        problems.append(
            f"{p} is readable by other users (mode {oct(p.stat().st_mode & 0o777)}); needs 0700"
        )
    for parent in (p, *p.parents):
        if (parent / ".git").exists():
            problems.append(f"{p} is inside the git work tree {parent}")
            break
    probe = str(p).lower() + "/"
    synced_by_marker = any(m in probe for m in _CLOUD_MARKERS)
    # HOME itself can hold client config (~/.dropbox, ~/.sync). Check every other
    # ancestor, including roots on external volumes.
    home = Path.home().resolve()
    synced_by_root = any(
        (parent / mark).exists()
        for parent in (p, *p.parents)
        if parent != home
        for mark in (".stfolder", ".sync", ".nextcloudsync.log", ".owncloudsync.log", ".dropbox")
    )
    if synced_by_marker or synced_by_root:
        problems.append(f"{p} is inside a known cloud-synced folder")
    return problems


@dataclass
class JsonlJournal:
    path: Path
    lock_timeout_s: float = 10.0
    unparsed: list[str] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        if self.path.name.casefold() == _LOCK_NAME:
            raise ValueError("the journal filename is reserved for locking")

    def read(self) -> dict[str, dict[str, Any]]:
        """Entries by date. Lines that do not parse are kept in ``self.unparsed``."""
        entries, _ = self._read_ordered()
        return {k: v for k, v in entries.items() if isinstance(v, dict)}

    def recent(self, n: int, *, live_only: bool = False) -> list[dict[str, Any]]:
        entries = self.read()
        result: list[dict[str, Any]] = []
        for d in sorted(entries):
            entry = entries[d]
            if live_only and entry.get("estimated") is True:
                if entry.get("safety_stop") is not True:
                    continue
                # Preserve the safety-stop marker without leaking estimated answers or scores.
                entry = {k: entry[k] for k in ("date", "at", "safety_stop") if k in entry}
            result.append(entry)
        return result[-n:]

    def record(self, day: str, fields: dict[str, Any], *, at: str | None = None) -> dict[str, Any]:
        """Merge ``fields`` into ``day``'s entry and persist atomically. Returns the merged entry."""
        if not _is_iso_day(day):
            raise ValueError("date must be a real YYYY-MM-DD date")
        if "safety_stop" in fields:
            if fields["safety_stop"] is not True:
                raise ValueError("safety_stop can only be True")
            if set(fields) != {"safety_stop"}:
                raise ValueError("safety_stop is recorded alone, with no other answers")
        if "estimated" in fields:
            if not isinstance(fields["estimated"], bool):
                raise ValueError("estimated must be a JSON boolean")
            if set(fields) == {"estimated"}:
                raise ValueError("estimated cannot be recorded alone without answers")
        if self.path.exists() and not self.path.is_file():
            raise ValueError(f"{self.path} exists and is not a regular file")
        if self.path.is_symlink():
            raise ValueError(f"{self.path} is a symlink; the journal must be a regular file")
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(self.path.parent, 0o700)
        lock_flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        lock_fd = os.open(self.path.parent / _LOCK_NAME, lock_flags, 0o600)
        with os.fdopen(lock_fd, "w") as lock:
            self._acquire(lock)
            try:
                entries, order = self._read_ordered()
                prior = dict(entries.get(day) or {})
                is_safety = fields.get("safety_stop") is True
                prior_has_live_answers = (
                    prior.get("estimated") is not True
                    and bool(set(prior) - {"date", "at", "safety_stop"})
                )
                if fields.get("estimated") is True and prior_has_live_answers:
                    raise ValueError("cannot mark a day with existing live answers as estimated")
                # Replacing an estimated entry with live answers drops prior imputed fields
                # so rough catch-up data is never promoted to live data; safety_stop stays intact.
                answer_keys = {
                    k
                    for k in fields
                    if k not in ("date", "at", "estimated", "safety_stop")
                    and not k.endswith("_score")
                }
                if prior.get("estimated") is True and not is_safety and fields.get("estimated") is not True:
                    if not answer_keys:
                        raise ValueError("replacing an estimated entry requires at least one answer")
                    merged: dict[str, Any] = {}
                    if prior.get("safety_stop") is True:
                        merged["safety_stop"] = True
                else:
                    merged = prior
                for key, answer in fields.items():
                    score_key = f"{key}_score"
                    if not key.endswith("_score") and merged.get(key) != answer and score_key not in fields:
                        merged.pop(score_key, None)
                merged.update(fields)
                if fields.get("estimated") is False:
                    merged.pop("estimated", None)
                merged["date"] = day
                if at:
                    merged["at"] = at
                if day not in entries:
                    order.append(day)
                entries[day] = merged
                self._replace(entries, order)
                return merged
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    # ── internals ────────────────────────────────────────────────────────────

    def _acquire(self, lock: Any) -> None:
        deadline = time.monotonic() + self.lock_timeout_s
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise JournalLockTimeout(
                        f"journal lock held for more than {self.lock_timeout_s}s; nothing written"
                    ) from None
                time.sleep(0.05)

    def _read_ordered(self) -> tuple[dict[str, Any], list[str]]:
        """Entries keyed by date (unparsed lines keyed ``~line-N``) and their file order."""
        self.unparsed = []
        entries: dict[str, Any] = {}
        order: list[str] = []
        try:
            text = self.path.read_text(encoding="utf-8", errors="surrogateescape")
        except FileNotFoundError:
            return entries, order
        # Split strictly on LF (trimming a trailing CR), never str.splitlines(): Unicode
        # line separators (\u2028, \u2029, \x85) inside JSON strings are valid JSONL content
        # and must not split a record into corrupt fragments.
        lines = [ln[:-1] if ln.endswith("\r") else ln for ln in text.split("\n")]
        for i, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                day = obj["date"] if isinstance(obj, dict) else None
                if not isinstance(day, str) or not _is_iso_day(day):
                    raise ValueError("no real ISO date")
                json.dumps(obj, allow_nan=False)  # a line we could not write back is kept as is
            except (ValueError, KeyError):
                key = f"~line-{i:06d}"
                self.unparsed.append(line)
                entries[key] = line
                order.append(key)
                continue
            if day not in entries:
                order.append(day)
            entries[day] = {**entries.get(day, {}), **obj}  # a duplicated date merges
        return entries, order

    def _replace(self, entries: dict[str, Any], order: list[str]) -> None:
        dated = sorted(k for k in order if not k.startswith("~"))
        it = iter(dated)
        # Dated entries come out sorted; an unparsed line keeps its slot among them.
        rows = [
            entries[k]
            if k.startswith("~")
            else json.dumps(entries[next(it)], ensure_ascii=False, allow_nan=False)
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029")
            .replace("\x85", "\\u0085")
            for k in order
        ]
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".journal-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as fh:
                fh.write("".join(r + "\n" for r in rows))
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
