"""No optional intervention without a trigger, compatible capability and budget."""

import sys
import unittest
from pathlib import Path

import test_planning

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import composition
from contracts import envelope
import planning


class Composition(unittest.TestCase):
    def setUp(self):
        test_planning.Findings.setUp(self)
        self.report = planning.assess(self.inv, self.facts)
        self.context = envelope("composition-context", assessment_revision=self.report["assessment_revision"],
                                finding="sample/05", signals=[], active=[], required=["cross-review"], budget=2,
                                available={name: dict(revision="a"*64, ready=True, cost=1)
                                           for name, _ in composition.ROUTES.values()})

    def route(self, *signals, **changes):
        context = dict(self.context, signals=list(signals), **changes)
        return composition.compose(self.report, context["finding"], context)

    def test_minimal_and_factorial_arms(self):
        self.assertEqual(self.route()["optional"], [])
        for inputs, expected in [(("self-report",), ["keel"]), (("absence",), ["prove-the-negative"]),
                                 (("absence", "self-report"), ["keel", "prove-the-negative"])]:
            result = self.route(*inputs)
            self.assertEqual([r["skill"] for r in result["optional"]], expected)
            self.assertTrue(result["advisory"])
            self.assertEqual(result["remaining"], 2 - len(expected))
        self.assertEqual(self.route("delivery", budget=0)["required"], ["cross-review"])

    def test_all_capabilities_and_overlap(self):
        for code in planning.BOOK:
            result = self.route("specialist", finding="sample/"+code, required=[])
            self.assertEqual(result["optional"][0]["trigger"], code)
        result = self.route("specialist", "self-report", "delivery", "consumer", budget=1)
        self.assertEqual([r["reason"] for r in result["withheld"]],
                         ["over budget", "already required by host", "active or duplicate"])
        self.assertEqual(len(result["optional"]), 1)

    def test_host_controls_and_closed_context(self):
        self.context["available"]["keel"]["ready"] = False
        out = self.route("self-report", "absence", "claims", active=["checkable"])
        self.assertEqual([p["skill"] for p in out["optional"]], ["prove-the-negative"])
        self.assertEqual(self.route("recurrence", available={})["optional"], [])
        for kwargs in (dict(assessment_revision="b"*64), dict(budget=True), dict(dispatch=True),
                       dict(available={"keel": {"ready": True}})):
            with self.assertRaises(ValueError):
                self.route("self-report", **kwargs)
        with self.assertRaises(ValueError):
            self.route("agentic-engineering")

    def test_preserve_suppresses_suggestions(self):
        self.fact.update(disposition="preserve", level="M3")
        self.report = planning.assess(self.inv, self.facts)
        out = self.route("specialist", assessment_revision=self.report["assessment_revision"])
        self.assertEqual(out["optional"], [])
        self.assertEqual(out["withheld"][0]["reason"], "no intervention")
