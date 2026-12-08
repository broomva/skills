import json
import os
import subprocess

import pytest

import crypto_inventory as ci
import migration_verify as mv
from conftest import CLASSICAL_HANDSHAKE, HYBRID_HANDSHAKE

CLEAN = {"introduced": 0, "resolved": 1, "resolved_file_absent": 0, "resolved_file_unread": 0,
         "remaining": 0, "protections_added": 1, "protections_removed": 0,
         "switch_offs_removed": 0, "files_no_longer_read": 0, "files_unreadable": 0, "files_too_large": 0,
         "classical_on_changed_lines": 0}
OK_CMD = {"command": "true", "exit_code": 0, "outcome": "passed"}
PASS_PROBE = {"target": "h:443", "verdict": "pass", "reason": "TLSv1.3 with X25519MLKEM768"}
NO_PROBE = ["--no-probe", "this fixture has no endpoint"]
# The usual first step: the hybrid group goes first and the classical one stays
# as a fallback, on the same line. That line is why most runs below pass KEPT.
HYBRID = {"tls.conf": "groups X25519MLKEM768:X25519\n"}
KEPT = ["--allow-kept-classical"]


def counts(scanned=(1, 1), **over):
    return {"counts": {**CLEAN, **over},
            "coverage": {"before": {"files_scanned": scanned[0], "files_skipped": {}},
                         "after": {"files_scanned": scanned[1], "files_skipped": {}}}}


# --- the decision, as a pure function --------------------------------------

def test_decide_passes_only_when_everything_was_observed_to_hold():
    assert mv.decide(counts(), [OK_CMD], [PASS_PROBE]) == ("PASS", [])


@pytest.mark.parametrize("diff,commands,probes,needle", [
    (counts(introduced=2), [OK_CMD], [PASS_PROBE], "2 finding(s) introduced"),
    (counts(protections_removed=1), [OK_CMD], [PASS_PROBE], "removed"),
    (counts(resolved=0, protections_added=0), [OK_CMD], [PASS_PROBE], "nothing was resolved"),
    (counts(), [{"command": "make test", "exit_code": 1, "outcome": "failed"}], [PASS_PROBE],
     "test command failed"),
    (counts(), [OK_CMD], [{"target": "h:443", "verdict": "fail", "reason": "classical"}], "probe failed"),
])
def test_decide_fails(diff, commands, probes, needle):
    verdict, reasons = mv.decide(diff, commands, probes)
    assert verdict == "FAIL" and len(reasons) == 1 and needle in reasons[0]


@pytest.mark.parametrize("diff,commands,probes,needle", [
    (counts(), [], [PASS_PROBE], "no test command was run"),
    # a command that did not finish showed nothing, which is not the same as showing a failure
    (counts(), [{"command": "make test", "exit_code": None, "outcome": "timed out"}], [PASS_PROBE],
     "test command timed out"),
    (counts(switch_offs_removed=2), [OK_CMD], [PASS_PROBE], "2 switch-off(s)"),
    (counts(files_no_longer_read=1), [OK_CMD], [PASS_PROBE], "not read at the head"),
    (counts(files_unreadable=1), [OK_CMD], [PASS_PROBE], "could not be read"),
    (counts(files_too_large=1), [OK_CMD], [PASS_PROBE], "too large to read"),
    (counts(), [OK_CMD], [], "no endpoint was probed"),
    (counts(), [OK_CMD], [{"target": "h:443", "verdict": "indeterminate", "reason": "no handshake"}],
     "could not determine"),
    (counts(scanned=(1, 0)), [OK_CMD], [PASS_PROBE], "the after inventory read no file"),
    (counts(scanned=(0, 1)), [OK_CMD], [PASS_PROBE], "the before inventory read no file"),
    (counts(resolved_file_unread=1), [OK_CMD], [PASS_PROBE], "no longer read as source"),
    (counts(resolved_file_absent=1), [OK_CMD], [PASS_PROBE], "went away with their file"),
    (counts(protections_added=0), [OK_CMD], [PASS_PROBE], "nothing hybrid or post-quantum was added"),
    (counts(classical_on_changed_lines=2), [OK_CMD], [PASS_PROBE], "2 classical name(s) sit on lines"),
    (counts(classical_on_changed_lines=None), [OK_CMD], [PASS_PROBE], "do not say which lines changed"),
])
def test_decide_is_unverified_when_something_was_not_checked(diff, commands, probes, needle):
    verdict, reasons = mv.decide(diff, commands, probes)
    assert verdict == "UNVERIFIED" and len(reasons) == 1 and needle in reasons[0]


def test_decide_adding_a_protection_is_progress_without_resolving_anything():
    # The usual first step puts a hybrid group in front and keeps the classical fallback.
    assert mv.decide(counts(resolved=0), [OK_CMD], [PASS_PROBE])[0] == "PASS"


def test_decide_a_failure_outranks_a_gap():
    verdict, reasons = mv.decide(counts(introduced=1), [], [PASS_PROBE])
    assert verdict == "FAIL" and "no test command was run" in reasons


def test_decide_no_probe_needs_a_reason():
    assert mv.decide(counts(), [OK_CMD], [], no_probe="a library; nothing listens")[0] == "PASS"
    assert mv.decide(counts(), [OK_CMD], [], no_probe="")[0] == "UNVERIFIED"


def test_decide_allow_no_progress_only_waives_the_progress_rule():
    nothing = dict(resolved=0, protections_added=0)
    assert mv.decide(counts(**nothing), [OK_CMD], [PASS_PROBE], True)[0] == "PASS"
    assert mv.decide(counts(**nothing, introduced=1), [OK_CMD], [PASS_PROBE], True)[0] == "FAIL"


def test_decide_allow_removal_waives_a_deleted_file_and_a_bare_removal_and_nothing_else():
    def verdict(**over):
        return mv.decide(counts(**over), [OK_CMD], [PASS_PROBE], allow_removal=True)[0]

    assert verdict(resolved_file_absent=1) == "PASS"
    assert verdict(protections_added=0) == "PASS"
    assert verdict(switch_offs_removed=1) == "PASS"
    assert verdict(resolved_file_unread=1) == "UNVERIFIED"      # a file the scan stopped reading
    assert verdict(files_no_longer_read=1) == "UNVERIFIED"
    assert verdict(files_unreadable=1) == "UNVERIFIED"
    assert verdict(files_too_large=1) == "UNVERIFIED"
    assert verdict(protections_removed=1) == "FAIL"


def test_decide_allow_kept_classical_waives_names_on_changed_lines_and_nothing_else():
    def verdict(**over):
        return mv.decide(counts(**over), [OK_CMD], [PASS_PROBE], allow_kept_classical=True)[0]

    assert verdict(classical_on_changed_lines=2) == "PASS"
    assert verdict(classical_on_changed_lines=None) == "PASS"
    assert verdict(classical_on_changed_lines=2, introduced=1) == "FAIL"
    assert verdict(resolved_file_absent=1) == "UNVERIFIED"


def test_decide_carries_extra_gaps():
    assert mv.decide(counts(), [OK_CMD], [PASS_PROBE], False, ["tracked files differ"]) == (
        "UNVERIFIED", ["tracked files differ"])


def test_run_command_records_the_exit_code_and_not_the_output():
    # The command prints "output-marker"; the string never appears in the command itself.
    r = mv.run_command("printf 'output-%s' marker; exit 7", 30)
    assert (r["exit_code"], r["outcome"], r["output_bytes"]) == (7, "failed", 13)
    assert "output-marker" not in json.dumps(r)
    assert mv.run_command("true", 30)["outcome"] == "passed"
    assert mv.run_command("sleep 5", 0.2)["outcome"] == "timed out"


def test_run_command_gives_the_command_no_input():
    # `cat` returns at once on an empty stdin; on an inherited one it would wait for the caller.
    assert mv.run_command("cat; true", 20)["outcome"] == "passed"


def test_run_command_does_not_wait_for_a_background_process_the_command_left_behind():
    import time
    started = time.monotonic()
    r = mv.run_command("sleep 30 & echo ok", 20)
    assert (r["outcome"], r["exit_code"], r["output_bytes"]) == ("passed", 0, 3)
    assert time.monotonic() - started < 10


# --- end to end in a git repository ----------------------------------------

def git(repo, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.test",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.test"}
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, files, message, delete=()):
    for rel in delete:
        (repo / rel).unlink()
    for rel, content in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "-q")
    base = commit(root, {"tls.conf": "groups X25519:P-256\n", "app.py": "print('ok')\n",
                         "legacy.py": "alg = 'RS256'\n"}, "classical")
    monkeypatch.chdir(root)
    return root, base


def run(args, capsys):
    code = mv.main(args)
    return code, json.loads(capsys.readouterr().out or "{}")


def verify(base, capsys, *extra, kept=True):
    return run(["--base-ref", base, "--test-cmd", "true", *NO_PROBE, *(KEPT if kept else []), *extra],
               capsys)


def test_git_mode_passes_a_real_migration_commit(repo, capsys):
    root, base = repo
    head = commit(root, HYBRID, "hybrid")
    code, receipt = verify(base, capsys)
    assert code == 0 and receipt["verdict"] == "PASS" and receipt["reasons"] == []
    assert receipt["inventory_source"] == {"kind": "git", "base": base, "head": head, "excludes": [],
                                           "tests_ran_in": "."}
    assert receipt["diff"]["resolved"] == 1 and receipt["diff"]["protections_added"] == 1
    assert receipt["resolved"][0]["now"] == "source"
    assert receipt["coverage"]["after"] == {"files_scanned": 3, "files_skipped": {}}
    assert receipt["waivers"] == {"no_probe": NO_PROBE[1], "allow_kept_classical": True,
                                  "allow_removal": False, "allow_no_progress": False}
    assert receipt["commands"][0]["outcome"] == "passed"
    assert receipt["evidence"] == "names and tests only"


# The inventory counts names per file. These are the cases a count cannot show.

def test_git_mode_a_classical_name_on_an_edited_line_must_be_accounted_for(repo, capsys):
    root, base = repo
    commit(root, HYBRID, "hybrid first, classical fallback kept on the same line")
    code, receipt = verify(base, capsys, kept=False)
    assert code == 3 and "1 classical name(s) sit on lines this change added or edited" in receipt["reasons"][0]
    assert receipt["classical_on_changed_lines"] == [
        {"path": "tls.conf", "line": 1, "rule": "x25519", "match": "X25519"}]
    assert verify(base, capsys)[0] == 0


def test_git_mode_a_use_that_replaces_another_in_the_same_file_does_not_pass_unseen(repo, capsys):
    # One RSA token signature is replaced, and a new one is added two lines
    # down. The file names RS256 once before and once after, so the count is
    # unchanged. The new line is what gives it away.
    root, base = repo
    base = commit(root, {"legacy.py": "def issue():\n    return sign(alg='RS256')\n\n\ndef other():\n    pass\n"},
                  "one classical token signature")
    commit(root, {"legacy.py": "def issue():\n    return sign(alg='ML-DSA-65')\n\n\ndef other():\n"
                               "    return sign(alg='RS256')\n"}, "migrate one, add another")
    code, receipt = verify(base, capsys, kept=False)
    assert code == 3 and receipt["diff"]["introduced"] == 0 and receipt["diff"]["resolved"] == 0
    assert len(receipt["reasons"]) == 1 and "sit on lines this change added or edited" in receipt["reasons"][0]
    assert receipt["classical_on_changed_lines"] == [
        {"path": "legacy.py", "line": 6, "rule": "jwt-alg", "match": "RS256"}]


def test_git_mode_a_classical_name_on_an_untouched_line_is_not_listed(repo, capsys):
    root, base = repo
    commit(root, {"tls.conf": "groups X25519:P-256\n# hybrid follows\nmore X25519MLKEM768\n"}, "append")
    code, receipt = verify(base, capsys, kept=False)
    assert code == 0 and receipt["classical_on_changed_lines"] == []


def test_git_mode_respelling_the_fallback_that_stays_is_not_a_new_use(repo, capsys):
    root, base = repo
    base = commit(root, {"openssl.cnf": "Groups = x25519:secp256r1\n"}, "lower-case group names")
    commit(root, {"openssl.cnf": "Groups = X25519MLKEM768:X25519:secp256r1\n"}, "hybrid first, respelled")
    code, receipt = verify(base, capsys)
    assert code == 0 and receipt["diff"]["introduced"] == 0 and receipt["diff"]["protections_added"] == 1


def test_git_mode_a_name_that_is_switched_off_is_not_a_protection(repo, capsys):
    root, base = repo
    commit(root, {"tls.conf": "groups default\ndisable_mlkem = true\n"}, "nothing post-quantum is in use")
    code, receipt = verify(base, capsys)
    assert code == 3 and receipt["diff"]["protections_added"] == 0
    assert any("nothing hybrid or post-quantum was added" in r for r in receipt["reasons"])


def test_git_mode_a_removed_switch_off_is_unverified_until_claimed(repo, capsys):
    # The head drops the line that refused SSLv3 and TLS 1.0. Whether something
    # stricter replaced it is not something the scanner can tell.
    root, base = repo
    base = commit(root, {"tls.py": "ctx.options |= ssl.OP_NO_SSLv3 | ssl.OP_NO_TLSv1\n"}, "old protocols refused")
    commit(root, {**HYBRID, "tls.py": "ctx = make_context()\n"}, "hybrid, and the refusals are gone")
    code, receipt = verify(base, capsys)
    assert code == 3 and "2 switch-off(s)" in receipt["reasons"][0]
    assert sorted(r["match"] for r in receipt["switch_offs_removed"]) == ["SSLv3", "TLSv1"]
    assert verify(base, capsys, "--allow-removal")[0] == 0


def test_git_mode_a_file_that_turned_binary_blocks_a_pass_even_with_no_finding_in_it(repo, capsys):
    root, base = repo
    commit(root, {**HYBRID, "app.py": b"print('ok')\nalgorithm = 'RS256'\n\x00"}, "hybrid, and app.py is now binary")
    code, receipt = verify(base, capsys, "--allow-removal")
    assert code == 3 and "not read at the head" in receipt["reasons"][0]
    assert receipt["files_no_longer_read"] == [{"path": "app.py", "now": "binary"}]


def test_git_mode_a_blob_that_cannot_be_read_blocks_a_pass(repo, capsys):
    root, base = repo
    commit(root, {**HYBRID, "new.conf": "algorithm = RSA-in-an-object-that-will-go-missing\n"}, "hybrid")
    oid = git(root, "rev-parse", "HEAD:new.conf")
    os.remove(root / ".git" / "objects" / oid[:2] / oid[2:])
    code, receipt = verify(base, capsys)
    assert code in (2, 3)                         # never a PASS, and never a FAIL it did not observe
    if code == 3:
        assert receipt["files_unreadable"] == ["after: new.conf"]


def test_git_mode_a_test_command_that_changes_the_tree_is_caught(repo, capsys):
    root, base = repo
    commit(root, HYBRID, "hybrid")
    code, receipt = run(["--base-ref", base, "--test-cmd", "echo 'groups X25519' > tls.conf", *NO_PROBE, *KEPT],
                        capsys)
    assert code == 3 and "tracked files differ" in receipt["reasons"][0]


def test_git_mode_a_file_that_was_too_large_and_then_changed_means_unverified(repo, capsys):
    root, base = repo
    base = commit(root, {"big.py": "alg = 'pass'\n" + "#" * 2000}, "a file over the limit used below")
    commit(root, {**HYBRID, "big.py": "alg = 'RS256'\n" + "#" * 2000}, "hybrid, and the big file changed")
    code, receipt = verify(base, capsys, "--max-bytes", "1000")
    assert code == 3 and receipt["files_too_large"] == ["big.py"]


def test_git_mode_a_submodule_at_another_revision_than_the_head_pins_is_caught(repo, capsys, tmp_path):
    # .gitmodules says "ignore = all", which makes a plain `git diff` silent
    # about the submodule. The tests would then run against a dependency the
    # head commit does not pin.
    root, base = repo
    dep = tmp_path / "dep"
    dep.mkdir()
    git(dep, "init", "-q")
    commit(dep, {"lib.txt": "one\n"}, "first")
    git(root, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(dep), "dep")
    git(root, "config", "-f", ".gitmodules", "submodule.dep.ignore", "all")
    commit(root, HYBRID, "hybrid, with a pinned dependency")
    assert verify(base, capsys)[0] == 0
    commit(root / "dep", {"lib.txt": "two\n"}, "the dependency moves on in the working tree")
    code, receipt = verify(base, capsys)
    assert code == 3 and "tracked files differ" in receipt["reasons"][0]


def test_git_mode_the_size_limit_applies_to_both_commits(repo, capsys):
    root, base = repo
    base = commit(root, {"big.py": "alg = 'RS256'\n" + "#" * 2000}, "a file over the limit used below")
    commit(root, HYBRID, "hybrid")
    code, receipt = verify(base, capsys, "--max-bytes", "1000")
    assert code == 0
    assert receipt["coverage"]["before"]["files_skipped"] == receipt["coverage"]["after"]["files_skipped"] \
        == {"too-large": 1}


# The base is where the branch started, not wherever the base branch is now.

def test_git_mode_compares_from_the_merge_base_when_the_base_branch_moved_on(repo, capsys):
    root, start = repo
    git(root, "checkout", "-q", "-b", "feature")
    commit(root, HYBRID, "hybrid, on the feature branch")
    git(root, "checkout", "-q", "-")
    moved_on = commit(root, {"new_on_main.py": "alg = 'ES384'\n"}, "the base branch gains a classical use")
    git(root, "checkout", "-q", "feature")
    code, receipt = verify(moved_on, capsys)
    # Compared with the tip of the base branch, the feature branch would be
    # credited with "resolving" ES384, which it never contained.
    assert code == 0 and receipt["inventory_source"]["base"] == start
    assert [r["path"] for r in receipt["resolved"]] == ["tls.conf"]
    assert "is not an ancestor of the head commit" in receipt["warnings"][0]


def test_git_mode_refuses_two_commits_with_no_common_history(repo, capsys):
    root, base = repo
    git(root, "checkout", "-q", "--orphan", "elsewhere")
    commit(root, {"x.py": "ML-KEM-768\n"}, "unrelated history")
    assert mv.main(["--base-ref", base, "--test-cmd", "true", *NO_PROBE]) == 2
    assert "share no history" in capsys.readouterr().err


def test_the_last_line_a_person_reads_says_what_a_pass_rests_on(repo, capsys):
    root, base = repo
    commit(root, HYBRID, "hybrid")
    assert mv.main(["--base-ref", base, "--test-cmd", "true", *NO_PROBE, *KEPT]) == 0
    assert capsys.readouterr().err.strip() == "PASS (names and tests only)"
    assert mv.main(["--base-ref", base, "--test-cmd", "true", *NO_PROBE]) == 3
    assert capsys.readouterr().err.startswith("UNVERIFIED\n  - ")


def test_git_mode_fails_a_commit_that_adds_a_classical_algorithm(repo, capsys):
    root, base = repo
    commit(root, {**HYBRID, "jwt.py": "alg = 'ES384'\n"}, "worse")
    code, receipt = verify(base, capsys)
    assert code == 1 and receipt["introduced"][0]["match"] == "ES384"


def test_git_mode_fails_when_the_projects_tests_fail(repo, capsys):
    root, base = repo
    commit(root, HYBRID, "hybrid")
    code, receipt = run(["--base-ref", base, "--test-cmd", "exit 1", *NO_PROBE, *KEPT], capsys)
    assert code == 1 and "test command failed" in receipt["reasons"][0]


def test_git_mode_is_unverified_without_tests_without_a_probe_and_with_uncommitted_changes(repo, capsys):
    root, base = repo
    commit(root, HYBRID, "hybrid")
    code, receipt = run(["--base-ref", base, *NO_PROBE, *KEPT], capsys)
    assert code == 3 and receipt["reasons"] == ["no test command was run"]
    code, receipt = run(["--base-ref", base, "--test-cmd", "true", *KEPT], capsys)
    assert code == 3 and "no endpoint was probed" in receipt["reasons"][0]
    (root / "app.py").write_text("print('edited after the commit')\n")
    code, receipt = verify(base, capsys)
    assert code == 3 and "tracked files differ" in receipt["reasons"][0]


def test_git_mode_is_unverified_when_the_head_ref_is_not_what_is_checked_out(repo, capsys):
    # The tests run on the working tree. Judging an older commit by them proves nothing.
    root, base = repo
    hybrid = commit(root, HYBRID, "hybrid")
    commit(root, {"app.py": "print('a later, unrelated change')\n"}, "later")
    code, receipt = verify(base, capsys, "--head-ref", hybrid)
    assert code == 3 and "tracked files differ" in receipt["reasons"][0]


def test_git_mode_reads_commits_not_the_working_tree(repo, capsys):
    # An untracked file with a classical algorithm must not count: the receipt
    # describes the head commit.
    root, base = repo
    commit(root, HYBRID, "hybrid")
    (root / "scratch.py").write_text("ES384\n")
    assert verify(base, capsys)[0] == 0


def test_git_mode_covers_the_whole_repository_from_a_subdirectory(repo, capsys, monkeypatch):
    # Started in docs/, the tool must still see the classical algorithm added at the root.
    root, base = repo
    commit(root, {**HYBRID, "docs/notes.cfg": "plain\n", "jwt.py": "alg = 'ES384'\n"}, "worse")
    monkeypatch.chdir(root / "docs")
    code, receipt = verify(base, capsys)
    assert code == 1 and receipt["introduced"][0]["path"] == "jwt.py"
    assert receipt["inventory_source"]["tests_ran_in"] == "docs"
    assert receipt["coverage"]["after"]["files_scanned"] == 5


def test_git_mode_sees_a_file_that_export_ignore_would_hide(repo, capsys):
    root, base = repo
    commit(root, {**HYBRID, ".gitattributes": "jwt.py export-ignore\n", "jwt.py": "alg = 'ES384'\n"}, "worse")
    code, receipt = verify(base, capsys)
    assert code == 1 and receipt["introduced"][0]["path"] == "jwt.py"


# A finding that is gone is only "resolved" if the file is still being read.

def test_git_mode_a_deleted_file_is_unverified_until_the_removal_is_claimed(repo, capsys):
    root, base = repo
    commit(root, HYBRID, "hybrid, and the legacy module is gone", delete=["legacy.py"])
    code, receipt = verify(base, capsys)
    assert code == 3 and "went away with their file" in receipt["reasons"][0]
    assert [r["now"] for r in receipt["resolved"] if r["path"] == "legacy.py"] == ["absent"]
    code, receipt = verify(base, capsys, "--allow-removal")
    assert code == 0 and receipt["waivers"]["allow_removal"] is True


@pytest.mark.parametrize("new_path,state", [
    ("vendor/legacy.py", "in-excluded-directory"),
    ("build/legacy.py", "in-excluded-directory"),
    ("legacy.md", "docs"),
    ("tests/legacy.py", "excluded-by-pattern"),
])
def test_git_mode_a_file_moved_where_the_scan_does_not_count_it_never_passes(repo, capsys, new_path, state):
    root, base = repo
    commit(root, {**HYBRID, new_path: "alg = 'RS256'\n"}, "moved", delete=["legacy.py"])
    for extra in ([], ["--allow-removal"]):
        code, receipt = verify(base, capsys, "--exclude", "tests", *extra)
        assert code == 3
        assert f"moved, not removed: legacy.py -> {new_path} ({state})" in receipt["reasons"]


def test_git_mode_a_file_moved_and_edited_is_still_recognised_as_moved(repo, capsys):
    root, base = repo
    base = commit(root, {"legacy.py": "".join(f"line_{i} = {i}\n" for i in range(30)) + "alg = 'RS256'\n"},
                  "a longer file")
    moved = "".join(f"line_{i} = {i}\n" for i in range(30)) + "alg = 'RS256'\n# one more line\n"
    commit(root, {**HYBRID, "vendor/legacy.py": moved}, "moved and edited", delete=["legacy.py"])
    code, receipt = verify(base, capsys, "--allow-removal")
    assert code == 3
    assert "moved, not removed: legacy.py -> vendor/legacy.py (in-excluded-directory)" in receipt["reasons"]


@pytest.mark.parametrize("flag", ["--skip-worktree", "--assume-unchanged"])
def test_git_mode_a_file_git_was_told_not_to_watch_means_unverified(repo, capsys, flag):
    # With either flag set, `git diff` reports no difference even though the
    # file on disk is not the committed one, so the tests ran on something else.
    root, base = repo
    commit(root, HYBRID, "hybrid")
    git(root, "update-index", flag, "tls.conf")
    (root / "tls.conf").write_text("groups X25519:P-256\n")
    code, receipt = verify(base, capsys)
    assert code == 3 and "marked assume-unchanged or skip-worktree" in receipt["reasons"][0]


def test_git_mode_a_new_file_too_large_to_read_means_unverified(repo, capsys):
    root, base = repo
    commit(root, {**HYBRID, "generated.py": "alg = 'ES384'\n" + "#" * 2000}, "hybrid, plus a big file")
    code, receipt = verify(base, capsys, "--max-bytes", "1000")
    assert code == 3 and "1 file(s) added or changed here are too large to read" in receipt["reasons"][0]
    assert receipt["files_too_large"] == ["generated.py"]
    assert verify(base, capsys, "--max-bytes", "5000")[0] == 1          # read, and it holds ES384
    assert verify(base, capsys, "--max-bytes", "1000", "--exclude", "generated.py")[0] == 0


@pytest.mark.parametrize("state", ["too-large", "binary"])
def test_git_mode_a_file_the_scan_stopped_reading_never_passes(repo, capsys, state):
    # The content is built here, not in the parameter list: pytest puts the
    # parameters in an environment variable, and a megabyte does not fit.
    content = {"too-large": "alg = 'RS256'\n" + "#" * (ci.DEFAULT_MAX_BYTES + 1),
               "binary": b"\x00alg = 'RS256'\n"}[state]
    root, base = repo
    commit(root, {**HYBRID, "legacy.py": content}, "hidden")
    code, receipt = verify(base, capsys, "--allow-removal")
    assert code == 3 and any("no longer read as source" in r for r in receipt["reasons"])
    assert [r["now"] for r in receipt["resolved"] if r["path"] == "legacy.py"] == [state]
    assert receipt["coverage"]["after"]["files_skipped"] == {state: 1}


def test_git_mode_removing_a_use_without_replacing_it_is_unverified_until_claimed(repo, capsys):
    root, base = repo
    commit(root, {"tls.conf": "groups X25519\n"}, "one curve fewer, nothing post-quantum")
    code, receipt = verify(base, capsys)
    assert code == 3 and "nothing hybrid or post-quantum was added" in receipt["reasons"][0]
    assert verify(base, capsys, "--allow-removal")[0] == 0


def test_git_mode_an_inventory_that_read_nothing_is_never_a_pass(repo, capsys):
    root, base = repo
    commit(root, HYBRID, "hybrid")
    code, receipt = verify(base, capsys, "--exclude", "*", "--allow-no-progress", "--allow-removal")
    assert code == 3 and "inventory read no file" in receipt["reasons"][0]
    assert receipt["coverage"]["after"]["files_scanned"] == 0


def test_git_mode_an_empty_head_commit_is_unverified_not_an_error(repo, capsys):
    root, base = repo
    commit(root, {}, "everything deleted", delete=["tls.conf", "app.py", "legacy.py"])
    code, receipt = verify(base, capsys, "--allow-removal")
    assert code == 3 and any("the after inventory read no file" in r for r in receipt["reasons"])


def test_git_mode_counts_a_symlink_and_does_not_follow_it(repo, capsys, tmp_path):
    root, base = repo
    outside = tmp_path / "outside.py"
    outside.write_text("ES384\n")
    os.symlink(outside, root / "link.py")
    commit(root, HYBRID, "hybrid, plus a link out of the repository")
    code, receipt = verify(base, capsys)
    assert code == 0 and receipt["coverage"]["after"]["files_skipped"] == {"symlink": 1}


def test_git_mode_applies_excludes_to_both_commits_and_records_them(repo, capsys):
    root, base = repo
    commit(root, {**HYBRID, "tests/fixture.py": "ES384\n"}, "hybrid")
    assert verify(base, capsys)[0] == 1                                          # the fixture counts
    for pattern in ("tests/*", "tests"):
        code, receipt = verify(base, capsys, "--exclude", pattern)
        assert code == 0 and receipt["inventory_source"]["excludes"] == [pattern]
        assert receipt["warnings"] == []
    code, receipt = verify(base, capsys, "--exclude", "test")                    # matches nothing
    assert code == 1 and receipt["warnings"] == ["--exclude 'test' matched no file in either commit"]


def test_git_mode_runs_the_probe(repo, capsys, fake_openssl, monkeypatch):
    root, base = repo
    commit(root, HYBRID, "hybrid")
    monkeypatch.setenv("FAKE_SCLIENT", HYBRID_HANDSHAKE)
    args = ["--base-ref", base, "--test-cmd", "true", "--probe", "example.test",
            "--openssl", fake_openssl, *KEPT]
    code, receipt = run(args, capsys)
    assert code == 0 and receipt["probes"][0]["verdict"] == "pass"
    assert receipt["evidence"] == "names, tests and a live handshake"
    assert receipt["probes"][0]["offered"].startswith("X25519MLKEM768")
    monkeypatch.setenv("FAKE_SCLIENT", CLASSICAL_HANDSHAKE)
    code, receipt = run(args, capsys)
    assert code == 1 and "probe failed" in receipt["reasons"][0]
    assert receipt["evidence"] == "names and tests only"        # a probe that failed is not evidence


# --- errors are exit 2, never a verdict ------------------------------------

@pytest.mark.parametrize("extra,needle", [
    (["--base-ref", "no-such-ref"], "not a commit"),
    (["--base-ref=--upload-pack=x"], "not a commit"),
    (["--base-ref", "HEAD", "--test-cmd", ""], "--test-cmd is empty"),
    (["--base-ref", "HEAD", "--test-cmd", "  "], "--test-cmd is empty"),
    (["--base-ref", "HEAD", "--no-probe", " "], "--no-probe needs a reason"),
    (["--base-ref", "HEAD", "--no-probe", "none", "--probe", "h"], "cannot be combined"),
    (["--base-ref", "HEAD", "--probe", "example.test:https"], "not a probe target"),
    (["--base-ref", "HEAD", "--timeout", "0"], "must be greater than zero"),
    (["--base-ref", "HEAD", "--probe-timeout", "-1"], "must be greater than zero"),
])
def test_git_mode_usage_errors(repo, capsys, extra, needle):
    assert mv.main(extra + ["--test-cmd", "true"]) == 2
    assert needle in capsys.readouterr().err


def test_outside_a_repository_is_an_error(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert mv.main(["--base-ref", "HEAD", "--test-cmd", "true"]) == 2
    assert "not inside a git repository" in capsys.readouterr().err


def test_a_failure_of_the_tool_is_exit_2_never_a_verdict(repo, capsys, monkeypatch):
    # exit 1 means FAIL and exit 3 means UNVERIFIED; a crash is neither
    root, base = repo
    commit(root, HYBRID, "hybrid")

    def broken(*_args):
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(mv, "run_command", broken)
    assert mv.main(["--base-ref", base, "--test-cmd", "true", *NO_PROBE, *KEPT]) == 2
    captured = capsys.readouterr()
    assert "RuntimeError: the disk went away" in captured.err and captured.out == ""


def test_the_receipt_cannot_be_written_is_an_error(repo, capsys):
    root, base = repo
    commit(root, HYBRID, "hybrid")
    # Without --out this run prints PASS. Nothing that reads as a verdict may
    # reach stdout when the receipt file could not be written.
    assert mv.main(["--base-ref", base, "--test-cmd", "true", *NO_PROBE, *KEPT]) == 0
    capsys.readouterr()
    assert mv.main(["--base-ref", base, "--test-cmd", "true", *NO_PROBE, *KEPT,
                    "--out", str(root / "no-such-dir" / "receipt.json")]) == 2
    assert capsys.readouterr().out == ""


# --- file mode -------------------------------------------------------------

def write_inventory(path, root, files, **scan):
    root.mkdir()
    for rel, content in files.items():
        (root / rel).write_text(content)
    path.write_text(json.dumps(ci.scan_tree(str(root), **scan)))


@pytest.fixture
def inventories(tmp_path):
    write_inventory(tmp_path / "b.json", tmp_path / "b", {"x.py": "RS256\n"})
    write_inventory(tmp_path / "a.json", tmp_path / "a", {"x.py": "ML-DSA-65\n"})
    return ["--before", str(tmp_path / "b.json"), "--after", str(tmp_path / "a.json")]


def test_file_mode_marks_the_inventories_as_supplied_by_the_caller(inventories, tmp_path, capsys):
    out = tmp_path / "receipt.json"
    code = mv.main([*inventories, "--test-cmd", "true", *NO_PROBE, "--out", str(out)])
    capsys.readouterr()
    receipt = json.loads(out.read_text())
    # Supplied inventories cannot say which lines changed, so that is a gap
    # until the caller claims to have read the change.
    assert code == 3 and "do not say which lines changed" in receipt["reasons"][0]
    assert receipt["classical_on_changed_lines"] is None
    code = mv.main([*inventories, "--test-cmd", "true", *NO_PROBE, *KEPT, "--out", str(out)])
    capsys.readouterr()
    receipt = json.loads(out.read_text())
    assert code == 0 and receipt["inventory_source"] == {"kind": "supplied by caller"}


def test_file_mode_an_empty_after_inventory_is_never_a_pass(tmp_path, capsys):
    write_inventory(tmp_path / "b.json", tmp_path / "b", {"x.py": "RS256\n"})
    write_inventory(tmp_path / "a.json", tmp_path / "a", {})
    code, receipt = run(["--before", str(tmp_path / "b.json"), "--after", str(tmp_path / "a.json"),
                         "--test-cmd", "true", *NO_PROBE, *KEPT, "--allow-removal"], capsys)
    assert code == 3 and "the after inventory read no file" in receipt["reasons"][0]


def test_file_mode_a_new_file_too_large_to_read_is_never_a_pass(tmp_path, capsys):
    write_inventory(tmp_path / "b.json", tmp_path / "b", {"tls.conf": "groups X25519\n"}, max_bytes=1000)
    write_inventory(tmp_path / "a.json", tmp_path / "a",
                    {"tls.conf": "groups X25519MLKEM768\n", "generated.conf": "signature=RS256\n" + "#" * 2000},
                    max_bytes=1000)
    code, receipt = run(["--before", str(tmp_path / "b.json"), "--after", str(tmp_path / "a.json"),
                         "--test-cmd", "true", *NO_PROBE, *KEPT], capsys)
    assert code == 3 and "too large to read" in receipt["reasons"][0]
    assert receipt["files_too_large"] == ["generated.conf"]


def test_file_mode_a_file_too_large_in_both_inventories_is_never_a_pass(tmp_path, capsys):
    # It may have changed between the two scans; supplied inventories cannot say.
    big = "signature=RS256\n" + "#" * 2000
    write_inventory(tmp_path / "b.json", tmp_path / "b", {"tls.conf": "groups X25519\n", "big.conf": big},
                    max_bytes=1000)
    write_inventory(tmp_path / "a.json", tmp_path / "a", {"tls.conf": "groups X25519MLKEM768\n", "big.conf": big},
                    max_bytes=1000)
    code, receipt = run(["--before", str(tmp_path / "b.json"), "--after", str(tmp_path / "a.json"),
                         "--test-cmd", "true", *NO_PROBE, *KEPT], capsys)
    assert code == 3 and receipt["files_too_large"] == ["big.conf"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a directory with no permissions")
def test_file_mode_a_directory_that_could_not_be_opened_is_never_a_pass(tmp_path, capsys):
    write_inventory(tmp_path / "b.json", tmp_path / "b", {"tls.conf": "groups X25519\n"})
    after = tmp_path / "a"
    (after / "config").mkdir(parents=True)
    (after / "tls.conf").write_text("groups X25519MLKEM768\n")
    (after / "config" / "app.conf").write_text("signature=RS256\n")
    os.chmod(after / "config", 0)
    try:
        (tmp_path / "a.json").write_text(json.dumps(ci.scan_tree(str(after))))
    finally:
        os.chmod(after / "config", 0o755)
    code, receipt = run(["--before", str(tmp_path / "b.json"), "--after", str(tmp_path / "a.json"),
                         "--test-cmd", "true", *NO_PROBE, *KEPT], capsys)
    assert code == 3 and "could not be read" in receipt["reasons"][0]
    assert receipt["files_unreadable"] == ["after: 1 directory(ies) that could not be opened"]


def test_file_mode_refuses_excludes_it_would_ignore(inventories, capsys):
    assert mv.main([*inventories, "--test-cmd", "true", "--exclude", "tests"]) == 2
    assert "--exclude applies with --base-ref" in capsys.readouterr().err


@pytest.mark.parametrize("args", [
    [], ["--before", "b.json"], ["--base-ref", "HEAD", "--before", "b.json", "--after", "a.json"]])
def test_usage_errors(args, capsys):
    assert mv.main(args + ["--test-cmd", "true"]) == 2
    capsys.readouterr()


@pytest.mark.parametrize("content", [None, "[]", "{", '{"schema": "other/1"}'])
def test_an_unreadable_inventory_is_an_error(inventories, tmp_path, capsys, content):
    bad = tmp_path / "bad.json"
    if content is not None:
        bad.write_text(content)
    assert mv.main(["--before", inventories[1], "--after", str(bad), "--test-cmd", "true"]) == 2
    capsys.readouterr()
