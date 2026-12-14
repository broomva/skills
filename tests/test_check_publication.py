"""Replay synthetic disclosures through the staged, push, and PR entry points."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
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
        self.env = dict(os.environ)
        self.env.pop("PUBLICATION_PRIVATE_TERMS_FILE", None)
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

    def install_hooks(self):
        scripts = self.repo / "scripts"
        scripts.mkdir()
        shutil.copy2(SCANNER, scripts / SCANNER.name)
        shutil.copytree(ROOT / ".githooks", self.repo / ".githooks")
        self.git("config", "core.hooksPath", ".githooks")


if __name__ == "__main__":
    unittest.main()
