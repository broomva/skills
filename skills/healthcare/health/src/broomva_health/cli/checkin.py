"""``health checkin`` — record and read the holistic daily check-in (BRO-3751).

The protocol (what to ask, how to reflect, the safety table) is ``Workflows/CheckIn.md``.
This command is the only writer of the journal, so its storage rules hold whichever agent
or person runs the check-in.
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path

import typer

from broomva_health.adapters.repositories.journal import (
    JournalLockTimeout,
    JsonlJournal,
    parse_value,
    private_dir_problems,
)
from broomva_health.config.paths import HealthPaths

__all__ = ["app"]

app = typer.Typer(
    no_args_is_help=True, help="Holistic daily check-in journal (physical, mental, spiritual)."
)


def _journal(journal: Path | None) -> JsonlJournal:
    """The journal to use. Every location, the default included, must pass the privacy checks."""
    env = os.environ.get("BROOMVA_HEALTH_JOURNAL")
    chosen = journal or (Path(env) if env else None)
    if chosen is None:
        chosen = HealthPaths.discover().data_dir / "journal.jsonl"
    chosen = chosen.expanduser()
    problems = private_dir_problems(chosen.parent)
    if chosen.is_symlink():
        problems.append(f"{chosen} is a symlink")
    elif chosen.exists() and not chosen.is_file():
        problems.append(f"{chosen} is not a regular file")
    if problems:
        raise typer.BadParameter("refusing this journal location: " + "; ".join(problems))
    try:
        return JsonlJournal(chosen)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from None


@app.command("record", context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def record(
    ctx: typer.Context,
    day: str | None = typer.Option(
        None, "--date", help="ISO date for a late check-in. Default: today."
    ),
    journal: Path | None = typer.Option(
        None, "--journal", help="Journal file (owner-only, no git, no cloud sync)."
    ),
) -> None:
    """Read one JSON object from stdin and merge its answers into a day's entry."""
    if ctx.args:
        raise typer.BadParameter("record accepts answers as a JSON object on stdin")
    try:
        fields = json.load(sys.stdin)
    except (ValueError, OSError, RecursionError):
        raise typer.BadParameter("stdin must contain a JSON object") from None
    if not isinstance(fields, dict) or not fields:
        raise typer.BadParameter("stdin must contain a non-empty JSON object")
    parsed: dict[str, object] = {}
    for key, value in fields.items():
        if not key or key != key.strip():
            raise typer.BadParameter("field names must be non-empty and have no surrounding whitespace")
        if key in ("date", "at"):
            raise typer.BadParameter("date and at are set by the command; use --date")
        try:
            parsed[key] = parse_value(key, value)
        except ValueError as exc:
            raise typer.BadParameter(str(exc)) from None
    if parsed.get("safety_stop") is True and set(parsed) != {"safety_stop"}:
        # A safety stop stores the marker and nothing else (Workflows/CheckIn.md).
        raise typer.BadParameter("safety_stop is recorded alone, with no other answers")
    if "estimated" in parsed and set(parsed) == {"estimated"}:
        raise typer.BadParameter("estimated cannot be recorded alone without answers")
    if day is not None and (
        not day.isascii() or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day)
    ):
        raise typer.BadParameter("--date must be YYYY-MM-DD")
    try:
        when = date.fromisoformat(day).isoformat() if day else date.today().isoformat()
    except ValueError as exc:
        raise typer.BadParameter("--date is not a real date") from exc
    try:
        j = _journal(journal)
        j.record(when, parsed, at=datetime.now().strftime("%H:%M"))
    except JournalLockTimeout as exc:
        typer.echo(f"not recorded: {exc}", err=True)
        raise typer.Exit(3) from exc
    except (OSError, ValueError) as exc:
        typer.echo(f"not recorded: {type(exc).__name__}", err=True)  # no journal content in errors
        raise typer.Exit(1) from exc
    if j.unparsed:
        # A count only: journal lines are private and never go to logs or stderr.
        typer.echo(f"kept {len(j.unparsed)} journal line(s) that do not parse, unchanged", err=True)
    receipt: dict[str, str | bool] = {"date": when, "recorded": True}
    if parsed.get("safety_stop") is True:
        receipt["safety_stop"] = True
    typer.echo(json.dumps(receipt))


@app.command("show")
def show(
    days: int = typer.Option(7, "--days", min=1, help="How many recent entries (at least 1)."),
    live_only: bool = typer.Option(
        False, "--live-only", help="Exclude catch-up entries marked estimated=true."
    ),
    journal: Path | None = typer.Option(None, "--journal"),
) -> None:
    """The last N entries, one JSON object per line."""
    try:
        entries = _journal(journal).recent(days, live_only=live_only)
    except OSError as exc:
        typer.echo(f"cannot read the journal: {type(exc).__name__}", err=True)
        raise typer.Exit(1) from exc
    for entry in entries:
        typer.echo(json.dumps(entry, ensure_ascii=False))
