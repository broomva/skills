"""``health activities`` — structured workout queries and summaries."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

import typer

from broomva_health.cli.formatters import format_value
from broomva_health.domain.source import Source
from broomva_health.domain.workout import Workout

if TYPE_CHECKING:
    from broomva_health.cli.container import Container

__all__ = ["app"]

_ISO_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_UTC_MIN = datetime.min.replace(tzinfo=UTC)
_UTC_MAX = datetime.max.replace(tzinfo=UTC)


app = typer.Typer(
    invoke_without_command=True,
    no_args_is_help=False,
    help="Query recorded workouts and per-type activity summaries.",
)


def _container_from_ctx(ctx: typer.Context) -> Container:
    container = ctx.obj["container"] if ctx.obj else None
    if container is None:
        raise typer.BadParameter("CLI was not initialized — container missing")
    return container  # type: ignore[no-any-return]


def _parse_date(raw: str, *, flag: str) -> date:
    if not raw.isascii() or not _ISO_DAY.fullmatch(raw):
        raise typer.BadParameter(f"{flag} must be a valid ISO date (YYYY-MM-DD)")
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise typer.BadParameter(f"{flag} must be a valid ISO date (YYYY-MM-DD)") from None


def _padded_utc_window(start: date, end: date) -> tuple[datetime, datetime]:
    """Pad [start, end] by 1 day on each side without overflowing datetime bounds."""
    start_dt = datetime(start.year, start.month, start.day, tzinfo=UTC)
    end_dt = datetime(end.year, end.month, end.day, 23, 59, 59, 999999, tzinfo=UTC)
    query_start = _UTC_MIN if start <= date.min + timedelta(days=1) else start_dt - timedelta(days=1)
    query_end = _UTC_MAX if end >= date.max - timedelta(days=1) else end_dt + timedelta(days=1)
    return query_start, query_end


def _workout_row(w: Workout) -> dict[str, Any]:
    local_day = w.start_ts.astimezone().date().isoformat()
    return {
        "date": local_day,
        "start_ts": w.start_ts.isoformat(),
        "source": w.source.value,
        "activity_id": w.activity_id,
        "activity_type": w.activity_type,
        "duration_min": round(w.duration_s / 60.0, 1),
        "distance_km": round(w.distance_m / 1000.0, 2) if w.distance_m is not None else None,
        "kcal": round(w.kcal, 1) if w.kcal is not None else None,
        "avg_hr": round(w.avg_hr, 1) if w.avg_hr is not None else None,
        "max_hr": round(w.max_hr, 1) if w.max_hr is not None else None,
    }


def _summarize_by_type(workouts: list[Workout]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[Workout]] = defaultdict(list)
    for w in workouts:
        grouped[w.activity_type].append(w)
    out: dict[str, dict[str, Any]] = {}
    for kind, items in sorted(grouped.items()):
        dists = [w.distance_m for w in items if w.distance_m is not None]
        kcals = [w.kcal for w in items if w.kcal is not None]
        max_hrs = [w.max_hr for w in items if w.max_hr is not None]
        out[kind] = {
            "count": len(items),
            "duration_min": round(sum(w.duration_s for w in items) / 60.0, 1),
            "distance_km": round(sum(dists) / 1000.0, 2) if dists else None,
            "kcal": round(sum(kcals), 1) if kcals else None,
            "max_hr": round(max(max_hrs), 1) if max_hrs else None,
        }
    return out


@app.callback()
def activities_root(
    ctx: typer.Context,
    from_date: str | None = typer.Option(
        None, "--from", help="Inclusive start (ISO YYYY-MM-DD). Default: 30 days before --to."
    ),
    to_date: str | None = typer.Option(
        None, "--to", help="Inclusive end (ISO YYYY-MM-DD). Default: today (local)."
    ),
    source: Source | None = typer.Option(
        None, "--source", "-s", help="Source (default: all registered)."
    ),
    activity_type: str | None = typer.Option(
        None, "--type", "-t", help="Filter by activity type (case-insensitive substring)."
    ),
    summary: bool = typer.Option(
        False, "--summary", help="Return totals and per-type breakdown only (omit activity rows)."
    ),
) -> None:
    """List workouts and summary totals over a date range."""
    if ctx.invoked_subcommand is not None:
        return

    container = _container_from_ctx(ctx)
    fmt = ctx.obj["format"]
    fields = ctx.obj["fields"]

    if source is not None and source not in container.sources:
        typer.secho(f"Source {source.value!r} is not registered.", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)

    local_today = container.clock.now().astimezone().date()
    end = _parse_date(to_date, flag="--to") if to_date is not None else local_today
    if from_date is not None:
        start = _parse_date(from_date, flag="--from")
    else:
        start = date.min if end <= date.min + timedelta(days=30) else end - timedelta(days=30)
    if end < start:
        raise typer.BadParameter("--to cannot precede --from")

    query_start, query_end = _padded_utc_window(start, end)

    targets = [source] if source is not None else list(container.sources.keys())
    workouts: list[Workout] = []
    for src in targets:
        try:
            repo = container.repository_for(src)
            workouts.extend(repo.query_workouts(src, query_start, query_end))
        except Exception as exc:
            typer.secho(
                f"Failed to read activities for {src.value!r}: {type(exc).__name__}",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(1) from exc

    filtered: list[Workout] = []
    needle = activity_type.casefold() if activity_type else None
    for w in workouts:
        local_day = w.start_ts.astimezone().date()
        if not (start <= local_day <= end):
            continue
        if needle and needle not in w.activity_type.casefold():
            continue
        filtered.append(w)

    filtered.sort(key=lambda w: (w.start_ts, w.activity_id))

    dists = [w.distance_m for w in filtered if w.distance_m is not None]
    kcals = [w.kcal for w in filtered if w.kcal is not None]
    max_hrs = [w.max_hr for w in filtered if w.max_hr is not None]

    document: dict[str, Any] = {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "count": len(filtered),
        "total_duration_min": round(sum(w.duration_s for w in filtered) / 60.0, 1),
        "total_distance_km": round(sum(dists) / 1000.0, 2) if dists else None,
        "total_kcal": round(sum(kcals), 1) if kcals else None,
        "max_hr": round(max(max_hrs), 1) if max_hrs else None,
        "by_type": _summarize_by_type(filtered),
    }
    if not summary:
        document["activities"] = [_workout_row(w) for w in filtered]

    typer.echo(format_value(document, fmt, fields=fields))
