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
         "files_newly_read": 0,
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
    (counts(files_newly_read=1), [OK_CMD], [PASS_PROBE], "skipped at the base"),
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
    assert verdict(files_newly_read=1) == "UNVERIFIED"
    assert verdict(protections_removed=1) == "FAIL"


def test_decide_allow_kept_classical_waives_names_on_changed_lines_and_nothing_else():
    def verdict(**over):
        return mv.decide(counts(**over), [OK_CMD], [PASS_PROBE], allow_kept_classical=True)[0]

    assert verdict(classical_on_changed_lines=2) == "PASS"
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
                                           "max_bytes": ci.DEFAULT_MAX_BYTES}
    assert receipt["tests_ran_in"] == {"checkout": "a clean checkout of the head commit", "subdirectory": "."}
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


# The tests run in a clean checkout of the head commit that the tool makes.

def test_the_tests_run_on_the_committed_files_not_on_what_is_in_the_working_tree(repo, capsys):
    # The head commit's check fails. An uncommitted edit makes it pass, and the
    # test command even restores the file afterwards so the tree looks clean.
    # None of that reaches a checkout the tool made itself.
    root, base = repo
    commit(root, {**HYBRID, "config.ini": "test_mode=broken\n"}, "hybrid, and a setting the check rejects")
    (root / "config.ini").write_text("test_mode=working\n")
    command = "grep -qx 'test_mode=working' config.ini && git restore config.ini"
    code, receipt = run(["--base-ref", base, "--test-cmd", command, *NO_PROBE, *KEPT], capsys)
    assert code == 1 and "test command failed" in receipt["reasons"][0]
    assert "uncommitted changes" in receipt["warnings"][0]
    assert (root / "config.ini").read_text() == "test_mode=working\n"      # the caller's file was not touched


@pytest.mark.parametrize("flag", ["--skip-worktree", "--assume-unchanged"])
def test_a_file_git_was_told_not_to_watch_cannot_stand_in_for_the_committed_one(repo, capsys, flag):
    root, base = repo
    commit(root, {**HYBRID, "config.ini": "test_mode=broken\n"}, "hybrid, and a setting the check rejects")
    git(root, "update-index", flag, "config.ini")
    (root / "config.ini").write_text("test_mode=working\n")
    code, _ = run(["--base-ref", base, "--test-cmd", "grep -qx 'test_mode=working' config.ini",
                   *NO_PROBE, *KEPT], capsys)
    assert code == 1


def test_a_test_command_cannot_change_the_callers_tree_and_the_checkout_is_removed(repo, capsys):
    root, base = repo
    commit(root, HYBRID, "hybrid")
    code, receipt = run(["--base-ref", base, "--test-cmd", "pwd > where.txt; echo 'groups X25519' > tls.conf",
                         *NO_PROBE, *KEPT], capsys)
    assert code == 0 and receipt["warnings"] == []
    assert (root / "tls.conf").read_text() == HYBRID["tls.conf"] and not (root / "where.txt").exists()
    assert git(root, "status", "--porcelain") == ""
    assert len(git(root, "worktree", "list").splitlines()) == 1


def test_a_checkout_hook_of_the_callers_repository_does_not_run_in_the_clean_checkout(repo, capsys, tmp_path):
    root, base = repo
    commit(root, HYBRID, "hybrid")
    # The repository names its own hooks directory, so the test does not
    # depend on where this machine's git looks for hooks by default.
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    hook = hooks / "post-checkout"
    hook.write_text("#!/bin/sh\necho planted > planted.txt\n")
    hook.chmod(0o755)
    git(root, "config", "core.hooksPath", str(hooks))
    code, receipt = run(["--base-ref", base, "--test-cmd", "test ! -e planted.txt", *NO_PROBE, *KEPT], capsys)
    assert code == 0 and receipt["commands"][0]["outcome"] == "passed"


def test_git_location_variables_from_the_caller_do_not_reach_the_tool_or_the_tests(repo, capsys, monkeypatch,
                                                                                  tmp_path):
    # A git hook sets these. Left in place they would point git somewhere else.
    root, base = repo
    commit(root, HYBRID, "hybrid")
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "no-such-index"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    code, receipt = run(["--base-ref", base, "--test-cmd", "git diff --quiet HEAD && test -z \"$GIT_WORK_TREE\"",
                         *NO_PROBE, *KEPT], capsys)
    assert code == 0 and receipt["commands"][0]["outcome"] == "passed"


def test_the_clean_checkout_is_complete_even_when_the_callers_is_sparse(repo, capsys):
    # A new worktree inherits the repository's sparse settings. The tests must
    # still get every tracked file, and the caller's checkout must stay sparse.
    root, base = repo
    commit(root, {**HYBRID, "src/kept.py": "pass\n", "other/dropped.py": "pass\n"}, "hybrid")
    git(root, "sparse-checkout", "set", "--no-cone", "/*", "!/other/")
    assert not (root / "other").exists()
    code, receipt = run(["--base-ref", base, "--test-cmd", "test -f other/dropped.py && test -f src/kept.py",
                         *NO_PROBE, *KEPT], capsys)
    assert code == 0 and receipt["reasons"] == []
    assert not (root / "other").exists() and git(root, "status", "--porcelain") == ""


def test_a_clean_checkout_that_stays_incomplete_means_unverified(repo, capsys, monkeypatch):
    root, base = repo
    commit(root, {**HYBRID, "other/dropped.py": "pass\n"}, "hybrid")
    git(root, "sparse-checkout", "set", "--no-cone", "/*", "!/other/")
    real = mv._git
    monkeypatch.setattr(mv, "_git", lambda top, *a, **k: real(top, "version") if "disable" in a
                        else real(top, *a, **k))                         # switching sparseness off has no effect
    code, receipt = run(["--base-ref", base, "--test-cmd", "true", *NO_PROBE, *KEPT], capsys)
    assert code == 3 and "does not hold every tracked file" in receipt["reasons"][0]


def test_a_command_can_reach_the_callers_checkout_only_by_naming_it(repo, capsys):
    root, base = repo
    commit(root, {**HYBRID, ".gitignore": "local.env\n"}, "hybrid")
    (root / "local.env").write_text("TOKEN=placeholder\n")
    assert run(["--base-ref", base, "--test-cmd", "test -f local.env", *NO_PROBE, *KEPT], capsys)[0] == 1
    code, receipt = run(["--base-ref", base, "--test-cmd", 'test -f "$MIGRATION_VERIFY_ORIGIN/local.env"',
                         *NO_PROBE, *KEPT], capsys)
    assert code == 0 and "MIGRATION_VERIFY_ORIGIN" in receipt["commands"][0]["command"]
def test_git_mode_a_file_that_was_too_large_and_then_changed_means_unverified(repo, capsys):
    root, base = repo
    base = commit(root, {"big.py": "alg = 'pass'\n" + "#" * 2000}, "a file over the limit used below")
    commit(root, {**HYBRID, "big.py": "alg = 'RS256'\n" + "#" * 2000}, "hybrid, and the big file changed")
    code, receipt = verify(base, capsys, "--max-bytes", "1000")
    assert code == 3 and receipt["files_too_large"] == ["big.py"]


@pytest.fixture
def with_submodule(repo, tmp_path, monkeypatch):
    """The repo fixture plus a head commit that pins a submodule at "one"."""
    root, base = repo
    # git refuses to clone a submodule from a local path unless told otherwise
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "protocol.file.allow")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "always")
    dep = tmp_path / "dep"
    dep.mkdir()
    git(dep, "init", "-q")
    commit(dep, {"lib.txt": "one\n"}, "first")
    git(root, "submodule", "add", "-q", str(dep), "dep")
    git(root, "config", "-f", ".gitmodules", "submodule.dep.ignore", "all")
    commit(root, HYBRID, "hybrid, with a pinned dependency")
    return root, base, dep


def test_the_tests_see_the_submodule_revision_the_head_commit_pins(with_submodule, capsys):
    # In the caller's tree the dependency has moved on, and .gitmodules says
    # "ignore = all", so git reports nothing. The tests still get the pinned one.
    root, base, _dep = with_submodule
    commit(root / "dep", {"lib.txt": "two\n"}, "the dependency moves on in the working tree")
    pinned = ["--base-ref", base, "--test-cmd", "grep -qx one dep/lib.txt", *NO_PROBE, *KEPT]
    assert run(pinned, capsys)[0] == 0
    moved_on = ["--base-ref", base, "--test-cmd", "grep -qx two dep/lib.txt", *NO_PROBE, *KEPT]
    assert run(moved_on, capsys)[0] == 1


def test_the_tests_get_a_submodule_the_caller_never_initialised(with_submodule, capsys, tmp_path, monkeypatch):
    root, base, _dep = with_submodule
    clone = tmp_path / "plain-clone"
    git(tmp_path, "clone", "-q", str(root), str(clone))
    assert git(clone, "submodule", "status").startswith("-")              # not initialised here
    monkeypatch.chdir(clone)
    assert run(["--base-ref", base, "--test-cmd", "grep -qx one dep/lib.txt", *NO_PROBE, *KEPT], capsys)[0] == 0


def test_a_submodule_that_cannot_be_checked_out_means_unverified(with_submodule, capsys, monkeypatch):
    root, base, dep = with_submodule
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "never")                      # the clone of the submodule now fails
    code, receipt = run(["--base-ref", base, "--test-cmd", "true", *NO_PROBE, *KEPT], capsys)
    assert code == 3 and "submodule(s) (dep) could not be checked out" in receipt["reasons"][0]
def test_git_mode_the_size_limit_applies_to_both_commits(repo, capsys):
    root, base = repo
    base = commit(root, {"big.py": "alg = 'RS256'\n" + "#" * 2000}, "a file over the limit used below")
    commit(root, HYBRID, "hybrid")
    code, receipt = verify(base, capsys, "--max-bytes", "1000")
    assert code == 0
    assert receipt["coverage"]["before"]["files_skipped"] == receipt["coverage"]["after"]["files_skipped"] \
        == {"too-large": 1}


# The base is where the branch started, not wherever the base branch is now.

def test_git_mode_a_file_that_only_became_readable_is_not_a_protection_added(repo, capsys):
    # sign.conf already said ML-DSA-65 at the base, in a file over the size
    # limit. The head trims a comment, the file is now read, and the setting
    # is newly VISIBLE. That is not migration progress.
    root, base = repo
    base = commit(root, {"sign.conf": "signature=ML-DSA-65\n" + "#" * 2000}, "already post-quantum, in a big file")
    commit(root, {"sign.conf": "signature=ML-DSA-65\n"}, "only a comment trimmed")
    code, receipt = verify(base, capsys, "--max-bytes", "1000")
    assert code == 1 and receipt["diff"]["protections_added"] == 0       # no progress
    assert receipt["files_newly_read"] == ["sign.conf"]
    assert any("skipped at the base" in r for r in receipt["reasons"])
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


def test_git_mode_is_unverified_without_tests_and_without_a_probe(repo, capsys):
    root, base = repo
    commit(root, HYBRID, "hybrid")
    code, receipt = run(["--base-ref", base, *NO_PROBE, *KEPT], capsys)
    assert code == 3 and receipt["reasons"] == ["no test command was run"]
    code, receipt = run(["--base-ref", base, "--test-cmd", "true", *KEPT], capsys)
    assert code == 3 and "no endpoint was probed" in receipt["reasons"][0]


def test_git_mode_an_uncommitted_change_is_reported_and_is_not_in_the_receipt(repo, capsys):
    root, base = repo
    commit(root, HYBRID, "hybrid")
    (root / "app.py").write_text("alg = 'ES384'  # edited after the commit\n")
    code, receipt = verify(base, capsys)
    assert code == 0 and receipt["diff"]["introduced"] == 0
    assert receipt["warnings"] == ["the working tree has uncommitted changes; they are not in the head "
                                   "commit, so they are not in this receipt"]
def test_git_mode_a_head_ref_that_is_not_checked_out_gets_its_own_tests(repo, capsys):
    # The receipt is for --head-ref. Its tests run on that commit, not on the
    # later one that happens to be checked out.
    root, base = repo
    hybrid = commit(root, {**HYBRID, "check.sh": "grep -q MLKEM tls.conf\n"}, "hybrid")
    commit(root, {"tls.conf": "groups X25519:P-256\n"}, "a later commit that undoes it")
    assert run(["--base-ref", base, "--head-ref", hybrid, "--test-cmd", "sh check.sh", *NO_PROBE, *KEPT],
               capsys)[0] == 0
    assert run(["--base-ref", base, "--test-cmd", "sh check.sh", *NO_PROBE, "--allow-no-progress"],
               capsys)[0] == 1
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
    assert receipt["tests_ran_in"]["subdirectory"] == "docs"
    # the tests start in the same subdirectory of the clean checkout
    code, receipt = run(["--base-ref", base, "--test-cmd", "test -f notes.cfg && test -f ../jwt.py",
                         *NO_PROBE, *KEPT], capsys)
    assert receipt["commands"][0]["outcome"] == "passed"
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


def test_git_mode_a_copy_that_was_already_there_does_not_make_a_deletion_a_move(repo, capsys):
    # vendor/legacy.py held the same bytes at the base and is untouched. Deleting
    # legacy.py is then a deletion, which --allow-removal can claim.
    root, base = repo
    base = commit(root, {"vendor/legacy.py": "alg = 'RS256'\n"}, "a vendored copy that was always there")
    commit(root, HYBRID, "hybrid, and the legacy module is gone", delete=["legacy.py"])
    code, receipt = verify(base, capsys, "--allow-removal")
    assert code == 0 and receipt["reasons"] == []


def test_git_mode_a_file_moved_and_edited_is_still_recognised_as_moved(repo, capsys):
    root, base = repo
    base = commit(root, {"legacy.py": "".join(f"line_{i} = {i}\n" for i in range(30)) + "alg = 'RS256'\n"},
                  "a longer file")
    moved = "".join(f"line_{i} = {i}\n" for i in range(30)) + "alg = 'RS256'\n# one more line\n"
    commit(root, {**HYBRID, "vendor/legacy.py": moved}, "moved and edited", delete=["legacy.py"])
    code, receipt = verify(base, capsys, "--allow-removal")
    assert code == 3
    assert "moved, not removed: legacy.py -> vendor/legacy.py (in-excluded-directory)" in receipt["reasons"]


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
    # and one probe that passed does not speak for another that failed
    real = mv.tls_probe.probe
    monkeypatch.setattr(mv.tls_probe, "probe", lambda target, *rest: (
        {**real(target, *rest), "verdict": "pass", "reason": "scripted"} if target.startswith("good")
        else real(target, *rest)))
    code, receipt = run([*args, "--probe", "good.example.test"], capsys)
    assert code == 1 and [p["verdict"] for p in receipt["probes"]] == ["fail", "pass"]
    assert receipt["evidence"] == "names and tests only"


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


def test_the_base_ref_is_required(repo, capsys):
    assert mv.main(["--test-cmd", "true"]) == 2
    assert "--base-ref is required" in capsys.readouterr().err
