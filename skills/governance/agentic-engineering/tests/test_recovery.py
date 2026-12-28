"""Adversarial controls for the trusted host boundary. No forge or host credentials."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import contracts as c
import dispatch
import flow
import planning
from test_flow import inputs, receipt


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name).resolve()
        root = self.d / "demo"
        root.mkdir()
        (root / "package.json").write_text('{"scripts":{"test":"exit 0"}}')
        self.inv = planning.freeze([root])
        self.report = planning.assess(self.inv)
        self.m = planning.plan(self.report, "demo/05")["work"][0]["manifest"]
        self.m.update(effects=c.LIVE, forbidden=["weaken-protections"])
        self.m["manifest_revision"] = c.plan_revision(self.m)
        self.now = int(time.time())
        self.run = c.envelope("flow-run", manifest=self.m, owner="worker", run_id="trial",
                              started_at=self.now, observe_until=self.now+1800, destinations=["one", "two"])
        self.pin = c.digest(self.run)
        self.source = self.save("run", self.run)
        self.sent = []
        self.step = "implementing"
        self.parent = dict(state=self.step, candidate=self.m["target"]["base"],
                           operation_id=dispatch.operation(self.run, self.step),
                           valid_until=self.now+60, checked_at=self.now, packet="b"*64)
        self.bind()

    def save(self, name, value):
        path = self.d / (name + ".json")
        path.write_text(json.dumps(value))
        return path

    def bind(self):
        predecessor, effect = dispatch.EFFECTS[self.step]
        self.previous = {predecessor: {"outputs": self.parent}, effect: {"outputs": {}}}
        self.current = dict(owner="worker", target=self.m["target"], candidate=self.parent["candidate"],
                            inputs=inputs(self.previous), parent=self.parent, granted=True,
                            lease_until=self.now+120, other_writers=[])
        flow.reserve(self.d, self.pin, self.step, "reserve")

    def dispatch(self, send=None, **changes):
        return dispatch.perform(self.d, self.pin, self.step, lambda *_: nullcontext(dict(self.current, **changes)),
                                send or self.sent.append, lambda op: ("lookup", op))

    def publish(self):
        self.step = "delivering"
        self.parent = dict(self.parent, state=self.step, candidate="c"*64,
                           operation_id=dispatch.operation(self.run, self.step))
        self.bind()

    def test_inert_projection(self):
        graph = flow.shadow(planning.plan(self.report))
        self.assertEqual(len(graph["nodes"]), 12)
        for node in graph["nodes"].values():
            self.assertEqual(node["verify"], ["/usr/bin/false"])
            self.assertEqual(node["class"], "work")

    def test_strict_live_and_sandbox_admission(self):
        for extra in (dict(destinations=[]), dict(destinations=["a", "a"]),
                      dict(observe_until=self.now), dict(owner=""), dict(started_at=self.now+30),
                      dict(run_id="unsafe/path"), dict(command="update")):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                flow.definition(dict(self.run, **extra), self.source)
        with self.assertRaises(ValueError):
            flow.definition({k:v for k,v in self.run.items() if k != "destinations"}, self.source)
        with self.assertRaises(ValueError):
            flow.reserve(self.d, self.pin, "discovered", "reserve")

    def test_lost_start_requires_unique_readable_match(self):
        item = dict(flow="test@1", ir_hash="pin", instance="original")
        for rows, unread in (([], []), ([item, item], []), ([item], ["unread"]), ([dict(item, ir_hash="wrong")], [])):
            with self.assertRaises(ValueError):
                flow.recover(dict(ok=True, open=dict(unread=unread, instances=rows)), "test", "pin")

    def test_conflicting_scope_and_unresolved_publication(self):
        other = deepcopy(self.m)
        other.update(task="other", scope=["another"])
        other["manifest_revision"] = c.plan_revision(other)
        for writers in (None, [self.m], [other]):
            with self.assertRaisesRegex(ValueError, "writers"):
                self.dispatch(other_writers=writers)
        other.update(effects=c.SANDBOX, forbidden=["weaken-protections", "publish"],
                     scope=[self.m["scope"][0].upper() + "/child"])
        other["manifest_revision"] = c.plan_revision(other)
        with self.assertRaisesRegex(ValueError, "writers"):
            self.dispatch(other_writers=[other])
        other.update(scope=["other"])
        other["manifest_revision"] = c.plan_revision(other)
        self.dispatch(other_writers=[other])
        self.assertEqual(self.sent, [self.parent["operation_id"]])

    def test_stale_policy_owner_base_head_or_lease_blocks_unissued_publication(self):
        self.publish()
        for change in (dict(owner="new"), dict(candidate="d"*64), dict(granted=False),
                       dict(target=dict(self.m["target"], policy="d"*40)),
                       dict(target=dict(self.m["target"], base="d"*40)), dict(lease_until=self.now),
                       dict(inputs={}), dict(inputs={**self.current["inputs"], "reserve_publication": "wrong"}),
                       dict(parent=dict(self.parent, valid_until=self.now+600))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.dispatch(**change)
        self.assertEqual(self.sent, [])
        self.dispatch()
        self.assertEqual(len(self.sent), 1)

    def test_approval_expires_before_publication(self):
        self.publish()
        with patch.object(time, "time", return_value=self.now+61), self.assertRaisesRegex(ValueError, "expired"):
            self.dispatch()
        self.assertFalse(self.sent)

    def test_crash_between_reservation_and_send_stays_uncertain(self):
        with patch.object(time, "time", side_effect=[self.now, self.now+121]), self.assertRaisesRegex(ValueError, "expired"):
            self.dispatch()
        self.assertEqual(self.dispatch()[0], "lookup")
        self.assertFalse(self.sent)

    def test_worker_death_during_edit_does_not_repeat_write(self):
        # The child exits without flushing Python buffers or unwinding the fence.
        pid = os.fork()
        if pid == 0:
            try:
                self.dispatch(send=lambda op: os._exit(17))
            finally:
                os._exit(1)
        self.assertEqual(os.waitpid(pid, 0)[1], 17 << 8)
        self.assertEqual(self.dispatch(owner="next"), ("lookup", self.parent["operation_id"]))
        self.assertFalse(self.sent)

    def test_competing_workers_cannot_issue_twice(self):
        # Also exercise exclusive creation with a deliberately non-locking test fence.
        def compete(_):
            try:
                return self.dispatch()
            except ValueError as exc:
                self.assertIn(str(exc), ("missing or oversized input", "unmatched dispatch"))
                return "uncertain"
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(compete, range(12)))
        self.assertEqual(self.sent, [self.parent["operation_id"]])

    def test_receipt_predating_dispatch_is_rejected(self):
        self.publish()
        with patch.object(time, "time", return_value=self.now+15):
            self.dispatch()
            with self.assertRaisesRegex(ValueError, "out-of-order"):
                self.prove("delivering", dict(checked_at=self.now+5))

    def test_lost_publication_after_deadline_allows_only_lookup(self):
        self.publish()
        self.dispatch()
        with patch.object(time, "time", return_value=self.now+999):
            self.assertEqual(self.dispatch(owner="other", granted=False)[0], "lookup")
        self.assertEqual(self.sent, [self.parent["operation_id"]])

    def test_reconciliation_never_recreates_missing_or_torn_request(self):
        with self.assertRaises(FileNotFoundError):
            flow.reserve(self.d, self.pin, "delivering", "reconcile")
        (self.d / "reserve_edit.request").write_bytes(b"partial")
        with self.assertRaises(ValueError):
            flow.reserve(self.d, self.pin, "implementing", "reconcile")
        with self.assertRaises(ValueError):
            self.dispatch()
        self.assertFalse(self.sent)

    def prove(self, step, changes=None, bad_pin=False):
        proof = receipt(self.run, self.parent, step)
        proof.update(changes or {})
        path = self.save(step + ".receipt", proof)
        packet = c.envelope("milestone", run=self.pin, step=step, predecessor=c.digest(self.parent),
                            evidence=["fixture"], proof=dict(operation_id=self.parent["operation_id"],
                                                           receipt=proof["id"]),
                            receipt_sha256="0"*64 if bad_pin else hashlib.sha256(path.read_bytes()).hexdigest())
        self.save(step, packet)
        return flow.milestone(self.d, self.pin, step, self.previous)

    def test_receipt_needs_independent_actor_scope_and_exact_bytes(self):
        self.publish()
        self.dispatch()
        for change in (dict(issuer="WORKER"), dict(actor="other"), dict(scope=["other"]),
                       dict(operation_id=dispatch.operation(self.run, "implementing")), dict(checks={}),
                       dict(checked_at=self.now-1), dict(expires_at=self.now)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.prove("delivering", change)
        with self.assertRaisesRegex(c.VerificationError, "pin mismatch"):
            self.prove("delivering", bad_pin=True)

    def test_review_requires_unexpired_local_replay(self):
        self.parent.update(state="reviewing", candidate="a"*64, valid_until=self.now)
        self.previous = {"verifying": {"outputs": self.parent}}
        with self.assertRaisesRegex(ValueError, "expired"):
            self.prove("reviewing")

    def test_delivery_requires_consumption_and_every_integrated_target(self):
        self.publish()
        with self.assertRaises(FileNotFoundError):
            self.prove("delivering")
        self.dispatch()
        for mapping in ({"one": "c"*64}, {"one": "c"*64, "two": "a"*64}, {}):
            with self.assertRaisesRegex(c.VerificationError, "partial"):
                self.prove("delivering", dict(destinations=mapping))

    def test_delayed_benefit_cannot_reopen_delivery(self):
        self.publish()
        self.dispatch()
        self.parent = self.prove("delivering")
        self.previous = {"delivering": {"outputs": self.parent}}
        self.assertEqual(self.parent["state"], "delivered")
        with patch.object(time, "time", return_value=self.now+1000):
            with self.assertRaises(c.VerificationError):
                self.prove("delivered", dict(checks={}))
            self.assertEqual(self.prove("delivered")["state"], "validated")
            with self.assertRaises(ValueError):
                flow.milestone(self.d, self.pin, "delivering", self.previous)
        with patch.object(time, "time", return_value=self.run["observe_until"]), self.assertRaises(ValueError):
            self.prove("delivered")
        self.assertEqual(len(self.sent), 1)

    def test_probe_binds_missing_and_positive_readings_without_edit(self):
        run = c.envelope("probe-run", inventory=self.inv, finding="demo/03", owner="host",
                         run_id="probe", started_at=self.now, deadline=self.now+60)
        pin = c.digest(run)
        graph = flow.definition(run, self.save("run", run))
        self.assertTrue(all(node["class"] == "work" for node in graph["nodes"].values()))
        parent = flow.milestone(self.d, pin, "question", {})
        previous = {"question": {"outputs": parent}}
        entry = dict(finding="demo/03", request=parent["request"], host="fixture", source="signals",
                     collected_at=self.now, expires_at=self.now+10, status="denied", records=[])
        def read(**edits):
            self.save("events", c.envelope("events", as_of=self.now, responses=[dict(entry, **edits)]))
            return flow.milestone(self.d, pin, "reading", previous)
        self.assertEqual(read()["status"], "denied")
        records = [dict(id="task", owner="a", contract="api")]
        self.assertEqual(read(status="ok", records=records)["status"], "sampled")
        for patch_ in (dict(request="a"*64), dict(expires_at=self.now), dict(finding="demo/02")):
            with self.assertRaises(ValueError):
                read(**patch_)
