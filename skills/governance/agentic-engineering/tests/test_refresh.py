"""Trusted cycle, adversarial responses and the portable file boundary."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from contracts import digest, envelope
import planning
import refresh


CONTROLS = dict(negative="broken", rejected=True, neighbor="healthy", accepted=True)


def reply(challenge, data, now=100):
    return dict(request=challenge["request"], status="ok", collected_at=now,
                expires_at=now+30, evidence=[digest(["log", data])], data=data)


class Cycle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "demo"
        self.root.mkdir()
        self.collect = lambda: planning.freeze([self.root])
        self.baseline = planning.assess(self.collect())
        self.sources = envelope("sources", bindings=[], budget=12)
        self.data, self.calls, self.readers = {}, [], {}
        self.now = 100
        self.bind("01", "bstack", dict(executed=2, failed=0, controls=CONTROLS))

    def bind(self, code, adapter, data):
        key = "demo/" + code
        row = next(f for f in self.baseline["findings"] if f["id"] == key)
        self.assertEqual(row["level"], "unknown")
        b = dict(finding=key, probe=row["probe"]["request"], adapter=adapter,
                 source="measure", host="test", path="tests/replay", context=digest("v1"), ttl=30)
        self.sources["bindings"].append(b)
        self.data[key] = data

        def read(challenge):
            self.calls.append(key)
            self.assertEqual(key, challenge["finding"])
            return reply(challenge, self.data[key], self.now)

        self.readers[key] = read
        return key

    def cycle(self, cache=None):
        return refresh.refresh(self.collect, self.sources, self.readers, cache, clock=lambda: self.now)

    def test_cache_renewal_does_not_reset_age_or_authorize_writes(self):
        result = self.cycle()
        self.assertEqual(result["next_expiry"], 130)
        self.now = 129
        cached = self.cycle(result["cache"])
        self.assertEqual(cached["cache"], result["cache"])
        self.assertEqual(cached["reads"], 0)
        self.now = 130
        renewed = self.cycle(cached["cache"])
        self.assertEqual(renewed["next_expiry"], 160)
        self.assertEqual(renewed["decisions"]["demo/01"]["cache"], "expired")
        self.assertEqual(self.calls, ["demo/01"] * 2)
        report = renewed["assessment"]
        observed = [r for r in report["findings"] if r["level"] == "M2"]
        self.assertEqual([(r["id"], r["confidence"]) for r in observed], [("demo/01", "reported")])
        self.assertFalse(any("manifest" in w for w in planning.plan(report)["work"]))
        self.assertEqual(self.baseline, planning.assess(self.collect()))

    def test_full_validation_before_reads_and_host_priority(self):
        key = self.bind("09", "environment", dict(platform="test", versions=["tool-2"], isolated=True,
                                                 adjusted=True, controls=CONTROLS))
        last = self.sources["bindings"][-1]
        for change in (dict(path="../outside"), dict(adapter="outcomes"), dict(ttl=True), dict(ttl=86401),
                       dict(probe="unbound"), dict(finding="demo/01"), dict(command="run")):
            self.sources["bindings"][-1] = dict(last, **change)
            with self.assertRaises(ValueError):
                self.cycle()
        self.assertFalse(self.calls)
        self.sources["bindings"][-1] = last
        self.sources["budget"] = 1
        first = self.cycle()
        self.assertEqual(first["decisions"][key]["status"], "budget")
        second = self.cycle(first["cache"])
        self.assertEqual(second["decisions"][key]["status"], "verified")
        self.assertEqual(self.calls, ["demo/01", key])

    def test_binding_changes_and_moved_checkout(self):
        cache = self.cycle()["cache"]
        b = self.sources["bindings"][0]
        for name in ("context", "source", "path", "host"):
            b[name] = digest(name)
            self.assertEqual(self.cycle(cache)["decisions"]["demo/01"]["cache"], "mismatch")
        (self.root / "package.json").write_text("{}")
        changed = self.cycle(cache)
        self.assertEqual(changed["reads"], 0)
        self.assertEqual(changed["decisions"]["demo/01"]["status"], "scope_changed")
        self.assertFalse(changed["cache"])

    def test_stale_host_answers_and_bad_controls_fail_closed(self):
        cached = self.cycle()["cache"]["demo/01"]
        for change, reason in [({"status": x}, x) for x in ("partial", "denied", "unsupported", "unavailable")] + [
                (dict(request=digest("other")), "mismatch"), (dict(evidence=[]), "invalid"),
                (dict(collected_at=101), "future"), (dict(expires_at=131), "invalid"),
                (dict(collected_at=80, expires_at=100), "expired"), (dict(level="M4"), "invalid"),
                (dict(data=dict(cached["data"], executed=False)), "invalid"),
                (dict(data=dict(cached["data"], failed=1)), "invalid"),
                (dict(data=dict(cached["data"], controls=dict(CONTROLS, rejected=False))), "invalid")]:
            self.readers["demo/01"] = lambda q: dict(cached, **change)
            result = self.cycle()
            self.assertEqual(result["assessment"], self.baseline)
            self.assertEqual(result["decisions"]["demo/01"]["status"], reason)
            self.assertFalse(result["cache"])

    def test_failure_and_expiry_during_another_read(self):
        def slow(_):
            self.now += 30
            raise PermissionError("private")

        key = self.bind("05", "bstack", {})
        self.readers[key] = slow
        result = self.cycle()
        self.assertEqual(result["decisions"]["demo/01"]["status"], "expired")
        self.assertEqual(result["decisions"][key]["status"], "denied")
        self.assertNotIn("private", str(result))
        self.assertEqual(result["assessment"], self.baseline)
        self.assertIsNone(result["next_expiry"])

    def test_changes_during_read_abort_the_cycle(self):
        for event in ("clock", "host", "repo"):
            def drift(q):
                entry = reply(q, self.data["demo/01"], self.now)
                if event == "clock":
                    self.now -= 1
                elif event == "host":
                    self.sources["budget"] -= 1
                else:
                    (self.root / "README.md").write_text("changed")
                return entry

            self.readers["demo/01"] = drift
            with self.assertRaises(ValueError, msg=event):
                self.cycle()

    def test_collision_history_and_missing_outcomes(self):
        claims = [dict(id="1", owner="one", contract="x"), dict(id="2", owner="two", contract="y")]
        key = self.bind("03", "maestro", dict(claims=claims, history=[dict(id="a", owner="one",
                                                                           event="recovered")],
                                                controls=CONTROLS))
        sample = dict(cutoff=50, eligible=3, retained=2, unknown=1, regressed=0, reverted=0,
                      adopted=2, supervision_seconds=3600, controls=CONTROLS)
        outcome = self.bind("12", "outcomes", sample)
        result = self.cycle()
        self.assertEqual(len(result["cache"]), 3)
        self.assertIn("sample = unknown", str(result["assessment"]))
        claims[1]["contract"] = "x"
        sample["unknown"] = 0
        result = self.cycle()
        for k in (key, outcome):
            self.assertEqual(result["decisions"][k]["status"], "invalid")
        sample.update(reverted=1)
        self.assertIn("sample = 2.", str(self.cycle()["assessment"]))
        sample.update(supervision_seconds=None)
        self.assertIn("sample = unknown", str(self.cycle()["assessment"]))

    def test_integration_never_fills_missing_job_identities(self):
        base = self.baseline["revisions"]["demo"]
        sha = digest("candidate")
        jobs = [dict(name=k, status="success", tested=v) for k, v in (("one", sha), ("two", None))]
        data = dict(head=digest("head"), base=digest("parent"), candidate=sha, landed=base,
                    parents=[digest("parent"), digest("head")], landed_tree=digest("tree"),
                    tested_tree=digest("tree"), required=["one", "two"], jobs=jobs)
        key = self.bind("08", "github", data)
        self.assertIn("1 of 2 required jobs bound", str(self.cycle()["assessment"]))
        for bad in (dict(parents=data["parents"][::-1]), dict(landed=digest("other")),
                    dict(tested_tree=digest("wrong")), dict(jobs=jobs[:1]), dict(required=["one"]),
                    dict(jobs=[jobs[0], dict(jobs[1], tested=digest("other"))]),
                    dict(jobs=[dict(jobs[0], tested=None), jobs[1]])):
            self.data[key] = dict(data, **bad)
            self.assertEqual(self.cycle()["decisions"][key]["status"], "invalid")

    def test_receipts_bind_provider_attempt_and_commit_graph(self):
        base, head, tree = map(digest, ("parent", "head", "tree"))
        sha = digest("merge")
        jobs = [dict(name="Check " + key, job=key, status="success", attempt=attempt)
                for key, attempt in (("build", 1), ("test", 2))]
        receipts = [dict(repository="demo/project", event="pull_request", run="42", job=j["job"],
                         attempt=j["attempt"], candidate=sha, tree=tree, parents=[base, head]) for j in jobs]
        data = dict(repository="demo/project", run="42", head=head, base=base, candidate=sha,
                    parents=[base, head], landed=self.baseline["revisions"]["demo"],
                    tested_tree=tree, landed_tree=tree, required=[j["name"] for j in jobs],
                    jobs=jobs, receipts=receipts)
        key = self.bind("08", "github", data)
        self.assertIn("2 of 2 required jobs bound", str(self.cycle()["assessment"]))
        self.data[key] = dict(data, receipts=receipts[:1])
        self.assertIn("1 of 2 required jobs bound", str(self.cycle()["assessment"]))
        for change in (dict(job="build"), dict(job="undeclared"), dict(attempt=1),
                       dict(run="41"), dict(candidate=head), dict(tree=head), dict(event="push"),
                       dict(repository="other/project"), dict(parents=[head, base])):
            self.data[key] = dict(data, receipts=[receipts[0], dict(receipts[1], **change)])
            self.assertEqual(self.cycle()["decisions"][key]["status"], "invalid", change)
        self.data[key] = dict(data, jobs=[jobs[0], dict(jobs[1], status="failure")])
        self.assertEqual(self.cycle()["decisions"][key]["status"], "invalid")

    def test_review_and_release_evidence(self):
        head = self.baseline["revisions"]["demo"]
        review = self.bind("06", "github", dict(head=head, reviewed=head, controls=CONTROLS))
        promotions = [dict(id=str(i), destination="test", generation=i, published_at=i) for i in (1, 2)]
        releases = self.bind("10", "github", dict(releases=promotions, controls=CONTROLS))
        self.assertEqual(len(self.cycle()["cache"]), 3)
        self.data[review]["reviewed"] = digest("past")
        promotions[0]["generation"] = 3
        for k in (review, releases):
            self.assertEqual(self.cycle()["decisions"][k]["status"], "invalid")

    def test_requests_share_a_budget_with_direct_reads(self):
        self.bind("05", "bstack", {})
        self.sources["budget"] = 1
        del self.readers["demo/01"]
        export = self.cycle()
        self.assertEqual([r["finding"] for r in export["requests"]], ["demo/01"])
        self.assertEqual(export["reads"], 0)
        self.assertEqual(export["decisions"]["demo/05"]["status"], "budget")
        self.sources["budget"] = 0
        self.assertEqual(self.cycle()["requests"], [])

    def test_pinned_reader_checks_actual_proof_bytes_when_acquiring(self):
        response = self.cycle()["cache"]["demo/01"]
        log, receipt = self.root.parent / "log", self.root.parent / "response"
        log.write_bytes(b"two checks")
        response["evidence"] = [hashlib.sha256(log.read_bytes()).hexdigest()]
        receipt.write_text(json.dumps(response))
        pin = hashlib.sha256(receipt.read_bytes()).hexdigest()
        self.readers["demo/01"] = refresh.receipt_reader(receipt, pin, [log])
        self.assertEqual(self.cycle()["cache"]["demo/01"], response)
        log.write_bytes(b"changed")
        self.assertFalse(self.cycle()["cache"])
        receipt.write_text("{}")
        self.assertFalse(self.cycle()["cache"])

    def test_cli_pin_and_plan_interop(self):
        self.now = int(time.time())
        packet = self.root.parent / "inbox"
        packet.write_text(json.dumps(envelope("refresh-input", sources=self.sources, cache={},
                                              readings=self.cycle()["cache"])))
        cmd = [sys.executable, "-I", "-B", str(ROOT / "scripts/ae.py"), "refresh", "--packet",
               str(packet), "--root", str(self.root), "--assessment-only"]
        pin = hashlib.sha256(packet.read_bytes()).hexdigest()
        env = dict(os.environ, AE_REFRESH_SHA256=pin)
        result = json.loads(subprocess.check_output(cmd, env=env))
        self.assertTrue(planning.plan(result)["work"])
        self.assertTrue(any(f["level"] == "M2" for f in result["findings"]))
        packet.write_bytes(packet.read_bytes() + b" ")
        failure = subprocess.run(cmd, capture_output=True, env=env)
        self.assertEqual(failure.returncode, 2)
        self.assertEqual(json.loads(failure.stdout)["reason"], "invalid")
