"""Exercise the same collision and controls as the journal, optionally in a real kernel."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

import test_integration_smoke as smoke

sys.path.insert(0, str(smoke.HERE / "scripts"))
import contracts as c
import flow


class Trial(unittest.TestCase):
    setUp = smoke.CliTest.setUp
    call = smoke.CliTest.call
    prepare = smoke.CliTest.prepare

    def save(self, name, obj):
        path = self.tmp / (name + ".json")
        path.write_text(json.dumps(obj))
        return path

    def anchor(self):
        m = self.prepare()
        run = c.envelope("flow-run", owner="worker", manifest=m, run_id="trial", started_at=int(time.time()))
        path = self.save("run", run)
        spec = self.call("flow", "--input", path)
        self.assertEqual(spec, flow.definition(run, path))
        return run, spec

    def test_shadow_and_boundaries(self):
        report = self.call("assess")
        shadow = self.call("shadow", data=report)
        self.assertEqual(len(shadow["nodes"]), 12)
        for node in shadow["nodes"].values():
            self.assertEqual(node["verify"], ["/usr/bin/false"])
            self.assertEqual(node["class"], "work")
        run, spec = self.anchor()
        self.assertTrue(spec["receipt_stdin"])
        self.assertFalse(self.db.exists())
        self.assertNotIn("delivery", str(spec))
        with patch.object(flow.time, "time", return_value=run["started_at"] + 900):
            with self.assertRaisesRegex(ValueError, "outside"):
                flow.check_run(run)
        run["manifest"].update(effects=c.LIVE, forbidden=["weaken-protections"])
        run["manifest"]["manifest_revision"] = c.plan_revision(run["manifest"])
        self.call("flow", "--input", self.save("run", run), exit=2)

    def kernel(self, *args, ok=True):
        p = subprocess.run(["maestro", "--workspace", str(self.tmp), "flow", *args, "--json"],
                           text=True, capture_output=True, timeout=30)
        result = json.loads(p.stdout)
        self.assertEqual(result["ok"], ok, p.stderr + str(result.get("stderr", "")))
        return result

    def test_receipt_chain(self):
        self.exercise(False)

    @unittest.skipUnless(os.getenv("AE_TEST_MAESTRO") == "1", "requires a verified Maestro session")
    def test_native_kernel(self):
        self.exercise(True)

    def exercise(self, native):
        run, spec = self.anchor()
        m, pin = run["manifest"], c.digest(run)
        if native:
            (self.tmp / ".broomva").mkdir()
            path = self.save("definition", spec)
            start = self.kernel("start", "--definition", str(path))
            instance = ["--instance", start["instance"]]
        previous, parent = {}, None
        self.assertFalse(smoke.replay(self.workflow))
        for step in flow.TRIAL:
            packet = c.envelope("milestone", run=pin, step=step, predecessor=c.digest(parent),
                                evidence=["fixture:" + step])
            if native:
                claim = self.kernel("claim", *instance, "--node-id", step)
                self.assertEqual(set(claim["inputs"]), set(previous))
            if step == "implementing":
                self.assertEqual(parent["operation_id"], flow.operation(run))
                self.workflow["concurrency"]["group"] = smoke.PR_GROUP
                self.path.write_text(json.dumps(self.workflow))
                packet["new_candidate"] = hashlib.sha256(self.path.read_bytes()).hexdigest()
            if step == "verifying":
                self.assertTrue(smoke.replay(json.loads(self.path.read_text())))
                self.workflow["concurrency"]["group"] = "constant"
                self.assertFalse(smoke.replay(self.workflow))
                now = int(time.time())
                receipt = c.envelope("receipt", id="test", issuer="oracle", actor=run["owner"],
                                     stage=step, checked_at=now, expires_at=now+60,
                                     operation_id=parent["operation_id"], candidate=parent["candidate"],
                                     checks={k: c.STAGE[step] for k in m["claims"]},
                                     **{k: m[k] for k in ("task", "manifest_revision", "target", "contract", "scope")})
                packet["proof"] = dict(receipt="test", operation_id=parent["operation_id"])
                packet["receipt_sha256"] = hashlib.sha256(self.save("receipt", receipt).read_bytes()).hexdigest()
                self.save(step, packet)
                other = self.save("receipt", dict(receipt, issuer="worker"))
                with self.assertRaisesRegex(c.VerificationError, "receipt pin mismatch"):
                    flow.milestone(self.tmp, pin, step, previous)
                self.save(step, dict(packet, receipt_sha256=hashlib.sha256(other.read_bytes()).hexdigest()))
                with self.assertRaisesRegex(c.VerificationError, "issuer is not independent"):
                    flow.milestone(self.tmp, pin, step, previous)
                self.save("receipt", receipt)
            if step in ("diagnosed", "planned", "ready", "implementing"):
                changes = [("candidate", "c" * 40, "candidate changed before edit")]
                if step != "implementing":
                    changes.append(("operation_id", "early", "unexpected operation"))
                for field, value, reason in changes:
                    altered = dict(parent, **{field: value})
                    self.save(step, dict(packet, predecessor=c.digest(altered)))
                    with self.assertRaisesRegex(ValueError, reason):
                        flow.milestone(self.tmp, pin, step, {next(iter(previous)): {"outputs": altered}})
            self.save(step, dict(packet, predecessor="wrong"))
            with self.assertRaisesRegex(ValueError, "predecessor"):
                flow.milestone(self.tmp, pin, step, previous)
            self.save(step, packet)
            with self.assertRaisesRegex(ValueError, "run changed"):
                flow.milestone(self.tmp, "stale", step, previous)
            args = ["--previous", self.save("previous", parent)] if parent else []
            parent = self.call("milestone", "--input", self.tmp / "run.json", "--step", step, *args)
            self.assertEqual(parent, flow.milestone(self.tmp, pin, step, previous))
            body = {"inputs": {"nodes": previous}, "outputs": parent}
            with self.assertRaises(ValueError):
                flow.verify_node(self.tmp, pin, step, dict(body, outputs={}))
            flow.verify_node(self.tmp, pin, step, body)
            if native:
                args = ["complete", "--claim-token", claim["claim_token"], "--outputs"]
                if step == "verifying":
                    self.kernel(*args, "{}", ok=False)
                self.kernel(*args, json.dumps(parent))
                # Recover after a lost reply by reading kernel state in another process.
                status = self.kernel("status", *instance)["status"]
                self.assertEqual(status["nodes"][step]["state"], "done")
                self.assertEqual(status["ir_hash"], start["ir_hash"])
            previous = {step: {"outputs": parent}}
        self.assertEqual(parent["state"], "local_complete")
        self.assertFalse(self.db.exists())
        if native:
            spine = self.kernel("spine", *instance)
            self.assertTrue(all(step in json.dumps(spine) for step in flow.TRIAL))
