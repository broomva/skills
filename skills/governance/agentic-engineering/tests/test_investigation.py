"""Advisory observations never mint a permission or turn missing evidence green."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import contracts as c
import planning


class Investigation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "demo"
        self.root.mkdir()

    def put(self, path, data):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(data if isinstance(data, str) else json.dumps(data))

    def signals(self):
        return planning.freeze([self.root])["repos"][0]["signals"]

    def test_structural_evidence(self):
        self.put(".github/ISSUE_TEMPLATE/new.yml", {
            "name": "Bug", "description": "Report an error", "body": [
                {"type": "textarea", "id": "problem", "attributes": {"label": "Problem"},
                 "validations": {"required": True}}]})
        self.put("Makefile", "review-queue:\n\t@python3 waiting.py\nprovenance-check:\n\t./verify\n")
        self.put(".github/workflows/ship.yml", {"on": "push", "jobs": {"ship": {
            "runs-on": "ubuntu-latest", "steps": [{"run": "gh release create v1"}]}}})
        s = self.signals()
        for code in ["01", "02", "10", "11", "12"]:
            self.assertEqual(s[code]["level"], "M2", code)
            self.assertEqual(len(s[code]["evidence"]), 1)
        self.assertEqual(s["03"]["level"], "unknown")

    def test_decoys(self):
        self.put(".github/ISSUE_TEMPLATE/config.yml", {"blank_issues_enabled": False})
        self.put("Makefile", "# review-queue:\ncheck:\n\t@true\nrelease:\n\t# gh release create v1\n")
        self.put(".github/workflows/release.yml", {"on": "push", "jobs": {"release": {
            "runs-on": "linux", "steps": [{"run": "# gh release create v1\necho npm publish"}]}}})
        for code in ["01", "02", "05", "10", "12"]:
            self.assertEqual(self.signals()[code]["level"], "unknown")

    def test_custom_guide_is_explicit_and_bounded(self):
        self.put("team/process/own.md", "Claim ownership before working.")
        self.assertEqual(self.signals()["03"]["level"], "unknown")
        def scan(path):
            return planning.freeze([self.root], [path])["repos"][0]
        self.assertEqual(scan("team/process/own.md")["signals"]["03"]["level"], "M1")
        (self.root / "other").symlink_to(self.root / "team", target_is_directory=True)
        self.assertFalse(scan("other/process/own.md")["sources"])
        self.put("team/.git", "gitdir: elsewhere")
        self.assertFalse(scan("team/process/own.md")["sources"])
        for path in ("../own.md", "/home/own.md", ".git/hooks/x.md", "team/.env", "a//b.md"):
            with self.assertRaises(ValueError):
                scan(path)

    def prepare(self):
        self.sha = "a"*40
        self.put(".git/HEAD", self.sha)
        self.inv = planning.freeze([self.root])
        self.report = planning.assess(self.inv)
        self.probes = {f["capability"]: f["probe"] for f in self.report["findings"]}

    def event(self, code, records, **changes):
        response = dict(finding="demo/"+code, request=self.probes[code]["request"], host="fixture",
                        source="read:1", collected_at=50, expires_at=70, status="ok", records=records)
        response.update(changes)
        return c.envelope("events", as_of=55, responses=[response])

    def read(self, code, rows, **updates):
        events = self.event(code, rows, **updates)
        result = planning.assess(self.inv, events=events)
        item, = planning.plan(result, "demo/"+code)["work"]
        self.assertNotIn("manifest", item)
        self.assertEqual(item["decision"], "investigate")
        self.assertEqual(item["blocker"], item["probe"]["next"])
        self.assertEqual(next(f for f in result["findings"] if f["capability"] == code)["level"], "unknown")
        return item["probe"]

    def test_reasons_and_leads(self):
        self.put("scripts/worktree-doctor.sh", "echo private\nexit 1")
        self.put(".github/workflows/bad.yml", "???")
        self.prepare()
        narrow = planning.freeze([self.root], leads=False)["repos"][0]
        self.assertFalse(narrow["coverage"]["leads"])
        self.assertNotEqual(narrow["fingerprint"], self.inv["repos"][0]["fingerprint"])
        self.assertEqual(self.probes["09"]["reason"], "unparsed_inputs")
        self.assertEqual(self.probes["03"]["leads"], ["scripts/worktree-doctor.sh"])
        self.assertEqual(self.probes["03"]["reason"], "inspect_local_leads")
        self.assertNotIn("private", json.dumps(self.report))
        self.assertEqual(len(set(v["request"] for v in self.probes.values())), 12)
        self.assertEqual(self.read("03", [], status="denied")["status"], "denied")
        self.assertEqual(self.read("03", [], status="unsupported")["status"], "unsupported")
        self.assertEqual(self.read("03", [])["status"], "empty")
        self.assertEqual(self.read("03", [], expires_at=55)["status"], "stale")
        self.assertEqual(self.read("03", [], request=self.probes["04"]["request"])["status"], "wrong_snapshot")
        self.inv["repos"][0]["policy"] = "0"*64
        self.inv["snapshot"] = c.digest(self.inv["repos"])
        self.assertEqual(self.read("03", [])["status"], "wrong_snapshot")

    def test_operational_samples(self):
        self.prepare()
        self.assertEqual(self.probes["10"]["reason"], "applicability_unconfirmed")
        case = dict(id="one", expected=True, actual=True, reproduced=None)
        self.assertEqual(self.read("01", [case])["summary"]["untested"], 1)
        duplicate = dict(id="one", duplicate_of="two", reopened=True, appeal=False)
        self.assertEqual(self.read("02", [duplicate])["summary"]["no_appeal_observed"], 1)
        owners = [dict(id=owner, owner=owner, contract="common") for owner in ("one", "two")]
        sample = self.read("03", owners)
        self.assertEqual(sample["summary"]["shared_contracts"], 1)
        self.assertNotIn("common", json.dumps(sample))
        releases = [dict(id="ship"+str(i), destination="feed", generation=8-i, published_at=i) for i in (1, 2)]
        self.assertEqual(self.read("10", releases[::-1])["summary"]["older_promotions"], 1)
        releases[1]["destination"] = "store"
        self.assertEqual(self.read("10", releases)["summary"]["comparisons"], 0)
        started = dict(id="one", stage="review", queued_at=30, started_at=31, attempts=2)
        waiting = dict(started, id="two", started_at=None, attempts=0)
        self.assertEqual(self.read("12", [started, waiting])["stage"], "review")
        self.assertEqual(self.read("12", [started, waiting])["summary"],
                         dict(sampled=2, started=1, waiting=1, oldest_wait_seconds=20,
                              max_start_delay_seconds=1, retries=1))
        with self.assertRaises(ValueError):
            self.read("12", [started, dict(waiting, stage="build")])
        with self.assertRaises(ValueError):
            self.read("12", [dict(started, started_at=51)])
        with self.assertRaises(ValueError):
            self.read("03", owners*2)
        with self.assertRaises(ValueError):
            self.read("01", [dict(case, expected=1)])

    def test_required_checks_and_tree_identity(self):
        self.prepare()
        run = dict(id="unit", head_sha="b"*40, status="success", required=True)
        pr = dict(id="pr", head_sha=run["head_sha"], merge_sha=self.sha, checks=[run],
                  head_tree="c"*40, merge_tree="c"*40)
        self.assertEqual(self.read("08", [pr])["summary"]["matching_tree"], 1)
        self.assertEqual(self.read("08", [dict(pr, checks=[])])["summary"]["no_required_runs"], 1)
        pr["merge_tree"] = "d"*40
        self.assertEqual(self.read("08", [pr])["summary"]["different_tree"], 1)
        run["status"] = "skipped"
        self.assertEqual(self.read("08", [pr])["summary"]["required_not_successful"], 1)
        run["head_sha"] = None
        self.assertEqual(self.read("08", [pr])["status"], "unbound_checks")
        run["head_sha"] = "e"*40
        self.assertEqual(self.read("08", [pr])["status"], "revision_mismatch")
        with self.assertRaises(ValueError):
            self.read("08", [dict(pr, checks=[run, run])])

    def test_duplicate_and_partial_captures_cannot_certify(self):
        self.prepare()
        row = dict(id="job", revision=self.sha, status="success", executed=0)
        self.assertEqual(self.read("05", [row])["summary"]["empty"], 1)
        self.assertNotIn("summary", self.read("05", [row], status="partial"))
        with self.assertRaises(ValueError):
            self.read("05", [dict(row, executed=True)])
        events = self.event("05", [row])
        events["responses"] *= 2
        with self.assertRaises(ValueError):
            planning.assess(self.inv, events=events)

    def test_host_capture_projects_native_checks_without_filling_revision_holes(self):
        import investigation
        self.prepare()
        pr = dict(state="merged", number=9, title="private", headSha="c"*40,
                  checkRuns=[dict(name="private test", status="success", required=True)])
        calls = []
        def reader(key, sensor, revision):
            calls.append((key, sensor, revision))
            return dict(host="host", source="sample:9", collected_at=9, expires_at=12, status="ok",
                        records=[investigation.merged_pr(pr, revision, "b"*40, "b"*40)])
        def capture(keys):
            return investigation.capture(self.report, keys, reader, 10)
        with self.assertRaises(ValueError):
            capture(["demo/08", "wrong/08"])
        self.assertEqual(calls, [])
        events = capture(["demo/08"])
        self.assertNotIn("private", json.dumps(events))
        self.assertEqual(calls, [("demo/08", "integration", self.sha)])
        result = planning.assess(self.inv, events=events)
        probe = planning.plan(result, "demo/08")["work"][0]["probe"]
        self.assertEqual(probe["status"], "unbound_checks")
        self.assertEqual(probe["summary"]["same_tree"], 1)

    def test_extra_directories_cannot_expand_policy_or_experiment_scope(self):
        for folder in ("scripts", "bin", "team", "team/process", "packages/app/sub/sub"):
            self.put(folder+"/package.json", {"scripts": {"test": "true"}})
            self.put(folder+"/AGENTS.md", "claim ownership")
            self.put(folder+"/Makefile", "review-queue:\n\tpython3 queue.py\n")
        self.put("scripts/doctor.py", "exit(1)")
        self.put("team/process/guide.md", "Use a merge queue")
        self.put("packages/app/sub/sub/guide.md", "Read the policy")
        only = planning.freeze([self.root])["repos"][0]
        self.assertEqual([s["path"] for s in only["sources"]], ["scripts/doctor.py"])
        scoped = planning.freeze([self.root], ["team/process/guide.md", "packages/app/sub/sub/guide.md"],
                                 leads=False)["repos"][0]
        self.assertEqual(len(scoped["sources"]), 2)
        self.assertEqual(scoped["policy"], only["policy"])
        self.assertEqual(scoped["signals"]["05"]["level"], "unknown")
        self.assertEqual(scoped["signals"]["08"]["level"], "M1")

    def test_keep_peer_mechanisms_but_do_not_expand_flagged_paths(self):
        self.put("Makefile", "test:\n\tpython3 suite.py\nintegration-test:\n\t./integration\n")
        self.put("package.json", {"scripts": {"test": "vitest"}})
        self.put(".github/workflows/gate.yml", {"on": ["pull_request", "merge_group"],
            "jobs": {"test": {"runs-on": "linux", "steps": [{
                "env": {"SHA": "${{ github.event.pull_request.head.sha }}"},
                "run": "gh api commits/$SHA/check-runs"}]}}})
        s = self.signals()
        self.assertEqual(s["05"]["paths"], ["Makefile", "package.json"])
        self.assertEqual(s["08"]["paths"], ["Makefile", ".github/workflows/gate.yml"])
        self.assertIn("merge_group", s["08"]["observed"])
        self.assertIn("PR head", s["08"]["observed"])
        self.assertEqual(len(s["08"]["evidence"]), 2)
        self.put("packages/app/package.json", {"scripts": {"test": "true"}})
        self.assertEqual(self.signals()["05"]["paths"], ["packages/app/package.json"])

    def test_parse_failure_is_specific_to_capability(self):
        self.put("package.json", "{broken")
        self.put("scripts/triage.py", "")
        self.prepare()
        self.assertEqual(self.probes["05"]["reason"], "unparsed_inputs")
        self.assertEqual(self.probes["02"]["reason"], "inspect_local_leads")
        self.assertEqual(self.probes["07"]["reason"], "no_local_match")
        self.put(".github/workflows/invalid.yml", "???")
        self.prepare()
        self.assertEqual(self.probes["01"]["reason"], "no_local_match")
        self.assertEqual(self.probes["07"]["unparsed"], [".github/workflows/invalid.yml"])

    def test_invalid_guide_diagnostic(self):
        with self.assertRaisesRegex(ValueError, "Markdown guide"):
            planning.freeze([self.root], ["../outside.md"])

    def test_validate_entire_read_batch_before_dispatch(self):
        import investigation
        from unittest.mock import Mock
        self.put(".git", "gitdir: elsewhere")
        report = planning.assess(planning.freeze([self.root]))
        reader = Mock(return_value=dict(host="host", source="sample:9", collected_at=9, expires_at=12,
                                        status="ok", records=[]))
        for selected, clock in [(["demo/03"], True), (["demo/03", "demo/05"], 10), (["demo/08"], 10)]:
            with self.assertRaises(ValueError):
                investigation.capture(report, selected, reader, clock)
            reader.assert_not_called()
