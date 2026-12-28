"""Greenfield proposals, isolated writes and the return to ordinary assessment."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "scripts"))
import bootstrap as b
import contracts
import flow
import planning
import runtime

INTENT = dict(profile="cli", owner="tools", consumer="shell user", outcome="Double a number",
              github=False, parallel=False, no_release=False, bstack=False)


class Bootstrap(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root = self.tmp / "sample"
        self.root.mkdir()
        self.packet = self.tmp / "proposal.json"

    def plan(self, **kwargs):
        return b.bootstrap(self.root, {**INTENT, **kwargs})

    def save(self, plan):
        data = json.dumps(plan).encode()
        self.packet.write_bytes(data)
        return b.fingerprint(data)

    def create(self, plan):
        return b.scaffold(self.root, self.packet, self.save(plan))

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
             "-c", "user.name=Fixture", "-c", "user.email=worker@example.org", *args],
            cwd=self.root, text=True).strip()

    def test_discovery_is_read_only_and_does_not_reclassify_unknowns(self):
        needs = self.plan(profile=None, owner=None, consumer=None, outcome=None)
        self.assertEqual(needs["decision"], "needs-intent")
        self.assertEqual(len(needs["profiles"]), 8)
        self.assertEqual(len(needs["missing"]), 4)
        self.assertNotIn("manifest", needs)
        plan = self.plan()
        self.assertEqual(plan, self.plan())
        self.assertFalse(list(self.root.iterdir()))
        ordinary = planning.plan(planning.assess(planning.freeze([self.root])))
        self.assertEqual(len(ordinary["work"]), 12)
        self.assertFalse(any("manifest" in row for row in ordinary["work"]))
        self.assertEqual(plan["baseline"]["concurrency"], "hold")
        self.assertIsNone(plan["baseline"]["supervision_seconds"])

    def test_unborn_and_metadata_only_git(self):
        self.git("init", "-q", "--template=")
        first = self.plan()
        self.assertEqual(len(first["manifest"]["target"]["base"]), 64)
        readme = self.root / "README.md"
        readme.write_bytes(b"# example\n")
        self.git("add", "README.md")
        self.git("commit", "-qm", "Initial commit")
        second = self.plan()
        self.assertEqual(second["manifest"]["target"]["base"], self.git("rev-parse", "HEAD"))
        with self.assertRaises(ValueError):
            self.create(first)
        self.create(second)
        self.assertEqual(readme.read_bytes(), b"# example\n")

    def test_profiles_share_recipes_and_select_different_boundaries(self):
        guides = set()
        for profile in b.PROFILES:
            plan = self.plan(profile=profile)
            choices = plan["capabilities"]
            self.assertEqual(len(choices), 12)
            self.assertEqual(set(choices), set(planning.BOOK))
            self.assertEqual(choices["05"]["state"], "required")
            self.assertEqual(choices["12"]["state"], "dormant")
            self.assertEqual(choices["10"]["state"], "dormant")
            self.assertEqual(choices["02"]["state"], "advisory")
            self.assertEqual(choices["03"]["state"] == "required", profile in b.SHARED)
            self.assertEqual(choices["11"]["state"] == "required", profile in {"service", "distributed", "web"})
            for code, item in choices.items():
                self.assertEqual(item["strategy"], planning.BOOK[code]["strategy"])
                self.assertTrue(item["first"] and item["trigger"] and item["acceptance"] and item["undo"])
            guides.add(plan["files"]["ARCHITECTURE.md"])
        self.assertEqual(len(guides), 8)
        chosen = self.plan(parallel=True, no_release=True, bstack=True)
        self.assertNotIn("AGENTS.md", chosen["files"])
        self.assertEqual(chosen["governance"], "bstack")
        self.assertEqual(chosen["capabilities"]["03"]["state"], "required")
        self.assertEqual(chosen["capabilities"]["10"]["state"], "inapplicable")

    def test_intent_never_becomes_executable(self):
        for override in (dict(profile="invented"), dict(owner="../owner"), dict(consumer=""),
                         dict(outcome="two\nlines"), dict(outcome="x"*241), dict(parallel=1)):
            with self.assertRaises(ValueError):
                self.plan(**override)
        injected = self.plan(github=True, outcome="<img src=x> | $(echo example)")
        for name, data in self.plan(github=True)["files"].items():
            if name != "ARCHITECTURE.md":
                self.assertEqual(data, injected["files"][name])
        self.assertNotIn("<img", injected["files"]["ARCHITECTURE.md"])

    def test_unrecognized_content_is_preserved_even_when_inventory_skips_it(self):
        for name in ("src", ".github", ".control", "tests", "scripts"):
            (self.root / name).mkdir()
            self.assertEqual(self.plan()["decision"], "assess-existing")
            (self.root / name).rmdir()
        (self.root / "app.py").write_text("raise AssertionError('never execute')\n")
        self.assertEqual(self.plan()["decision"], "assess-existing")
        self.assertNotIn("manifest", self.plan())

    def test_existing_customized_and_partial_projects(self):
        plan = self.plan()
        self.assertEqual(self.create(plan)["created"], plan["hashes"])
        self.assertEqual(self.plan()["decision"], "initialized")
        with self.assertRaises(ValueError):
            self.create(plan)
        path = self.root / "AGENTS.md"
        path.write_text("local rules")
        self.assertEqual(self.plan()["decision"], "assess-existing")
        with self.assertRaises(ValueError):
            self.create(plan)
        self.assertEqual(path.read_text(), "local rules")
        path.unlink()
        self.assertEqual(self.plan()["decision"], "assess-existing")

    def test_unsafe_roots_and_links(self):
        link = self.tmp / "alias"
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            b.bootstrap(link, INTENT)
        (self.root / "scripts").symlink_to(self.tmp, target_is_directory=True)
        self.assertEqual(self.plan()["decision"], "assess-existing")
        self.assertFalse((self.tmp / "verify.py").exists())

    def test_plan_pin_rederivation_and_root_identity(self):
        plan = self.plan()
        self.save(plan)
        with self.assertRaises(ValueError):
            b.scaffold(self.root, self.packet, None)
        other = self.tmp / "other" / "sample"
        other.mkdir(parents=True)
        with self.assertRaises(ValueError):
            b.scaffold(other, self.packet, self.save(plan))
        for key in ("../outside", "scripts/verify.py"):
            forged = self.plan()
            forged["files"][key] = "not the template"
            with self.assertRaises(ValueError):
                self.create(forged)
        self.assertFalse((self.tmp / "outside").exists())
        self.assertEqual(list(self.root.iterdir()), [])
        (self.root / "LICENSE").write_text("old")
        old = self.plan()
        (self.root / "LICENSE").write_text("new")
        with self.assertRaises(ValueError):
            self.create(old)
        self.assertFalse((self.root / "AGENTS.md").exists())

    def test_collision_during_creation_stops_without_clobber(self):
        plan = self.plan()
        real = os.mkdir

        def collide(name, mode, **kwargs):
            if name == "scripts":
                (self.root / name).symlink_to(self.tmp, target_is_directory=True)
            return real(name, mode, **kwargs)

        with patch.object(b.os, "mkdir", collide), self.assertRaises(FileExistsError):
            self.create(plan)
        self.assertFalse((self.tmp / "verify.py").exists())
        self.assertTrue((self.root / "scripts").is_symlink())
        self.assertEqual(self.plan()["decision"], "assess-existing")

    def test_manifest_and_portable_edit_reconcile(self):
        bundle = self.plan()
        manifest = contracts.validate(bundle["manifest"])
        self.assertEqual(sorted(bundle["files"]), manifest["scope"])
        self.assertIn("publish", manifest["forbidden"])
        self.assertEqual(manifest["effects"], contracts.SANDBOX)
        self.assertEqual(contracts.statement(manifest)["checkable"], 1)
        actor = dict(owner="worker", task=manifest["task"], manifest_revision=manifest["manifest_revision"],
                     expected_policy=manifest["target"]["policy"], base=manifest["target"]["base"])
        store = self.tmp / "journal.db"

        def step(op, **args):
            return runtime.run(op, store, manifest, contracts.envelope(op, **actor, **args), None)

        step("start", lease_seconds=120, event_id="start")
        for i in range(4):
            action = step("next")
            fence = {k: action[k] for k in ("event_seq", "lease_generation", "operation_id", "candidate")}
            step("record", **fence, outcome="pass", event_id="pass-"+str(i), evidence=["fixture"])
        issued = step("next")
        self.assertEqual(issued["next"]["action"], "sandbox-edit")
        self.create(bundle)
        self.assertEqual(step("next")["next"]["action"], "reconcile")
        self.assertEqual(self.plan()["decision"], "initialized")

    def test_kernel_definition_uses_the_same_sandbox_contract(self):
        manifest = self.plan()["manifest"]
        run = contracts.envelope("flow-run", owner="worker", manifest=manifest,
                                 run_id="trial", started_at=int(time.time()))
        path = self.tmp / "run.json"
        path.write_text(json.dumps(run))
        definition = flow.definition(run, path)
        self.assertEqual(list(definition["nodes"]), list(flow.TRIAL))
        self.assertNotIn("delivering", definition["nodes"])
        self.assertFalse(list(self.root.iterdir()))

    def test_unusual_metadata_never_opens_a_device_or_pipe(self):
        os.mkfifo(self.root / "README.md")
        self.assertEqual(self.plan()["decision"], "assess-existing")
        self.assertNotIn("manifest", self.plan())

    def test_cli_and_optional_ci(self):
        cmd = [sys.executable, "-I", "-B", str(HERE / "scripts/ae.py")]
        root = ["--root", str(self.root)]
        args = ["--profile", "cli", "--owner", "tools", "--consumer", "person",
                "--outcome", "Convert seconds", "--github"]
        raw = subprocess.check_output(cmd + ["bootstrap", *root, *args])
        bundle = json.loads(raw)
        self.packet.write_bytes(raw)
        self.assertNotIn(".github/workflows/verify.yml", self.plan()["files"])
        env = dict(os.environ, AE_BOOTSTRAP_SHA256=b.fingerprint(raw))
        argv = cmd + ["scaffold", *root, "--input", str(self.packet)]
        self.assertEqual(json.loads(subprocess.check_output(argv, env=env))["created"], bundle["hashes"])
        cfg = (self.root / ".github/workflows/verify.yml").read_text()
        self.assertIn("github.event.pull_request.number || github.run_id", cfg)
        self.assertIn("cancel-in-progress: ${{ github.event_name == 'pull_request' }}", cfg)
        self.assertIn("persist-credentials: false", cfg)
        self.assertIn("merge_group:", cfg)
        self.assertIn("GITHUB_SHA", cfg)
        self.assertNotIn("pull_request_target", cfg)
        self.assertNotIn("write", cfg)
        replay = subprocess.run(argv, env=env, capture_output=True)
        self.assertEqual(replay.returncode, 2)
        self.assertEqual(json.loads(replay.stdout)["kind"], "error")
        report = json.loads(subprocess.check_output(cmd + ["assess", *root]))
        self.assertEqual(len(report["findings"]), 12)
        self.assertFalse(any(r["gap"] for r in report["findings"]))

    def test_real_consumer_neighbor_mutation_and_missing_checks(self):
        self.create(self.plan())
        test = self.root / "tests/test_acceptance.py"

        def verify(status, expected):
            result = subprocess.run([sys.executable, "-I", "-B", "scripts/verify.py"],
                                    cwd=self.root, text=True, capture_output=True)
            self.assertEqual(result.returncode, status, result.stderr)
            self.assertIn(expected, result.stderr)

        verify(1, "failures=2")
        healthy = '''import subprocess, sys, unittest

def double(n):
    return int(subprocess.check_output([sys.executable, "-I", "-B", "app.py", str(n)]))

class Acceptance(unittest.TestCase):
    def test_outcome(self):
        self.assertEqual(double(2), 4)

    def test_neighbor(self):
        self.assertEqual(double(0), 0)
'''
        test.write_text(healthy)
        app = self.root / "app.py"
        app.write_text("import sys\nprint(int(sys.argv[1]) * 2)\n")
        verify(0, "Ran 2 tests")
        app.write_text("import sys\nprint(int(sys.argv[1]) * 3)\n")
        verify(1, "failures=1")
        test.write_text(healthy.replace("def test_outcome", "@unittest.skip('gap')\n    def test_outcome"))
        verify(1, "Missing successful acceptance cases")
        test.write_text("")
        verify(1, "Ran 0 tests")
        self.assertEqual(self.plan()["decision"], "assess-existing")
