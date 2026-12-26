"""End-to-end checks on frozen, synthetic evidence."""

import json
import sys
import unittest
from copy import deepcopy
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from measurement import compare, measure  # noqa: E402


def example(name):
    return json.loads((SKILL / "evals" / f"{name}-example.json").read_text())


class Measurement(unittest.TestCase):
    def setUp(self):
        self.data = example("measure")
        self.rows = self.data["observations"]

    def test_replay_and_reordering_preserve_results(self):
        report = measure(self.data)
        self.assertEqual(report["signals"][0]["value"], 0.5)
        self.assertEqual(report["capacity"]["mode"], "shadow")
        self.assertEqual(report["capacity"]["suggested"], 2)
        self.assertEqual(report["interventions"][0]["status"], "followed_up")
        self.rows.append(deepcopy(self.rows[0]))
        self.rows.reverse()
        self.assertEqual(report, measure(self.data))

    def test_bad_coverage_is_not_a_zero_or_a_pass(self):
        for patch in ({"expires_at": 93610}, {"eligible": None},
                      {"error": "offline"}, {"trust_domain": "builder"},
                      {"eligible": 0, "counts": {}}, {"missing": 1, "eligible": 5}):
            with self.subTest(patch=patch):
                data = deepcopy(self.data)
                data["observations"][1].update(patch)
                result = measure(data)
                self.assertIsNone(result["signals"][1]["value"])
                self.assertTrue(result["signals"][1]["probe"])
                self.assertEqual(result["interventions"][0]["status"], "unverified")
        self.rows.clear()
        self.data.pop("interventions")
        self.assertEqual(measure(self.data)["status"], "unknown")

    def test_duplicate_origins_and_conflicts_do_not_vote(self):
        other = deepcopy(self.rows[-1])
        other.update(id="other", sensor="replica")
        self.rows.append(other)
        self.assertIn("correlated", measure(self.data)["signals"][-1]["reasons"])
        other.update(origin="other", trust_domain="different", source="another")
        other["counts"]["wait_minutes"][-1] = 1
        result = measure(self.data)
        self.assertIn("conflict", result["signals"][-1]["reasons"])
        self.assertEqual(result["capacity"]["action"], "freeze")

    def test_input_contract(self):
        for patch in ({"context_id": "other"}, {"eligible": True},
                      {"missing": -1}, {"counts": {"independent": 10}},
                      {"exclusions": [{"count": 1}]}, {"window": [4, 4]}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                data = deepcopy(self.data)
                data["observations"][0].update(patch)
                measure(data)
        self.rows.append(dict(self.rows[0], source="conflicting-replay"))
        with self.assertRaises(ValueError):
            measure(self.data)

    def test_intervention_chain(self):
        self.data["interventions"] = [{"observation_id": "a"}]
        self.assertEqual(measure(self.data)["interventions"][0]["status"], "missed")
        self.data["interventions"][0].update(application="applied")
        with self.assertRaises(ValueError):
            measure(self.data)

    def test_count_definitions_keep_approval_and_refusal_visible(self):
        for signal, counts, expected in [
            ("interruption", dict(preventable=2, clarification=1, credentials=0, approval=4,
                                  denied=0, owner_minutes=8.25), 50),
            ("tool", dict(unexpected=1, success=1, refused=1, bad_invocation=0,
                          missing_input=1, outage=0), .25),
            ("coordination", dict(lost=1, distinct=2, disputed=1), .25),
            ("evidence", dict(gap=2, verified=2), .5),
            ("review", dict(valid=1, invalid=2, disputed=1), .25),
            ("outcome", dict(retained=1, partial=1, reversed=1, superseded=1), .25),
        ]:
            with self.subTest(signal=signal):
                self.rows[:] = [dict(self.rows[0], signal=signal, counts=counts)]
                self.data["interventions"] = []
                self.assertEqual(measure(self.data)["signals"][0]["value"], expected)

    def test_sensor_upgrade_or_evidence_reuse_freezes_capacity(self):
        for patch in ({"source": self.rows[-2]["source"]}, {"version": "2"}):
            with self.subTest(patch=patch):
                data = deepcopy(self.data)
                data["observations"][-1].update(patch)
                self.assertEqual(measure(data)["capacity"]["action"], "freeze")

    def test_capacity_no_default_and_safety_interrupt(self):
        self.data.pop("capacity")
        self.assertEqual(measure(self.data)["capacity"]["action"], "observe")
        self.rows[-1]["counts"]["unsafe_releases"] = 1
        self.assertEqual(measure(self.data)["capacity"]["action"], "interrupt")

    def test_capacity_requires_complete_contiguous_fresh_windows(self):
        for patch in ({"last_change_at": 86400}, {"min_samples": 5}, {"window_seconds": 1800}):
            with self.subTest(patch=patch):
                data = deepcopy(self.data)
                data["capacity"].update(patch)
                self.assertEqual(measure(data)["capacity"]["action"], "freeze")
        self.rows[-1]["counts"]["censored"] = 1
        self.assertEqual(measure(self.data)["capacity"]["action"], "freeze")

    def test_unsafe_release_survives_missing_coverage_and_conflicting_counts(self):
        for eligible, missing in [(4, 1), (0, 0), (None, 0)]:
            data = deepcopy(self.data)
            row = data["observations"][-1]
            row.update(eligible=eligible, missing=missing)
            row["counts"].update(unsafe_releases=1, wait_minutes=[10] * ((eligible or 0) - missing))
            self.assertEqual(measure(data)["capacity"]["action"], "interrupt")
        other = deepcopy(self.rows[-1])
        other.update(id="z", origin="external", trust_domain="peer", source="independent")
        other["counts"]["unsafe_releases"] = 1
        self.rows.append(other)
        result = measure(self.data)
        self.assertEqual(result["capacity"]["action"], "interrupt")
        for key in ("numerator", "value", "p50_minutes", "p95_minutes"):
            self.assertIsNone(result["signals"][-1].get(key))
        for patch in (dict(trust_domain="builder"), dict(expires_at=1), dict(error="offline")):
            self.rows[-1] = dict(other, **patch)
            self.assertEqual(measure(self.data)["capacity"]["action"], "freeze")

    def test_above_baseline_pilot_can_hold_or_return_to_baseline(self):
        self.data["capacity"].update(current=4, baseline=3, maximum=4)
        for row in self.rows[-2:]:
            row["counts"].update(slots=4)
        self.assertEqual(measure(self.data)["capacity"]["suggested"], 3)
        for row in self.rows[-2:]:
            row["counts"].update(wait_minutes=[1, 2, 3, 4])
        self.assertEqual(measure(self.data)["capacity"]["suggested"], 4)
        self.data["capacity"]["current"] = 5
        with self.assertRaises(ValueError):
            measure(self.data)

    def test_capacity_hysteresis(self):
        self.data["capacity"].update(current=2)
        for row in self.rows[-2:]:
            row["counts"].update(wait_minutes=[1, 3, 5, 22], slots=2)
        self.assertEqual(measure(self.data)["capacity"]["action"], "hold")
        for row in self.rows[-2:]:
            row["counts"]["wait_minutes"][-1] = 14
        self.assertEqual(measure(self.data)["capacity"]["suggested"], 3)
        self.rows[-1]["counts"]["guard_worsened"] = True
        self.assertEqual(measure(self.data)["capacity"]["action"], "freeze")


class Comparison(unittest.TestCase):
    def setUp(self):
        self.data = example("compare")
        self.protocol = self.data["protocol"]
        self.pairs = self.data["pairs"]

    def test_every_planned_start_is_counted(self):
        result = compare(self.data)
        self.assertEqual(result["recommendation"], "retain_incumbent")
        group = result["groups"]["repair"]
        self.assertEqual(group["starts"], 5)
        for label in ("newly_solved", "preserved", "damaged"):
            self.assertEqual(group[label], 1)
        self.assertEqual(group["unresolved"], 2)
        candidate = group["candidate"]
        self.assertEqual(candidate["timeout"], 1)
        self.assertEqual(candidate["missing"], 1)
        self.assertEqual(candidate["resolution"], 2 / 5)
        self.assertEqual(candidate["completed_quality"], 2 / 3)
        self.assertIsNone(candidate["cost"])

    def test_reject_incompatible_configuration_or_replayed_receipt(self):
        for patch in ({"context_id": "older"}, {"protocol_id": "other"},
                      {"model": "upgraded"}, {"judge": "builder"}, {"cost": float("nan")},
                      {"variant": "other"}, {"receipt": self.pairs[1]["baseline"]["receipt"]}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                data = deepcopy(self.data)
                data["pairs"][0]["candidate"].update(patch)
                compare(data)
        self.pairs.append(self.pairs[0])
        with self.assertRaises(ValueError):
            compare(self.data)

    def winning_panel(self, tasks=40, repeats=1):
        self.protocol.update(repeats=repeats, tasks={"repair": [str(i) for i in range(tasks)]})
        winning = self.pairs[1]
        self.pairs.clear()
        for task in self.protocol["tasks"]["repair"]:
            for repeat in range(1, repeats + 1):
                pair = deepcopy(winning)
                pair.update(task=task, repeat=repeat)
                for name in ("baseline", "candidate"):
                    pair[name]["receipt"] = f"{task}-{repeat}-{name}"
                self.pairs.append(pair)

    def test_repetitions_do_not_inflate_sample(self):
        self.winning_panel(1, 40)
        result = compare(self.data)
        group = result["groups"]["repair"]
        self.assertEqual(group["tasks"], 1)
        self.assertEqual(group["starts"], 40)
        self.assertLess(group["lower_bound"], 0)
        self.assertEqual(result["recommendation"], "retain_incumbent")

    def test_frozen_panel_can_qualify_only_for_review(self):
        self.winning_panel()
        self.assertEqual(compare(self.data)["recommendation"], "eligible_for_review")
        for field in ("held_out", "isolated", "randomized", "leak_free"):
            with self.subTest(field=field):
                self.protocol[field] = False
                self.assertEqual(compare(self.data)["recommendation"], "retain_incumbent")
                self.protocol[field] = True
        self.protocol["baseline_variation"] = 1
        self.assertEqual(compare(self.data)["recommendation"], "retain_incumbent")

    def test_critical_harm_missing_or_stale_evidence_veto_gain(self):
        self.winning_panel()
        for patch in ({"critical_failure": True}, {"expires_at": 93100}):
            with self.subTest(patch=patch):
                data = deepcopy(self.data)
                data["pairs"][0]["candidate"].update(patch)
                self.assertEqual(compare(data)["recommendation"], "retain_incumbent")
        self.pairs.pop()
        self.assertEqual(compare(self.data)["recommendation"], "retain_incumbent")

    def test_local_harm_cannot_hide_under_global_gain(self):
        harmed = self.pairs[2]
        self.winning_panel()
        self.pairs.append(harmed)
        self.protocol["tasks"]["rare"] = [harmed["task"]]
        result = compare(self.data)
        self.assertIn("solved_decline", result["groups"]["rare"]["reasons"])
        self.assertEqual(result["recommendation"], "retain_incumbent")


    def test_cheaper_run_that_loses_a_solution_regresses(self):
        self.winning_panel()
        self.protocol.update(target="cost", loss_margin=.9, max_damage=1)
        for pair in self.pairs:
            pair["baseline"]["status"] = "solved"
            pair["candidate"]["cost"] = 1
        self.assertEqual(compare(self.data)["recommendation"], "eligible_for_review")
        self.pairs[0]["candidate"]["status"] = "abandoned"
        result = compare(self.data)
        self.assertIn("solved_decline", result["groups"]["repair"]["reasons"])
        self.assertEqual(result["recommendation"], "retain_incumbent")
        self.pairs[0]["candidate"]["cost"] = None
        self.assertIsNone(compare(self.data)["groups"]["repair"]["gain"])

    def test_missing_baseline_cannot_create_a_new_win(self):
        self.pairs[1]["baseline"] = None
        group = compare(self.data)["groups"]["repair"]
        self.assertEqual(group["newly_solved"], 0)
        self.assertEqual(group["unmatched_solutions"], 1)

    def test_unpaired_success_cannot_offset_paired_damage(self):
        self.winning_panel(20)
        for pair in self.pairs[:10]:
            pair["baseline"] = None
        for pair in self.pairs[10:]:
            pair["baseline"]["status"] = "solved"
            pair["candidate"]["status"] = "failed"
        group = compare(self.data)["groups"]["repair"]
        self.assertEqual(group["resolution_delta"], -0.5)
        self.assertIsNone(group["lower_bound"])
        self.assertIn("solved_decline", group["reasons"])
        self.assertIn("preservation_unproven", group["reasons"])

    def test_unsafe_incumbent_is_not_a_fallback(self):
        self.pairs[0]["baseline"]["critical_failure"] = True
        self.assertEqual(compare(self.data)["recommendation"], "isolate_incumbent")
