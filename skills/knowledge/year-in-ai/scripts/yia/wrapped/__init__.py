"""The Wrapped reel: a 9:16 story film of the year, rendered through filmcraft.

Three steps, each its own function so they can be tested apart:

1. ``build_payload``: the attention fold (and, if present, the reflect step's
   ``data.json``) become an aggregates-only payload plus a card plan. No message
   text, quote, file path or repository name is ever read into it.
2. ``write_page``: the payload is inlined into ``assets/template.html`` with the
   fonts, giving one self-contained page that obeys the motion-lab render
   contract (``window.renderAt(t)``, pure in ``t``).
3. ``score.write_score``: a synthesized 120 BPM soundtrack cut to the plan, so
   the drop lands on the busiest-day card.

``render`` then runs the motion-lab renderer, mastering, muxing and
``filmcraft verify``, the delivery gate.
"""

from __future__ import annotations

import base64
import calendar
import datetime as dt
import json
from pathlib import Path
from typing import Iterable, List, Optional

ASSETS = Path(__file__).resolve().parent / "assets"
SHOT_SECONDS = 4
FONTS = ("Bricolage", "SpaceMono-700")
MONTH = ["", "January", "February", "March", "April", "May", "June", "July", "August", "September",
         "October", "November", "December"]
MON = [m[:3] for m in MONTH]
FAMILY = {"claude-cli": "Claude Code", "claude-code": "Claude Code", "claude": "Claude Code", "bridged": "Claude Code",
          "t3": "T3", "conductor": "Conductor", "codex": "Codex", "gemini-cli": "Gemini", "gemini": "Gemini",
          "paseo": "Paseo", "export": "Exports"}
# The top steering style names the agent type. A label, not a measurement: the
# reel says which style it came from.
AGENT_TYPE = {
    "directed": ("The Director", "You set the goal and let agents run."),
    "delegated": ("The Dispatcher", "You handed off whole jobs, then checked them."),
    "iterative": ("The Sculptor", "You shaped the work turn by turn."),
    "conversational": ("The Sparring Partner", "You talked problems through."),
    "exploratory": ("The Explorer", "You went looking before you built."),
    "corrective": ("The Editor", "You steered closely and corrected often."),
}
CORE = ["intro", "first", "prompts", "words", "read", "month", "hour", "days", "harnesses"]
# Fixed vocabularies from the digest schema (reflect/digest.py). Only these
# labels reach the reel by default: a topic name is free text a model wrote,
# so it can carry a client or a phrase from a prompt, and is opt-in.
KINDS = ("build", "fix", "research", "review", "operations", "planning", "writing", "design", "data",
         "learning", "meta", "personal")


class NoDataError(ValueError):
    """The window holds no prompts a person wrote: there is no year to wrap."""


def _day(iso: str) -> str:
    d = dt.date.fromisoformat(iso)
    return f"{MON[d.month]} {d.day}"


def check_reflect(reflect: object) -> None:
    """Raise ValueError unless this is the reflect step's data.json shape (the fields the reel reads)."""
    if not isinstance(reflect, dict):
        raise ValueError("expected a JSON object")
    totals, outcomes = reflect.get("totals"), reflect.get("outcomes")
    need = {"totals": (totals, ("episodes", "tool_calls", "subagents", "episodes_with_corrections_pct")),
            "outcomes": (outcomes, ("merged_prs_linked",))}
    for name, (obj, keys) in need.items():
        if not isinstance(obj, dict):
            raise ValueError(f"missing `{name}`")
        missing = [k for k in keys if not isinstance(obj.get(k), (int, float))]
        if missing:
            raise ValueError(f"`{name}` lacks numeric {', '.join(missing)}")
    for name in ("steering", "kinds", "topics", "outcome_status"):
        rows = reflect.get(name, [])
        if not isinstance(rows, list) or not all(isinstance(r, dict) and isinstance(r.get("name"), str) for r in rows):
            raise ValueError(f"`{name}` must be a list of named rows")


def plan_cards(has_reflect: bool, has_agents: bool = True, harnesses: int = 2, has_hours: bool = True,
               show_topics: bool = False, has_steering: bool = True) -> List[str]:
    """Card ids in order. The busiest day sits in the middle, where the score drops.

    A card the data cannot carry is left out rather than shown empty: no
    agent-to-agent replies drops "agents"; a single harness drops the ranking.
    """
    core = [c for c in CORE if (c != "harnesses" or harnesses >= 2) and (c != "hour" or has_hours)]
    reflect_core = ["topics" if show_topics else "kinds", "scale"]
    tail = ["shipped"] + (["type"] if has_steering else [])
    body = core + (reflect_core if has_reflect else []) + (["agents"] if has_agents else []) \
        + (tail if has_reflect else [])
    total = len(body) + 2  # busiest + outro
    body.insert(total // 2, "busiest")
    return body + ["outro"]


def build_payload(summary: dict, year: int, reflect: Optional[dict] = None,
                  hide_topics: Iterable[str] = (), reflect_through: Optional[str] = None,
                  show_topics: bool = False) -> dict:
    """Aggregates for the reel. ``summary`` is ``attention.fold`` output for the year."""
    act, written, read = summary["activity"], summary["written"], summary["read"]
    if not written["prompts"] or not act.get("first_day"):
        raise NoDataError(f"no human-written prompts in {year}: run `harvest --backfill` first, "
                          "or check that your stores hold prompts you typed")
    by_day = act.get("by_day", {})
    months = {m: v.get("prompts", 0) for m, v in summary["by_month"].items() if m.startswith(str(year))}
    peak_m = max(months.items(), key=lambda kv: kv[1])
    hours = act["by_hour"]
    families: dict = {}
    for harness, n in summary["by_harness"].items():
        name = FAMILY.get(harness, harness.replace("-", " ").title())
        families[name] = families.get(name, 0) + n
    first = dt.date(year, 1, 1)
    last = dt.date.fromisoformat(act["last_day"])
    cal, d = [], first - dt.timedelta(days=first.weekday())
    while d <= last:
        cal.append(-1 if d < first else by_day.get(d.isoformat(), 0))
        d += dt.timedelta(days=1)
    busy = act["busiest_days"][0]
    out = {
        "year": year,
        "plan": plan_cards(reflect is not None, summary["agents_own"]["replies"] > 0, len(families),
                           sum(hours) > 0, show_topics,
                           any(s["name"] in AGENT_TYPE for s in (reflect or {}).get("steering", []))),
        "first_day": _day(act["first_day"]),
        "last_day": _day(act["last_day"]),
        "prompts": written["prompts"],
        "authored_words": written["authored_words"],
        "novels": round(written["authored_words"] / 90000, 1),
        "read_central": read["words_central"],
        "read_low": read["words_low"],
        "read_high": read["words_high"],
        "ratio": summary["ratio_read_to_written"] or 0,
        "agents_replies": summary["agents_own"]["replies"],
        "agents_words": summary["agents_own"]["words"],
        "active_days": act["active_days"],
        "streak": act["longest_streak"],
        "per_day": round(written["prompts"] / max(act["active_days"], 1)),
        "busiest_day": _day(busy["day"]),
        "busiest_n": busy["prompts"],
        "peak_hour": max(range(24), key=lambda h: hours[h]),
        "by_hour": hours,
        "night_share_pct": round(100 * sum(hours[0:4]) / max(sum(hours), 1)),
        "months": [[MON[int(m[5:])], n] for m, n in sorted(months.items())],
        "peak_month": MONTH[int(peak_m[0][5:])],
        "peak_month_n": peak_m[1],
        "peak_month_days": calendar.monthrange(year, int(peak_m[0][5:]))[1],
        "families": sorted(([k, v] for k, v in families.items()), key=lambda kv: -kv[1])[:5],
        "calendar": cal,
        "ledger_rows": summary.get("ledger_rows", 0),
        "reflect_through": None,
        "topics": [], "steering": [], "kinds": [],
        "agent_type": {"name": "", "line": ""},
    }
    if reflect is not None:
        hide = {t.lower() for t in hide_topics}
        status = {s["name"]: s for s in reflect.get("outcome_status", [])}
        steering = [s for s in reflect.get("steering", []) if s["name"] in AGENT_TYPE]
        name, line = AGENT_TYPE[steering[0]["name"]] if steering else ("", "")
        totals, outcomes = reflect["totals"], reflect["outcomes"]
        out.update({
            "reflect_through": _day(reflect_through) if reflect_through else out["last_day"],
            "sessions": totals["episodes"],
            "tool_calls": totals["tool_calls"],
            "subagents": totals["subagents"],
            "corrected_pct": totals["episodes_with_corrections_pct"],
            "steering": [[s["name"], s["pct"]] for s in steering[:3]],
            "kinds": [[k["name"], k["pct"]] for k in reflect.get("kinds", []) if k["name"] in KINDS][:5],
            "topics": [[t["name"], t["count"]] for t in reflect.get("topics", [])
                       if t["name"].lower() not in hide][:5] if show_topics else [],
            "merged_prs": outcomes["merged_prs_linked"],
            "shipped": status.get("shipped", {}).get("count", 0),
            "agent_type": {"name": name, "line": line},
        })
    return out


def duration(payload: dict) -> int:
    return len(payload["plan"]) * SHOT_SECONDS


STYLES = {"standard": "standard.html"}


def write_page(payload: dict, out: Path, style: str = "standard", page_src: Optional[Path] = None) -> Path:
    """Inline the payload (and the shipped fonts) into a page.

    ``style="standard"`` uses the shipped shader reel. ``page_src`` is a page
    the user's agent wrote in their own style (see ``assets/brief.md``); its
    ``/*DATA*/`` placeholder gets the same payload.
    """
    src = page_src if page_src is not None else ASSETS / STYLES[style]
    page = src.read_text(encoding="utf-8")
    page = page.replace("/*DATA*/", json.dumps(payload, separators=(",", ":")).replace("</", "<\\/"))
    for face in FONTS:
        b64 = base64.b64encode((ASSETS / f"{face}.woff2").read_bytes()).decode()
        page = page.replace(f"/*FONT:{face}*/", f"data:font/woff2;base64,{b64}")
    out.write_text(page, encoding="utf-8")
    return out


def write_brief(payload: dict, out: Path, seconds: int, drop: float) -> Path:
    """The contract an agent follows to build the reel in the user's own style."""
    text = (ASSETS / "brief.md").read_text(encoding="utf-8")
    plan = "\n".join(f"{k + 1:>2}. `{cid}`  {k * SHOT_SECONDS}-{(k + 1) * SHOT_SECONDS} s" for k, cid in enumerate(payload["plan"]))
    text = text.replace("{{PLAN}}", plan).replace("{{SECONDS}}", str(seconds)).replace("{{DROP}}", f"{drop:g}")
    out.write_text(text, encoding="utf-8")
    return out
