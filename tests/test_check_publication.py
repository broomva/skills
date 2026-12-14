"""Replay synthetic disclosures through the staged, push, and PR entry points."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from itertools import takewhile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCANNER = ROOT / "scripts/check_publication.py"
CONTACT = "client " + "email: synthetic-person@fixture.invalid"


class TestPublication(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.env = {name: value for name, value in os.environ.items()
                    if not name.startswith("GIT_") and name != "PUBLICATION_PRIVATE_TERMS_FILE"}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Synthetic Contributor")
        self.git("config", "user.email", "author@example.invalid")
        self.git("config", "commit.gpgSign", "false")
        self.git("commit", "-qm", "Initial tree", "--allow-empty")

    def git(self, *args, check=True):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env,
                              capture_output=True, text=True, check=check)

    def scan(self, *args, data=""):
        return subprocess.run([sys.executable, str(SCANNER), *map(str, args)], cwd=self.repo,
                              env=self.env, input=data, capture_output=True, text=True)

    def document(self, text):
        self.repo.joinpath("draft.md").write_text(text)
        self.git("add", "draft.md")

    def assert_blocked(self, result, rule):
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(f"[{rule}]", result.stderr)
        self.assertNotIn("synthetic-person@", result.stdout + result.stderr)

    def test_exact_publication_draft_has_redacted_findings(self):
        self.assert_blocked(self.scan("text", data=CONTACT), "private-contact")
        self.assert_blocked(self.scan("text", data=f"Copy {CONTACT.split()[-1]} on the thread."),
                            "private-contact")
        accepted = "Sample@example.invalid or 1234+fixture@users.noreply.github.com"
        self.assertEqual(self.scan("text", data=accepted).returncode, 0)

    def test_public_github_clone_urls_are_not_email_addresses(self):
        clone_urls = (
            "git clone git@github.com:broomva/skills.git",
            "git clone ssh://git@github.com/broomva/skills.git",
        )
        for url in clone_urls:
            with self.subTest(url=url):
                self.assertEqual(self.scan("text", data=url).returncode, 0)
                self.assert_blocked(self.scan("text", data=f"{url} ({CONTACT.split()[-1]})"),
                                    "private-contact")
        for address in ("person@github.com", "git@github.com", "somegit@github.com:repo/name"):
            self.assert_blocked(self.scan("text", data=address), "private-contact")

    def test_staged_nested_yaml_and_json_fields(self):
        email = CONTACT.split()[-1]
        email_field = "email"
        ssn_field = "ssn"
        synthetic_id = "000" + "-12-0000"
        examples = {
            "nested YAML email": (f"client:\n  {email_field}: {email}", "private-contact"),
            "nested JSON email": (json.dumps({"client": {email_field: email}}, indent=2), "private-contact"),
            "inline JSON email": (json.dumps({"client": {email_field: email}}), "private-contact"),
            "nested YAML record": (f"customer:\n  {ssn_field}: {synthetic_id}", "private-record"),
            "nested JSON record": (json.dumps({"customer": {ssn_field: synthetic_id}}, indent=2),
                                   "private-record"),
        }
        for name, (data, rule) in examples.items():
            with self.subTest(name=name):
                self.document(data)
                self.assert_blocked(self.scan("staged"), rule)
        self.document("client:\n  " + email_field + ": info@example.invalid")
        self.assertEqual(self.scan("staged").returncode, 0)

    def test_documented_sensitive_classes(self):
        examples = {
            "private-key": "-----BEGIN " + "PRIVATE KEY-----",
            "private-workspace-path": "crm" + "/fictional-contract.md",
            "private-home-path": "/Users/" + "fictional/.ssh/config",
            "private-repository": "client " + "repository: synthetic-team/fixture",
            "private-record": "patient " + "ssn: 000-12-0000",
        }
        for rule, value in examples.items():
            with self.subTest(rule=rule):
                result = self.scan("text", data=value)
                self.assert_blocked(result, rule)
                self.assertNotIn(value, result.stderr)

    def test_local_inventory_never_prints_term_or_path(self):
        path = self.root / "SyntheticInventory.txt"
        path.write_text("Synthetic Project QX9\n")
        self.env["PUBLICATION_PRIVATE_TERMS_FILE"] = str(path)
        result = self.scan("text", data="Published by SYNTHETIC PROJECT QX9")
        self.assert_blocked(result, "private-inventory")
        self.assertNotIn("PROJECT QX9", result.stderr)
        self.env["PUBLICATION_PRIVATE_TERMS_FILE"] = str(path.with_name("missing"))
        result = self.scan("text", data="A safe draft")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(str(self.root), result.stderr)

    def test_staged_snapshot_uses_index_and_handles_utf16(self):
        path = self.repo / "draft.md"
        path.write_bytes(CONTACT.encode("utf-16"))
        self.git("add", "draft.md")
        path.write_text("clean working tree version")
        self.assert_blocked(self.scan("staged"), "private-contact")
        self.git("add", "draft.md")
        self.assertEqual(self.scan("staged").returncode, 0)

    def test_refuse_private_config_filename_without_printing_it(self):
        path = ".env" + ".local"
        self.repo.joinpath(path).write_text("NOT_A_TOKEN=1")
        self.git("add", path)
        result = self.scan("staged")
        self.assert_blocked(result, "private-config-file")
        self.assertNotIn(path, result.stderr)

    def test_commit_message_hook_blocks_before_creating_commit(self):
        self.install_hooks()
        before = self.git("rev-parse", "HEAD").stdout
        result = self.git("commit", "-qm", CONTACT, "--allow-empty", check=False)
        self.assert_blocked(result, "private-contact")
        self.assertEqual(self.git("rev-parse", "HEAD").stdout, before)

    def test_push_hook_blocks_reverted_intermediate_disclosure(self):
        remote = self.root / "origin.git"
        self.git("init", "--bare", "-q", str(remote))
        self.git("remote", "add", "origin", str(remote))
        self.git("push", "-q", "origin", "main")
        self.document("public draft")
        self.git("commit", "-qm", "Clean change")
        self.install_hooks()
        self.git("push", "-q", "origin", "main")
        self.document(CONTACT)
        self.git("-c", "core.hooksPath=/dev/null", "commit", "-qm", "Draft")
        self.document("revised text")
        self.git("commit", "-qm", "Clean up draft")
        result = self.git("push", "origin", "main", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("[private-contact]", result.stderr)
        self.assertNotIn("synthetic-person@", result.stderr)
        self.assertEqual(self.git("rev-list", "--count", "origin/main").stdout.strip(), "2")

    def test_pr_event_checks_payload_and_commit_history(self):
        base = self.git("rev-parse", "HEAD").stdout.strip()
        self.document("clean")
        self.git("commit", "-qm", "Public docs")
        head = self.git("rev-parse", "HEAD").stdout.strip()
        path = self.root / "event.json"
        pr = {"title": "Fixture title", "body": f"Contact {CONTACT.split()[-1]} for details.",
              "head": {"sha": head, "ref": "docs"}, "base": {"sha": base}}
        path.write_text(json.dumps({"pull_request": pr}))
        self.assert_blocked(self.scan("pull-request", path), "private-contact")
        pr["body"] = None
        path.write_text(json.dumps({"pull_request": pr}))
        self.assertEqual(self.scan("pull-request", path).returncode, 0)
        pr["head"]["ref"] = f"review/{CONTACT.split()[-1]}"
        path.write_text(json.dumps({"pull_request": pr}))
        self.assert_blocked(self.scan("pull-request", path), "private-contact")
        pr["head"]["ref"] = "docs"
        self.document(CONTACT)
        self.git("commit", "-qm", "Synthetic disclosure")
        self.document("clean again")
        self.git("commit", "-qm", "Remove synthetic disclosure")
        pr["head"]["sha"] = self.git("rev-parse", "HEAD").stdout.strip()
        path.write_text(json.dumps({"pull_request": pr}))
        self.assert_blocked(self.scan("pull-request", path), "private-contact")

    def test_merge_resolution_is_checked_without_replaying_base_content(self):
        self.document("common")
        self.git("commit", "-qm", "Common file")
        self.git("switch", "-qc", "topic")
        self.document("topic edit")
        self.git("commit", "-qm", "Topic edit")
        self.git("switch", "-q", "main")
        self.document("main edit")
        self.git("commit", "-qm", "Main edit")
        self.repo.joinpath("older.md").write_text(CONTACT)
        self.git("add", "older.md")
        self.git("commit", "-qm", "Older published content")
        base = self.git("rev-parse", "HEAD").stdout.strip()
        self.git("switch", "-q", "topic")
        self.assertNotEqual(self.git("merge", "main", check=False).returncode, 0)
        self.document("safe conflict resolution")
        self.git("commit", "-qm", "Merge main")
        path = self.root / "event.json"

        def write_event():
            path.write_text(json.dumps({"pull_request": {
                "title": "Fixture title", "body": None, "base": {"sha": base},
                "head": {"sha": self.git("rev-parse", "HEAD").stdout.strip(), "ref": "topic"},
            }}))

        write_event()
        self.assertEqual(self.scan("pull-request", path).returncode, 0)
        self.document(CONTACT)
        self.git("commit", "--amend", "--no-edit", "-q")
        write_event()
        self.assert_blocked(self.scan("pull-request", path), "private-contact")

    def test_push_hook_blocks_an_address_in_the_destination_ref(self):
        remote = self.root / "origin.git"
        self.git("init", "--bare", "-q", str(remote))
        self.git("remote", "add", "origin", str(remote))
        self.install_hooks()
        ref = f"refs/heads/{CONTACT.split()[-1]}"
        result = self.git("push", "origin", f"HEAD:{ref}", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("[private-contact] in outgoing Git ref", result.stderr)
        self.assertEqual(self.git("ls-remote", "origin").stdout, "")

    def test_merge_gate_fetches_a_fork_head_via_the_pull_request_ref(self):
        self.copy_scanner()
        self.git("add", "scripts")
        self.git("commit", "-qm", "Trusted base scanner")
        base = self.git("rev-parse", "HEAD").stdout.strip()
        upstream = self.make_upstream()
        self.git("switch", "-qc", "fork")
        self.git("rm", "scripts/check_publication.py")
        self.document("safe fork contribution")
        self.git("commit", "-qm", "Fork change")
        self.git("push", "-q", str(upstream), "HEAD:refs/pull/42/head")
        head = self.git("rev-parse", "HEAD").stdout.strip()
        event = self.root / "event.json"
        event.write_text(json.dumps({"pull_request": {
            "title": "Fixture title", "body": None, "base": {"sha": base},
            "head": {"sha": head, "ref": "fork"},
        }}))
        result = self.run_first_workflow_step(
            "merge-gate.yml", BASE=base, HEAD=head, GITHUB_EVENT_PATH=str(event))
        self.assertEqual(result.returncode, 0, result.stderr)
        stale = self.run_first_workflow_step(
            "merge-gate.yml", BASE=base, HEAD=base, GITHUB_EVENT_PATH=str(event))
        self.assertNotEqual(stale.returncode, 0)
        self.assertIn("moved after this event", stale.stdout)

    def test_stability_workflow_rejects_missing_levels_even_if_evaluator_passes(self):
        upstream = self.make_upstream()
        evaluator = self.root / "bstack"
        self.git("init", "-q", "-b", "main", str(evaluator))
        (evaluator / "assets/templates").mkdir(parents=True)
        (evaluator / "scripts").mkdir()
        # Return the supplied evidence with success, even if it has no levels.
        (evaluator / "scripts/compute-lambda.sh").write_text('cat "${1#--config=}"\n')
        healthy = {"levels": [{"id": f"L{i}", "lambda": 1.0, "stable": True} for i in range(4)],
                   "all_stable": True}
        (evaluator / "assets/templates/rcs-parameters.toml.template").write_text(json.dumps(healthy))
        self.git("-C", str(evaluator), "add", ".")
        self.git("-C", str(evaluator), "-c", "user.name=Fixture", "-c",
                 "user.email=fixture@example.invalid", "commit", "-qm", "Pinned evaluator")
        pin = self.git("-C", str(evaluator), "rev-parse", "HEAD").stdout.strip()
        self.add_git_redirect("https://github.com/broomva/bstack.git", evaluator)
        self.git("push", "-q", str(upstream), "HEAD:refs/pull/42/head")
        base_args = {"BSTACK_SHA": pin, "HEAD": self.git("rev-parse", "HEAD").stdout.strip()}
        healthy_result = self.run_first_workflow_step("l3-stability.yml", **base_args)
        self.assertEqual(healthy_result.returncode, 0, healthy_result.stderr)

        self.repo.joinpath(".control").mkdir()
        config = self.repo / ".control/rcs-parameters.toml"
        config.write_text(json.dumps({"levels": [], "all_stable": True}))
        self.git("add", ".control")
        self.git("commit", "-qm", "Incomplete stability parameters")
        self.git("push", "-q", str(upstream), "HEAD:refs/pull/42/head")
        base_args["HEAD"] = self.git("rev-parse", "HEAD").stdout.strip()
        incomplete = self.run_first_workflow_step("l3-stability.yml", **base_args)
        self.assertNotEqual(incomplete.returncode, 0)
        self.assertIn("could not verify stable RCS parameters", incomplete.stdout)

    def add_git_redirect(self, url, target):
        index = int(self.env.get("GIT_CONFIG_COUNT", "0"))
        self.env[f"GIT_CONFIG_KEY_{index}"] = f"url.{target.as_uri()}.insteadOf"
        self.env[f"GIT_CONFIG_VALUE_{index}"] = url
        self.env["GIT_CONFIG_COUNT"] = str(index + 1)

    def make_upstream(self):
        upstream = self.root / "upstream.git"
        self.git("init", "--bare", "-q", str(upstream))
        self.git("push", "-q", str(upstream), "HEAD:refs/heads/main")
        self.add_git_redirect("https://github.com/fixture/repo.git", upstream)
        return upstream

    def run_first_workflow_step(self, workflow, **variables):
        source = (ROOT / ".github/workflows" / workflow).read_text()
        step_lines = source.split("        run: |\n", 1)[1].splitlines()
        script = textwrap.dedent("\n".join(takewhile(lambda line: not line or line.startswith("          "),
                                                    step_lines)))
        with tempfile.TemporaryDirectory(dir=self.root) as runner:
            env = dict(self.env, GITHUB_REPOSITORY="fixture/repo", PR_NUMBER="42",
                       RUNNER_TEMP=runner, **variables)
            return subprocess.run(["bash", "-c", script], cwd=runner, env=env,
                                  capture_output=True, text=True)

    def copy_scanner(self):
        scripts = self.repo / "scripts"
        scripts.mkdir()
        shutil.copy2(SCANNER, scripts / SCANNER.name)

    def install_hooks(self):
        self.copy_scanner()
        shutil.copytree(ROOT / ".githooks", self.repo / ".githooks")
        self.git("config", "core.hooksPath", ".githooks")


if __name__ == "__main__":
    unittest.main()
