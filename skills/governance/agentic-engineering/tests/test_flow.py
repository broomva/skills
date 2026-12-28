"""Real and offline executions share the same candidate, evidence and fault controls."""

import hashlib
import json
import os
import re
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
import subprocess
import sys
import time
import unittest

import test_integration_smoke as smoke

sys.path.insert(0, str(smoke.HERE / "scripts"))
import bootstrap
import contracts as c
import dispatch
import flow
import planning

native = unittest.skipUnless(os.getenv("AE_TEST_MAESTRO") == "1", "requires a verified Maestro session")


def inputs(previous):
    return {name: "sha256:" + c.digest(dict(outputs=data["outputs"], value=None))
            for name, data in previous.items()}


def receipt(run, parent, stage):
    m = run["manifest"]
    now = int(time.time())
    result = c.envelope("receipt", id="proof-" + stage, issuer="oracle", actor=run["owner"],
                        stage=stage, checked_at=now, expires_at=now+120,
                        operation_id=parent["operation_id"], candidate=parent["candidate"],
                        checks={k: c.STAGE[stage] for k in m["claims"]},
                        **{k: m[k] for k in ("task", "manifest_revision", "target", "contract", "scope")})
    if stage in flow.DELIVERY:
        result["destinations"] = dict.fromkeys(run["destinations"], parent["candidate"])
    return result


class Trial(unittest.TestCase):
    setUp = smoke.CliTest.setUp
    call = smoke.CliTest.call
    prepare = smoke.CliTest.prepare

    def save(self, name, obj):
        path = self.tmp / (name + ".json")
        path.write_text(json.dumps(obj))
        return path

    def kernel(self, *args, ok=True):
        p = subprocess.run(["maestro", "--workspace", str(self.tmp), "flow", *args, "--json"],
                           text=True, capture_output=True, timeout=30)
        result = json.loads(p.stdout)
        self.assertEqual(result["ok"], ok, p.stderr + str(result.get("stderr", "")) + str(result.get("reason", "")))
        return result

    def test_sandbox(self):
        self.exercise(False)

    def test_delivery(self):
        self.exercise(False, live=True)

    @native
    def test_native_kernel(self):
        self.exercise(True)

    @native
    def test_native_delivery(self):
        self.exercise(True, live=True)

    @native
    def test_native_bootstrap(self):
        self.exercise(True, fresh=True)

    def exercise(self, real, live=False, fresh=False):
        now = int(time.time())
        extra = {}
        if live:
            inv = planning.freeze([self.root])
            fact = dict(repo="demo", fingerprint=inv["repos"][0]["fingerprint"], capability="07",
                        host="fixture", path=".github/workflows/ci.yml", level="M3", disposition="repair",
                        evidence=["replay"], observation="Two independent requests collide.",
                        source="fixture", collected_at=now, expires_at=now+900)
            report = planning.assess(inv, c.envelope("facts", as_of=now, records=[fact]))
            m = planning.plan(report, "demo/07", live=True)["work"][0]["manifest"]
            extra = dict(destinations=["primary", "replica"], observe_until=now+3600)
        elif fresh:
            project = self.tmp.resolve() / "new"
            project.mkdir()
            bundle = bootstrap.bootstrap(project, dict(profile="cli", owner="tools", consumer="user",
                                         outcome="Double a number", github=False, parallel=False,
                                         no_release=False, bstack=False))
            proposal = self.save("proposal", bundle)
            m = bundle["manifest"]
        else:
            m = self.prepare()
        run = c.envelope("flow-run", owner="worker", manifest=m, run_id="trial", started_at=now, **extra)
        pin = c.digest(run)
        source = self.save("run", run)
        spec = self.call("flow", "--input", source)
        self.assertEqual(spec, flow.definition(run, source))
        self.assertTrue(spec["receipt_stdin"])
        self.assertEqual("reserve_publication" in spec["nodes"], live)
        if real:
            (self.tmp / ".broomva").mkdir()
            path = self.save("definition", spec)
            driver = self.kernel("driver-skill", "--definition", str(path))
            compiled = re.search(r"sha256:[0-9a-f]{64}", driver["skill"]).group()
            start = self.kernel("start", "--definition", str(path))
            # Ignore the start response's instance. Resolve it from the host inventory.
            recovered = flow.recover(self.kernel("open"), spec["flow"], compiled)
            self.assertEqual(recovered, start["instance"])
            instance = ["--instance", recovered]
        previous, parent = {}, None
        sent = []
        self.assertFalse(smoke.replay(self.workflow))
        steps = flow.check_run(run)
        for step in steps:
            if step in dispatch.EFFECTS:
                effect = dispatch.EFFECTS[step][1]
                if real:
                    claim = self.kernel("claim", *instance, "--node-id", effect)
                    self.kernel("complete", "--claim-token", claim["claim_token"], "--outputs", "{}")
                else:
                    flow.reserve(self.tmp, pin, step, "reserve")
                flow.reserve(self.tmp, pin, step, "reconcile")
                previous[effect] = {"outputs": {}}
            if real:
                claim = self.kernel("claim", *instance, "--node-id", step)
                self.assertEqual(claim["inputs"], inputs(previous))
                if step == "implementing":
                    self.kernel("claim", *instance, "--node-id", step, ok=False)
            packet = c.envelope("milestone", run=pin, step=step, predecessor=c.digest(parent),
                                evidence=["fixture:" + step])
            if step in dispatch.EFFECTS:
                expiry = now + 900
                if real:
                    beat = self.kernel("heartbeat", "--claim-token", claim["claim_token"])
                    expiry = int(datetime.fromisoformat(beat["lease_until"].split(".")[0].rstrip("Z")
                                                        + "+00:00").timestamp())

                def fence(*_):
                    return nullcontext(dict(owner="worker", target=m["target"], candidate=parent["candidate"],
                                            parent=parent, inputs=claim["inputs"] if real else inputs(previous),
                                            granted=True, other_writers=[], lease_until=expiry))

                def send(op):
                    sent.append(op)
                    if step == "implementing":
                        if fresh:
                            bootstrap.scaffold(project, proposal, bootstrap.fingerprint(proposal.read_bytes()))
                        else:
                            self.workflow["concurrency"]["group"] = smoke.PR_GROUP
                            self.path.write_text(json.dumps(self.workflow))
                    else:
                        for destination in run["destinations"]:
                            with (self.tmp / destination).open("x") as out:
                                out.write(parent["candidate"])
                    raise TimeoutError("response lost")

                args = self.tmp, pin, step, fence, send, lambda op: sent.count(op)
                with self.assertRaises(TimeoutError):
                    dispatch.perform(*args)
                self.assertEqual(dispatch.perform(*args), 1)
                if step == "implementing":
                    if fresh:
                        tree = {k: (project/k).read_text() for k in bundle["files"]}
                        self.assertEqual(tree, bundle["files"])
                        check = subprocess.run([sys.executable, "-I", "-B", "scripts/verify.py"],
                                               cwd=project, text=True, capture_output=True)
                        self.assertEqual(check.returncode, 1)
                        self.assertIn("failures=2", check.stderr)
                        packet["new_candidate"] = c.digest(tree)
                    else:
                        packet["new_candidate"] = hashlib.sha256(self.path.read_bytes()).hexdigest()
                else:
                    for destination in run["destinations"]:
                        self.assertEqual((self.tmp / destination).read_text(), parent["candidate"])
            if step in c.STAGE:
                if step == "verifying" and not fresh:
                    self.assertTrue(smoke.replay(json.loads(self.path.read_text())))
                    self.workflow["concurrency"]["group"] = "constant"
                    self.assertFalse(smoke.replay(self.workflow))
                proof = receipt(run, parent, step)
                packet["proof"] = dict(receipt=proof["id"], operation_id=parent["operation_id"])
                path = self.save(step + ".receipt", proof)
                packet["receipt_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            self.save(step, dict(packet, predecessor="wrong"))
            with self.assertRaisesRegex(ValueError, "predecessor"):
                flow.milestone(self.tmp, pin, step, previous)
            self.save(step, packet)
            with self.assertRaisesRegex(ValueError, "run changed"):
                flow.milestone(self.tmp, "stale", step, previous)
            args = ["--previous", self.save("previous", parent)] if parent else []
            parent = self.call("milestone", "--input", source, "--step", step, *args)
            self.assertEqual(parent, flow.milestone(self.tmp, pin, step, previous))
            body = {"inputs": {"nodes": previous}, "outputs": parent}
            with self.assertRaises(ValueError):
                flow.verify_node(self.tmp, pin, step, dict(body, outputs={}))
            flow.verify_node(self.tmp, pin, step, body)
            if real:
                args = ["complete", "--claim-token", claim["claim_token"], "--outputs"]
                if step == "verifying":
                    self.kernel(*args, "{}", ok=False)
                self.kernel(*args, json.dumps(parent))
                status = self.kernel("status", *instance)["status"]
                self.assertEqual(status["nodes"][step]["state"], "done")
                self.assertEqual(status["ir_hash"], start["ir_hash"])
            previous = {step: {"outputs": parent}}
        self.assertEqual(parent["state"], "validated" if live else "local_complete")
        self.assertEqual(len(set(sent)), 2 if live else 1)
        self.assertFalse(self.db.exists())
        if real:
            self.assertTrue(status["terminal"])
            spine = self.kernel("spine", *instance)
            self.assertTrue(all(step in json.dumps(spine) for step in spec["nodes"]))
