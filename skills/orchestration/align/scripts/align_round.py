#!/usr/bin/env python3
"""Deterministic state machine, reply parser, HTML renderer, and decision exporter for `align`.

Stdlib-only Python 3.11+. Exit codes:
  0 — success / valid
  1 — validation or policy refusal (e.g., schema error, unknown choice, blocked one-way door)
  2 — CLI usage or I/O error
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VALID_REVERSIBILITY = ("reversible", "one-way")
ALT_KEY_RE = re.compile(r"^[A-Z]$")
MAX_PROPOSALS_PER_ROUND = 10


class AlignError(Exception):
    """Expected validation or domain refusal (exit 1)."""


class AlignIOError(Exception):
    """CLI / filesystem / parse error (exit 2)."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_json(path: Path) -> Any:
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise AlignIOError(f"could not read file: {exc}") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AlignIOError(f"invalid JSON at line {exc.lineno}, col {exc.colno}: {exc.msg}") from exc


def _write_text(path: Path, content: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as exc:
        raise AlignIOError(f"could not write file: {exc}") from exc


def _write_json(path: Path, payload: Any) -> None:
    _write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def validate_proposals(proposals: Any) -> list[dict[str, Any]]:
    """Validate and normalize a list of round proposals."""
    if not isinstance(proposals, list) or not proposals:
        raise AlignError("proposals must be a non-empty list")
    if len(proposals) > MAX_PROPOSALS_PER_ROUND:
        raise AlignError(
            f"too many proposals in one round ({len(proposals)} > {MAX_PROPOSALS_PER_ROUND}); split into rounds"
        )

    normalized: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    for idx, item in enumerate(proposals, start=1):
        if not isinstance(item, dict):
            raise AlignError(f"proposal #{idx} must be an object")

        pid = item.get("id", idx)
        if not isinstance(pid, int) or isinstance(pid, bool) or pid != idx:
            raise AlignError(f"proposal #{idx} must have sequential integer id={idx} (got {pid!r})")
        if pid in seen_ids:
            raise AlignError(f"duplicate proposal id {pid}")
        seen_ids.add(pid)

        statement = item.get("statement")
        if not isinstance(statement, str) or not statement.strip():
            raise AlignError(f"proposal {pid}: missing non-empty 'statement'")

        foldout_title = item.get("foldout_title")
        if not isinstance(foldout_title, str) or not foldout_title.strip():
            raise AlignError(f"proposal {pid}: missing non-empty 'foldout_title'")

        rationale = item.get("rationale")
        if not isinstance(rationale, str) or not rationale.strip():
            raise AlignError(f"proposal {pid}: missing non-empty 'rationale'")

        reversibility = item.get("reversibility", "reversible")
        if reversibility not in VALID_REVERSIBILITY:
            raise AlignError(
                f"proposal {pid}: reversibility must be one of {VALID_REVERSIBILITY} (got {reversibility!r})"
            )

        alternatives_raw = item.get("alternatives")
        if not isinstance(alternatives_raw, dict) or not alternatives_raw:
            raise AlignError(f"proposal {pid}: 'alternatives' must be a non-empty object mapping A/B/C -> text")

        alternatives: dict[str, str] = {}
        expected_letters = [chr(ord("A") + i) for i in range(len(alternatives_raw))]
        for k, v in alternatives_raw.items():
            if not isinstance(k, str) or not ALT_KEY_RE.match(k):
                raise AlignError(f"proposal {pid}: alternative key {k!r} must be a single uppercase letter A-Z")
            if not isinstance(v, str) or not v.strip():
                raise AlignError(f"proposal {pid}: alternative {k} must have non-empty text")
            alternatives[k] = v.strip()

        if sorted(alternatives.keys()) != expected_letters:
            raise AlignError(
                f"proposal {pid}: alternative keys must be contiguous starting at A (expected {expected_letters}, got {sorted(alternatives.keys())})"
            )

        carried_from = item.get("carried_from")
        if carried_from is not None and (
            not isinstance(carried_from, int) or isinstance(carried_from, bool) or carried_from < 1
        ):
            raise AlignError(
                f"proposal {pid}: 'carried_from' must be a positive integer or null (got {carried_from!r})"
            )

        normalized.append(
            {
                "id": pid,
                "statement": statement.strip(),
                "foldout_title": foldout_title.strip(),
                "rationale": rationale.strip(),
                "reversibility": reversibility,
                "alternatives": {k: alternatives[k] for k in expected_letters},
                "status": "open",
                "unread": bool(item.get("unread", False)),
                "carried_from": carried_from,
            }
        )

    return normalized


def validate_round_payload(data: Any) -> dict[str, Any]:
    """Validate an input round specification JSON object."""
    if not isinstance(data, dict):
        raise AlignError("round payload must be a JSON object")
    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        raise AlignError("round payload requires a non-empty 'title'")
    context = data.get("context", "")
    if not isinstance(context, str):
        raise AlignError("'context' must be a string when provided")
    proposals = validate_proposals(data.get("proposals"))
    return {
        "title": title.strip(),
        "context": context.strip(),
        "proposals": proposals,
    }


def init_state(round_payload: dict[str, Any]) -> dict[str, Any]:
    validated = validate_round_payload(round_payload)
    return {
        "version": 1,
        "title": validated["title"],
        "context": validated["context"],
        "round": 1,
        "created_at": _utc_now(),
        "updated_at": _utc_now(),
        "decisions": [],
        "open_proposals": validated["proposals"],
        "last_interpretation": None,
        "last_reply_summary": None,
        "last_reply_round": None,
        "ready_to_implement": False,
    }


def _record_decision(
    state: dict[str, Any],
    proposal: dict[str, Any],
    *,
    chosen_key: str | None,
    via: str,
    note: str | None = None,
) -> dict[str, Any]:
    if chosen_key is None:
        chosen_statement = proposal["statement"]
        rejected = dict(proposal["alternatives"])
    else:
        chosen_statement = proposal["alternatives"][chosen_key]
        rejected = {"recommended": proposal["statement"]}
        for k, v in proposal["alternatives"].items():
            if k != chosen_key:
                rejected[k] = v

    entry = {
        "round": state["round"],
        "source_id": proposal["id"],
        "statement": chosen_statement,
        "chosen_alternative": chosen_key,
        "reversibility": proposal["reversibility"],
        "rationale": proposal["rationale"],
        "rejected_alternatives": rejected,
        "decided_via": via,
        "decided_at": _utc_now(),
    }
    if note:
        entry["note"] = note
    state["decisions"].append(entry)
    return entry


def _format_id_list(ids: list[int]) -> str:
    if not ids:
        return ""
    if len(ids) == 1:
        return str(ids[0])
    if len(ids) == 2:
        return f"{ids[0]} and {ids[1]}"
    return ", ".join(str(x) for x in ids[:-1]) + f", and {ids[-1]}"


def _parse_clauses(reply: str) -> tuple[list[dict[str, Any]], str | None]:
    """Parse terse reply grammar into structured directives plus optional freeform note."""
    text = reply.strip()
    if not text:
        raise AlignError("reply cannot be empty")

    note: str | None = None
    found_seps = [(text.find(sep), sep) for sep in (" — ", " -- ") if sep in text]
    if found_seps:
        _, earliest_sep = min(found_seps, key=lambda pair: pair[0])
        text, tail = text.split(earliest_sep, 1)
        note = tail.strip() or None

    raw_parts = [p.strip() for p in re.split(r"[,;\n]+", text) if p.strip()]
    if not raw_parts:
        raise AlignError("reply contained no actionable clauses")

    clauses: list[dict[str, Any]] = []
    for part in raw_parts:
        low = part.lower().strip()

        if low in ("accept-all", "confirm-all", "accept all", "confirm all"):
            clauses.append({"op": "accept_all"})
            continue
        if low in ("accept", "ok", "yes", "lgtm", "approve"):
            clauses.append({"op": "accept"})
            continue
        if low in ("implement", "ship", "go", "build"):
            clauses.append({"op": "implement"})
            continue

        # "accept, but I don't know about 4.." or "4.." / "stop 4" / "unread 4.."
        m_cutoff = re.match(r"^(?:but\s+)?(?:i\s+don'?t\s+know\s+about\s+|unsure\s+about\s+|unread\s+|stop\s+at\s+)?(\d+)\.\.$", low)
        if m_cutoff:
            clauses.append({"op": "cutoff", "id": int(m_cutoff.group(1))})
            continue

        # "hold 2", "skip 2", "defer 2", "2 hold"
        m_hold = re.match(r"^(?:hold|skip|defer|unsure)\s+#?(\d+)$", low) or re.match(
            r"^#?(\d+)\s+(?:hold|skip|defer|unsure)$", low
        )
        if m_hold:
            clauses.append({"op": "hold", "id": int(m_hold.group(1))})
            continue

        # "1 ok", "1 accept", "1 yes", "confirm 1"
        m_ok = re.match(r"^#?(\d+)\s+(?:ok|accept|yes|confirm)$", low) or re.match(
            r"^(?:ok|accept|confirm)\s+#?(\d+)$", low
        )
        if m_ok:
            clauses.append({"op": "confirm", "id": int(m_ok.group(1))})
            continue

        # "3b", "3 b", "3B"
        m_pick = re.match(r"^#?(\d+)\s*([a-z])$", low)
        if m_pick:
            clauses.append({"op": "pick", "id": int(m_pick.group(1)), "letter": m_pick.group(2).upper()})
            continue

        raise AlignError(
            f"unrecognized reply clause {part!r}; use 'accept', 'accept-all', 'implement', "
            "'<N><letter>' (e.g. '3b'), '<N> ok', 'hold <N>', or '<N>..'"
        )

    return clauses, note


def apply_reply(state: dict[str, Any], reply: str) -> dict[str, Any]:
    """Apply a user reply deterministically to open proposals, enforcing one-way-door safety."""
    open_props: list[dict[str, Any]] = state.get("open_proposals", [])
    if not open_props:
        raise AlignError("no open proposals to apply reply to")

    by_id: dict[int, dict[str, Any]] = {p["id"]: p for p in open_props}
    ordered_ids = [p["id"] for p in open_props]
    clauses, note = _parse_clauses(reply)

    explicit_confirm: set[int] = set()
    explicit_hold: set[int] = set()
    explicit_picks: dict[int, str] = {}
    wants_accept = False
    wants_accept_all = False
    wants_implement = False
    cutoff_id: int | None = None

    for clause in clauses:
        op = clause["op"]
        if op == "accept":
            wants_accept = True
        elif op == "accept_all":
            wants_accept_all = True
        elif op == "implement":
            wants_implement = True
        elif op == "confirm":
            pid = clause["id"]
            if pid not in by_id:
                raise AlignError(f"proposal {pid} is not open (open ids: {ordered_ids})")
            explicit_confirm.add(pid)
        elif op == "hold":
            pid = clause["id"]
            if pid not in by_id:
                raise AlignError(f"proposal {pid} is not open (open ids: {ordered_ids})")
            explicit_hold.add(pid)
        elif op == "cutoff":
            pid = clause["id"]
            if pid not in by_id:
                raise AlignError(f"cutoff proposal {pid} is not open (open ids: {ordered_ids})")
            cutoff_id = pid if cutoff_id is None else min(cutoff_id, pid)
        elif op == "pick":
            pid = clause["id"]
            letter = clause["letter"]
            if pid not in by_id:
                raise AlignError(f"proposal {pid} is not open (open ids: {ordered_ids})")
            if letter not in by_id[pid]["alternatives"]:
                valid = sorted(by_id[pid]["alternatives"].keys())
                raise AlignError(f"proposal {pid} has no alternative {letter} (available: {valid})")
            if pid in explicit_picks and explicit_picks[pid] != letter:
                raise AlignError(f"conflicting alternatives for proposal {pid}: {explicit_picks[pid]} vs {letter}")
            explicit_picks[pid] = letter

    overlap = (explicit_confirm & explicit_hold) | (set(explicit_picks) & explicit_hold) | (
        explicit_confirm & set(explicit_picks)
    )
    if overlap:
        raise AlignError(f"conflicting directives for proposal(s): {sorted(overlap)}")

    # Prefix-truncation boundary:
    # - A pick (e.g. `3b`) without `accept`/`accept-all`/`implement` implies:
    #   prefix 1..(max_picked-1) considered accepted (reversible only; one-way held unless explicitly confirmed),
    #   items after max_picked marked unread.
    # - A cutoff (`4..`) implies: items >= 4 are held/unread; items < 4 considered accepted when paired with `accept`.
    prefix_limit: int | None = None
    unread_from: int | None = None

    if explicit_picks and not (wants_accept or wants_accept_all or wants_implement):
        last_pick = max(explicit_picks.keys())
        prefix_limit = last_pick - 1
        unread_from = last_pick + 1

    if cutoff_id is not None:
        prefix_limit = cutoff_id - 1 if prefix_limit is None else min(prefix_limit, cutoff_id - 1)
        unread_from = cutoff_id if unread_from is None else min(unread_from, cutoff_id)

    accepted_ids: list[int] = []
    overridden: list[dict[str, Any]] = []
    held_one_way_ids: list[int] = []
    held_explicit_ids: list[int] = []
    unread_ids: list[int] = []
    remaining_open: list[dict[str, Any]] = []

    for prop in open_props:
        pid = prop["id"]
        is_one_way = prop["reversibility"] == "one-way"

        if pid in explicit_hold:
            held_explicit_ids.append(pid)
            remaining_open.append({**prop, "unread": False})
            continue

        if pid in explicit_picks:
            letter = explicit_picks[pid]
            _record_decision(state, prop, chosen_key=letter, via=f"{pid}{letter.lower()}", note=note)
            overridden.append({"id": pid, "letter": letter, "statement": prop["alternatives"][letter]})
            continue

        if pid in explicit_confirm:
            _record_decision(state, prop, chosen_key=None, via=f"{pid} ok", note=note)
            accepted_ids.append(pid)
            continue

        if unread_from is not None and pid >= unread_from:
            unread_ids.append(pid)
            remaining_open.append({**prop, "unread": True})
            continue

        in_implicit_accept_scope = (
            wants_accept_all
            or wants_accept
            or wants_implement
            or (prefix_limit is not None and pid <= prefix_limit)
        )

        if in_implicit_accept_scope:
            if is_one_way and not wants_accept_all:
                held_one_way_ids.append(pid)
                remaining_open.append({**prop, "unread": False})
            else:
                via = "accept-all" if wants_accept_all else ("implement" if wants_implement else "prefix-accept")
                _record_decision(state, prop, chosen_key=None, via=via, note=note)
                accepted_ids.append(pid)
            continue

        # Not covered by any directive (e.g., user only typed `2 ok`) -> stays open, preserving unread state
        remaining_open.append(dict(prop))

    state["open_proposals"] = remaining_open
    state["updated_at"] = _utc_now()

    ready_to_implement = bool(wants_implement and not remaining_open)
    state["ready_to_implement"] = ready_to_implement

    # Build canonical single-line state-echo header
    segments: list[str] = []
    if accepted_ids:
        segments.append(f"{_format_id_list(accepted_ids)} accepted")
    for ov in overridden:
        segments.append(f"{ov['id']} switched to {ov['letter']}")
    if held_one_way_ids:
        segments.append(
            f"{_format_id_list(held_one_way_ids)} held (one-way door — needs explicit '{held_one_way_ids[0]} ok' or 'accept-all')"
        )
    if held_explicit_ids:
        segments.append(f"{_format_id_list(held_explicit_ids)} deferred")
    if unread_ids:
        segments.append(f"{_format_id_list(unread_ids)} unread")
    if wants_implement and remaining_open:
        segments.append("implement blocked until open one-way/deferred items are settled")
    elif ready_to_implement:
        segments.append("all proposals settled — ready to implement")

    decided_count = len(state["decisions"])
    open_count = len(remaining_open)
    summary_text = "; ".join(segments) if segments else "no change"
    header = f"Read as: {summary_text}. Decided: {decided_count} · Open: {open_count}"
    state["last_interpretation"] = header
    state["last_reply_summary"] = summary_text
    state["last_reply_round"] = int(state.get("round", 1))

    return {
        "header": header,
        "accepted": accepted_ids,
        "overridden": overridden,
        "held_one_way": held_one_way_ids,
        "deferred": held_explicit_ids,
        "unread": unread_ids,
        "decided_count": decided_count,
        "open_count": open_count,
        "ready_to_implement": ready_to_implement,
    }


def advance_round(state: dict[str, Any], new_proposals: list[dict[str, Any]], *, drop_carried: bool = False) -> dict[str, Any]:
    """Start the next round by combining newly proposed items with still-open proposals from prior rounds."""
    carried = [] if drop_carried else state.get("open_proposals", [])
    combined: list[dict[str, Any]] = []
    next_id = 1

    # New follow-up proposals come first (ordered by blast radius); still-open carried items follow.
    for idx, item in enumerate(new_proposals, start=1):
        if not isinstance(item, dict):
            raise AlignError(f"new proposal #{idx} must be an object (got {type(item).__name__})")
        entry = dict(item)
        entry["id"] = next_id
        entry["unread"] = False
        combined.append(entry)
        next_id += 1

    for idx, old in enumerate(carried, start=1):
        if not isinstance(old, dict):
            raise AlignError(f"carried proposal #{idx} in state must be an object")
        entry = dict(old)
        entry["carried_from"] = old.get("id")
        entry["id"] = next_id
        combined.append(entry)
        next_id += 1

    validated = validate_proposals(combined)
    prev_round = int(state.get("round", 1))
    state["round"] = prev_round + 1
    state["open_proposals"] = validated
    state["ready_to_implement"] = False
    state["updated_at"] = _utc_now()

    reply_summary = state.get("last_reply_summary")
    reply_round = state.get("last_reply_round")
    if reply_summary and reply_round == prev_round:
        renumbered = [
            f"old {p['carried_from']} → #{p['id']}"
            for p in validated
            if p.get("carried_from") is not None
        ]
        carried_note = f" ({', '.join(renumbered)})" if renumbered else ""
        decided_count = len(state.get("decisions", []))
        open_count = len(validated)
        state["last_interpretation"] = (
            f"Round {prev_round} reply: {reply_summary}. "
            f"Decided: {decided_count} · Open: {open_count}{carried_note}"
        )
    else:
        state["last_interpretation"] = None
    return state


def render_html(state: dict[str, Any], *, mode: str = "t3") -> str:
    """Render the current alignment round as HTML (mode='t3' for html_render, or mode='standalone')."""
    if mode not in ("t3", "standalone"):
        raise AlignError(f"unsupported render mode {mode!r}; use 't3' or 'standalone'")

    title = html.escape(state.get("title", "Plan Alignment"))
    round_num = int(state.get("round", 1))
    header_line = state.get("last_interpretation")
    open_props: list[dict[str, Any]] = state.get("open_proposals", [])
    decided_count = len(state.get("decisions", []))
    open_count = len(open_props)

    items_html: list[str] = []
    for prop in open_props:
        pid = prop["id"]
        stmt = html.escape(prop["statement"])
        ftitle = html.escape(prop["foldout_title"])
        rationale = html.escape(prop["rationale"])
        is_one_way = prop["reversibility"] == "one-way"
        is_unread = bool(prop.get("unread"))
        carried_from = prop.get("carried_from")

        badges: list[str] = []
        if is_one_way:
            badges.append('<span class="badge badge-oneway">ONE-WAY DOOR</span>')
        if is_unread:
            label = f"UNREAD · WAS #{carried_from}" if carried_from else "UNREAD"
            badges.append(f'<span class="badge badge-unread">{html.escape(label)}</span>')
        elif carried_from is not None:
            badges.append(f'<span class="badge badge-carried">{html.escape(f"OPEN · WAS #{carried_from}")}</span>')

        badge_html = f'<div class="badges">{"".join(badges)}</div>' if badges else ""

        alts_rows = []
        for letter, desc in prop["alternatives"].items():
            alts_rows.append(
                f'<li><span class="alt-key">{html.escape(letter)}.</span> '
                f'<span>{html.escape(desc)}</span></li>'
            )
        alts_html = "".join(alts_rows)

        items_html.append(
            f"""<section class="proposal{' is-oneway' if is_one_way else ''}" id="p{pid}">
  <div class="proposal-head">
    <span class="num">{pid}</span>
    <div class="proposal-body">
      <div class="statement">{stmt}</div>
      {badge_html}
      <details class="foldout">
        <summary>{ftitle}</summary>
        <div class="foldout-body">
          <p class="rationale">{rationale}</p>
          <div class="alts-label">Alternatives</div>
          <ul class="alts">{alts_html}</ul>
        </div>
      </details>
    </div>
  </div>
</section>"""
        )

    echo_html = (
        f'<div class="echo">{html.escape(header_line)}</div>'
        if header_line
        else ""
    )

    legend_html = ""
    if round_num == 1:
        legend_html = """<div class="legend">
  <div class="legend-title">Terse replies</div>
  <div class="legend-grid">
    <code>accept</code><span>Accept all reversible proposals (one-way doors stay held)</span>
    <code>3b</code><span>Accept reversible 1–2, pick B for 3, keep 4+ unread</span>
    <code>1 ok, 3b</code><span>Explicitly confirm one-way #1, pick B for 3</span>
    <code>accept-all</code><span>Explicitly confirm every open proposal including one-way doors</span>
    <code>implement</code><span>Start building once no one-way doors remain open</span>
  </div>
</div>"""

    if mode == "t3":
        # T3 Code html_render contract: no background on html/body/root, no outer border/card/padding, no vh units,
        # use theme CSS variables on :root.
        return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
<style>
  *, *::before, *::after {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    font-family: var(--font-sans, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif);
    color: var(--foreground);
    line-height: 1.48;
  }}
  .wrap {{
    width: 100%;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }}
  .meta-bar {{
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    padding-bottom: 4px;
    border-bottom: 1px solid var(--border);
  }}
  .meta-title {{
    font-size: 14px;
    font-weight: 600;
    letter-spacing: -0.01em;
    color: var(--foreground);
  }}
  .meta-tally {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11px;
    color: var(--muted-foreground);
  }}
  .echo {{
    font-size: 12.5px;
    padding: 8px 12px;
    border-radius: var(--radius, 8px);
    background: var(--secondary);
    color: var(--secondary-foreground, var(--foreground));
    border-left: 3px solid var(--accent);
  }}
  .proposal {{
    padding: 12px 14px;
    border-radius: var(--radius, 8px);
    background: var(--card);
    border: 1px solid var(--border);
  }}
  .proposal.is-oneway {{
    border-left: 3px solid var(--warning);
  }}
  .proposal-head {{
    display: flex;
    align-items: flex-start;
    gap: 10px;
  }}
  .num {{
    flex: 0 0 22px;
    height: 22px;
    border-radius: 999px;
    background: var(--secondary);
    color: var(--foreground);
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11.5px;
    font-weight: 600;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    margin-top: 1px;
  }}
  .proposal.is-oneway .num {{
    background: var(--warning-surface, var(--secondary));
    color: var(--warning);
  }}
  .proposal-body {{
    flex: 1 1 auto;
    min-width: 0;
  }}
  .statement {{
    font-size: 13.5px;
    font-weight: 600;
    color: var(--foreground);
  }}
  .badges {{
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-top: 5px;
  }}
  .badge {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 0.03em;
    padding: 2px 6px;
    border-radius: 4px;
  }}
  .badge-oneway {{
    background: var(--warning-surface, var(--secondary));
    color: var(--warning);
  }}
  .badge-unread, .badge-carried {{
    background: var(--secondary);
    color: var(--muted-foreground);
  }}
  .foldout {{
    margin-top: 6px;
  }}
  .foldout summary {{
    cursor: pointer;
    font-size: 12.5px;
    color: var(--muted-foreground);
    user-select: none;
    list-style: none;
  }}
  .foldout summary::-webkit-details-marker {{ display: none; }}
  .foldout summary::before {{
    content: "▸ ";
    display: inline-block;
    width: 12px;
    color: var(--muted-foreground);
  }}
  .foldout[open] summary::before {{
    content: "▾ ";
  }}
  .foldout summary:hover {{
    color: var(--foreground);
  }}
  .foldout-body {{
    margin-top: 8px;
    padding-top: 8px;
    border-top: 1px solid var(--border);
    font-size: 12.5px;
    color: var(--muted-foreground);
  }}
  .rationale {{
    margin: 0 0 8px 0;
    color: var(--foreground);
  }}
  .alts-label {{
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted-foreground);
    margin-bottom: 4px;
  }}
  .alts {{
    margin: 0;
    padding: 0;
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }}
  .alts li {{
    display: flex;
    gap: 6px;
    color: var(--foreground);
  }}
  .alt-key {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-weight: 600;
    color: var(--accent);
    flex: 0 0 auto;
  }}
  .legend {{
    padding: 10px 14px;
    border-radius: var(--radius, 8px);
    background: var(--secondary);
    font-size: 12px;
  }}
  .legend-title {{
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted-foreground);
    margin-bottom: 6px;
  }}
  .legend-grid {{
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 4px 12px;
    align-items: baseline;
  }}
  .legend-grid code {{
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11.5px;
    padding: 1px 5px;
    border-radius: 4px;
    background: var(--code-background, var(--card));
    color: var(--foreground);
  }}
  .legend-grid span {{
    color: var(--muted-foreground);
  }}
</style>
</head>
<body>
<div class="wrap">
  <div class="meta-bar">
    <div class="meta-title">{title} · Round {round_num}</div>
    <div class="meta-tally">Decided {decided_count} · Open {open_count}</div>
  </div>
  {echo_html}
  {"".join(items_html)}
  {legend_html}
</div>
</body>
</html>
"""

    # Standalone mode for terminal/CLI hosts without inline HTML rendering.
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} — Round {round_num}</title>
<style>
  :root {{
    color-scheme: light dark;
    --bg: #ffffff; --fg: #14171f; --muted: #5a6475; --card: #f6f8fa;
    --border: #d8dee6; --accent: #2563eb; --warn: #b45309; --warn-bg: #fef3c7;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --bg: #0d1117; --fg: #e6edf3; --muted: #8b949e; --card: #161b22;
      --border: #30363d; --accent: #58a6ff; --warn: #f59e0b; --warn-bg: #3b2a0a;
    }}
  }}
  body {{
    margin: 0; padding: 24px 16px; background: var(--bg); color: var(--fg);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; line-height: 1.5;
  }}
  main {{ max-width: 720px; margin: 0 auto; display: flex; flex-direction: column; gap: 12px; }}
  .meta-bar {{ display: flex; justify-content: space-between; border-bottom: 1px solid var(--border); padding-bottom: 8px; }}
  .meta-title {{ font-weight: 600; font-size: 16px; }}
  .meta-tally {{ font-family: ui-monospace, monospace; font-size: 12px; color: var(--muted); }}
  .echo {{ padding: 10px 12px; border-radius: 8px; background: var(--card); border-left: 3px solid var(--accent); font-size: 13px; }}
  .proposal {{ padding: 14px; border-radius: 8px; background: var(--card); border: 1px solid var(--border); }}
  .proposal.is-oneway {{ border-left: 3px solid var(--warn); }}
  .proposal-head {{ display: flex; gap: 10px; align-items: flex-start; }}
  .num {{ font-family: ui-monospace, monospace; font-weight: 700; min-width: 22px; }}
  .statement {{ font-weight: 600; }}
  .badges {{ display: flex; gap: 6px; margin-top: 4px; }}
  .badge {{ font-family: ui-monospace, monospace; font-size: 10px; font-weight: 600; padding: 2px 6px; border-radius: 4px; }}
  .badge-oneway {{ background: var(--warn-bg); color: var(--warn); }}
  .badge-unread, .badge-carried {{ background: var(--border); color: var(--fg); }}
  .foldout {{ margin-top: 6px; }}
  .foldout summary {{ cursor: pointer; color: var(--muted); font-size: 13px; }}
  .foldout-body {{ margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--border); font-size: 13px; }}
  .alts-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); margin: 8px 0 4px; }}
  .alts {{ margin: 0; padding-left: 0; list-style: none; display: flex; flex-direction: column; gap: 4px; }}
  .alt-key {{ font-family: ui-monospace, monospace; font-weight: 700; color: var(--accent); }}
  .legend {{ padding: 12px; border-radius: 8px; background: var(--card); border: 1px solid var(--border); font-size: 12.5px; }}
  .legend-grid {{ display: grid; grid-template-columns: auto 1fr; gap: 4px 12px; margin-top: 6px; }}
</style>
</head>
<body>
<main>
  <div class="meta-bar">
    <div class="meta-title">{title} · Round {round_num}</div>
    <div class="meta-tally">Decided {decided_count} · Open {open_count}</div>
  </div>
  {echo_html}
  {"".join(items_html)}
  {legend_html}
</main>
<script>
  function openAnchoredFoldout() {{
    const targetId = location.hash ? location.hash.slice(1) : "";
    if (!targetId) return;
    const section = document.getElementById(targetId);
    const details = section && section.querySelector("details");
    if (details) details.open = true;
  }}
  window.addEventListener("hashchange", openAnchoredFoldout);
  openAnchoredFoldout();
</script>
</body>
</html>
"""


def export_decisions_markdown(state: dict[str, Any]) -> str:
    """Export settled decisions (and any remaining open items) to a durable Markdown decision log."""
    lines: list[str] = [
        f"# Alignment Decisions: {state.get('title', 'Untitled Plan')}",
        "",
        f"- **Updated:** {state.get('updated_at', _utc_now())}",
        f"- **Rounds completed:** {state.get('round', 1)}",
        f"- **Settled:** {len(state.get('decisions', []))} · **Still open:** {len(state.get('open_proposals', []))}",
        "",
    ]
    if state.get("context"):
        lines.extend(["## Context", "", state["context"], ""])

    decisions = state.get("decisions", [])
    lines.extend(["## Settled Decisions", ""])
    if not decisions:
        lines.append("_No decisions settled yet._")
        lines.append("")
    else:
        for idx, dec in enumerate(decisions, start=1):
            rev = dec.get("reversibility", "reversible")
            rev_label = "ONE-WAY DOOR" if rev == "one-way" else "reversible"
            chosen = dec.get("chosen_alternative")
            via = dec.get("decided_via", "unknown")
            lines.append(f"### D{idx}. {dec['statement']}")
            lines.append("")
            lines.append(
                f"- **Reversibility:** `{rev_label}` · **Round:** {dec.get('round', '?')} · **Decided via:** `{via}`"
                + (f" (alternative `{chosen}`)" if chosen else " (recommended)")
            )
            if chosen:
                lines.append(f"- **Overridden recommendation rationale:** {dec['rationale']}")
            else:
                lines.append(f"- **Rationale:** {dec['rationale']}")
            if dec.get("note"):
                lines.append(f"- **Owner note:** {dec['note']}")
            rejected = dec.get("rejected_alternatives") or {}
            if rejected:
                lines.append("- **Rejected alternatives:**")
                for k, v in rejected.items():
                    lines.append(f"  - `{k}`: {v}")
            lines.append("")

    open_props = state.get("open_proposals", [])
    if open_props:
        lines.extend(["## Open / Deferred Proposals", ""])
        for prop in open_props:
            rev = "ONE-WAY DOOR" if prop.get("reversibility") == "one-way" else "reversible"
            unread = " (unread)" if prop.get("unread") else ""
            lines.append(f"- **#{prop['id']} [{rev}]{unread}:** {prop['statement']}")
        lines.append("")

    return "\n".join(lines)


def _cmd_validate(args: argparse.Namespace) -> int:
    data = _load_json(Path(args.input))
    validated = validate_round_payload(data)
    out = {
        "ok": True,
        "title": validated["title"],
        "proposal_count": len(validated["proposals"]),
        "one_way_count": sum(1 for p in validated["proposals"] if p["reversibility"] == "one-way"),
    }
    print(json.dumps(out, indent=2))
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    data = _load_json(Path(args.input))
    state = init_state(data)
    _write_json(Path(args.state), state)
    print(
        json.dumps(
            {
                "ok": True,
                "state": args.state,
                "round": state["round"],
                "open_count": len(state["open_proposals"]),
            },
            indent=2,
        )
    )
    return 0


def _cmd_apply(args: argparse.Namespace) -> int:
    state_path = Path(args.state)
    state = _load_json(state_path)
    result = apply_reply(state, args.reply)
    _write_json(state_path, state)
    print(json.dumps({"ok": True, **result}, indent=2))
    return 0


def _cmd_next_round(args: argparse.Namespace) -> int:
    state_path = Path(args.state)
    state = _load_json(state_path)
    payload = _load_json(Path(args.proposals))
    proposals = payload["proposals"] if isinstance(payload, dict) and "proposals" in payload else payload
    if not isinstance(proposals, list):
        raise AlignError("proposals file must contain a JSON list or an object with a 'proposals' list")
    advance_round(state, proposals, drop_carried=args.drop_carried)
    _write_json(state_path, state)
    print(
        json.dumps(
            {
                "ok": True,
                "round": state["round"],
                "open_count": len(state["open_proposals"]),
            },
            indent=2,
        )
    )
    return 0


def _cmd_render(args: argparse.Namespace) -> int:
    state = _load_json(Path(args.state))
    rendered = render_html(state, mode=args.mode)
    if args.out:
        _write_text(Path(args.out), rendered)
        print(json.dumps({"ok": True, "mode": args.mode, "out": args.out, "bytes": len(rendered.encode("utf-8"))}))
    else:
        sys.stdout.write(rendered)
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    state = _load_json(Path(args.state))
    md = export_decisions_markdown(state)
    if args.out:
        _write_text(Path(args.out), md)
        print(
            json.dumps(
                {
                    "ok": True,
                    "out": args.out,
                    "decisions": len(state.get("decisions", [])),
                    "open": len(state.get("open_proposals", [])),
                }
            )
        )
    else:
        sys.stdout.write(md)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="align_round.py", description="Deterministic foldout alignment state machine.")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_val = sub.add_parser("validate", help="Validate a round JSON specification.")
    p_val.add_argument("input", help="Path to round JSON file.")
    p_val.set_defaults(func=_cmd_validate)

    p_init = sub.add_parser("init", help="Initialize an alignment session state file from round-1 JSON.")
    p_init.add_argument("input", help="Path to round-1 JSON file.")
    p_init.add_argument("--state", required=True, help="Output state JSON path.")
    p_init.set_defaults(func=_cmd_init)

    p_apply = sub.add_parser("apply", help="Apply a terse user reply to an alignment state file.")
    p_apply.add_argument("--state", required=True, help="Path to state JSON file.")
    p_apply.add_argument("--reply", required=True, help="User reply string (e.g. '3b', '1 ok, 3b', 'accept').")
    p_apply.set_defaults(func=_cmd_apply)

    p_next = sub.add_parser("next-round", help="Advance to the next round, carrying forward still-open proposals.")
    p_next.add_argument("--state", required=True, help="Path to state JSON file.")
    p_next.add_argument("--proposals", required=True, help="Path to JSON file with new follow-up proposals.")
    p_next.add_argument("--drop-carried", action="store_true", help="Drop carried open proposals instead of keeping them.")
    p_next.set_defaults(func=_cmd_next_round)

    p_render = sub.add_parser("render", help="Render the active round to HTML (t3 or standalone).")
    p_render.add_argument("--state", required=True, help="Path to state JSON file.")
    p_render.add_argument("--mode", choices=("t3", "standalone"), default="t3", help="Target surface.")
    p_render.add_argument("--out", help="Optional output HTML path (defaults to stdout).")
    p_render.set_defaults(func=_cmd_render)

    p_exp = sub.add_parser("export-decisions", help="Export settled decisions to a durable Markdown log.")
    p_exp.add_argument("--state", required=True, help="Path to state JSON file.")
    p_exp.add_argument("--out", help="Optional output Markdown path (defaults to stdout).")
    p_exp.set_defaults(func=_cmd_export)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        return args.func(args)
    except AlignError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 1
    except AlignIOError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
