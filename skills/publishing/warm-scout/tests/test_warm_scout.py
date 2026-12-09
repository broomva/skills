from __future__ import annotations

import concurrent.futures
import datetime as dt
import json
import os
import pathlib
import subprocess
import sys

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "warm_scout.py"


def run_cli(state_dir: pathlib.Path, *args: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--state-dir", str(state_dir), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    raw = (proc.stdout or proc.stderr).strip()
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        data = {"raw": raw}
    return proc.returncode, data


@pytest.fixture
def state_dir(tmp_path: pathlib.Path) -> pathlib.Path:
    sd = tmp_path / "warming_state"
    sd.mkdir()
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    (sd / "policy.json").write_text(
        json.dumps(
            {
                "schema": "content-flow/warming-policy@1",
                "owner_approved_at": today,
                "account": "@broomva.science",
                "platforms": ["youtube", "instagram", "tiktok"],
                "niche_topics": ["3d mechanical cutaway", "blender physics", "engineering explainer"],
                "dwell_seconds_per_clip": [8, 45],
                "daily_caps_per_platform": {
                    "week_1": {"like": 2, "follow": 2, "save": 1, "comment": 1},
                    "week_2_plus": {"like": 15, "follow": 5, "save": 4, "comment": 3},
                },
                "min_passive_before_react": 2,
                "start_jitter_min": [2, 8],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (sd / "state.json").write_text(
        json.dumps(
            {
                "phase_started_date": today,
                "session_count": 0,
                "rotation_index": 0,
                "references_captured": [],
                "checkit_filed": [],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return sd


def seed_verified_session(sd: pathlib.Path, platform: str = "youtube", watches: int = 2) -> None:
    rc, _ = run_cli(sd, "record", "--platform", platform, "--action", "account_verified", "--status", "ok")
    assert rc == 0
    for i in range(watches):
        url = (
            f"https://www.youtube.com/watch?v=SeedVid00{i}A"
            if platform == "youtube"
            else f"https://www.tiktok.com/@creator{i}/video/770000000000000000{i}"
            if platform == "tiktok"
            else f"https://www.instagram.com/reel/SeedReel{i}X/"
        )
        rc, _ = run_cli(
            sd,
            "record",
            "--platform",
            platform,
            "--action",
            "watch_passive",
            "--url",
            url,
            "--creator",
            f"@creator{i}",
            "--dwell-s",
            "24",
            "--status",
            "ok",
        )
        assert rc == 0


def test_exact_item_approval_required_and_bound(state_dir: pathlib.Path) -> None:
    seed_verified_session(state_dir, "youtube", watches=2)
    url = "https://www.youtube.com/watch?v=AbCdEf12345"
    text = "Holding 1.5s on the cutaway shows the swashplate ring tilt without needing labels."
    evidence = "Observed swashplate ring tilt at 0:14 with 1.5s orthographic hold in white studio."

    # Without an exact-item approval receipt, policy.owner_approved_at alone MUST refuse.
    rc, out = run_cli(
        state_dir,
        "check-action",
        "--platform", "youtube",
        "--action", "comment",
        "--url", url,
        "--creator", "@aviontra",
        "--text", text,
        "--evidence", evidence,
    )
    assert rc == 1
    codes = {f["code"] for f in out["failures"]}
    assert "MISSING_EXACT_ITEM_APPROVAL" in codes

    # Owner approves exact item.
    rc, app = run_cli(
        state_dir,
        "approve-action",
        "--platform", "youtube",
        "--action", "comment",
        "--url", url,
        "--creator", "@aviontra",
        "--text", text,
        "--approved-by", "owner",
    )
    assert rc == 0 and app["approval"]["action_sha256"].startswith("sha256:")

    # Mutating even 1 character of comment text fails closed!
    rc, bad = run_cli(
        state_dir,
        "check-action",
        "--platform", "youtube",
        "--action", "comment",
        "--url", url,
        "--creator", "@aviontra",
        "--text", text + "!",
        "--evidence", evidence,
    )
    assert rc == 1
    assert any(f["code"] == "MISSING_EXACT_ITEM_APPROVAL" for f in bad["failures"])

    # Exact match passes and returns a reservation_id; decimal "1.5s" does not break sentence count.
    rc, ok = run_cli(
        state_dir,
        "check-action",
        "--platform", "youtube",
        "--action", "comment",
        "--url", url,
        "--creator", "@aviontra",
        "--text", text,
        "--evidence", evidence,
    )
    assert rc == 0 and ok["ok"] is True and ok["reservation_id"]


def test_mutex_concurrency_and_owner_release(state_dir: pathlib.Path) -> None:
    # Spawn 6 concurrent processes trying to acquire the same lock with distinct PIDs.
    def try_acquire(idx: int) -> int:
        # Use current live PID + unique session so each contender is distinct and alive.
        rc, _ = run_cli(state_dir, "lock", "acquire", "--pid", str(os.getpid()), "--session", f"session-{idx}")
        return rc

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(try_acquire, range(6)))

    assert results.count(0) == 1
    assert results.count(1) == 5

    # Read lock payload to find winner.
    payload = json.loads((state_dir / "interceptor.lock").read_text(encoding="utf-8"))
    winner_session = payload["session"]
    wrong_session = "session-wrong"

    # Non-owner cannot release an active lock.
    rc, out = run_cli(state_dir, "lock", "release", "--pid", str(os.getpid()), "--session", wrong_session)
    assert rc == 1 and out["code"] == "LOCK_NOT_OWNED"
    assert (state_dir / "interceptor.lock").exists()

    # Owner releases cleanly.
    rc, out = run_cli(state_dir, "lock", "release", "--pid", str(os.getpid()), "--session", winner_session)
    assert rc == 0 and out["released"] is True
    assert not (state_dir / "interceptor.lock").exists()

    # Stale dead-PID lock is refused on release without --force, succeeds with --force.
    (state_dir / "interceptor.lock").write_text(
        json.dumps({"pid": 999999, "session": "dead-session", "token": "abc", "acquired_at": "2026-01-01T00:00:00+00:00"}),
        encoding="utf-8",
    )
    rc, out = run_cli(state_dir, "lock", "release", "--pid", str(os.getpid()), "--session", "other")
    assert rc == 1 and out["code"] == "STALE_LOCK_REQUIRES_FORCE"
    rc, out = run_cli(state_dir, "lock", "release", "--pid", str(os.getpid()), "--session", "other", "--force")
    assert rc == 0 and out["released"] is True


def test_transactional_cap_reservation_prevents_race(state_dir: pathlib.Path) -> None:
    seed_verified_session(state_dir, "youtube", watches=2)
    # Daily cap for save is 1 in week_1. Approve two distinct videos.
    urls = [
        ("https://www.youtube.com/watch?v=CapRaceVid01", "@creatorA"),
        ("https://www.youtube.com/watch?v=CapRaceVid02", "@creatorB"),
    ]
    for url, creator in urls:
        rc, _ = run_cli(
            state_dir, "approve-action", "--platform", "youtube", "--action", "save",
            "--url", url, "--creator", creator, "--approved-by", "owner",
        )
        assert rc == 0

    def check_save(pair: tuple[str, str]) -> tuple[int, dict]:
        u, c = pair
        return run_cli(state_dir, "check-action", "--platform", "youtube", "--action", "save", "--url", u, "--creator", c)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        outcomes = list(ex.map(check_save, urls))

    rcs = [rc for rc, _ in outcomes]
    assert rcs.count(0) == 1
    assert rcs.count(1) == 1
    loser = next(out for rc, out in outcomes if rc == 1)
    assert any(f["code"] == "DAILY_CAP_REACHED" for f in loser["failures"])


def test_qualifying_passive_watches_targets_and_protected_extra_json(state_dir: pathlib.Path) -> None:
    rc, _ = run_cli(state_dir, "record", "--platform", "youtube", "--action", "account_verified", "--status", "ok")
    assert rc == 0

    # Two failed / zero-second watches must NOT satisfy the passive floor.
    for i in range(2):
        rc, _ = run_cli(
            state_dir, "record", "--platform", "youtube", "--action", "watch_passive",
            "--url", f"https://www.youtube.com/watch?v=ZeroSec00{i}",
            "--creator", "@someone", "--dwell-s", "0", "--status", "failed",
        )
        assert rc == 0

    url = "https://www.youtube.com/watch?v=RealTarget01"
    rc, _ = run_cli(
        state_dir, "approve-action", "--platform", "youtube", "--action", "like",
        "--url", url, "--creator", "@aviontra", "--approved-by", "owner",
    )
    assert rc == 0

    rc, out = run_cli(
        state_dir, "check-action", "--platform", "youtube", "--action", "like",
        "--url", url, "--creator", "@aviontra",
    )
    assert rc == 1 and out["session_passive_watches"] == 0
    assert any(f["code"] == "PASSIVE_RATIO_FLOOR" for f in out["failures"])

    # Blank target URL and blank creator are rejected.
    rc, out = run_cli(state_dir, "check-action", "--platform", "youtube", "--action", "like", "--url", "", "--creator", "")
    assert rc == 1
    codes = {f["code"] for f in out["failures"]}
    assert "INVALID_TARGET_URL" in codes and "INVALID_CREATOR" in codes

    # --extra-json cannot overwrite protected ledger keys.
    rc, out = run_cli(
        state_dir, "record", "--platform", "youtube", "--action", "watch_passive",
        "--url", url, "--dwell-s", "15", "--extra-json", '{"ts": "1999-01-01", "action": "like"}',
    )
    assert rc == 2 and out["code"] == "RESERVED_EXTRA_KEY"


def test_youtube_url_canonicalization_preserves_case_sensitive_ids(state_dir: pathlib.Path) -> None:
    seed_verified_session(state_dir, "youtube", watches=2)
    u1 = "https://www.youtube.com/watch?v=AbCdEf12345&t=12"
    u1_short = "https://youtu.be/AbCdEf12345?si=tracking123"
    u2 = "https://www.youtube.com/watch?v=XyZ98765432"
    u1_lower = "https://www.youtube.com/watch?v=abcdef12345"

    for u in (u1, u2, u1_lower):
        rc, _ = run_cli(
            state_dir, "approve-action", "--platform", "youtube", "--action", "like",
            "--url", u, "--creator", "@aviontra", "--approved-by", "owner",
        )
        assert rc == 0

    # Like u1 -> passes and records canonical watch?v=AbCdEf12345.
    rc, ok1 = run_cli(state_dir, "check-action", "--platform", "youtube", "--action", "like", "--url", u1, "--creator", "@aviontra")
    assert rc == 0
    rc, _ = run_cli(
        state_dir, "record", "--platform", "youtube", "--action", "like",
        "--url", u1, "--creator", "@aviontra", "--reservation-id", ok1["reservation_id"],
    )
    assert rc == 0

    # Equivalent youtu.be URL is detected as duplicate!
    rc, dup = run_cli(state_dir, "check-action", "--platform", "youtube", "--action", "like", "--url", u1_short, "--creator", "@aviontra")
    assert rc == 1 and any(f["code"] == "DUPLICATE_TARGET" for f in dup["failures"])

    # Distinct YouTube video u2 does NOT false-collide with u1!
    rc, ok2 = run_cli(state_dir, "check-action", "--platform", "youtube", "--action", "like", "--url", u2, "--creator", "@aviontra", "--dry-run")
    assert rc == 0 and ok2["ok"] is True

    # Case-different ID (abcdef12345 vs AbCdEf12345) is NOT conflated!
    rc, ok3 = run_cli(state_dir, "check-action", "--platform", "youtube", "--action", "like", "--url", u1_lower, "--creator", "@aviontra", "--dry-run")
    assert rc == 0 and ok3["ok"] is True


def test_comment_linter_rejects_vague_evidence_and_slop(state_dir: pathlib.Path) -> None:
    seed_verified_session(state_dir, "youtube", watches=2)
    url = "https://www.youtube.com/shorts/AbC123xYz"
    text = "Showing flames blowing forward out of the fan makes pressure stalling clear."
    rc, _ = run_cli(
        state_dir, "approve-action", "--platform", "youtube", "--action", "comment",
        "--url", url, "--creator", "@aviontra", "--text", text, "--approved-by", "owner",
    )
    assert rc == 0

    # Vague placeholder evidence "some details" is rejected.
    rc, out = run_cli(
        state_dir, "check-action", "--platform", "youtube", "--action", "comment",
        "--url", url, "--creator", "@aviontra", "--text", text, "--evidence", "some details",
    )
    assert rc == 1 and any(f["code"] == "COMMENT_MISSING_EVIDENCE" for f in out["failures"])


def test_emit_demand_blocks_pii_quotes_bad_platform_and_outside_paths(state_dir: pathlib.Path, tmp_path: pathlib.Path) -> None:
    good_out = state_dir / "demand_signals.jsonl"

    # Rejects email in platform
    rc, out = run_cli(
        state_dir, "emit-demand", "--out", str(good_out), "--platform", "person@example.com",
        "--source-url", "https://www.youtube.com/shorts/AbC123", "--kind", "question",
        "--theme", "rotor-pitch", "--angle", "Explain cyclic blade pitch cleanly.", "--redaction-reviewed",
    )
    assert rc == 1 and out["code"] == "INVALID_PLATFORM"

    # Rejects short curly-quoted statement
    rc, out = run_cli(
        state_dir, "emit-demand", "--out", str(good_out), "--platform", "youtube",
        "--source-url", "https://www.youtube.com/shorts/AbC123", "--kind", "question",
        "--theme", "rotor-pitch", "--angle", "Viewers ask \u201chow?\u201d repeatedly.", "--redaction-reviewed",
    )
    assert rc == 1 and out["code"] == "PII_DETECTED"

    # Rejects missing --redaction-reviewed
    rc, out = run_cli(
        state_dir, "emit-demand", "--out", str(good_out), "--platform", "youtube",
        "--source-url", "https://www.youtube.com/shorts/AbC123", "--kind", "question",
        "--theme", "rotor-pitch", "--angle", "Explain cyclic blade pitch across one rotation.",
    )
    assert rc == 1 and out["code"] == "REDACTION_REVIEW_REQUIRED"

    # Rejects output path outside state_dir
    outside = tmp_path / "escaped.jsonl"
    rc, out = run_cli(
        state_dir, "emit-demand", "--out", str(outside), "--platform", "youtube",
        "--source-url", "https://www.youtube.com/shorts/AbC123", "--kind", "question",
        "--theme", "rotor-pitch", "--angle", "Explain cyclic blade pitch across one rotation.", "--redaction-reviewed",
    )
    assert rc == 1 and out["code"] == "OUT_OF_STATE_DIR"

    # Strips TikTok handle from source_url and preserves YouTube watch?v= ID cleanly.
    rc, out = run_cli(
        state_dir, "emit-demand", "--out", str(good_out), "--platform", "tiktok",
        "--source-url", "https://www.tiktok.com/@1hidden_by_design/video/7700738191388658974?q=foo",
        "--kind", "confusion", "--theme", "catch-basin-baffle",
        "--angle", "Explain how a submerged sump traps floating debris before outflow.",
        "--evidence-count", "4", "--redaction-reviewed",
    )
    assert rc == 0
    assert out["signal"]["source_url"] == "https://www.tiktok.com/video/7700738191388658974"
    assert "@" not in out["signal"]["source_url"]

    rc, yt_out = run_cli(
        state_dir, "emit-demand", "--out", str(good_out), "--platform", "youtube",
        "--source-url", "https://www.youtube.com/watch?v=u1lU64CG8p8&t=30",
        "--kind", "question", "--theme", "sprag-clutch-autorotation",
        "--angle", "Explain how the freewheeling clutch decouples a failed engine.",
        "--evidence-count", "3", "--redaction-reviewed",
    )
    assert rc == 0
    assert yt_out["signal"]["source_url"] == "https://www.youtube.com/watch?v=u1lU64CG8p8"


def test_probe_reads_handle_column_and_report_splits_surfaces_chronologically(state_dir: pathlib.Path) -> None:
    tsv = state_dir / "niche.tsv"
    tsv.write_text("handle\twhy\n@engineeredwithin1\tclarity\n@aviontra\tadditive\n", encoding="utf-8")

    # Matches handle column (@aviontra), NOT the "why" column ("clarity")!
    rc, p1 = run_cli(
        state_dir, "record-probe", "--platform", "youtube", "--surface", "home",
        "--niche-tsv", str(tsv),
        "--items-json", json.dumps([
            {"title": "Jet cutaway", "creator": "@aviontra", "url": "https://www.youtube.com/shorts/aaa"},
            {"title": "Unrelated clarity vlog", "creator": "@randomvlog", "url": "https://www.youtube.com/watch?v=bbb"},
        ]),
    )
    assert rc == 0 and p1["probe"]["niche_matches"] == 1 and p1["probe"]["feed_purity"] == 0.5

    # Append out-of-order probes across two distinct surfaces ("home" and "shorts")
    ledger = state_dir / "ledger.jsonl"
    now = dt.datetime.now(dt.timezone.utc)
    older_home = {
        "ts": (now - dt.timedelta(hours=10)).isoformat(),
        "session": 1,
        "platform": "youtube",
        "account": "@broomva.science",
        "action": "feed_probe",
        "surface": "home",
        "sample_size": 10,
        "niche_matches": 2,
        "feed_purity": 0.2,
    }
    shorts_probe = {
        "ts": (now - dt.timedelta(hours=2)).isoformat(),
        "session": 2,
        "platform": "youtube",
        "account": "@broomva.science",
        "action": "feed_probe",
        "surface": "shorts",
        "sample_size": 10,
        "niche_matches": 9,
        "feed_purity": 0.9,
    }
    with ledger.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(older_home) + "\n")
        fh.write(json.dumps(shorts_probe) + "\n")

    rc, rep = run_cli(state_dir, "report", "--days", "7")
    assert rc == 0
    yt_purity = rep["feed_purity"]["youtube"]
    assert "home" in yt_purity and "shorts" in yt_purity
    # Chronological order on home: older 0.2 -> newer 0.5 => +0.3 (NOT mixed with shorts 0.9!)
    assert yt_purity["home"]["first"] == 0.2
    assert yt_purity["home"]["latest"] == 0.5
    assert yt_purity["home"]["delta"] == 0.3
    assert yt_purity["shorts"]["first"] == 0.9
    assert yt_purity["shorts"]["delta"] == 0.0


def test_forbidden_actions_self_interaction_and_youtube_canaries(state_dir: pathlib.Path) -> None:
    seed_verified_session(state_dir, "youtube", watches=2)

    # Forbidden actions always fail closed regardless of policy.
    for forbidden in ("publish", "upload", "dm", "edit_profile"):
        rc, out = run_cli(
            state_dir, "check-action", "--platform", "youtube", "--action", forbidden,
            "--url", "https://www.youtube.com/watch?v=Forbid00001", "--creator", "@aviontra",
        )
        assert rc == 1 and any(f["code"] == "FORBIDDEN_ACTION" for f in out["failures"])

    # Self-interaction always fails closed.
    rc, out = run_cli(
        state_dir, "check-action", "--platform", "youtube", "--action", "like",
        "--url", "https://www.youtube.com/watch?v=SelfVid0001", "--creator", "@broomva.science",
    )
    assert rc == 1 and any(f["code"] == "SELF_INTERACTION" for f in out["failures"])

    # Two distinct YouTube watch?v= comments aged 30h are tracked as separate due canaries.
    old_ts = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=30)).isoformat()
    ledger = state_dir / "ledger.jsonl"
    with ledger.open("a", encoding="utf-8") as fh:
        for vid in ("CanaryVid01", "CanaryVid02"):
            fh.write(
                json.dumps(
                    {
                        "ts": old_ts,
                        "session": 1,
                        "platform": "youtube",
                        "account": "@broomva.science",
                        "action": "comment",
                        "url": f"https://www.youtube.com/watch?v={vid}",
                        "creator": "@aviontra",
                        "text": "Holding on the compressor stage clarifies pressure rise before ignition.",
                    }
                )
                + "\n"
            )
    rc, plan = run_cli(state_dir, "plan-session", "--no-jitter")
    assert rc == 0 and len(plan["due_canaries"]) == 2


def test_policy_platforms_normalized_and_probe_items_validated(state_dir: pathlib.Path) -> None:
    # Mixed-case policy.platforms normalizes to lowercase cleanly across plan-session and rotation.
    pol_path = state_dir / "policy.json"
    pol = json.loads(pol_path.read_text(encoding="utf-8"))
    pol["platforms"] = ["YouTube", "TikTok"]
    pol_path.write_text(json.dumps(pol, indent=2), encoding="utf-8")
    rc, plan = run_cli(state_dir, "plan-session", "--no-jitter")
    assert rc == 0 and plan["recommended_platforms"] == ["youtube", "tiktok"]

    # Non-list policy.platforms fails closed with exit 2.
    pol["platforms"] = "youtube"
    pol_path.write_text(json.dumps(pol, indent=2), encoding="utf-8")
    rc, _ = run_cli(state_dir, "plan-session", "--no-jitter")
    assert rc == 2

    # Restore valid platforms and verify record-probe MISSING_ITEMS / AMBIGUOUS_ITEMS.
    pol["platforms"] = ["youtube", "tiktok"]
    pol_path.write_text(json.dumps(pol, indent=2), encoding="utf-8")
    rc, out = run_cli(state_dir, "record-probe", "--platform", "youtube", "--surface", "home")
    assert rc == 2 and out["code"] == "MISSING_ITEMS"
    items_file = state_dir / "items.json"
    items_file.write_text('[{"title": "demo"}]', encoding="utf-8")
    rc, out = run_cli(
        state_dir, "record-probe", "--platform", "youtube", "--surface", "home",
        "--items-file", str(items_file), "--items-json", '[{"title": "demo"}]',
    )
    assert rc == 2 and out["code"] == "AMBIGUOUS_ITEMS"


def test_policy_approval_platform_allowlist_and_duplicate_follow(state_dir: pathlib.Path) -> None:
    seed_verified_session(state_dir, "youtube", watches=2)

    # Disallowed platform fails closed with PLATFORM_NOT_ALLOWED.
    pol_path = state_dir / "policy.json"
    pol = json.loads(pol_path.read_text(encoding="utf-8"))
    pol["platforms"] = ["youtube"]
    pol_path.write_text(json.dumps(pol, indent=2), encoding="utf-8")
    rc, out = run_cli(
        state_dir, "check-action", "--platform", "tiktok", "--action", "like",
        "--url", "https://www.tiktok.com/@creator/video/1234567890", "--creator", "@creator",
    )
    assert rc == 1 and any(f["code"] == "PLATFORM_NOT_ALLOWED" for f in out["failures"])

    # Missing owner_approved_at fails closed with POLICY_UNAPPROVED.
    pol["owner_approved_at"] = ""
    pol_path.write_text(json.dumps(pol, indent=2), encoding="utf-8")
    rc, out = run_cli(
        state_dir, "check-action", "--platform", "youtube", "--action", "like",
        "--url", "https://www.youtube.com/watch?v=UnappVid001", "--creator", "@aviontra",
    )
    assert rc == 1 and any(f["code"] == "POLICY_UNAPPROVED" for f in out["failures"])

    # Restore owner approval and prove duplicate follow is blocked.
    pol["owner_approved_at"] = dt.date.today().isoformat()
    pol["platforms"] = ["youtube", "instagram", "tiktok"]
    pol_path.write_text(json.dumps(pol, indent=2), encoding="utf-8")
    rc, _ = run_cli(
        state_dir, "approve-action", "--platform", "youtube", "--action", "follow",
        "--creator", "@aviontra", "--approved-by", "owner",
    )
    assert rc == 0
    rc, first = run_cli(
        state_dir, "check-action", "--platform", "youtube", "--action", "follow",
        "--creator", "@aviontra",
    )
    assert rc == 0 and first["reservation_id"]
    rc, _ = run_cli(
        state_dir, "record", "--platform", "youtube", "--action", "follow",
        "--creator", "@aviontra", "--reservation-id", first["reservation_id"],
    )
    assert rc == 0

    # Even with a fresh approval, following the same creator again is refused as DUPLICATE_TARGET.
    rc, _ = run_cli(
        state_dir, "approve-action", "--platform", "youtube", "--action", "follow",
        "--creator", "@aviontra", "--approved-by", "owner",
    )
    assert rc == 0
    rc, dup = run_cli(
        state_dir, "check-action", "--platform", "youtube", "--action", "follow",
        "--creator", "@aviontra",
    )
    assert rc == 1 and any(f["code"] == "DUPLICATE_TARGET" for f in dup["failures"])


def test_phase_graduation_reservation_ttl_and_canary_dedupe(state_dir: pathlib.Path) -> None:
    # Setting phase_started_date 10 days ago graduates account to week_2_plus with higher caps.
    st_path = state_dir / "state.json"
    st = json.loads(st_path.read_text(encoding="utf-8"))
    st["phase_started_date"] = (dt.date.today() - dt.timedelta(days=10)).isoformat()
    st_path.write_text(json.dumps(st, indent=2), encoding="utf-8")
    rc, plan = run_cli(state_dir, "plan-session", "--no-jitter")
    assert rc == 0 and plan["phase"] == "week_2_plus"
    assert plan["caps"]["like"] == 15 and plan["caps"]["comment"] >= 3

    # Expired reservation must NOT block a duplicate target or consume a cap slot.
    seed_verified_session(state_dir, "youtube", watches=2)
    target_url = "https://www.youtube.com/watch?v=ExpiredRes01"
    past_ts = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=30)).isoformat()
    (state_dir / "reservations.jsonl").write_text(
        json.dumps(
            {
                "id": "res-expired",
                "ts": past_ts,
                "expires_at": past_ts,
                "consumed": False,
                "platform": "youtube",
                "action": "like",
                "url": target_url,
                "creator": "@aviontra",
                "action_sha256": "sha256:" + "0" * 64,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    rc, _ = run_cli(
        state_dir, "approve-action", "--platform", "youtube", "--action", "like",
        "--url", target_url, "--creator", "@aviontra", "--approved-by", "owner",
    )
    assert rc == 0
    rc, res = run_cli(
        state_dir, "check-action", "--platform", "youtube", "--action", "like",
        "--url", target_url, "--creator", "@aviontra", "--dry-run",
    )
    assert rc == 0, res

    # Canary dedupe: once canary_check is logged for a comment URL, it drops from due_canaries.
    old_ts = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=30)).isoformat()
    canary_url = "https://www.youtube.com/watch?v=CanaryDone01"
    with (state_dir / "ledger.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {
                    "ts": old_ts,
                    "session": 1,
                    "platform": "youtube",
                    "account": "@broomva.science",
                    "action": "comment",
                    "url": canary_url,
                    "creator": "@aviontra",
                    "text": "Holding on the stator vanes shows how flow straightens before the nozzle.",
                }
            )
            + "\n"
        )
    rc, before = run_cli(state_dir, "plan-session", "--no-jitter")
    assert rc == 0 and any(c["url"] == canary_url for c in before["due_canaries"])
    rc, _ = run_cli(
        state_dir, "record", "--platform", "youtube", "--action", "canary_check",
        "--url", canary_url, "--status", "visible",
    )
    assert rc == 0
    rc, after = run_cli(state_dir, "plan-session", "--no-jitter")
    assert rc == 0 and not any(c["url"] == canary_url for c in after["due_canaries"])


def test_self_interaction_url_segment_matching_and_comment_lint_suite(state_dir: pathlib.Path) -> None:
    seed_verified_session(state_dir, "tiktok", watches=2)
    seed_verified_session(state_dir, "instagram", watches=2)
    seed_verified_session(state_dir, "youtube", watches=2)

    # TikTok /@own_handle/video/... is blocked as SELF_INTERACTION even if --creator names someone else.
    rc, out = run_cli(
        state_dir, "check-action", "--platform", "tiktok", "--action", "like",
        "--url", "https://www.tiktok.com/@broomva.science/video/1234567890",
        "--creator", "@someoneelse", "--dry-run",
    )
    assert rc == 1 and any(f["code"] == "SELF_INTERACTION" for f in out["failures"])

    # Substring handle (/broomva.sciencefan/) must NOT false-positive as SELF_INTERACTION.
    fan_url = "https://www.instagram.com/broomva.sciencefan/reel/FanClip123"
    rc, _ = run_cli(
        state_dir, "approve-action", "--platform", "instagram", "--action", "like",
        "--url", fan_url, "--creator", "@broomva.sciencefan", "--approved-by", "owner",
    )
    assert rc == 0
    rc, fan_ok = run_cli(
        state_dir, "check-action", "--platform", "instagram", "--action", "like",
        "--url", fan_url, "--creator", "@broomva.sciencefan", "--dry-run",
    )
    assert rc == 0, fan_ok

    # Dedicated known-bad checks for every comment linter rule.
    evidence = "At 0:15 the beveled stator vanes redirect exhaust flow cleanly."
    # Unverified session (without account_verified receipt on a fresh state) fails specifically with ACCOUNT_NOT_VERIFIED.
    cases = [
        ("COMMENT_LENGTH", "Too short vanes."),
        ("COMMENT_TOO_MANY_SENTENCES", "First sentence on stator vanes. Second sentence on bevel angles. Third sentence on exhaust flow."),
        ("COMMENT_GENERIC_PRAISE", "Great video showing the beveled stator vanes redirecting exhaust flow cleanly at 0:15."),
        ("COMMENT_SELF_PROMO", "Check out my channel for more stator vanes and beveled exhaust flow breakdowns."),
        ("COMMENT_OWN_HANDLE", "Over on broomva.science we also modeled these stator vanes and exhaust bevels."),
        ("COMMENT_AI_SLOP", "The beveled stator vanes redirecting exhaust flow — a true testament to clean CAD work."),
        ("COMMENT_TOO_MANY_EMOJIS", "The beveled stator vanes redirecting exhaust flow at 0:15 are crystal clear 🔥🚀"),
    ]
    for code, text in cases:
        rc, out = run_cli(
            state_dir, "check-action", "--platform", "youtube", "--action", "comment",
            "--url", "https://www.youtube.com/watch?v=LintCase001", "--creator", "@aviontra",
            "--evidence", evidence, "--text", text, "--dry-run",
        )
        assert rc == 1 and any(f["code"] == code for f in out["failures"]), (code, out)


def test_git_ancestor_guard_instagram_reels_possessive_and_probe_validation(state_dir: pathlib.Path) -> None:
    # A path inside a .git directory inside state_dir is still refused by has_git_ancestor.
    git_sub = state_dir / "nested_repo"
    (git_sub / ".git").mkdir(parents=True)
    rc, out = run_cli(
        state_dir, "emit-demand", "--platform", "instagram",
        "--source-url", "https://www.instagram.com/reels/ReelGuard01/", "--kind", "question",
        "--theme", "why the pilot’s cyclic stick tilts the rotor swashplate",
        "--angle", "compare collective vs cyclic blade pitch around the azimuth",
        "--evidence-count", "4", "--redaction-reviewed",
        "--out", str(git_sub / "demand_signals.jsonl"),
    )
    assert rc == 1 and out["code"] == "OUT_OF_STATE_DIR"

    # Valid external path accepts Instagram /reels/<id> (canonicalized to /reel/<id>) and possessive curly apostrophe.
    good_out = state_dir / "demand_signals.jsonl"
    rc, ok = run_cli(
        state_dir, "emit-demand", "--platform", "instagram",
        "--source-url", "https://www.instagram.com/reels/ReelGuard01/", "--kind", "question",
        "--theme", "why the pilot’s cyclic stick tilts the rotor swashplate",
        "--angle", "compare collective vs cyclic blade pitch around the azimuth",
        "--evidence-count", "4", "--redaction-reviewed",
        "--out", str(good_out),
    )
    assert rc == 0, ok
    assert ok["signal"]["source_url"] == "https://www.instagram.com/reel/ReelGuard01"

    # Quoted curly speech still fails PII_DETECTED.
    rc, bad_quote = run_cli(
        state_dir, "emit-demand", "--platform", "instagram",
        "--source-url", "https://www.instagram.com/reels/ReelGuard02/", "--kind", "question",
        "--theme", "viewer wrote ‘make a turbine video next’ in thread",
        "--angle", "compare collective vs cyclic blade pitch around the azimuth",
        "--evidence-count", "4", "--redaction-reviewed",
        "--out", str(good_out),
    )
    assert rc == 1 and bad_quote["code"] == "PII_DETECTED"

    # Non-dict probe items and non-list policy.niche_topics exit 2 with named codes (no traceback).
    rc, bad_items = run_cli(
        state_dir, "record-probe", "--platform", "youtube", "--surface", "home",
        "--items-json", '["not-an-object"]',
    )
    assert rc == 2 and bad_items["code"] == "INVALID_PROBE_ITEMS"

    pol_path = state_dir / "policy.json"
    pol = json.loads(pol_path.read_text(encoding="utf-8"))
    pol["niche_topics"] = "engineering"
    pol_path.write_text(json.dumps(pol, indent=2), encoding="utf-8")
    rc, bad_topics = run_cli(
        state_dir, "record-probe", "--platform", "youtube", "--surface", "home",
        "--items-json", '[{"title": "How a jet engine works"}]',
    )
    assert rc == 2 and bad_topics["code"] == "INVALID_POLICY_TOPICS"


def test_unverified_session_isolated_refusal(state_dir: pathlib.Path) -> None:
    # Even with passive watches and exact-item owner approval, missing account_verified fails ACCOUNT_NOT_VERIFIED.
    url = "https://www.youtube.com/watch?v=UnverVid001"
    for i in range(2):
        rc, _ = run_cli(
            state_dir, "record", "--platform", "youtube", "--action", "watch_passive",
            "--url", f"https://www.youtube.com/watch?v=UnverWatch{i}", "--creator", f"@creator{i}", "--dwell-s", "24", "--status", "ok",
        )
        assert rc == 0
    rc, _ = run_cli(
        state_dir, "approve-action", "--platform", "youtube", "--action", "like",
        "--url", url, "--creator", "@aviontra", "--approved-by", "owner",
    )
    assert rc == 0
    rc, out = run_cli(
        state_dir, "check-action", "--platform", "youtube", "--action", "like",
        "--url", url, "--creator", "@aviontra", "--dry-run",
    )
    assert rc == 1 and [f["code"] for f in out["failures"]] == ["ACCOUNT_NOT_VERIFIED"], out


def test_youtube_url_normalization_distinct_videos_and_cross_form_collision(state_dir: pathlib.Path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("warm_scout_mod", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # 1. Watch links keep only `v`, strip tracking parameters, and preserve case-sensitive IDs.
    v1 = mod.normalize_url("https://www.youtube.com/watch?v=Y1tJuVFg5Dk&t=42s&si=track123&pp=ygU", "youtube")
    v2 = mod.normalize_url("https://www.youtube.com/watch?v=_F9mMe9a-Dg&feature=share&si=other", "youtube")
    v1_lower = mod.normalize_url("https://www.youtube.com/watch?v=y1tjuvfg5dk", "youtube")
    assert v1 == "https://www.youtube.com/watch?v=Y1tJuVFg5Dk"
    assert v2 == "https://www.youtube.com/watch?v=_F9mMe9a-Dg"
    assert v1 != v2
    assert v1 != v1_lower

    # 2. Same video across watch, mobile watch, youtu.be, and /shorts/ collides to one canonical URL.
    forms = [
        "https://www.youtube.com/watch?si=abc&v=Y1tJuVFg5Dk&t=19",
        "https://m.youtube.com/watch?v=Y1tJuVFg5Dk&pp=ygU",
        "https://youtu.be/Y1tJuVFg5Dk?si=xyz&t=5",
        "https://www.youtube.com/shorts/Y1tJuVFg5Dk?feature=share&si=999",
        "https://www.youtube.com/shorts/Y1tJuVFg5Dk/",
    ]
    assert {mod.normalize_url(u, "youtube") for u in forms} == {"https://www.youtube.com/watch?v=Y1tJuVFg5Dk"}

    # Missing or invalid video IDs fail closed.
    assert mod.normalize_url("https://www.youtube.com/watch?si=trackonly", "youtube") == ""
    assert mod.normalize_url("https://youtu.be/?si=trackonly", "youtube") == ""
    assert mod.normalize_url("https://www.youtube.com/shorts/?feature=share", "youtube") == ""

    # 3. Instagram and TikTok normalization remain unchanged.
    assert (
        mod.normalize_url("https://www.instagram.com/reel/De4T3wvgLAQ/?igsh=abc&utm_source=ig", "instagram")
        == "https://www.instagram.com/reel/De4T3wvgLAQ"
    )
    assert (
        mod.normalize_url("https://www.instagram.com/reels/De4T3wvgLAQ/?igsh=abc", "instagram")
        == "https://www.instagram.com/reel/De4T3wvgLAQ"
    )
    assert (
        mod.normalize_url("https://www.instagram.com/p/DgK1BjNICvk/?utm_source=ig_web_copy_link", "instagram")
        == "https://www.instagram.com/p/DgK1BjNICvk"
    )
    assert (
        mod.normalize_url(
            "https://www.tiktok.com/@jaredowenanimations/video/7708931405257968927?is_from_webapp=1&sender_device=pc",
            "tiktok",
        )
        == "https://www.tiktok.com/@jaredowenanimations/video/7708931405257968927"
    )

    # 4. End-to-end CLI: two different YouTube watch videos do NOT collide, while the same video
    #    in youtu.be and /shorts/ forms DOES collide as DUPLICATE_TARGET.
    seed_verified_session(state_dir, "youtube", watches=2)
    url_a = "https://www.youtube.com/watch?v=Y1tJuVFg5Dk&si=trackA"
    url_b = "https://www.youtube.com/watch?v=_F9mMe9a-Dg&si=trackB"
    for target_url in (url_a, url_b):
        rc, _ = run_cli(
            state_dir, "approve-action", "--platform", "youtube", "--action", "like",
            "--url", target_url, "--creator", "@aviontra", "--approved-by", "owner",
        )
        assert rc == 0
        rc, res = run_cli(
            state_dir, "check-action", "--platform", "youtube", "--action", "like",
            "--url", target_url, "--creator", "@aviontra",
        )
        assert rc == 0 and res["reservation_id"], res
        rc, _ = run_cli(
            state_dir, "record", "--platform", "youtube", "--action", "like",
            "--url", target_url, "--creator", "@aviontra", "--reservation-id", res["reservation_id"],
        )
        assert rc == 0

    for dup_form in (
        "https://youtu.be/Y1tJuVFg5Dk?si=second",
        "https://www.youtube.com/shorts/Y1tJuVFg5Dk?feature=share",
    ):
        rc, _ = run_cli(
            state_dir, "approve-action", "--platform", "youtube", "--action", "like",
            "--url", dup_form, "--creator", "@aviontra", "--approved-by", "owner",
        )
        assert rc == 0
        rc, dup = run_cli(
            state_dir, "check-action", "--platform", "youtube", "--action", "like",
            "--url", dup_form, "--creator", "@aviontra", "--dry-run",
        )
        assert rc == 1 and any(f["code"] == "DUPLICATE_TARGET" for f in dup["failures"]), (dup_form, dup)

    # 5. emit-demand preserves canonical watch?v= ID across watch, youtu.be, and /shorts/ inputs.
    good_out = state_dir / "demand_signals.jsonl"
    for idx, src_url in enumerate([
        "https://www.youtube.com/watch?v=Y1tJuVFg5Dk&t=12&si=abc",
        "https://youtu.be/tRMWvOH3MHc?si=xyz",
        "https://www.youtube.com/shorts/AbC123xYz99?feature=share",
    ]):
        rc, emitted = run_cli(
            state_dir, "emit-demand", "--out", str(good_out), "--platform", "youtube",
            "--source-url", src_url, "--kind", "question",
            "--theme", f"starship-catch-topic-{idx}",
            "--angle", f"Explain concrete mechanism detail {idx} clearly.",
            "--redaction-reviewed",
        )
        assert rc == 0, emitted
        expected_id = ["Y1tJuVFg5Dk", "tRMWvOH3MHc", "AbC123xYz99"][idx]
        assert emitted["signal"]["source_url"] == f"https://www.youtube.com/watch?v={expected_id}"
