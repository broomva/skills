"""Exercise the portable host protocol across independent database connections."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import runtime
from contracts import plan_revision, validate


class Journal(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.store = Path(scratch.name) / "journal.db"
        self.manifest = dict(
            schema=runtime.SCHEMA, kind="manifest", task="ci-4", manifest_revision="a" * 64,
            objective="Keep independent builds running", finding="cross-cancel", strategy="local-groups",
            target={"repo": "fixture", "base": "b" * 40, "policy": "c" * 64}, scope=["tests/ci"],
            effects=runtime.SANDBOX, forbidden=["weaken-protections", "publish"], requires=["collision"],
            evidence=["receipt:collision"], claims=["isolation"], contract="contract:fixture",
            budget={"attempts": 3, "seconds": 100}, undo="restore-fixture", follow_up="live-queue")
        self.manifest["manifest_revision"] = plan_revision(self.manifest)
        validate(self.manifest)
        self.verify = Mock(return_value={"issuer": "reviewer", "expires_at": 2000})
        clock = patch.object(runtime.time, "time", return_value=1000)
        self.now = clock.start()
        self.addCleanup(clock.stop)

    def call(self, op, plan=None, **kwargs):
        m = self.manifest if plan is None else plan
        req = dict(schema=runtime.SCHEMA, kind=op)
        if op != "status":
            req.update(task=m["task"], manifest_revision=m["manifest_revision"], owner="host-a",
                       expected_policy=m["target"]["policy"], base=m["target"]["base"])
        if op == "start":
            req.update(event_id="start", lease_seconds=10)
        return runtime.run(op, self.store, m, {**req, **kwargs}, self.verify)

    def event(self, state, outcome="pass", **extra):
        event = {k: state[k] for k in ("event_seq", "lease_generation", "candidate", "operation_id", "owner")}
        seq = str(state["event_seq"])
        event.update(event_id="e" + seq, evidence=["receipt:" + seq], outcome=outcome)
        if outcome == "pass":
            if state["state"] == "implementing":
                event["new_candidate"] = "d" * 40
            if state["state"] in runtime.PROOFS:
                event["proof"] = {"operation_id": state["operation_id"]}
        return {**event, **extra}

    def reach(self, target):
        self.call("start")
        for _ in range(12):
            n = self.call("next")
            if n["state"] == target:
                return n
            self.call("record", **self.event(n))
        self.fail("failed to reach " + target)

    def test_sandbox_restart_and_replay(self):
        n = self.reach("verifying")
        self.assertEqual((n["candidate"], n["attempts_left"]), ("d" * 40, 2))
        self.assertEqual(n["next"], {"action": "fixture-replay", "checks": ["isolation"]})
        event = self.event(n)
        result = self.call("record", **event)
        self.assertEqual(result["state"], "local_complete")
        self.now.return_value += 500
        self.assertEqual(self.call("record", **event), result)
        self.verify.assert_called_once_with(self.manifest, "d" * 40, event["proof"], "verifying", "host-a")
        self.assertIsNone(self.call("next")["next"])
        with self.assertRaisesRegex(ValueError, "reused"):
            self.call("record", **{**event, "evidence": ["other"]})
        with self.assertRaisesRegex(ValueError, "terminal"):
            self.call("record", **self.event(result, "diagnose", recovery="receipt:undo"))
        self.assertEqual(self.call("status"), result)
        self.assertEqual(self.call("start")["event_seq"], 1)

    def live(self):
        self.manifest.update(effects=runtime.LIVE, forbidden=["weaken-protections"])
        self.manifest["manifest_revision"] = plan_revision(self.manifest)
        validate(self.manifest)

    def test_live_stages_require_bound_proofs_and_separate_publication(self):
        self.live()
        n = self.reach("verifying")
        for stage in ("verifying", "reviewing", "delivering", "delivered"):
            self.assertEqual(n["state"], stage)
            with self.assertRaisesRegex(ValueError, "reserved operation"):
                self.call("record", **self.event(n, proof={"operation_id": "other"}))
            self.verify.side_effect = ValueError("unverified")
            with self.assertRaisesRegex(ValueError, "unverified"):
                self.call("record", **self.event(n))
            self.assertEqual(self.call("status")["event_seq"], n["event_seq"])
            self.verify.side_effect = None
            self.call("record", **self.event(n))
            n = self.call("next")
            if n["state"] == "delivering":
                self.assertNotEqual(n["edit_id"], n["operation_id"])
                self.assertEqual(n["next"]["action"], "host-delivery")
        self.assertEqual(n["state"], "validated")
        self.assertIsNone(n["next"])

    def test_unissued_publication_needs_new_approval_after_takeover(self):
        self.live()
        original = self.reach("reviewing")
        reserved = self.call("record", **self.event(original))
        self.now.return_value += 10
        takeover = self.call("next", owner="host-b")
        self.assertEqual(takeover["state"], "reviewing")
        self.assertEqual(takeover["operation_id"], original["operation_id"])
        self.assertNotIn("reviewing", takeover["verified"])
        with self.assertRaises(ValueError):
            self.call("record", **self.event(reserved, "stop"))
        self.call("record", **self.event(takeover))
        issued = self.call("next", owner="host-b")
        self.assertEqual(issued["next"]["action"], "host-delivery")
        self.assertNotEqual(issued["operation_id"], reserved["operation_id"])
        self.now.return_value += 10
        self.assertEqual(self.call("next", owner="host-c")["next"]["action"], "reconcile")

    def test_takeover_before_review_can_publish_with_fresh_approval(self):
        self.live()
        self.reach("verifying")
        self.now.return_value += 10
        verify = self.call("next", owner="host-b")
        review = self.call("record", **self.event(verify))
        self.verify.return_value["issuer"] = "host-a"
        with self.assertRaisesRegex(ValueError, "certify"):
            self.call("record", **self.event(review))
        self.verify.return_value["issuer"] = "reviewer"
        self.call("record", **self.event(review))
        self.assertEqual(self.verify.call_args.args[4], "host-b")
        self.assertEqual(self.call("next", owner="host-b")["next"]["action"], "host-delivery")

    def test_publication_approval_cannot_transfer_or_outlive_receipt(self):
        self.live()
        current = self.reach("reviewing")
        self.verify.return_value["expires_at"] = 1020
        self.call("record", **self.event(current))
        self.now.return_value = 1009
        with self.assertRaisesRegex(ValueError, "lease held"):
            self.call("next", owner="reviewer")
        self.now.return_value = 1020
        stopped = self.call("next")
        self.assertEqual(stopped["reason"], "approval-expired")
        self.assertIsNone(stopped["next"])

    def test_lease_transfer_does_not_allow_self_certification(self):
        self.reach("verifying")
        self.now.return_value = 1010
        n = self.call("next", owner="REVIEWER")
        with self.assertRaisesRegex(ValueError, "certify"):
            self.call("record", **self.event(n))
        self.assertEqual(self.call("status")["state"], "verifying")

    def test_closed_inputs_and_fences_reject_stale_or_mixed_events(self):
        with self.assertRaises((ValueError, sqlite3.Error)):
            self.call("status")
        self.assertFalse(self.store.exists())
        n = self.call("start")
        for change in ({"event_seq": True}, {"candidate": None}, {"event_seq": 9}, {"operation_id": "fake"},
                       {"lease_generation": 0}, {"owner": "other"}, {"outcome": "resume"}, {"outcome": "jump"},
                       {"evidence": []}, {"proof": {}}, {"wake": "now"}, {"new_candidate": "d" * 40},
                       {"base": "old"}, {"task": "old"}, {"expected_policy": "old"}, {"manifest_revision": "old"},
                       {"schema": "agentic-engineering/2"}, {"kind": "status"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.call("record", **self.event(n, **change))
        with self.assertRaisesRegex(ValueError, "immutable"):
            self.call("next", {**self.manifest, "claims": ["changed"]})
        self.assertEqual(self.call("status"), n)

    def test_concurrent_issuance_and_event_compare_and_swap(self):
        ready = self.reach("ready")
        reserved = self.call("record", **self.event(ready))
        with self.assertRaisesRegex(ValueError, "next"):
            self.call("record", **self.event(reserved))
        with ThreadPoolExecutor(2) as pool:
            actions = list(pool.map(lambda _: self.call("next"), range(2)))
            self.assertCountEqual([a["next"]["action"] for a in actions], ["sandbox-edit", "reconcile"])
            self.assertEqual(actions[0]["operation_id"], actions[1]["operation_id"])
            futures = [pool.submit(self.call, "record", **self.event(actions[0], event_id=str(i))) for i in range(2)]
            self.assertCountEqual([type(f.exception()) for f in futures], [type(None), ValueError])
        self.assertEqual(self.call("status")["state"], "verifying")

    def test_wake_with_new_lease_reconciles_without_resubmission(self):
        n = self.reach("implementing")
        waiting = self.call("record", **self.event(n, "defer", wake="callback:17"))
        with self.assertRaisesRegex(ValueError, "held"):
            self.call("next", owner="host-b")
        self.now.return_value += 10
        with self.assertRaisesRegex(ValueError, "expired"):
            self.call("record", **self.event(waiting, "resume"))
        current = self.call("next", owner="host-b")
        self.assertEqual((current["wake"], current["lease_generation"]), ("callback:17", 2))
        with self.assertRaisesRegex(ValueError, "stale"):
            self.call("record", **self.event(waiting, "resume"))
        self.call("record", **self.event(current, "resume"))
        reconcile = self.call("next", owner="host-b")
        self.assertEqual(reconcile["operation_id"], n["operation_id"])
        self.assertEqual(reconcile["next"]["action"], "reconcile")
        with self.assertRaises(ValueError):
            self.call("record", **self.event(reconcile, new_candidate="HEAD"))
        verify = self.call("record", **self.event(reconcile))
        self.call("record", **self.event(verify))
        self.assertEqual(self.verify.call_args.args[-1], "host-a")

    def test_failed_cycles_need_recovery_and_new_evidence(self):
        n = self.reach("verifying")
        with self.assertRaisesRegex(ValueError, "recover"):
            self.call("record", **self.event(n, "diagnose"))
        retry = self.call("record", **self.event(n, "diagnose", recovery="receipt:undo", evidence=["failure"]))
        self.assertEqual((retry["state"], retry["attempts_left"], retry["candidate"]), ("discovered", 2, "b" * 40))
        stopped = self.call("record", **self.event(retry, "diagnose", evidence=["failure"]))
        self.assertEqual(stopped["reason"], "unchanged-failure")

    def test_budget_persists_even_before_first_edit(self):
        n = self.call("start")
        for _ in range(3):
            n = self.call("record", **self.event(n, "diagnose"))
        self.assertEqual((n["state"], n["reason"]), ("stopped", "attempts-exhausted"))

    def test_stopped_effect_blocks_only_conflicting_work_until_recovery(self):
        n = self.reach("implementing")
        self.now.return_value += 101
        stopped = self.call("next")
        self.assertEqual((stopped["state"], stopped["reason"]), ("stopped", "deadline"))
        self.assertTrue(stopped["recovery_required"])
        other = {**self.manifest, "task": "another", "scope": ["tests/CI/case.py"]}
        with self.assertRaisesRegex(ValueError, "scope held"):
            self.call("start", other)
        self.call("start", {**other, "task": "disjoint", "scope": ["tests/ci2"]})
        settled = self.call("record", **self.event(stopped, "resolve"))
        self.assertEqual(settled["state"], "stopped")
        self.assertFalse(settled["recovery_required"])
        self.call("start", other)

    def test_verifier_cannot_cross_deadline_or_lease(self):
        n = self.reach("verifying")
        self.now.side_effect = [1009, 1010]
        with self.assertRaisesRegex(ValueError, "lease expired"):
            self.call("record", **self.event(n))
        self.now.side_effect = [1095, 1099, 1100]
        current = self.call("next")
        self.assertEqual(self.call("record", **self.event(current))["reason"], "deadline")

    def test_confirmed_publication_detaches_and_cannot_reopen_even_while_waiting(self):
        self.live()
        n = self.reach("delivered")
        self.assertTrue(n["observation_only"])
        self.assertEqual(n["on_failure"], "stop")
        waiting = self.call("record", **self.event(n, "defer", wake="cohort closes"))
        successor = dict(self.manifest, task="new", scope=["other"])
        successor["manifest_revision"] = plan_revision(successor)
        self.call("start", validate(successor))
        self.now.return_value = 1200
        resumed = self.call("next", owner="host-b")
        self.assertEqual(resumed["state"], "waiting")
        self.assertEqual(resumed["operation_id"], n["operation_id"])
        self.assertGreater(resumed["lease_generation"], waiting["lease_generation"])
        for step in ("waiting", "delivered"):
            self.assertEqual(resumed["state"], step)
            with self.assertRaisesRegex(ValueError, "observation"):
                self.call("record", **self.event(resumed, "diagnose", recovery="undo"))
            if step == "waiting":
                resumed = self.call("record", **self.event(resumed, "resume"))
        self.assertEqual(self.call("record", **self.event(resumed))["state"], "validated")

    def test_lost_publication_still_holds_repository_after_deadline(self):
        self.live()
        n = self.reach("delivering")
        self.assertEqual(self.call("next")["next"]["action"], "reconcile")
        self.now.return_value += 120
        stopped = self.call("next")
        self.assertTrue(stopped["recovery_required"])
        self.assertEqual(stopped["operation_id"], n["operation_id"])
        other = dict(self.manifest, task="other", scope=["other"])
        other["manifest_revision"] = plan_revision(other)
        with self.assertRaisesRegex(ValueError, "scope held"):
            self.call("start", validate(other))

    def test_unknown_benefit_can_close_without_publication_recovery(self):
        self.live()
        n = self.call("record", **self.event(self.reach("delivered"), "stop"))
        self.assertFalse(n["recovery_required"])
        self.assertEqual(n["state"], "stopped")
        self.assertNotIn("delivered", n["verified"])


if __name__ == "__main__":
    unittest.main()
