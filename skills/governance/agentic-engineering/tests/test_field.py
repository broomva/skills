"""Control attribution, abstention and isolation at the public assessment boundary."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import inventory
import mechanisms
import planning


def workflow(run="npm test", **settings):
    step = {"run": run, **settings}
    return {"on": "pull_request", "jobs": {"test": {"runs-on": "linux", "steps": [step]}}}


class Field(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "example"
        self.root.mkdir()
        self.ci = ".github/workflows/ci.yml"

    def put(self, path, data):
        dest = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(data if isinstance(data, str) else json.dumps(data))

    def report(self, *children, **options):
        return planning.assess(planning.freeze([self.root, *children], **options))

    def finding(self, code, **options):
        return next(r for r in self.report(**options)["findings"] if r["capability"] == code)

    def test_fixed_groups_and_neighbors(self):
        ci = workflow()
        job = ci["jobs"]["test"]
        job["steps"].insert(0, {"uses": "actions/setup-python@v5", "with": {"allow-prereleases": True}})
        condition = "${{ github.event_name == 'pull_request' }}"
        for group, cancel, gap in [("fixed", True, "cross-pr-cancel"), ("fixed", condition, "cross-pr-cancel"),
                                    ("fixed", False, None), ("fixed", condition+" || true", None),
                                    ("pr-${{ github.event.pull_request.number }}", True, None)]:
            ci["concurrency"] = {"group": group, "cancel-in-progress": cancel}
            self.put(self.ci, ci)
            self.assertEqual(self.finding("07")["gap"], gap)
        ci["concurrency"] = {"group": "fixed", "cancel-in-progress": condition}
        for step in [{"run": "npm publish"}, {"uses": "example/deploy@v1"}, {"run": "docker push image"}]:
            job["steps"][-1] = step
            self.put(self.ci, ci)
            finding = self.finding("07")
            self.assertIsNone(finding["gap"])
            self.assertIn("shared-group-review", {m["kind"] for m in finding["probe"]["mechanisms"]})

    def test_opaque_calls_and_local_links(self):
        ci = workflow()
        ci["concurrency"] = {"group": "fixed", "cancel-in-progress": True}
        ci["jobs"]["shared"] = {"uses": "./.github/workflows/helper.yml"}
        ci["jobs"]["remote"] = {"uses": "org/project/.github/workflows/main.yml@v2"}
        self.put(self.ci, ci)
        self.assertIsNone(self.finding("07")["gap"])
        self.assertEqual({e["status"] for e in self.finding("07")["probe"]["references"]}, {"remote", "unresolved"})
        self.put(".github/workflows/helper.yml", workflow("cargo test"))
        self.assertIn("sampled", {e["status"] for e in self.finding("07")["probe"]["references"]})
        ci["jobs"]["shared"]["uses"] = "../other/file.yml"
        self.put(self.ci, ci)
        self.assertIn(self.ci, self.finding("07")["probe"]["unparsed"])

    def test_empty_success_refusals_and_real_work(self):
        for value in ("true", 'echo "No tests" && exit 0', "echo skip; true", "exit 0"):
            self.assertEqual(mechanisms.test_body(value), "empty")
        for value in ("echo $(node tests) && exit 0", 'echo "exit 0"', "npm test && exit 0", "pytest"):
            self.assertEqual(mechanisms.test_body(value), "configured")
        for body in ("echo 'use package tests' && exit 1", """node -e "console.error('use scripts'); process.exit(1)" """):
            self.put("package.json", {"scripts": {"test": body}})
            f = self.finding("05")
            self.assertEqual(f["level"], "unknown")
            self.assertEqual(f["probe"]["mechanisms"][0]["kind"], "root-refusal")
            self.assertIsNone(f["gap"])

    def test_precise_scope_and_replay(self):
        self.put(self.ci, workflow("npm test", **{"working-directory": "apps/ui"}))
        manifest = "apps/ui/package.json"
        self.put(manifest, {"scripts": {"test": "echo skip && exit 0"}})
        self.put("pyproject.toml", "[tool.pytest.ini_options]\ntestpaths=['tests']")
        data = self.report()
        work = next(r for r in planning.plan(data)["work"] if r["id"] == "example/05")
        self.assertEqual(work["manifest"]["scope"], [manifest])
        self.assertEqual(work["probe"]["references"][0]["body"], "empty")
        with self.assertRaisesRegex(ValueError, "confirmed repair"):
            planning.plan(data, selected="example/05", live=True)
        self.put(manifest, {"scripts": {"test": "node --test"}})
        self.assertEqual(set(self.finding("05")["paths"]), {manifest, "pyproject.toml", self.ci})

    def test_language_invocations_and_near_misses(self):
        for command in ("node --test a", "npm run test:ci", "pnpm --dir ui test", "xvfb-run -a bun run test:e2e",
                        "cargo nextest run", "cargo test", "cargo +nightly test", "uv run --locked tox run", "python -m nox -s tests-py",
                        "./mvnw -B verify", "go test ./...", "make test", "dotnet test", "npm run validate"):
            self.assertTrue(mechanisms.verification(command), command)
        for command in ("echo pytest", "# cargo test", "npm run testing", "cargo run --workspace", "make testing", "$CARGO test"):
            self.assertFalse(mechanisms.verification(command), command)

    def test_consumer_is_a_reference_only(self):
        self.put(self.ci, workflow("node apps/web/check.js"))
        child = self.root / "apps/web"
        sibling = self.root / "apps/web-old"
        for directory in (child, sibling):
            directory.mkdir(parents=True)
        result = self.report(child, sibling)
        self.assertEqual(result["coverage"]["web"]["links"][0]["status"], "parent-reference")
        self.assertEqual(result["coverage"]["web-old"]["links"], [])
        self.assertTrue(all(f["level"] == "unknown" for f in result["findings"] if f["id"].startswith("web/")))
        self.put("apps/web/.git", "gitdir: elsewhere")
        self.assertEqual(self.report(child)["coverage"]["web"]["links"], [])

    def test_optional_inspection_has_boundaries(self):
        path = "team/proof.ts"
        self.put(path, "private source string")
        before = self.report()
        after = self.report(inspect=[path])
        self.assertNotIn("private source string", json.dumps(after))
        self.assertFalse(after["coverage"]["example"]["inspected"][0]["matched"])
        self.assertNotEqual(before["snapshot"], after["snapshot"])
        for bad in ("../proof.ts", "/tmp/foo.py", ".git/index", "one/.git/a.js", "team/data.key"):
            with self.assertRaises(ValueError):
                self.report(inspect=[bad])
        (self.root / "alias").symlink_to(self.root / "team", target_is_directory=True)
        self.assertTrue(self.report(inspect=["alias/proof.ts"])["coverage"]["example"]["empty_sample"])
        with self.assertRaises(ValueError):
            self.report(self.root / "team", inspect=[path])

    def test_unsupported_does_not_hide_behind_good_neighbor(self):
        self.put(self.ci, "x" * (inventory.LIMIT + 1))
        self.put(".github/workflows/check.yml", workflow())
        report = self.report()
        self.assertEqual(report["coverage"]["example"]["omissions"], [{"path": self.ci, "reason": "oversized"}])
        self.assertEqual(self.finding("07")["level"], "M2")
        self.assertEqual(self.finding("07")["probe"]["reason"], "omitted_workflow")
        self.put(self.ci, "on: [push]")
        with patch.object(inventory, "yaml", None):
            self.assertEqual(self.finding("07")["probe"]["reason"], "yaml_unavailable")
            self.assertFalse(self.report()["coverage"]["example"]["yaml_available"])

    @unittest.skipUnless(inventory.yaml, "needs YAML support")
    def test_step_aliases_are_bounded(self):
        valid = """on: [pull_request, merge_group]
jobs:
  a:
    runs-on: linux
    steps: &steps
      - run: pytest
      - wait: build
  b:
    runs-on: windows
    steps: *steps
"""
        self.put(self.ci, valid)
        self.assertEqual(self.finding("05")["paths"], [self.ci])
        for bad in ("steps: &x [*x]", "steps: &s [{run: one}]\nother: *s",
                    "steps: &s [{run: x}]\nsteps: *s", "steps: &s [{steps: *s}]",
                    "steps: &s [{run: " + "a" * 90000 + "}]\na: {steps: *s}\nb: {steps: *s}\nc: {steps: *s}"):
            with self.assertRaises(ValueError):
                inventory._mapping(bad, allow_yaml=True)
