"""Exercise the installed command and a disposable host across real process restarts."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parents[1]
SCHEMA = "agentic-engineering/1"
PR_GROUP = "${{ github.workflow }}-pr-${{ github.event.pull_request.number }}"


def replay(workflow):
    """Small independent oracle for this fixture's two placeholders, never a CI emulator."""
    config = workflow["concurrency"]
    events = [("A", 1), ("B", 1), ("A", 2), (None, 3), (None, 4)]
    groups = {}
    for pr, run in events:
        if pr is None:
            # Pushes never enter the PR-only workflow. Its separate push suite must survive.
            if "push" in workflow["on"]:
                return False
            continue
        key = config["group"].replace("${{ github.workflow }}", workflow["name"])
        key = key.replace("${{ github.event.pull_request.number }}", pr)
        if not config["cancel-in-progress"]:
            key += str(run)
        groups[key] = (pr, run)
    return set(groups.values()) == {("B", 1), ("A", 2)}


class CliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "demo"
        self.path = self.root / ".github/workflows/ci.yml"
        self.path.parent.mkdir(parents=True)
        self.workflow = {"name": "checks", "on": ["pull_request"],
                         "concurrency": {"group": "constant", "cancel-in-progress": True},
                         "jobs": {"test": {"runs-on": "ubuntu-latest", "steps": [{"run": "test -f ok"}]}}}
        self.path.write_text(json.dumps(self.workflow))
        self.plan = self.tmp / "plan.json"
        self.db = self.tmp / "arc.db"

    def call(self, *args, data=None, exit=0, pin=None, results_pin=None):
        argv = [sys.executable, "-I", "-B", str(HERE / "scripts/ae.py"), *map(str, args)]
        env = os.environ.copy()
        env.pop("AE_RECEIPT_SHA256", None)
        env.pop("AE_RESULTS_SHA256", None)
        if results_pin:
            env["AE_RESULTS_SHA256"] = results_pin
        if pin:
            env["AE_RECEIPT_SHA256"] = pin
        if data is not None:
            argv.extend(["--input", "-"])
            if not isinstance(data, str):
                data = json.dumps(data)
        p = subprocess.run(argv, text=True, input=data, capture_output=True, env=env, cwd=self.root)
        self.assertEqual(p.returncode, exit, p.stderr)
        out = json.loads(p.stdout)
        if exit:
            self.assertEqual(out["kind"], "error")
        return out

    def prepare(self):
        inv = self.call("collect")
        report = self.call("assess", data=inv)
        work = self.call("plan", data=report)["work"]
        self.assertEqual(len(work), 12)
        self.assertEqual(work[0]["id"], "demo/07")
        self.assertEqual(work[0]["decision"], "investigate")
        m = self.call("plan", "--select", "demo/07", "--manifest-only", data=report)
        self.assertEqual(m, work[0]["manifest"])
        self.assertFalse(self.db.exists())
        self.plan.write_text(json.dumps(m))
        return m

    def test_host_arc(self):
        self.assertFalse(replay(self.workflow))
        m = self.prepare()
        self.assertEqual(self.call("validate", data=m), m)
        self.assertEqual(self.call("statement", data=m)["checkable"], 1)
        now = int(time.time())
        run = dict(schema=SCHEMA, kind="flow-run", owner="worker", manifest=m,
                   run_id="independent-replay", started_at=now)
        path = self.tmp / "run.json"
        path.write_text(json.dumps(run))
        spec = self.call("flow", "--input", path)
        self.assertEqual(spec["nodes"]["reserve_edit"]["class"], "effect")
        self.assertEqual(m["scope"], [".github/workflows/ci.yml"])
        self.workflow["concurrency"]["group"] = PR_GROUP
        self.path.write_text(json.dumps(self.workflow))
        self.assertTrue(replay(self.workflow))
        self.assertIsNone(self.call("collect")["repos"][0]["signals"]["07"]["gap"])
        candidate = hashlib.sha256(self.path.read_bytes()).hexdigest()
        op = "host-edit"
        roles = {"base": m["target"]["base"], "candidate": candidate,
                 "neighbor": candidate, "mutant": "e"*64}
        runs = {c: {role: dict(id=role+"-"+c, revision=rev, skipped=0, errors=0,
                               failed=[c] if role in ("base", "mutant") else [],
                               passed=[c] if role in ("candidate", "neighbor") else [])
                    for role, rev in roles.items()} for c in m["claims"]}
        report = dict(schema=SCHEMA, kind="replay", issuer="test-oracle", actor="worker",
                      manifest_revision=m["manifest_revision"], operation_id=op,
                      candidate=candidate, checked_at=now, expires_at=now+60, runs=runs)
        source = self.tmp / "results.json"
        def save():
            source.write_text(json.dumps(report))
            return hashlib.sha256(source.read_bytes()).hexdigest()
        issue = ["issue", "--manifest", self.plan, "--input", source]
        approved = save()
        self.call(*issue, exit=3)
        self.call(*issue, results_pin="0"*64, exit=3)
        control = runs[m["claims"][0]]["mutant"]
        for key, value in (("failed", []), ("failed", ["wrong"]), ("revision", candidate),
                           ("revision", m["target"]["base"]),
                           ("errors", 1), ("skipped", 1), ("id", "base-"+m["claims"][0])):
            original = control[key]
            control[key] = value
            self.call(*issue, results_pin=save(), exit=3)
            control[key] = original
        report["issuer"] = "WORKER"
        self.call(*issue, results_pin=save(), exit=3)
        report["issuer"] = "test-oracle"
        self.assertEqual(save(), approved)
        receipt = self.call(*issue, results_pin=approved)
        packet = self.tmp / "receipt.json"
        packet.write_text(json.dumps(receipt))
        pin = hashlib.sha256(packet.read_bytes()).hexdigest()
        check = dict(schema=SCHEMA, kind="verify", candidate=candidate, owner="worker", stage="verifying",
                     proof={"operation_id": op, "receipt": receipt["id"]})
        args = ["verify", "--manifest", self.plan, "--receipt", packet]
        self.call(*args, data=check, exit=3)
        self.call(*args, data=check, pin="0"*64, exit=3)
        self.assertEqual(self.call(*args, data=check, pin=pin)["pin"], pin)
        self.assertFalse(self.db.exists())

    def test_old_writer_commands_cannot_create_or_mutate_an_archive(self):
        self.db.write_bytes(b"archived")
        for op in ("start", "next", "record", "status"):
            self.call(op, "--store", self.db, data={}, exit=2)
        self.assertEqual(self.db.read_bytes(), b"archived")

    def test_failures_are_typed_and_never_start_a_task(self):
        for bad in ('{}', '[]', '{"kind":"manifest","kind":"manifest"}', '{"x":NaN}', '{'):
            self.call("validate", data=bad, exit=2)
        self.call("validate", "--input", self.tmp/"none", exit=4)
        m = self.prepare()
        for patch in (dict(kind="next_action"), dict(scope=["../outside"]), dict(unknown=1),
                      dict(effects=["shell"]), dict(objective="replanned"), dict(claims=[])):
            self.call("validate", data=dict(m, **patch), exit=2)
        self.call("assess", "--root", self.root, data=m, exit=2)
        self.assertFalse(self.db.exists())

    def test_cli_examples(self):
        measures = self.call("measure", "--input", HERE/"evals/measure-example.json")
        self.assertEqual(measures["capacity"]["mode"], "shadow")
        result = self.call("compare", "--input", HERE/"evals/compare-example.json")
        self.assertEqual(result["recommendation"], "retain_incumbent")
        self.call("compare", data=measures, exit=2)
