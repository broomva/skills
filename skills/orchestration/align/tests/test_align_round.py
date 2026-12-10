"""Comprehensive tests for skills/orchestration/align/scripts/align_round.py."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "align_round.py"
sys.path.insert(0, str(SCRIPT.parent))

import align_round  # noqa: E402


def _sample_round() -> dict:
    return {
        "title": "CSV import pipeline",
        "context": "100k-row uploads into the CRM contacts table.",
        "proposals": [
            {
                "id": 1,
                "statement": "Enforce email uniqueness with a Postgres unique index.",
                "foldout_title": "Why enforce uniqueness in the database?",
                "rationale": "Concurrent imports race past app-level checks.",
                "reversibility": "one-way",
                "alternatives": {
                    "A": "Validate only in application code.",
                    "B": "Key contacts by external import ID instead.",
                },
            },
            {
                "id": 2,
                "statement": "Run imports asynchronously in a background job.",
                "foldout_title": "Why not import inside the HTTP request?",
                "rationale": "100k rows exceed standard 30s request timeouts.",
                "reversibility": "reversible",
                "alternatives": {
                    "A": "Run synchronously for files under 5k rows.",
                    "B": "Chunk rows from the browser in 500-row API calls.",
                },
            },
            {
                "id": 3,
                "statement": "Update existing contacts when an email matches.",
                "foldout_title": "Why not skip existing emails?",
                "rationale": "Operators usually re-import files to refresh fields.",
                "reversibility": "reversible",
                "alternatives": {
                    "A": "Skip duplicates and log them as row errors.",
                    "B": "Let the uploader choose update or skip per import.",
                },
            },
            {
                "id": 4,
                "statement": "Store row errors and provide a downloadable error CSV.",
                "foldout_title": "Why not render every error inline on the page?",
                "rationale": "Thousands of error rows slow down the browser.",
                "reversibility": "reversible",
                "alternatives": {
                    "A": "Show the first 50 errors inline with no CSV export.",
                },
            },
        ],
    }


class TestValidation:
    def test_valid_round_passes(self) -> None:
        validated = align_round.validate_round_payload(_sample_round())
        assert validated["title"] == "CSV import pipeline"
        assert len(validated["proposals"]) == 4
        assert validated["proposals"][0]["reversibility"] == "one-way"

    def test_rejects_empty_proposals(self) -> None:
        bad = _sample_round()
        bad["proposals"] = []
        with pytest.raises(align_round.AlignError, match="non-empty list"):
            align_round.validate_round_payload(bad)

    def test_rejects_over_cap_proposals(self) -> None:
        bad = _sample_round()
        base = bad["proposals"][1]
        bad["proposals"] = [{**base, "id": i} for i in range(1, 12)]
        with pytest.raises(align_round.AlignError, match="too many proposals"):
            align_round.validate_round_payload(bad)

    def test_rejects_non_sequential_ids(self) -> None:
        bad = _sample_round()
        bad["proposals"][1]["id"] = 99
        with pytest.raises(align_round.AlignError, match="sequential integer id=2"):
            align_round.validate_round_payload(bad)

    def test_rejects_non_contiguous_alternatives(self) -> None:
        bad = _sample_round()
        bad["proposals"][1]["alternatives"] = {"A": "one", "C": "skipped B"}
        with pytest.raises(align_round.AlignError, match="contiguous starting at A"):
            align_round.validate_round_payload(bad)

    def test_rejects_invalid_reversibility(self) -> None:
        bad = _sample_round()
        bad["proposals"][0]["reversibility"] = "permanent"
        with pytest.raises(align_round.AlignError, match="reversibility"):
            align_round.validate_round_payload(bad)


class TestOneWayDoorProtectionAndReplies:
    def test_prefix_3b_holds_one_way_door_1_accepts_2_switches_3_and_leaves_4_unread(self) -> None:
        state = align_round.init_state(_sample_round())
        res = align_round.apply_reply(state, "3b")

        assert res["accepted"] == [2]
        assert res["held_one_way"] == [1]
        assert res["unread"] == [4]
        assert len(res["overridden"]) == 1
        assert res["overridden"][0]["id"] == 3
        assert res["overridden"][0]["letter"] == "B"
        assert res["decided_count"] == 2
        assert res["open_count"] == 2
        assert "one-way door" in res["header"]
        assert "3 switched to B" in res["header"]
        assert "4 unread" in res["header"]

        open_ids = [p["id"] for p in state["open_proposals"]]
        assert open_ids == [1, 4]
        assert state["open_proposals"][0]["unread"] is False
        assert state["open_proposals"][1]["unread"] is True

    def test_explicit_confirm_plus_3b_clears_one_way_door(self) -> None:
        state = align_round.init_state(_sample_round())
        res = align_round.apply_reply(state, "1 ok, 3b -- keep Postgres")

        assert res["accepted"] == [1, 2]
        assert res["held_one_way"] == []
        assert res["unread"] == [4]
        assert res["decided_count"] == 3
        assert res["open_count"] == 1
        assert state["decisions"][0]["note"] == "keep Postgres"
        assert state["decisions"][2]["chosen_alternative"] == "B"

    def test_accept_holds_one_way_doors_while_accept_all_clears_them(self) -> None:
        state = align_round.init_state(_sample_round())
        r1 = align_round.apply_reply(state, "accept")
        assert r1["accepted"] == [2, 3, 4]
        assert r1["held_one_way"] == [1]
        assert r1["open_count"] == 1

        r2 = align_round.apply_reply(state, "accept-all")
        assert r2["accepted"] == [1]
        assert r2["held_one_way"] == []
        assert r2["open_count"] == 0
        assert r2["decided_count"] == 4

    def test_implement_blocked_by_open_one_way_door_until_confirmed(self) -> None:
        state = align_round.init_state(_sample_round())
        r1 = align_round.apply_reply(state, "implement")
        assert r1["ready_to_implement"] is False
        assert r1["held_one_way"] == [1]
        assert "implement blocked" in r1["header"]

        # Confirm the remaining one-way door explicitly
        r2 = align_round.apply_reply(state, "1 ok, implement")
        assert r2["ready_to_implement"] is True
        assert r2["open_count"] == 0

    def test_cutoff_accept_leaves_tail_unread(self) -> None:
        state = align_round.init_state(_sample_round())
        res = align_round.apply_reply(state, "1 ok, accept, but I don't know about 4..")
        assert res["accepted"] == [1, 2, 3]
        assert res["unread"] == [4]
        assert res["open_count"] == 1

    def test_hold_directive_defers_specific_item(self) -> None:
        state = align_round.init_state(_sample_round())
        res = align_round.apply_reply(state, "1 ok, hold 3, accept")
        assert res["accepted"] == [1, 2, 4]
        assert res["deferred"] == [3]
        assert [p["id"] for p in state["open_proposals"]] == [3]

    def test_rejects_unknown_alternative_and_conflicting_directives(self) -> None:
        state = align_round.init_state(_sample_round())
        with pytest.raises(align_round.AlignError, match="no alternative Z"):
            align_round.apply_reply(state, "3z")
        with pytest.raises(align_round.AlignError, match="conflicting directives"):
            align_round.apply_reply(state, "2 ok, 2b")
        with pytest.raises(align_round.AlignError, match="unrecognized reply clause"):
            align_round.apply_reply(state, "do whatever feels right")


class TestRoundProgressionAndExport:
    def test_next_round_carries_open_and_unread_proposals(self) -> None:
        state = align_round.init_state(_sample_round())
        align_round.apply_reply(state, "1 ok, 3b")
        follow_up = [
            {
                "statement": "Default the upload form duplicate toggle to skip.",
                "foldout_title": "Why default to skip instead of update?",
                "rationale": "Avoids accidental overwrites on first upload.",
                "reversibility": "reversible",
                "alternatives": {"A": "Default to update."},
            }
        ]
        align_round.advance_round(state, follow_up)
        assert state["round"] == 2
        assert len(state["open_proposals"]) == 2
        assert state["open_proposals"][0]["id"] == 1
        assert state["open_proposals"][0]["carried_from"] is None
        assert state["open_proposals"][1]["id"] == 2
        assert state["open_proposals"][1]["carried_from"] == 4
        assert state["open_proposals"][1]["unread"] is True

    def test_export_decisions_markdown_captures_overrides_and_rejections(self) -> None:
        state = align_round.init_state(_sample_round())
        align_round.apply_reply(state, "1 ok, 3b -- prefer uploader control")
        md = align_round.export_decisions_markdown(state)
        assert "# Alignment Decisions: CSV import pipeline" in md
        assert "`ONE-WAY DOOR`" in md
        assert "Let the uploader choose update or skip per import." in md
        assert "`recommended`: Update existing contacts when an email matches." in md
        assert "prefer uploader control" in md
        assert "## Open / Deferred Proposals" in md
        assert "(unread)" in md


class TestHtmlRendering:
    def test_t3_mode_honors_html_render_contract_and_escapes_html(self) -> None:
        payload = _sample_round()
        payload["proposals"][0]["statement"] = "Use <script>alert(1)</script> safe escaping."
        state = align_round.init_state(payload)
        out = align_round.render_html(state, mode="t3")

        # Escaping: raw script tag must never appear
        assert "<script>alert(1)</script>" not in out
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in out
        # Foldouts start collapsed (no `<details open`)
        assert '<details class="foldout">' in out
        assert "<details open" not in out
        # One-way door badge present
        assert "ONE-WAY DOOR" in out
        # T3 html_render contract: no vh units, uses theme CSS vars
        assert "vh" not in out
        assert "var(--foreground)" in out
        assert "var(--card)" in out
        # Round 1 includes reply legend
        assert "Terse replies" in out

    def test_standalone_mode_includes_anchors_and_hashchange_opener(self) -> None:
        state = align_round.init_state(_sample_round())
        out = align_round.render_html(state, mode="standalone")
        assert 'id="p1"' in out
        assert 'id="p4"' in out
        assert "hashchange" in out
        assert "openAnchoredFoldout" in out


class TestCliEndToEnd:
    def test_full_cli_lifecycle(self, tmp_path: Path) -> None:
        r1 = tmp_path / "round1.json"
        r1.write_text(json.dumps(_sample_round()), encoding="utf-8")
        state_file = tmp_path / "state.json"
        html_file = tmp_path / "round1.html"
        md_file = tmp_path / "decisions.md"

        def run(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, str(SCRIPT), *args],
                capture_output=True,
                text=True,
                check=False,
            )

        res_val = run("validate", str(r1))
        assert res_val.returncode == 0
        assert json.loads(res_val.stdout)["one_way_count"] == 1

        res_init = run("init", str(r1), "--state", str(state_file))
        assert res_init.returncode == 0

        res_render = run("render", "--state", str(state_file), "--mode", "t3", "--out", str(html_file))
        assert res_render.returncode == 0
        assert html_file.exists()

        res_apply = run("apply", "--state", str(state_file), "--reply", "1 ok, 3b")
        assert res_apply.returncode == 0
        data = json.loads(res_apply.stdout)
        assert data["decided_count"] == 3
        assert data["open_count"] == 1

        res_exp = run("export-decisions", "--state", str(state_file), "--out", str(md_file))
        assert res_exp.returncode == 0
        assert "Alignment Decisions" in md_file.read_text(encoding="utf-8")

        # Bad input returns exit 1/2 with JSON error and zero Python tracebacks
        res_bad = run("apply", "--state", str(state_file), "--reply", "99z")
        assert res_bad.returncode == 1
        assert "Traceback" not in res_bad.stderr
        assert json.loads(res_bad.stderr)["ok"] is False

        res_missing = run("validate", str(tmp_path / "nope.json"))
        assert res_missing.returncode == 2
        assert "Traceback" not in res_missing.stderr


class TestP20Regressions:
    def test_carried_from_rejects_non_int_and_escapes_html_defense_in_depth(self) -> None:
        bad = _sample_round()
        bad["proposals"][0]["carried_from"] = "<em>marker</em>"
        with pytest.raises(align_round.AlignError, match="carried_from"):
            align_round.validate_round_payload(bad)

        # Defense in depth: even a hand-edited state file with string carried_from must escape HTML
        state = align_round.init_state(_sample_round())
        state["open_proposals"][0]["carried_from"] = "<em>marker</em>"
        for mode in ("t3", "standalone"):
            rendered = align_round.render_html(state, mode=mode)
            assert "<em>marker</em>" not in rendered
            assert "&lt;em&gt;marker&lt;/em&gt;" in rendered

    def test_unrelated_confirmation_preserves_unread_flag_across_next_round(self) -> None:
        state = align_round.init_state(_sample_round())
        align_round.apply_reply(state, "3b")
        assert state["open_proposals"][1]["id"] == 4
        assert state["open_proposals"][1]["unread"] is True

        align_round.apply_reply(state, "1 ok")
        assert len(state["open_proposals"]) == 1
        assert state["open_proposals"][0]["id"] == 4
        assert state["open_proposals"][0]["unread"] is True

        align_round.advance_round(state, [])
        assert state["open_proposals"][0]["id"] == 1
        assert state["open_proposals"][0]["carried_from"] == 4
        assert state["open_proposals"][0]["unread"] is True

    def test_earliest_note_delimiter_wins_when_note_contains_em_dash(self) -> None:
        state = align_round.init_state(_sample_round())
        res = align_round.apply_reply(state, "1 ok, 3b -- keep Postgres — preserve rollback")
        assert res["accepted"] == [1, 2]
        assert res["overridden"][0]["id"] == 3
        assert state["decisions"][0]["note"] == "keep Postgres — preserve rollback"

    def test_overridden_decision_export_labels_original_rationale_accurately(self) -> None:
        state = align_round.init_state(_sample_round())
        align_round.apply_reply(state, "1a")
        md = align_round.export_decisions_markdown(state)
        assert "- **Overridden recommendation rationale:** Concurrent imports race past app-level checks." in md
        assert "- **Rationale:** Concurrent imports race past app-level checks." not in md

    def test_cli_non_dict_next_round_and_invalid_utf8_exit_cleanly_without_tracebacks(self, tmp_path: Path) -> None:
        r1 = tmp_path / "round1.json"
        r1.write_text(json.dumps(_sample_round()), encoding="utf-8")
        state_file = tmp_path / "state.json"
        bad_props = tmp_path / "null_props.json"
        bad_props.write_text("[null]", encoding="utf-8")
        bad_utf8 = tmp_path / "binary.json"
        bad_utf8.write_bytes(b"\xff\xfe")

        def run(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, str(SCRIPT), *args],
                capture_output=True,
                text=True,
                check=False,
            )

        assert run("init", str(r1), "--state", str(state_file)).returncode == 0

        res_null = run("next-round", "--state", str(state_file), "--proposals", str(bad_props))
        assert res_null.returncode == 1
        assert "Traceback" not in res_null.stderr
        assert json.loads(res_null.stderr)["ok"] is False

        res_bin = run("validate", str(bad_utf8))
        assert res_bin.returncode == 2
        assert "Traceback" not in res_bin.stderr
        assert json.loads(res_bin.stderr)["ok"] is False

    def test_advance_round_scopes_prior_reply_summary_and_refreshes_open_tally(self) -> None:
        two_prop_round = _sample_round()
        two_prop_round["proposals"] = two_prop_round["proposals"][:2]
        state = align_round.init_state(two_prop_round)

        align_round.apply_reply(state, "1 ok")
        align_round.advance_round(
            state,
            [
                {
                    "statement": "Use a dedicated queue for CSV imports.",
                    "foldout_title": "Why not share the default job queue?",
                    "rationale": "Prevents large imports from starving password-reset emails.",
                    "reversibility": "reversible",
                    "alternatives": {"A": "Share the default queue with low priority."},
                }
            ],
        )

        assert state["round"] == 2
        assert state["last_interpretation"] == "Round 1 reply: 1 accepted. Decided: 1 · Open: 2 (old 2 → #2)"
        for mode in ("t3", "standalone"):
            rendered = align_round.render_html(state, mode=mode)
            assert "Round 1 reply: 1 accepted." in rendered
            assert "Decided: 1 · Open: 2 (old 2 → #2)" in rendered
            assert "Open: 1" not in rendered
