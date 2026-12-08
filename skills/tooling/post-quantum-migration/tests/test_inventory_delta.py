import json
import os
import subprocess

import pytest

import crypto_inventory as ci
import inventory_delta as delta

# The usual first step: the hybrid group goes first and the classical one stays
# as a fallback, on the same line.
HYBRID = {"tls.conf": "groups X25519MLKEM768:X25519\n"}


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


def run(base, capsys, *extra):
    code = delta.main(["--base-ref", base, *extra])
    return code, json.loads(capsys.readouterr().out or "{}")


def review(report, name):
    return report["review"][name]


# --- the three results ------------------------------------------------------

def test_clean_when_a_protection_is_added_on_its_own_line(repo, capsys):
    root, base = repo
    head = commit(root, {"tls.conf": "groups X25519:P-256\nmore X25519MLKEM768\n"}, "a hybrid group, appended")
    code, report = run(base, capsys)
    assert code == 0 and report["result"] == "CLEAN"
    assert report["source"] == {"base": base, "head": head, "excludes": [], "max_bytes": ci.DEFAULT_MAX_BYTES,
                                "renamed": {}}
    assert report["info"]["protections_added"] == [
        {"path": "tls.conf", "rule": "hybrid-tls-group", "match": "X25519MLKEM768", "count": 1}]
    assert report["worse"] == {"classical_added": [], "protections_removed": []}
    assert all(rows == [] for rows in report["review"].values())
    assert "does not run tests" in report["what_this_is"]


def test_worse_when_a_classical_name_is_added(repo, capsys):
    root, base = repo
    commit(root, {**HYBRID, "jwt.py": "alg = 'ES384'\n"}, "a new classical token algorithm")
    code, report = run(base, capsys)
    assert code == 1 and report["result"] == "WORSE"
    assert report["worse"]["classical_added"] == [{"path": "jwt.py", "rule": "jwt-alg", "match": "ES384", "count": 1}]


def test_worse_when_a_protection_is_gone(repo, capsys):
    root, base = repo
    hybrid = commit(root, HYBRID, "hybrid")
    commit(root, {"tls.conf": "groups X25519:P-256\n"}, "revert")
    code, report = run(hybrid, capsys)
    assert code == 1 and report["worse"]["protections_removed"][0]["match"] == "X25519MLKEM768"
    assert report["worse"]["classical_added"][0]["match"] == "P-256"


def test_review_when_a_classical_name_sits_on_a_changed_line(repo, capsys):
    # The fallback stays on the line that gained the hybrid group. Kept on
    # purpose, or a new use? The count cannot say; a reader has to.
    root, base = repo
    commit(root, HYBRID, "hybrid first, classical fallback kept on the same line")
    code, report = run(base, capsys)
    assert code == 3 and report["result"] == "REVIEW"
    assert review(report, "classical_on_changed_lines") == [
        {"path": "tls.conf", "line": 1, "rule": "x25519", "match": "X25519"}]
    assert report["info"]["classical_removed"] == [
        {"path": "tls.conf", "rule": "named-curve", "match": "P-256", "count": 1}]


def test_the_last_line_names_the_result_and_what_needs_a_reader(repo, capsys):
    root, base = repo
    commit(root, HYBRID, "hybrid")
    assert delta.main(["--base-ref", base]) == 3
    assert capsys.readouterr().err.strip() == "REVIEW\n  - classical_on_changed_lines: 1"


# --- what a count per file cannot show --------------------------------------

def test_a_use_that_replaces_another_in_the_same_file_is_listed(repo, capsys):
    # One RS256 is replaced and another is added two lines down. The file
    # names RS256 once before and once after. The new line gives it away.
    root, base = repo
    base = commit(root, {"legacy.py": "def issue():\n    return sign(alg='RS256')\n\n\ndef other():\n    pass\n"},
                  "one classical token signature")
    commit(root, {"legacy.py": "def issue():\n    return sign(alg='ML-DSA-65')\n\n\ndef other():\n"
                               "    return sign(alg='RS256')\n"}, "migrate one, add another")
    code, report = run(base, capsys)
    assert code == 3 and report["worse"]["classical_added"] == []
    assert review(report, "classical_on_changed_lines") == [
        {"path": "legacy.py", "line": 6, "rule": "jwt-alg", "match": "RS256"}]


def test_a_classical_name_on_an_untouched_line_is_not_listed(repo, capsys):
    root, base = repo
    commit(root, {"tls.conf": "groups X25519:P-256\n# hybrid follows\nmore X25519MLKEM768\n"}, "append")
    code, report = run(base, capsys)
    assert code == 0 and review(report, "classical_on_changed_lines") == []


def test_respelling_a_name_that_stays_is_not_a_change(repo, capsys):
    root, base = repo
    base = commit(root, {"openssl.cnf": "Groups = x25519:secp256r1\n"}, "lower-case group names")
    commit(root, {"openssl.cnf": "Groups = X25519MLKEM768:X25519:secp256r1\n"}, "hybrid first, respelled")
    code, report = run(base, capsys)
    assert code == 3 and report["worse"]["classical_added"] == []


# --- files that changed place -----------------------------------------------

def test_a_renamed_file_is_compared_with_itself(repo, capsys):
    root, base = repo
    text = "".join(f"line_{i} = {i}\n" for i in range(30)) + "alg = 'RS256'\n"
    base = commit(root, {"legacy.py": text}, "a longer file")
    commit(root, {"tokens.py": text + "# renamed\n"}, "renamed and lightly edited", delete=["legacy.py"])
    code, report = run(base, capsys)
    assert code == 0 and report["source"]["renamed"] == {"legacy.py": "tokens.py"}
    assert report["worse"]["classical_added"] == [] and review(report, "removed_with_file") == []


def test_a_deleted_file_is_a_review_item_not_a_fix(repo, capsys):
    root, base = repo
    commit(root, {}, "the legacy module is gone", delete=["legacy.py"])
    code, report = run(base, capsys)
    assert code == 3 and review(report, "removed_with_file") == [
        {"path": "legacy.py", "rule": "jwt-alg", "match": "RS256", "count": 1}]
    assert report["info"]["classical_removed"] == []


@pytest.mark.parametrize("new_path,listed", [
    ("vendor/legacy.py", [{"path": "vendor/legacy.py", "state": "in-excluded-directory"}]),
    ("legacy.md", []),                    # prose is read, so nothing was written out of sight
    ("tests/legacy.py", []),              # the caller excluded this path; the report records the exclude
])
def test_a_file_moved_away_is_a_name_that_left_with_its_file(repo, capsys, new_path, listed):
    root, base = repo
    commit(root, {new_path: "alg = 'RS256'\n"}, "moved", delete=["legacy.py"])
    code, report = run(base, capsys, "--exclude", "tests")
    assert code == 3 and review(report, "removed_with_file")[0]["path"] == "legacy.py"
    assert review(report, "changed_but_not_read") == listed


def test_a_protection_moved_where_the_scan_does_not_read_is_not_reported_as_removed(repo, capsys):
    # `git mv tls.conf vendor/tls.conf`, with the hybrid group intact. The tool
    # did not see a protection go; it stopped seeing the file.
    root, base = repo
    base = commit(root, {"tls.conf": "groups X25519MLKEM768\n"}, "hybrid")
    commit(root, {"vendor/tls.conf": "groups X25519MLKEM768\n"}, "moved to vendor", delete=["tls.conf"])
    code, report = run(base, capsys)
    assert code == 3 and report["worse"]["protections_removed"] == []
    assert review(report, "removed_with_file")[0]["match"] == "X25519MLKEM768"
    assert review(report, "changed_but_not_read") == [{"path": "vendor/tls.conf", "state": "in-excluded-directory"}]
@pytest.mark.parametrize("copy", ["sign = RSA\n", "sign = RSA\n# copied, then edited\n"])
def test_anything_written_where_the_scan_does_not_read_is_listed(repo, capsys, copy):
    # sign.conf now only includes the copy. The name left the file the scan
    # reads; the setting did not leave the system. The tool cannot follow an
    # include, so it lists what was written out of its sight, edited or not.
    root, base = repo
    base = commit(root, {"sign.conf": "sign = RSA\n"}, "a classical setting")
    commit(root, {"vendor/sign.conf": copy, "sign.conf": "include vendor/sign.conf\n"}, "moved behind an include")
    code, report = run(base, capsys)
    assert code == 3 and review(report, "changed_but_not_read") == [
        {"path": "vendor/sign.conf", "state": "in-excluded-directory"}]
def test_a_change_of_file_mode_alone_counts_as_a_change(repo, capsys):
    # Same bytes, so the same blob id. The file became executable.
    root, base = repo
    base = commit(root, {"tool.bin": b"\x7fELF\x00"}, "a binary")
    os.chmod(root / "tool.bin", 0o755)
    commit(root, {}, "made executable")
    code, report = run(base, capsys)
    assert code == 3 and review(report, "changed_but_not_read") == [{"path": "tool.bin", "state": "binary"}]


def test_an_exclude_covers_a_lockfile_a_link_and_a_skipped_directory_too(repo, capsys):
    root, base = repo
    os.symlink("app.py", root / "link")
    commit(root, {"package-lock.json": "{}\n", "vendor/lib.py": "RS256\n"}, "three files the scan does not read")
    code, report = run(base, capsys)
    assert code == 3 and [r["path"] for r in review(report, "changed_but_not_read")] == [
        "link", "package-lock.json", "vendor/lib.py"]
    code, report = run(base, capsys, "--exclude", "vendor", "--exclude", "package-lock.json", "--exclude", "link")
    assert code == 0 and review(report, "changed_but_not_read") == [] and report["warnings"] == []


def test_an_unread_file_this_change_did_not_touch_is_not_listed(repo, capsys):
    root, base = repo
    base = commit(root, {"vendor/legacy.py": "alg = 'RS256'\n", "logo.png": b"\x89PNG\x00"}, "unread files, there before")
    commit(root, {}, "the legacy module is gone", delete=["legacy.py"])
    code, report = run(base, capsys)
    assert review(report, "changed_but_not_read") == []
    assert review(report, "removed_with_file")[0]["path"] == "legacy.py"
def test_a_file_moved_into_the_scan_reads_as_new(repo, capsys):
    # The tool does not guess where content came from. A file that arrives
    # where the scan reads is reported as it now reads, names and all.
    root, base = repo
    base = commit(root, {"vendor/client.cfg": "group = MLKEM768\nold = ES384\n"}, "in a vendored file")
    commit(root, {"client.cfg": "group = MLKEM768\nold = ES384\n"}, "moved in", delete=["vendor/client.cfg"])
    code, report = run(base, capsys)
    assert code == 1 and report["worse"]["classical_added"][0]["path"] == "client.cfg"
    assert report["info"]["protections_added"][0]["path"] == "client.cfg"
def test_a_new_file_with_new_content_is_compared_as_usual(repo, capsys):
    root, base = repo
    commit(root, {"client.cfg": "group = X25519MLKEM768\n"}, "a new file, written here")
    code, report = run(base, capsys)
    assert code == 0 and report["info"]["protections_added"][0]["path"] == "client.cfg"


# --- files read on one side only --------------------------------------------

@pytest.mark.parametrize("state", ["too-large", "binary"])
def test_a_file_the_scan_stopped_reading_is_not_compared(repo, capsys, state):
    content = {"too-large": "alg = 'RS256'\n" + "#" * (ci.DEFAULT_MAX_BYTES + 1),
               "binary": b"\x00alg = 'RS256'\n"}[state]
    root, base = repo
    commit(root, {"legacy.py": content}, "no longer readable")
    code, report = run(base, capsys)
    assert code == 3 and report["info"]["classical_removed"] == []      # not "fixed": not read
    row = review(report, "not_comparable")[0]
    assert (row["path"], row["before"], row["after"]) == ("legacy.py", "source", state)


def test_a_protection_in_a_file_that_became_unreadable_is_not_reported_as_removed(repo, capsys):
    # The setting is untouched; padding pushed the file over the size limit.
    # The tool did not see the protection go. It did not see the file at all.
    root, base = repo
    base = commit(root, {"sign.conf": "sign = ML-DSA\n"}, "post-quantum signing")
    commit(root, {"sign.conf": "sign = ML-DSA\n" + "#" * 2000}, "padding")
    code, report = run(base, capsys, "--max-bytes", "1000")
    assert code == 3 and report["worse"]["protections_removed"] == []
    assert review(report, "not_comparable")[0]["path"] == "sign.conf"


def test_a_file_that_only_became_readable_is_not_compared(repo, capsys):
    root, base = repo
    base = commit(root, {"sign.conf": "signature=ML-DSA-65\nold=ES384\n" + "#" * 2000}, "in a big file")
    commit(root, {"sign.conf": "signature=ML-DSA-65\nold = ES384\n"}, "a comment trimmed, a line respaced")
    code, report = run(base, capsys, "--max-bytes", "1000")
    assert code == 3 and report["info"]["protections_added"] == [] and report["worse"]["classical_added"] == []
    assert review(report, "not_comparable")[0]["before"] == "too-large"
    assert review(report, "classical_on_changed_lines") == []        # listed once, as not comparable


def test_a_file_too_large_on_both_sides_that_changed_is_listed(repo, capsys):
    root, base = repo
    base = commit(root, {"big.py": "alg = 'pass'\n" + "#" * 2000}, "over the limit used below")
    commit(root, {"big.py": "alg = 'RS256'\n" + "#" * 2000}, "changed while unread")
    code, report = run(base, capsys, "--max-bytes", "1000")
    assert code == 3 and review(report, "changed_but_not_read") == [{"path": "big.py", "state": "too-large"}]
    assert run(base, capsys, "--max-bytes", "5000")[0] == 1               # read, and it holds RS256
def test_a_new_file_too_large_to_read_is_listed(repo, capsys):
    root, base = repo
    commit(root, {"generated.py": "alg = 'ES384'\n" + "#" * 2000}, "a big new file")
    code, report = run(base, capsys, "--max-bytes", "1000")
    assert code == 3 and review(report, "changed_but_not_read") == [{"path": "generated.py", "state": "too-large"}]
    assert run(base, capsys, "--max-bytes", "1000", "--exclude", "generated.py")[0] == 0
def test_a_blob_that_cannot_be_read_is_reported(repo, capsys):
    root, base = repo
    commit(root, {"new.conf": "algorithm = RSA-in-an-object-that-will-go-missing\n"}, "a new file")
    oid = git(root, "rev-parse", "HEAD:new.conf")
    os.remove(root / ".git" / "objects" / oid[:2] / oid[2:])
    code, report = run(base, capsys)
    assert code in (2, 3)                         # never CLEAN, and never WORSE it did not observe
    if code == 3:
        assert review(report, "not_comparable")[0]["why"] == "could not be read (after)"


def test_an_inventory_that_read_nothing_is_reported(repo, capsys):
    root, base = repo
    commit(root, HYBRID, "hybrid")
    code, report = run(base, capsys, "--exclude", "*")
    assert code == 3 and review(report, "inventory_read_no_file") == ["before", "after"]


# --- switch-offs ---------------------------------------------------------------

def test_a_removed_switch_off_is_a_review_item(repo, capsys):
    root, base = repo
    base = commit(root, {"tls.py": "ctx.options |= ssl.OP_NO_SSLv3 | ssl.OP_NO_TLSv1\n"}, "old protocols refused")
    commit(root, {"tls.py": "ctx = make_context()\n"}, "the refusals are gone")
    code, report = run(base, capsys)
    assert code == 3 and sorted(r["match"] for r in review(report, "switch_offs_removed")) == ["SSLv3", "TLSv1"]


def test_a_new_switch_off_is_a_review_item_because_the_scanner_knows_forms_not_meanings(repo, capsys):
    root, base = repo
    commit(root, {"nginx.conf": "ssl_ciphers HIGH:!kRSA;\n"}, "a cipher refused")
    code, report = run(base, capsys)
    assert code == 3 and review(report, "switch_offs_added") == [
        {"path": "nginx.conf", "rule": "rsa", "match": "RSA", "count": 1}]


def test_a_name_that_is_switched_off_is_not_a_protection(repo, capsys):
    root, base = repo
    commit(root, {"tls.conf": "groups X25519:P-256\ndisable_mlkem = true\n"}, "nothing post-quantum is in use")
    code, report = run(base, capsys)
    assert report["info"]["protections_added"] == []


# --- how the commits are read ------------------------------------------------

def test_reads_commits_not_the_working_tree(repo, capsys):
    root, base = repo
    commit(root, {"tls.conf": "groups X25519:P-256\nmore X25519MLKEM768\n"}, "hybrid")
    (root / "scratch.py").write_text("ES384\n")                            # untracked
    (root / "app.py").write_text("alg = 'ES384'\n")                        # uncommitted
    assert run(base, capsys)[0] == 0


def test_covers_the_whole_repository_from_a_subdirectory(repo, capsys, monkeypatch):
    root, base = repo
    commit(root, {"docs/notes.cfg": "plain\n", "jwt.py": "alg = 'ES384'\n"}, "worse, at the root")
    monkeypatch.chdir(root / "docs")
    code, report = run(base, capsys)
    assert code == 1 and report["worse"]["classical_added"][0]["path"] == "jwt.py"
    assert report["coverage"]["after"]["files_scanned"] == 5


def test_sees_a_file_that_export_ignore_would_hide(repo, capsys):
    root, base = repo
    commit(root, {".gitattributes": "jwt.py export-ignore\n", "jwt.py": "alg = 'ES384'\n"}, "worse")
    assert run(base, capsys)[0] == 1


def test_lists_a_new_symlink_and_does_not_follow_it(repo, capsys, tmp_path):
    root, base = repo
    outside = tmp_path / "outside.py"
    outside.write_text("ES384\n")
    os.symlink(outside, root / "link.py")
    commit(root, {"tls.conf": "groups X25519:P-256\nmore X25519MLKEM768\n"}, "a link out of the repository")
    code, report = run(base, capsys)
    assert code == 3 and report["worse"]["classical_added"] == []
    assert review(report, "changed_but_not_read") == [{"path": "link.py", "state": "symlink"}]
def test_a_head_ref_that_is_not_checked_out_is_the_commit_that_is_read(repo, capsys):
    root, base = repo
    appended = commit(root, {"tls.conf": "groups X25519:P-256\nmore X25519MLKEM768\n"}, "hybrid")
    commit(root, {"tls.conf": "groups X25519:P-256\n"}, "a later commit that undoes it")
    code, report = run(base, capsys, "--head-ref", appended)
    assert code == 0 and report["source"]["head"] == appended


def test_compares_from_the_merge_base_when_the_base_branch_moved_on(repo, capsys):
    root, start = repo
    git(root, "checkout", "-q", "-b", "feature")
    commit(root, {"tls.conf": "groups X25519:P-256\nmore X25519MLKEM768\n"}, "hybrid, on the feature branch")
    git(root, "checkout", "-q", "-")
    moved_on = commit(root, {"new_on_main.py": "alg = 'ES384'\n"}, "the base branch gains a classical use")
    git(root, "checkout", "-q", "feature")
    code, report = run(moved_on, capsys)
    # Against the tip of the base branch, the feature branch would look as if
    # it had removed ES384, which it never contained.
    assert code == 0 and report["source"]["base"] == start
    assert review(report, "removed_with_file") == []
    assert "is not an ancestor of the head commit" in report["warnings"][0]


def test_a_git_replacement_does_not_stand_in_for_the_commit_named(repo, capsys):
    # `git replace` makes git show another object in place of this commit.
    # The report names the commit id, so it must read that commit's own tree.
    root, base = repo
    real = commit(root, {"jwt.py": "alg = 'ES384'\n"}, "worse")
    git(root, "checkout", "-q", "--detach", base)
    fake = commit(root, {"tls.conf": "groups X25519:P-256\nmore X25519MLKEM768\n"}, "what the replacement shows")
    git(root, "replace", real, fake)
    code, report = run(base, capsys, "--head-ref", real)
    assert code == 1 and report["worse"]["classical_added"][0]["match"] == "ES384"


def test_two_paths_that_differ_only_in_bytes_that_are_not_utf8_stay_two_files(repo, capsys):
    # Git paths are bytes. Decoded carelessly, "a\xe9.conf" and "a\xf6.conf"
    # become the same name, and a protection moved from one to the other
    # looks like nothing happened.
    root, base = repo
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.test",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.test"}

    def put(path: bytes, content: bytes):
        oid = subprocess.run(["git", "-C", str(root), "hash-object", "-w", "--stdin"], input=content,
                             capture_output=True, check=True).stdout.decode().strip()
        subprocess.run([b"git", b"-C", os.fsencode(str(root)), b"update-index", b"--add", b"--cacheinfo",
                        b"100644," + oid.encode() + b"," + path], check=True, capture_output=True, env=env)

    def commit_index(message):
        subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", message], check=True,
                       capture_output=True, env=env)
        return git(root, "rev-parse", "HEAD")

    put(b"a\xe9.conf", b"groups X25519MLKEM768\n")
    put(b"a\xf6.conf", b"groups none\n")
    first = commit_index("two files")
    put(b"a\xe9.conf", b"groups none\n")
    put(b"a\xf6.conf", b"groups X25519MLKEM768\n")
    commit_index("the protection moves from one to the other")
    code, report = run(first, capsys)
    assert report["coverage"]["after"]["files_scanned"] == report["coverage"]["before"]["files_scanned"] == 5
    assert code == 1 and len(report["worse"]["protections_removed"]) == 1


def test_a_repository_setting_cannot_turn_an_unchanged_line_into_a_changed_one(repo, capsys):
    root, base = repo
    base = commit(root, {"tls.conf": "# before\ngroup = X25519\n# after\n"}, "three lines")
    commit(root, {"tls.conf": "# before, edited\ngroup = X25519\n# after, edited\n"}, "the lines around it change")
    git(root, "config", "diff.interHunkContext", "1")
    code, report = run(base, capsys)
    assert code == 0 and review(report, "classical_on_changed_lines") == []


def test_a_partial_clone_is_not_made_to_fetch(repo, capsys, tmp_path, monkeypatch):
    # In a clone made without file contents, reading a file would fetch it
    # from the remote and write a pack. The tool reads what is there and
    # reports the rest as unreadable.
    root, base = repo
    commit(root, {"tls.conf": "groups X25519:P-256\nmore X25519MLKEM768\n"}, "hybrid")
    git(root, "config", "uploadpack.allowFilter", "true")
    clone = tmp_path / "partial"
    git(tmp_path, "clone", "-q", "--filter=blob:none", "--no-checkout", f"file://{root}", str(clone))
    packs = sorted((clone / ".git" / "objects" / "pack").glob("*.pack"))
    monkeypatch.chdir(clone)
    code, report = run(base, capsys)
    assert sorted((clone / ".git" / "objects" / "pack").glob("*.pack")) == packs
    assert code == 3 and review(report, "not_comparable")
    assert review(report, "not_comparable")[0]["why"] == "could not be read (before and after)"


def test_a_partial_clone_with_a_file_deleted_and_another_added_still_gets_a_report(repo, capsys, tmp_path,
                                                                                   monkeypatch):
    # Looking for a rename that was also edited means reading both files, and
    # here they are not present. The tool settles for exact renames and says so.
    root, base = repo
    commit(root, {"renamed.py": "alg = 'RS256'\n# and edited\n"}, "renamed and edited", delete=["legacy.py"])
    git(root, "config", "uploadpack.allowFilter", "true")
    clone = tmp_path / "partial"
    git(tmp_path, "clone", "-q", "--filter=blob:none", "--no-checkout", f"file://{root}", str(clone))
    monkeypatch.chdir(clone)
    code, report = run(base, capsys)
    assert code == 3 and any("only exact renames were recognised" in w for w in report["warnings"])


def test_git_location_variables_from_the_caller_do_not_reach_git(repo, capsys, monkeypatch, tmp_path):
    root, base = repo
    commit(root, {"tls.conf": "groups X25519:P-256\nmore X25519MLKEM768\n"}, "hybrid")
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "no-such-index"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "no-such-repository"))
    assert run(base, capsys)[0] == 0


def test_the_callers_repository_is_left_byte_for_byte_alone(repo, capsys):
    root, base = repo
    commit(root, {"tls.conf": "groups X25519:P-256\nmore X25519MLKEM768\n"}, "hybrid")
    os.utime(root / "app.py", (1, 1))                    # stale stat data: git would refresh the index
    index = (root / ".git" / "index").read_bytes()
    assert run(base, capsys)[0] == 0
    assert (root / ".git" / "index").read_bytes() == index
    assert git(root, "worktree", "list").count("\n") == 0


def test_applies_excludes_to_both_commits_and_records_them(repo, capsys):
    root, base = repo
    commit(root, {"tests/fixture.py": "ES384\n"}, "a fixture")
    assert run(base, capsys)[0] == 1
    for pattern in ("tests/*", "tests"):
        code, report = run(base, capsys, "--exclude", pattern)
        assert code == 0 and report["source"]["excludes"] == [pattern] and report["warnings"] == []
    code, report = run(base, capsys, "--exclude", "test")
    assert code == 1 and report["warnings"] == ["--exclude 'test' matched no file in either commit"]
    # two patterns that cover the same file are both matched
    code, report = run(base, capsys, "--exclude", "tests", "--exclude", "tests/fixture.py")
    assert code == 0 and report["warnings"] == []


# --- errors are exit 2, never a result -----------------------------------------

@pytest.mark.parametrize("args,needle", [
    ([], "--base-ref is required"),
    (["--base-ref", "no-such-ref"], "not a commit"),
    (["--base-ref=--upload-pack=x"], "not a commit"),
])
def test_usage_errors(repo, capsys, args, needle):
    assert delta.main(args) == 2
    assert needle in capsys.readouterr().err


def test_two_commits_with_no_common_history_are_refused(repo, capsys):
    root, base = repo
    git(root, "checkout", "-q", "--orphan", "elsewhere")
    commit(root, {"x.py": "ML-KEM-768\n"}, "unrelated history")
    assert delta.main(["--base-ref", base]) == 2
    assert "share no history" in capsys.readouterr().err


def test_outside_a_repository_is_an_error(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert delta.main(["--base-ref", "HEAD"]) == 2
    assert "not inside a git repository" in capsys.readouterr().err


def test_a_failure_of_the_tool_is_exit_2_never_a_result(repo, capsys, monkeypatch):
    root, base = repo
    commit(root, HYBRID, "hybrid")

    def broken(*_args):
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(delta, "renames", broken)
    assert delta.main(["--base-ref", base]) == 2
    captured = capsys.readouterr()
    assert "RuntimeError: the disk went away" in captured.err and captured.out == ""


def test_nothing_reads_as_a_result_when_the_report_cannot_be_written(repo, capsys):
    root, base = repo
    commit(root, {"tls.conf": "groups X25519:P-256\nmore X25519MLKEM768\n"}, "hybrid")
    assert delta.main(["--base-ref", base, "--out", str(root / "no-such-dir" / "report.json")]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "CLEAN" not in captured.err


def test_a_reader_that_went_away_is_exit_2_with_no_result_line(repo, tmp_path):
    # stdout is a pipe whose reader has closed. The report could not be
    # delivered, so there is no result to announce.
    root, base = repo
    commit(root, {"tls.conf": "groups X25519:P-256\nmore X25519MLKEM768\n"}, "hybrid")
    script = os.path.join(os.path.dirname(os.path.abspath(delta.__file__)), "inventory_delta.py")
    reader, writer = os.pipe()
    os.close(reader)
    try:
        r = subprocess.run(["python3", script, "--base-ref", base], stdout=writer, stderr=subprocess.PIPE,
                           text=True, cwd=root)
    finally:
        os.close(writer)
    assert r.returncode == 2 and "CLEAN" not in r.stderr
