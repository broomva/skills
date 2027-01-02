"""Unit tests for ``health activities`` workout queries and summaries."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from broomva_health.adapters.repositories.sqlite import SQLiteTraceRepository
from broomva_health.cli.activities import _padded_utc_window, _summarize_by_type, _workout_row
from broomva_health.cli.app import app
from broomva_health.domain.source import Source
from broomva_health.domain.workout import Workout


@pytest.fixture(autouse=True)
def _restore_tz() -> object:
    yield
    if hasattr(time, "tzset"):
        time.tzset()


def _set_tz(monkeypatch: pytest.MonkeyPatch, tz: str) -> None:
    monkeypatch.setenv("TZ", tz)
    if hasattr(time, "tzset"):
        time.tzset()


def _sample_workouts() -> list[Workout]:
    return [
        Workout(
            source=Source.GARMIN,
            activity_id="w-1",
            activity_type="cycling",
            start_ts=datetime(2026, 5, 10, 14, 0, tzinfo=UTC),
            duration_s=2700,
            distance_m=18500.0,
            kcal=480.0,
            avg_hr=142.0,
            max_hr=174.0,
        ),
        Workout(
            source=Source.GARMIN,
            activity_id="w-2",
            activity_type="lap_swimming",
            start_ts=datetime(2026, 5, 10, 16, 0, tzinfo=UTC),
            duration_s=1800,
            distance_m=1000.0,
            kcal=260.0,
            avg_hr=126.0,
            max_hr=158.0,
        ),
        Workout(
            source=Source.GARMIN,
            activity_id="w-3",
            activity_type="cycling",
            start_ts=datetime(2026, 5, 12, 13, 30, tzinfo=UTC),
            duration_s=3600,
            distance_m=24000.0,
            kcal=620.0,
            avg_hr=148.0,
            max_hr=181.0,
        ),
    ]


def test_workout_row_and_by_type_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_tz(monkeypatch, "UTC")
    workouts = _sample_workouts()
    row = _workout_row(workouts[0])
    assert row["date"] == "2026-05-10"
    assert row["activity_id"] == "w-1"
    assert row["activity_type"] == "cycling"
    assert row["duration_min"] == 45.0
    assert row["distance_km"] == 18.5
    assert row["max_hr"] == 174.0

    summary = _summarize_by_type(workouts)
    assert set(summary) == {"cycling", "lap_swimming"}
    assert summary["cycling"]["count"] == 2
    assert summary["cycling"]["duration_min"] == 105.0
    assert summary["cycling"]["distance_km"] == 42.5
    assert summary["cycling"]["max_hr"] == 181.0
    assert summary["lap_swimming"]["count"] == 1
    assert summary["lap_swimming"]["duration_min"] == 30.0


def test_activities_cli_lists_filters_and_summarizes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_tz(monkeypatch, "UTC")
    data_dir = tmp_path / "data"
    monkeypatch.setenv("BROOMVA_HEALTH_DATA_DIR", str(data_dir))
    monkeypatch.setenv("BROOMVA_HEALTH_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("BROOMVA_HEALTH_VAULT_DIR", str(tmp_path / "vault"))

    repo = SQLiteTraceRepository(data_dir / "traces" / "garmin.db")
    repo.migrate()
    repo.upsert_workout(_sample_workouts())
    repo.close()

    runner = CliRunner()

    res = runner.invoke(
        app,
        ["--format", "json", "activities", "--from", "2026-05-10", "--to", "2026-05-12"],
    )
    assert res.exit_code == 0, res.output
    doc = json.loads(res.stdout)
    assert doc["count"] == 3
    assert doc["total_duration_min"] == 135.0
    assert doc["total_distance_km"] == 43.5
    assert doc["total_kcal"] == 1360.0
    assert doc["max_hr"] == 181.0
    assert [a["activity_id"] for a in doc["activities"]] == ["w-1", "w-2", "w-3"]

    # Type filter (case-insensitive substring)
    res_type = runner.invoke(
        app,
        [
            "--format",
            "json",
            "activities",
            "--from",
            "2026-05-10",
            "--to",
            "2026-05-12",
            "--type",
            "SWIM",
        ],
    )
    assert res_type.exit_code == 0, res_type.output
    doc_type = json.loads(res_type.stdout)
    assert doc_type["count"] == 1
    assert doc_type["activities"][0]["activity_type"] == "lap_swimming"

    # Summary-only omits activity rows
    res_sum = runner.invoke(
        app,
        [
            "--format",
            "json",
            "activities",
            "--from",
            "2026-05-10",
            "--to",
            "2026-05-12",
            "--summary",
        ],
    )
    assert res_sum.exit_code == 0, res_sum.output
    doc_sum = json.loads(res_sum.stdout)
    assert "activities" not in doc_sum
    assert doc_sum["by_type"]["cycling"]["count"] == 2


def test_activities_cli_respects_local_timezone_midnight_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 13:30 UTC workout on May 12 is May 13 01:30 in Pacific/Auckland (UTC+12)."""
    _set_tz(monkeypatch, "Pacific/Auckland")
    data_dir = tmp_path / "data"
    monkeypatch.setenv("BROOMVA_HEALTH_DATA_DIR", str(data_dir))
    monkeypatch.setenv("BROOMVA_HEALTH_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("BROOMVA_HEALTH_VAULT_DIR", str(tmp_path / "vault"))

    repo = SQLiteTraceRepository(data_dir / "traces" / "garmin.db")
    repo.migrate()
    repo.upsert_workout(_sample_workouts())
    repo.close()

    runner = CliRunner()
    res = runner.invoke(
        app,
        ["--format", "json", "activities", "--from", "2026-05-13", "--to", "2026-05-13"],
    )
    assert res.exit_code == 0, res.output
    doc = json.loads(res.stdout)
    assert doc["count"] == 1
    assert doc["activities"][0]["activity_id"] == "w-3"
    assert doc["activities"][0]["date"] == "2026-05-13"


def test_activities_cli_validates_dates_extreme_bounds_and_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_tz(monkeypatch, "UTC")
    monkeypatch.setenv("BROOMVA_HEALTH_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("BROOMVA_HEALTH_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("BROOMVA_HEALTH_VAULT_DIR", str(tmp_path / "vault"))

    runner = CliRunner()

    # Reversed range
    res_bad_range = runner.invoke(
        app, ["activities", "--from", "2026-05-15", "--to", "2026-05-10"]
    )
    assert res_bad_range.exit_code == 2

    # Empty string is rejected rather than silently defaulted
    res_empty = runner.invoke(app, ["activities", "--from", ""])
    assert res_empty.exit_code == 2

    # Malformed date does not echo raw input back in error text
    secret_probe = "SECRET_TOKEN_12345"
    res_invalid = runner.invoke(app, ["activities", "--from", secret_probe])
    assert res_invalid.exit_code == 2
    assert secret_probe not in res_invalid.output

    # Extreme min/max ISO dates do not overflow
    q_min, q_max = _padded_utc_window(datetime.min.date(), datetime.max.date())
    assert q_min.year == 1
    assert q_max.year == 9999
    res_min = runner.invoke(
        app, ["--format", "json", "activities", "--from", "0001-01-01", "--to", "0001-01-01"]
    )
    assert res_min.exit_code == 0, res_min.output
    res_max = runner.invoke(
        app, ["--format", "json", "activities", "--from", "9999-12-31", "--to", "9999-12-31"]
    )
    assert res_max.exit_code == 0, res_max.output

    # Unregistered source fails cleanly
    res_bad_src = runner.invoke(app, ["activities", "--source", "whoop"])
    assert res_bad_src.exit_code == 1
    assert "not registered" in res_bad_src.output


def test_activities_cli_fails_on_unreadable_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_tz(monkeypatch, "UTC")
    data_dir = tmp_path / "data"
    traces = data_dir / "traces"
    traces.mkdir(parents=True)
    # Place a directory where garmin.db should be so SQLite open raises OperationalError.
    (traces / "garmin.db").mkdir()

    monkeypatch.setenv("BROOMVA_HEALTH_DATA_DIR", str(data_dir))
    monkeypatch.setenv("BROOMVA_HEALTH_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("BROOMVA_HEALTH_VAULT_DIR", str(tmp_path / "vault"))

    runner = CliRunner()
    res = runner.invoke(app, ["activities", "--source", "garmin"])
    assert res.exit_code == 1
    assert "Failed to read activities" in res.output
