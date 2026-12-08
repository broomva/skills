import json
import os
import subprocess

import pytest

import crypto_inventory as ci
import migration_verify as mv
from conftest import CLASSICAL_HANDSHAKE, HYBRID_HANDSHAKE

CLEAN = {"introduced": 0, "resolved": 1, "remaining": 0,
         "protections_added": 1, "protections_removed": 0}
OK_CMD = {"command": "true", "exit_code": 0, "outcome": "passed"}
PASS_PROBE = {"target": "h:443", "verdict": "pass", "reason": "TLSv1.3 with X25519MLKEM768"}


def counts(**over):
    return {"counts": {**CLEAN, **over}}


# --- the decision, as a pure function --------------------------------------

def test_decide_passes_only_when_everything_was_observed_to_hold():
    assert mv.decide(counts(), [OK_CMD], [PASS_PROBE], False) == ("PASS", [])


@pytest.mark.parametrize("diff,commands,probes,needle", [
    (counts(introduced=2), [OK_CMD], [], "2 finding(s) introduced"),
    (counts(protections_removed=1), [OK_CMD], [], "removed"),
    (counts(resolved=0), [OK_CMD], [], "no finding was resolved"),
    (counts(), [{"command": "make test", "exit_code": 1, "outcome": "failed"}], [], "test command failed"),
    (counts(), [{"command": "make test", "exit_code": None, "outcome": "timed out"}], [], "timed out"),
    (counts(), [OK_CMD], [{"target": "h:443", "verdict": "fail", "reason": "classical"}], "probe failed"),
])
def test_decide_fails(diff, commands, probes, needle):
    verdict, reasons = mv.decide(diff, commands, probes, False)
    assert verdict == "FAIL" and any(needle in r for r in reasons)


def test_decide_is_unverified_without_a_test_command():
    assert mv.decide(counts(), [], [], False) == ("UNVERIFIED", ["no test command was run"])


def test_decide_is_unverified_when_a_probe_could_not_tell():
    probe = {"target": "h:443", "verdict": "indeterminate", "reason": "no handshake"}
    verdict, reasons = mv.decide(counts(), [OK_CMD], [probe], False)
    assert verdict == "UNVERIFIED" and "could not determine" in reasons[0]


def test_decide_a_failure_outranks_a_gap():
    verdict, reasons = mv.decide(counts(introduced=1), [], [], False)
    assert verdict == "FAIL" and "no test command was run" in reasons


def test_decide_allow_no_progress_only_waives_the_progress_rule():
    assert mv.decide(counts(resolved=0), [OK_CMD], [], True)[0] == "PASS"
    assert mv.decide(counts(resolved=0, introduced=1), [OK_CMD], [], True)[0] == "FAIL"


def test_decide_carries_extra_gaps():
    assert mv.decide(counts(), [OK_CMD], [], False, ["tracked files differ"]) == (
        "UNVERIFIED", ["tracked files differ"])


def test_run_command_records_the_exit_code_and_not_the_output():
    # The command prints "output-marker"; the string never appears in the command itself.
    r = mv.run_command("printf 'output-%s' marker; exit 7", 30)
    assert (r["exit_code"], r["outcome"], r["output_bytes"]) == (7, "failed", 13)
    assert "output-marker" not in json.dumps(r)
    assert mv.run_command("true", 30)["outcome"] == "passed"
    assert mv.run_command("sleep 5", 0.2)["outcome"] == "timed out"


# --- end to end in a git repository ----------------------------------------

def git(repo, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.test",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.test"}
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, files, message):
    for rel, content in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "-q")
    base = commit(root, {"tls.conf": "groups X25519:P-256\n", "app.py": "print('ok')\n"}, "classical")
    monkeypatch.chdir(root)
    return root, base


def run(args, capsys):
    code = mv.main(args)
    return code, json.loads(capsys.readouterr().out or "{}")


def test_git_mode_passes_a_real_migration_commit(repo, capsys):
    root, base = repo
    head = commit(root, {"tls.conf": "groups X25519MLKEM768:X25519\n"}, "hybrid")
    code, receipt = run(["--base-ref", base, "--test-cmd", "true"], capsys)
    assert code == 0 and receipt["verdict"] == "PASS"
    assert receipt["inventory_source"] == {"kind": "git", "base": base, "head": head, "excludes": []}
    assert receipt["diff"]["resolved"] == 1 and receipt["diff"]["protections_added"] == 1
    assert receipt["commands"][0]["outcome"] == "passed"


def test_git_mode_fails_a_commit_that_adds_a_classical_algorithm(repo, capsys):
    root, base = repo
    commit(root, {"tls.conf": "groups X25519MLKEM768:X25519\n", "jwt.py": "alg = 'RS256'\n"}, "worse")
    code, receipt = run(["--base-ref", base, "--test-cmd", "true"], capsys)
    assert code == 1 and receipt["introduced"][0]["match"] == "RS256"


def test_git_mode_fails_when_the_projects_tests_fail(repo, capsys):
    root, base = repo
    commit(root, {"tls.conf": "groups X25519MLKEM768:X25519\n"}, "hybrid")
    code, receipt = run(["--base-ref", base, "--test-cmd", "exit 1"], capsys)
    assert code == 1 and "test command failed" in receipt["reasons"][0]


def test_git_mode_is_unverified_without_tests_and_with_uncommitted_changes(repo, capsys):
    root, base = repo
    commit(root, {"tls.conf": "groups X25519MLKEM768:X25519\n"}, "hybrid")
    assert run(["--base-ref", base], capsys)[0] == 3
    (root / "app.py").write_text("print('edited after the commit')\n")
    code, receipt = run(["--base-ref", base, "--test-cmd", "true"], capsys)
    assert code == 3 and "tracked files differ" in receipt["reasons"][0]


def test_git_mode_is_unverified_when_the_head_ref_is_not_what_is_checked_out(repo, capsys):
    # The tests run on the working tree. Judging an older commit by them proves nothing.
    root, base = repo
    hybrid = commit(root, {"tls.conf": "groups X25519MLKEM768:X25519\n"}, "hybrid")
    commit(root, {"app.py": "print('a later, unrelated change')\n"}, "later")
    code, receipt = run(["--base-ref", base, "--head-ref", hybrid, "--test-cmd", "true"], capsys)
    assert code == 3 and "tracked files differ" in receipt["reasons"][0]


def test_git_mode_reads_commits_not_the_working_tree(repo, capsys):
    # An untracked file with a classical algorithm must not count: the receipt
    # describes the head commit.
    root, base = repo
    commit(root, {"tls.conf": "groups X25519MLKEM768:X25519\n"}, "hybrid")
    (root / "scratch.py").write_text("RS256\n")
    assert run(["--base-ref", base, "--test-cmd", "true"], capsys)[0] == 0


def test_git_mode_applies_excludes_to_both_commits_and_records_them(repo, capsys):
    root, base = repo
    commit(root, {"tls.conf": "groups X25519MLKEM768:X25519\n", "tests/fixture.py": "RS256\n"}, "hybrid")
    assert run(["--base-ref", base, "--test-cmd", "true"], capsys)[0] == 1          # the fixture counts
    code, receipt = run(["--base-ref", base, "--test-cmd", "true", "--exclude", "tests/*"], capsys)
    assert code == 0 and receipt["inventory_source"]["excludes"] == ["tests/*"]


def test_git_mode_rejects_an_unknown_ref(repo, capsys):
    assert mv.main(["--base-ref", "no-such-ref", "--test-cmd", "true"]) == 2
    assert "not a commit" in capsys.readouterr().err


def test_git_mode_runs_the_probe(repo, capsys, fake_openssl, monkeypatch):
    root, base = repo
    commit(root, {"tls.conf": "groups X25519MLKEM768:X25519\n"}, "hybrid")
    monkeypatch.setenv("FAKE_SCLIENT", HYBRID_HANDSHAKE)
    args = ["--base-ref", base, "--test-cmd", "true", "--probe", "example.test",
            "--openssl", fake_openssl]
    code, receipt = run(args, capsys)
    assert code == 0 and receipt["probes"][0]["verdict"] == "pass"
    monkeypatch.setenv("FAKE_SCLIENT", CLASSICAL_HANDSHAKE)
    code, receipt = run(args, capsys)
    assert code == 1 and "probe failed" in receipt["reasons"][0]


# --- file mode -------------------------------------------------------------

def write_inventory(path, root, files):
    root.mkdir()
    for rel, content in files.items():
        (root / rel).write_text(content)
    path.write_text(json.dumps(ci.scan_tree(str(root))))


def test_file_mode_marks_the_inventories_as_supplied_by_the_caller(tmp_path, capsys):
    write_inventory(tmp_path / "b.json", tmp_path / "b", {"x.py": "RS256\n"})
    write_inventory(tmp_path / "a.json", tmp_path / "a", {"x.py": "pass\n"})
    out = tmp_path / "receipt.json"
    code = mv.main(["--before", str(tmp_path / "b.json"), "--after", str(tmp_path / "a.json"),
                    "--test-cmd", "true", "--out", str(out)])
    capsys.readouterr()
    receipt = json.loads(out.read_text())
    assert code == 0 and receipt["inventory_source"] == {"kind": "supplied by caller"}


@pytest.mark.parametrize("args", [
    [], ["--before", "b.json"], ["--base-ref", "HEAD", "--before", "b.json", "--after", "a.json"]])
def test_usage_errors(args, capsys):
    assert mv.main(args + ["--test-cmd", "true"]) == 2
    capsys.readouterr()


def test_an_unreadable_inventory_is_a_usage_error(tmp_path, capsys):
    assert mv.main(["--before", str(tmp_path / "nope.json"), "--after", str(tmp_path / "nope.json"),
                    "--test-cmd", "true"]) == 2
    capsys.readouterr()
