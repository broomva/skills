"""Contract, assessment and negative controls using only fictional data."""

from copy import deepcopy
from pathlib import Path
import hashlib
import json
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import contracts as c
import inventory
import planning as p
from score import score


class Findings(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        project = self.tmp / "sample"
        project.mkdir()
        (project / "package.json").write_text('{"scripts":{"test":"exit 0"}}')
        self.inv = p.freeze([project])
        self.fact = dict(repo="sample", host="example", source="ci", capability="05",
                         path="package.json", fingerprint=self.inv["repos"][0]["fingerprint"],
                         level="M2", disposition="repair", evidence=["suite:run"],
                         observation="Placeholder returns success without running anything.",
                         collected_at=1, expires_at=100)
        self.facts = c.envelope("facts", as_of=2, records=[self.fact])

    def work(self):
        return p.plan(p.assess(self.inv, self.facts))["work"]

    def test_frozen_multi_repo_unknowns_and_live_is_opt_in(self):
        blank = self.tmp / "blank"
        blank.mkdir()
        inv = p.freeze([blank, self.tmp / "sample"])
        a = p.assess(inv)
        self.assertEqual(a, p.assess(deepcopy(inv)))
        self.assertEqual(len(a["findings"]), 24)
        by_id = {f["id"]: f for f in p.plan(a)["work"]}
        self.assertFalse(any("manifest" in row for key, row in by_id.items() if key.startswith("blank/")))
        with self.assertRaises(ValueError):
            p.plan(a, "sample/05", live=True)
        with self.assertRaises(ValueError):
            p.freeze([blank, blank])
        inv["repos"][0]["policy"] = "b"*64
        with self.assertRaises(ValueError):
            p.assess(inv)

    def test_live_export_requires_delivery_approval_after_local_proof(self):
        work = p.plan(p.assess(self.inv, self.facts), "sample/05", live=True)["work"][0]
        live = c.statement(work["manifest"])
        self.assertEqual(len(live["actions"]), 2)
        gate = live["actions"][1]
        self.assertEqual(gate["reversibility"], "irreversible")
        self.assertEqual(gate["gate"], "claim:delivery-authorized")
        self.assertIn("delivery-authorized", gate["requires"])
        self.assertEqual(live["flow"]["steps"][-2:], ["delivery-authorized", "host-delivery"])
        self.assertEqual(len(c.statement(self.work()[0]["manifest"])["actions"]), 1)

    def test_preserve_matches_fresh_scoped_evidence_only(self):
        self.fact.update(disposition="preserve", level="M3",
                         observation="This placeholder delegates to a verified external suite.")
        f = next(f for f in p.assess(self.inv, self.facts)["findings"] if f["id"] == "sample/05")
        self.assertEqual(f["disposition"], "preserve")
        self.assertEqual(f["evidence"], self.fact["evidence"])
        self.assertNotIn("manifest", next(w for w in self.work() if w["id"] == "sample/05"))
        self.fact.update(path="other/package.json")
        self.assertEqual(self.work()[0]["decision"], "investigate")

    def test_graph_has_only_earlier_prerequisites(self):
        self.facts["records"].append(dict(self.fact, capability="09"))
        work = self.work()
        self.assertEqual(work[0]["depends_on"], [])
        self.assertEqual(work[1]["depends_on"], [work[0]["id"]])
        m = p.plan(p.assess(self.inv, self.facts), "sample/05", live=True)["work"][0]["manifest"]
        self.assertEqual(m["effects"], c.LIVE)
        self.assertNotIn("publish", m["forbidden"])

    def test_ambiguous_or_stale_facts_never_authorize_a_plan(self):
        for field, value in [("fingerprint", "d"*64), ("expires_at", 2)]:
            self.facts["records"] = [dict(self.fact, **{field: value})]
            item = next(w for w in self.work() if w["id"] == "sample/05")
            self.assertEqual(item["decision"], "investigate")
            self.assertNotIn("manifest", item)
        self.facts["records"] = [self.fact, dict(self.fact, host="other")]
        self.assertNotIn("manifest", self.work()[0])
        self.facts["records"] = [dict(self.fact, level="unknown")]
        with self.assertRaises(ValueError):
            self.work()

    def test_identical_stale_records_are_not_conflicting(self):
        for change, reason in [({"expires_at": 2}, "stale_fact"), ({"fingerprint": "d"*64}, "wrong_snapshot")]:
            old = dict(self.fact, **change)
            self.facts["records"] = [old, dict(old)]
            item = next(w for w in self.work() if w["id"] == "sample/05")
            self.assertEqual(item["probe"]["reason"], reason)
            self.facts["records"].append(dict(old, host="other"))
            item = next(w for w in self.work() if w["id"] == "sample/05")
            self.assertEqual(item["probe"]["reason"], "conflicting_facts")

    def test_manifest_rejects_traversal_and_ambiguous_revisions(self):
        m = self.work()[0]["manifest"]
        for path in ("/outside", ".", "a//b", "../outside", ".git/config", "x\\y", "*"):
            other = dict(m, scope=[path])
            other["manifest_revision"] = c.plan_revision(other)
            with self.assertRaises(ValueError):
                c.validate(other)
        self.assertNotEqual(c.plan_revision(dict(m, objective="Different")), m["manifest_revision"])

    def test_pinned_receipt_cannot_prove_another_operation_actor_or_claim(self):
        m = self.work()[0]["manifest"]
        receipt = {k:m[k] for k in ("task", "manifest_revision", "target", "scope", "contract")}
        evidence = {k:c.STAGE["verifying"] for k in m["claims"]}
        now = int(time.time())
        receipt.update(schema=c.SCHEMA, kind="receipt", actor="a", issuer="b", candidate="e"*40,
                       id="r", operation_id="op", stage="verifying", checks=evidence,
                       checked_at=now, expires_at=now+100)
        path = self.tmp / "receipt"

        def verify(obj):
            path.write_text(json.dumps(obj))
            pin = hashlib.sha256(path.read_bytes()).hexdigest()
            return c.verifier(path, pin)(m, "e"*40, {"operation_id":"op","receipt":"r"}, "verifying", "a")

        self.assertEqual(verify(receipt)["issuer"], "b")
        for change in [dict(issuer="A"), dict(candidate="f"*40), dict(task="other"),
                       dict(scope=["other"]), dict(operation_id="op2"), dict(checks={}),
                       dict(checked_at=now+30), dict(expires_at=now), dict(stage="delivering"),
                       dict(checks={k:dict(v, mutant="pass") for k,v in evidence.items()})]:
            with self.assertRaises(c.VerificationError):
                verify(dict(receipt, **change))

    @unittest.skipUnless(inventory.yaml, "PyYAML unavailable")
    def test_scheduled_and_shared_workflow_filters(self):
        config = inventory._mapping("""
on:
  push:
    paths: &paths [source]
  pull_request:
    paths: *paths
  schedule:
    - cron: '20 9 * * *'
jobs:
  checks:
    runs-on: linux
    steps:
      - run: check
""", allow_yaml=True)
        self.assertIn("schedule", inventory._workflow(config)[0])
        for bad in ("paths: &x [*x]", "paths: &x [[z]]\npaths-ignore: *x",
                    "paths: &x [z]\nother: *x", "paths: !!seq [abc]"):
            with self.assertRaises(ValueError):
                inventory._mapping(bad, allow_yaml=True)

    def test_always_accept_judge_and_missing_rows_fail(self):
        cases = json.loads((ROOT / "evals/calibration.json").read_text())
        labels = json.loads((ROOT / "evals/labels.json").read_text())
        self.assertTrue(score(cases, labels)["pilot_matches"])
        self.assertFalse(score(cases, dict(labels, observed=labels["observed"][1:]))["pilot_matches"])
        for row in labels["observed"]:
            row[-1] = "accept"
        self.assertFalse(score(cases, labels)["pilot_matches"])
