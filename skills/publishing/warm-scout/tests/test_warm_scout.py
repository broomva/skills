from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import subprocess
import sys

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "warm_scout.py"


def run_cli(*args: str, state_dir: pathlib.Path | None = None) -> tuple[int, dict]:
    cmd = [sys.executable, str(SCRIPT)]
    if state_dir is not None:
        cmd.extend(["--state-dir", str(state_dir)])
    cmd.extend(args)
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    raw = proc.stdout.strip() or proc.stderr.strip()
    data = json.loads(raw) if raw else {}
    return proc.returncode, data


def make_env(tmp_path: pathlib.Path, *, approved: str | None = "2026-11-30", phase_start: str | None = None) -> pathlib.Path:
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    policy = {
        "schema": "content-flow/warming-policy@1",
        "owner_approved_at": approved,
        "account": "@broomva.science",
        "platforms": ["youtube", "instagram", "tiktok"],
        "niche_topics": ["3D mechanical cutaways", "Blender Cycles", "aerospace propulsion"],
        "daily_caps_per_platform": {
            "week_1": {"likes": 2, "follows": 1, "saves": 1, "comments": 1},
            "week_2_plus": {"likes": 18, "follows": 5, "saves": 4, "comments": 4},
        },
        "min_passive_before_react": 2,
    }
    state = {
        "account_age_phase": "week_1",
        "phase_started_date": phase_start or today,
        "session_count": 0,
        "rotation_index": 0,
        "references_captured": [],
        "checkit_filed": [],
    }
    (tmp_path / "policy.json").write_text(json.dumps(policy), encoding="utf-8")
    (tmp_path / "state.json").write_text(json.dumps(state), encoding="utf-8")
    (tmp_path / "ledger.jsonl").write_text("", encoding="utf-8")
    return tmp_path


def seed_verified_and_passive(state_dir: pathlib.Path, platform: str = "youtube", count: int = 2) -> None:
    rc, _ = run_cli("record", "--platform", platform, "--action", "account_verified", "--status", "ok", state_dir=state_dir)
    assert rc == 0
    for i in range(count):
        rc, _ = run_cli(
            "record",
            "--platform",
            platform,
            "--action",
            "watch_passive",
            "--url",
            f"https://www.youtube.com/shorts/vid{i}",
            "--creator",
            f"@creator{i}",
            "--dwell-s",
            "18",
            state_dir=state_dir,
        )
        assert rc == 0


def test_lock_acquire_conflict_and_release(tmp_path: pathlib.Path) -> None:
    rc, data = run_cli("lock", "acquire", "--pid", str(os.getpid()), "--session", "s1", state_dir=tmp_path)
    assert rc == 0 and data["ok"] is True

    # Different PID sees live holder and refuses
    rc2, data2 = run_cli("lock", "acquire", "--pid", "999999", "--session", "s2", state_dir=tmp_path)
    assert rc2 == 1 and data2["code"] == "LOCK_HELD"

    # Release clears lock
    rc3, data3 = run_cli("lock", "release", state_dir=tmp_path)
    assert rc3 == 0 and data3["released"] is True

    # Stale PID lock is reclaimed cleanly
    (tmp_path / "interceptor.lock").write_text(json.dumps({"pid": 999998, "session": "dead"}), encoding="utf-8")
    rc4, data4 = run_cli("lock", "acquire", "--pid", str(os.getpid()), "--session", "s3", state_dir=tmp_path)
    assert rc4 == 0 and data4["ok"] is True


def test_known_bad_unapproved_and_unverified_and_passive_floor(tmp_path: pathlib.Path) -> None:
    env = make_env(tmp_path, approved=None)
    rc, data = run_cli(
        "check-action",
        "--platform",
        "youtube",
        "--action",
        "like",
        "--url",
        "https://www.youtube.com/shorts/abc",
        "--creator",
        "@jaredowen",
        state_dir=env,
    )
    codes = {f["code"] for f in data["failures"]}
    assert rc == 1
    assert {"POLICY_UNAPPROVED", "ACCOUNT_NOT_VERIFIED", "PASSIVE_RATIO_FLOOR"} <= codes


def test_known_bad_self_interaction_and_forbidden_action(tmp_path: pathlib.Path) -> None:
    env = make_env(tmp_path)
    seed_verified_and_passive(env, "youtube", 2)

    rc, data = run_cli(
        "check-action",
        "--platform",
        "youtube",
        "--action",
        "like",
        "--url",
        "https://www.youtube.com/@broomva.science/shorts/xyz",
        "--creator",
        "@broomva.science",
        state_dir=env,
    )
    assert rc == 1
    assert any(f["code"] == "SELF_INTERACTION" for f in data["failures"])

    rc2, data2 = run_cli("check-action", "--platform", "youtube", "--action", "publish", state_dir=env)
    assert rc2 == 1
    assert any(f["code"] == "FORBIDDEN_ACTION" for f in data2["failures"])


def test_known_bad_comment_filters_and_good_comment_passes(tmp_path: pathlib.Path) -> None:
    env = make_env(tmp_path)
    seed_verified_and_passive(env, "youtube", 2)

    # Generic praise rejected
    rc, data = run_cli(
        "check-action",
        "--platform",
        "youtube",
        "--action",
        "comment",
        "--url",
        "https://www.youtube.com/shorts/5y2yjd4lSM8",
        "--creator",
        "@jaredowen",
        "--text",
        "Great video! Amazing breakdown of how escalators work every day.",
        "--evidence",
        "frame 1:20 orange drive wheel",
        state_dir=env,
    )
    assert rc == 1 and any(f["code"] == "COMMENT_GENERIC_PRAISE" for f in data["failures"])

    # Self promo rejected
    rc, data = run_cli(
        "check-action",
        "--platform",
        "youtube",
        "--action",
        "comment",
        "--url",
        "https://www.youtube.com/shorts/5y2yjd4lSM8",
        "--creator",
        "@jaredowen",
        "--text",
        "the friction wheel gear ratio is neat, check out our channel for more 3d cutaways.",
        "--evidence",
        "frame 1:20 orange drive wheel",
        state_dir=env,
    )
    assert rc == 1 and any(f["code"] == "COMMENT_SELF_PROMO" for f in data["failures"])

    # AI tell (em-dash / staged contrast) + missing evidence rejected
    rc, data = run_cli(
        "check-action",
        "--platform",
        "youtube",
        "--action",
        "comment",
        "--url",
        "https://www.youtube.com/shorts/5y2yjd4lSM8",
        "--creator",
        "@jaredowen",
        "--text",
        "It's not just a drive wheel, but a wear compensator — the real secret behind smooth handrails.",
        "--evidence",
        "",
        state_dir=env,
    )
    codes = {f["code"] for f in data["failures"]}
    assert rc == 1 and {"COMMENT_AI_TELLS", "COMMENT_MISSING_EVIDENCE"} <= codes

    # Grounded, humanized technical comment passes
    rc, data = run_cli(
        "check-action",
        "--platform",
        "youtube",
        "--action",
        "comment",
        "--url",
        "https://www.youtube.com/shorts/5y2yjd4lSM8",
        "--creator",
        "@jaredowen",
        "--text",
        "the handrail starting out slightly faster than the step chain to leave room for friction wheel wear is a neat detail. always noticed my hand creeping ahead on newer escalators.",
        "--evidence",
        "frame 1:20 orange friction drive wheel + transcript",
        state_dir=env,
    )
    assert rc == 0 and data["ok"] is True


def test_daily_cap_and_duplicate_refusal(tmp_path: pathlib.Path) -> None:
    env = make_env(tmp_path)
    seed_verified_and_passive(env, "youtube", 2)

    url = "https://www.youtube.com/shorts/one?feature=share"
    rc, _ = run_cli("check-action", "--platform", "youtube", "--action", "like", "--url", url, "--creator", "@a", state_dir=env)
    assert rc == 0
    run_cli("record", "--platform", "youtube", "--action", "like", "--url", url, "--creator", "@a", state_dir=env)

    # Duplicate normalized URL refused
    rc_dup, data_dup = run_cli(
        "check-action", "--platform", "youtube", "--action", "like", "--url", "https://www.youtube.com/shorts/one", "--creator", "@a", state_dir=env
    )
    assert rc_dup == 1 and any(f["code"] == "DUPLICATE_TARGET" for f in data_dup["failures"])

    # Second distinct like uses remaining cap (2/2), third is refused
    run_cli("record", "--platform", "youtube", "--action", "like", "--url", "https://www.youtube.com/shorts/two", "--creator", "@b", state_dir=env)
    rc_cap, data_cap = run_cli(
        "check-action", "--platform", "youtube", "--action", "like", "--url", "https://www.youtube.com/shorts/three", "--creator", "@c", state_dir=env
    )
    assert rc_cap == 1 and any(f["code"] == "DAILY_CAP_REACHED" for f in data_cap["failures"])


def test_feed_probe_demand_pii_gate_and_report(tmp_path: pathlib.Path) -> None:
    env = make_env(tmp_path)
    seed_verified_and_passive(env, "youtube", 2)

    items = [
        {"title": "Inside a jet engine mechanical cutaway", "creator": "@Animagraffs", "url": "https://yt/1"},
        {"title": "Funny cat compilation", "creator": "@cats", "url": "https://yt/2"},
        {"title": "Blender Cycles shader lighting rig", "creator": "@cg", "url": "https://yt/3"},
        {"title": "Deep house mix 2026", "creator": "@dj", "url": "https://yt/4"},
    ]
    rc, data = run_cli("record-probe", "--platform", "youtube", "--surface", "home", "--items-json", json.dumps(items), state_dir=env)
    assert rc == 0 and data["probe"]["feed_purity"] == 0.5

    # PII in demand signal refused
    demand_path = tmp_path / "demand_signals.jsonl"
    rc_pii, data_pii = run_cli(
        "emit-demand",
        "--out",
        str(demand_path),
        "--platform",
        "youtube",
        "--source-url",
        "https://www.youtube.com/shorts/5y2yjd4lSM8",
        "--kind",
        "backlash",
        "--theme",
        "Viewers including @someone complained the hook baited spiral escalators",
        "--angle",
        "Explain the actual spiral step radius difference directly in 40s",
        "--evidence-count",
        "3",
        state_dir=env,
    )
    assert rc_pii == 1 and data_pii["code"] == "PII_DETECTED"

    # Anonymized demand signal passes and carries sha256
    rc_ok, data_ok = run_cli(
        "emit-demand",
        "--out",
        str(demand_path),
        "--platform",
        "youtube",
        "--source-url",
        "https://www.youtube.com/shorts/5y2yjd4lSM8",
        "--kind",
        "backlash",
        "--theme",
        "Viewers flagged bait-and-redirect when a spiral escalator hook only explained straight escalators",
        "--angle",
        "Show how inner and outer step arcs travel different radii on a curved track in 40s",
        "--evidence-count",
        "3",
        state_dir=env,
    )
    assert rc_ok == 0 and data_ok["signal"]["sha256"].startswith("sha256:")

    # Report aggregates cleanly
    rc_rep, rep = run_cli("report", "--days", "7", state_dir=env)
    assert rc_rep == 0
    assert rep["feed_purity"]["youtube"]["latest"] == 0.5
    assert rep["passive_watch_ratio"]["youtube"] == 1.0


def test_live_warming_policy_v1_schema_compatibility(tmp_path: pathlib.Path) -> None:
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    policy = {
        "schema": "content-flow/warming-policy@1",
        "owner_approved_at": "2026-11-30",
        "accounts": ["broomva.science"],
        "platforms": ["youtube", "instagram", "tiktok"],
        "start_jitter_min": [2, 8],
        "passive_watch_ratio_min": 0.65,
        "ramp_schedule": {
            "week_1": {
                "max_likes_per_platform_day": 1,
                "max_follows_per_platform_day": 3,
                "max_saves_per_platform_day": 2,
                "max_comments_per_platform_day": 2,
            }
        },
    }
    state = {"account_age_phase": "week_1", "phase_started_date": today, "session_count": 0, "rotation_index": 0}
    (tmp_path / "policy.json").write_text(json.dumps(policy), encoding="utf-8")
    (tmp_path / "state.json").write_text(json.dumps(state), encoding="utf-8")
    (tmp_path / "ledger.jsonl").write_text("", encoding="utf-8")

    rc, plan = run_cli("plan-session", state_dir=tmp_path)
    assert rc == 0
    assert plan["account"] == "@broomva.science"
    assert plan["caps"]["like"] == 1
    assert 120 <= plan["jitter_seconds"] <= 480
