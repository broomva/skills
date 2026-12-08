"""`scan <repository> --commit <commit>` reads a commit from git's object store.

The contract these tests hold it to: the inventory is of the COMMIT. Every
path in the commit's tree is listed with what became of it, the file contents
are the ones git stores for that commit, and nothing on disk plays a part.
"""
import json
import os
import subprocess
import sys

import pytest

import crypto_inventory as ci

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.test",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.test"}
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "crypto_inventory.py")


def git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=ENV)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, files, message="change"):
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


def put(repo, path: bytes, content: bytes, mode: bytes = b"100644"):
    """Add a tree entry without creating a file: for paths a filesystem cannot hold."""
    oid = subprocess.run(["git", "-C", str(repo), "hash-object", "-w", "--stdin"], input=content,
                         capture_output=True, check=True).stdout.strip()
    subprocess.run([b"git", b"-C", os.fsencode(str(repo)), b"update-index", b"--add", b"--cacheinfo",
                    mode + b"," + oid + b"," + path], check=True, capture_output=True, env=ENV)


def commit_index(repo, message="index"):
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", message], check=True, capture_output=True, env=ENV)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "-q")
    head = commit(root, {"app/main.py": "alg = 'RS256'\n", "deploy/tls.conf": "ssl_protocols TLSv1.2;\n"}, "base")
    return root, head


def names(inv):
    return [(f["path"], f["match"]) for f in inv["findings"]]


def run_cli(*args, env=None):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, timeout=120,
                          env=env or os.environ)


# --- the inventory is of the commit ------------------------------------------

def test_the_inventory_names_the_commit_it_is_of(repo):
    root, head = repo
    inv = ci.scan_commit(str(root), "HEAD")
    assert inv["commit"] == head and len(head) == 40
    assert inv == ci.scan_commit(str(root), head)
    assert inv["files"] == {"app/main.py": "source", "deploy/tls.conf": "source"}
    assert names(inv) == [("app/main.py", "RS256"), ("deploy/tls.conf", "TLSv1.2")]


def test_nothing_on_disk_plays_a_part(repo):
    # An uncommitted edit, an untracked file, an ignored file and a deleted
    # file are all states of the directory, not of the commit.
    root, head = repo
    before = ci.scan_commit(str(root), head)
    (root / "app" / "main.py").write_text("alg = 'none'\n")
    (root / "untracked.py").write_text("ES384\n")
    (root / ".git" / "info" / "exclude").write_text("ignored.py\n")
    (root / "ignored.py").write_text("ES512\n")
    (root / "deploy" / "tls.conf").unlink()
    assert ci.scan_commit(str(root), head) == before


def test_a_commit_that_is_not_checked_out_is_read(repo):
    root, head = repo
    later = commit(root, {"jwt.py": "alg = 'ES384'\n"}, "later")
    assert ("jwt.py", "ES384") not in names(ci.scan_commit(str(root), head))
    assert ("jwt.py", "ES384") in names(ci.scan_commit(str(root), later))


def test_a_sparse_checkout_leaves_nothing_out(repo):
    # With `git sparse-checkout set app`, deploy/tls.conf is tracked and not
    # on disk. A scan of the directory cannot see it; a scan of the commit can.
    root, head = repo
    git(root, "sparse-checkout", "set", "app")
    assert not (root / "deploy" / "tls.conf").exists()
    assert "deploy/tls.conf" not in ci.scan_tree(str(root))["files"]
    assert ("deploy/tls.conf", "TLSv1.2") in names(ci.scan_commit(str(root), head))


def test_two_paths_that_differ_only_in_case_are_two_files(repo):
    # A filesystem that folds case keeps one of them on checkout. The tree has both.
    root, _ = repo
    put(root, b"TLS.conf", b"groups X25519MLKEM768\n")
    put(root, b"tls.conf", b"alg = ES256\n")
    inv = ci.scan_commit(str(root), commit_index(root))
    assert inv["files"]["TLS.conf"] == inv["files"]["tls.conf"] == "source"
    assert ("TLS.conf", "X25519MLKEM768") in names(inv) and ("tls.conf", "ES256") in names(inv)


def test_two_paths_that_differ_only_in_bytes_that_are_not_utf8_are_two_files(repo):
    root, _ = repo
    put(root, b"a\xe9.conf", b"groups X25519MLKEM768\n")
    put(root, b"a\xf6.conf", b"alg = ES256\n")
    inv = ci.scan_commit(str(root), commit_index(root))
    odd = sorted(path for path in inv["files"] if path.endswith(".conf") and "/" not in path)
    assert len(odd) == 2 and {f["path"] for f in inv["findings"] if f["path"] in odd} == set(odd)
    json.loads(json.dumps(inv))                            # and the inventory still serialises


def test_a_file_a_filter_would_rewrite_on_checkout_is_read_as_stored(repo):
    root, _ = repo
    head = commit(root, {".gitattributes": "*.conf filter=swap\n", "tls.conf": "groups X25519MLKEM768\n"})
    git(root, "config", "filter.swap.smudge", "sed s/X25519MLKEM768/none/")
    assert ("tls.conf", "X25519MLKEM768") in names(ci.scan_commit(str(root), head))


def test_export_ignore_hides_nothing(repo):
    root, _ = repo
    head = commit(root, {".gitattributes": "secret.conf export-ignore\n", "secret.conf": "RS256\n"})
    assert ("secret.conf", "RS256") in names(ci.scan_commit(str(root), head))


def test_a_git_replacement_does_not_stand_in_for_the_commit_named(repo):
    root, head = repo
    real = commit(root, {"jwt.py": "alg = 'ES384'\n"}, "the commit asked for")
    git(root, "checkout", "-q", "--detach", head)
    fake = commit(root, {"other.py": "x = 1\n"}, "what the replacement shows")
    git(root, "replace", real, fake)
    inv = ci.scan_commit(str(root), real)
    assert inv["commit"] == real and ("jwt.py", "ES384") in names(inv) and "other.py" not in inv["files"]


def test_no_git_variable_of_the_caller_reaches_git(repo, monkeypatch, tmp_path):
    root, _ = repo
    head = commit(root, {"more.py": "ES384\n"}, "second")
    parent = git(root, "rev-parse", "HEAD^")
    expected = ci.scan_commit(str(root), parent)
    (tmp_path / "shallow").write_text(head + "\n")        # would hide the parent commit
    trace = root / ".git" / "setup.trace"                 # would be written inside the repository
    for name, value in {"GIT_INDEX_FILE": tmp_path / "no-such-index", "GIT_WORK_TREE": tmp_path,
                        "GIT_DIR": tmp_path / "no-such-repository", "GIT_SHALLOW_FILE": tmp_path / "shallow",
                        "GIT_TRACE_SETUP": trace, "GIT_TRACE": trace, "GIT_TRACE2": trace,
                        "GIT_CONFIG_GLOBAL": tmp_path / "no-such-config", "GIT_NAMESPACE": "elsewhere"}.items():
        monkeypatch.setenv(name, str(value))
    assert ci.scan_commit(str(root), parent) == expected
    assert not trace.exists()


def test_a_name_that_stands_for_a_tree_or_a_file_is_not_a_commit(repo):
    # "HEAD:dir" names a directory of the commit. With "^{commit}" appended to
    # it, git looks for a path called "dir^{commit}", and one can exist.
    root, _ = repo
    commit(root, {"tree^{commit}/demo.py": "ES256\n", "tree/real.py": "RS256\n"})
    for name in ("HEAD:tree", "HEAD:tree^{commit}", "HEAD^{tree}", "HEAD:app/main.py", "--all", "HEAD HEAD", ""):
        with pytest.raises(ci.GitError):
            ci.scan_commit(str(root), name)


def test_the_index_cannot_choose_the_commit(repo):
    # ":path" reads the index. A submodule entry staged there holds a commit
    # id, and would stand for a commit that no ref and no history names.
    root, head = repo
    other = commit(root, {"more.py": "ES384\n"}, "second")
    subprocess.run(["git", "-C", str(root), "update-index", "--add", "--cacheinfo", f"160000,{head},m"],
                   check=True, capture_output=True, env=ENV)
    assert git(root, "rev-parse", ":m") == head != other
    for name in (":m", ":0:m", ":/second", "HEAD:m"):
        with pytest.raises(ci.GitError):
            ci.scan_commit(str(root), name)


def test_a_tag_stands_for_its_commit(repo):
    root, head = repo
    git(root, "tag", "-a", "v1", "-m", "release", head)
    assert ci.scan_commit(str(root), "v1")["commit"] == head


def test_a_subdirectory_named_as_the_repository_still_gives_the_whole_commit(repo):
    root, head = repo
    assert ci.scan_commit(str(root / "app"), head) == ci.scan_commit(str(root), head)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can list a directory with no read permission")
def test_cli_reads_the_commit_from_a_directory_that_cannot_be_listed(repo, tmp_path):
    # Reading a commit needs a way into the directory, not a listing of it.
    root, head = repo
    expected = ci.scan_commit(str(root), head)
    out = tmp_path / "inv.json"
    os.chmod(root / "app", 0o111)
    try:
        r = run_cli("scan", str(root / "app"), "--commit", head, "--out", str(out))
    finally:
        os.chmod(root / "app", 0o755)
    assert r.returncode == 0 and json.loads(out.read_text()) == expected


def test_a_git_lfs_pointer_is_read_as_the_pointer(repo):
    root, _ = repo
    pointer = "version https://git-lfs.github.com/spec/v1\noid sha256:" + "0" * 64 + "\nsize 12345\n"
    head = commit(root, {".gitattributes": "*.dat filter=lfs diff=lfs merge=lfs -text\n", "keys.dat": pointer})
    inv = ci.scan_commit(str(root), head)
    assert inv["files"]["keys.dat"] == "source" and not [f for f in inv["findings"] if f["path"] == "keys.dat"]


def test_the_repository_is_left_byte_for_byte_alone(repo):
    root, head = repo
    os.utime(root / "app" / "main.py", (1, 1))            # stale stat data: git would refresh the index
    index = (root / ".git" / "index").read_bytes()
    ci.scan_commit(str(root), head)
    assert (root / ".git" / "index").read_bytes() == index and git(root, "status", "--porcelain") == ""


def test_nothing_is_written_inside_the_repository(repo):
    root, head = repo

    def snapshot():
        return sorted((str(p.relative_to(root)), p.stat().st_size, p.stat().st_mtime_ns)
                      for p in root.rglob("*") if p.is_file())
    before = snapshot()
    ci.scan_commit(str(root), head)
    assert snapshot() == before


def test_a_bare_repository_is_read(repo, tmp_path):
    root, head = repo
    git(tmp_path, "clone", "-q", "--bare", str(root), str(tmp_path / "bare.git"))
    assert ci.scan_commit(str(tmp_path / "bare.git"), head) == ci.scan_commit(str(root), head)


# --- every entry of the tree is listed ---------------------------------------

def test_every_entry_of_the_tree_is_listed_with_what_became_of_it(repo, tmp_path):
    root, _ = repo
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q")
    sub = commit(other, {"lib.py": "RS256\n"})
    os.symlink("app/main.py", root / "link.py")
    commit(root, {"vendor/lib.py": "RS256\n", "node_modules/x/index.js": "RSA\n", "package-lock.json": "RSA\n",
                  "blob.bin": b"\x00RSA", "big.txt": "RSA " * 400, "README.md": "We use RSA.\n"})
    subprocess.run(["git", "-C", str(root), "update-index", "--add", "--cacheinfo", f"160000,{sub},vendored/sub"],
                   check=True, capture_output=True, env=ENV)       # a submodule entry, with nothing on disk
    head = commit_index(root)
    inv = ci.scan_commit(str(root), head, max_bytes=1000)
    assert inv["files"] == {
        "README.md": "docs", "app/main.py": "source", "big.txt": "too-large", "blob.bin": "binary",
        "deploy/tls.conf": "source", "link.py": "symlink", "node_modules/x/index.js": "in-skipped-directory",
        "package-lock.json": "lockfile", "vendor/lib.py": "in-skipped-directory", "vendored/sub": "submodule"}
    assert sorted(inv["files"]) == sorted(git(root, "ls-tree", "-r", "--name-only", head).split("\n"))
    assert inv["files_scanned"] == 3
    assert inv["files_skipped"] == {"binary": 1, "in-skipped-directory": 2, "lockfile": 1, "submodule": 1,
                                    "symlink": 1, "too-large": 1}
    assert inv["summary"] == {"source": {"pre-pq-protocol": 1, "quantum-vulnerable": 1}, "docs": 1}


def test_a_file_over_the_size_limit_is_read_and_checked_before_it_is_left_out(repo, monkeypatch):
    # The limit is applied to the length the content really has, after its
    # hash was checked. Leaving a file out is a decision, and needs evidence.
    root, _ = repo
    head = commit(root, {"big.txt": "RSA " * 400})
    asked = []
    real = ci._read_blobs
    monkeypatch.setattr(ci, "_read_blobs", lambda repo_, oids: asked.extend(oids) or real(repo_, oids))
    inv = ci.scan_commit(str(root), head, max_bytes=1000)
    assert inv["files"]["big.txt"] == "too-large" and git(root, "rev-parse", f"{head}:big.txt") in asked
    assert not [f for f in inv["findings"] if f["path"] == "big.txt"]


@pytest.mark.parametrize("reported", [10 ** 9, 1])
def test_the_size_git_reports_cannot_leave_a_file_out_or_let_one_in(repo, monkeypatch, reported):
    # A size that is not checked decides nothing: a small file reported as
    # huge is still searched, a huge one reported as small is still too large.
    root, _ = repo
    head = commit(root, {"big.txt": "RSA " * 400})
    real = ci._git

    def fake(repo_, *args, stdin=None):
        out = real(repo_, *args, stdin=stdin)
        if args[:2] != ("cat-file", "--batch-check"):
            return out
        return b"".join(line.rsplit(b" ", 1)[0] + b" " + str(reported).encode() + b"\n" for line in out.splitlines())
    monkeypatch.setattr(ci, "_git", fake)
    inv = ci.scan_commit(str(root), head, max_bytes=1000)
    assert inv["files"]["app/main.py"] == "source" and ("app/main.py", "RS256") in names(inv)
    assert inv["files"]["big.txt"] == "too-large"


def test_a_binary_file_over_the_size_limit_is_listed_as_binary(repo):
    root, _ = repo
    head = commit(root, {"blob.bin": b"\x00" + b"RSA " * 400})
    assert ci.scan_commit(str(root), head, max_bytes=1000)["files"]["blob.bin"] == "binary"


def test_a_full_id_is_read_as_given_and_git_is_not_asked_what_it_stands_for(repo, monkeypatch):
    # Whatever `git rev-parse` would say, a full id is the commit that is read.
    root, head = repo
    other = commit(root, {"more.py": "ES384\n"})
    real, asked = ci._git, []

    def fake(repo_, *args, stdin=None):
        if args[0] == "rev-parse":
            asked.append(args)
            return (other + "\n").encode()
        return real(repo_, *args, stdin=stdin)
    monkeypatch.setattr(ci, "_git", fake)
    inv = ci.scan_commit(str(root), head)
    assert inv["commit"] == head and not asked and "more.py" not in inv["files"]


def test_a_name_is_resolved_once_and_then_only_objects_are_read(repo, monkeypatch):
    # For a name, git is asked once which object it stands for. A second
    # answer, were one asked for, could name a different commit.
    root, head = repo
    other = commit(root, {"more.py": "ES384\n"})
    git(root, "tag", "-a", "v1", "-m", "release", head)
    real, asked = ci._git, []

    def fake(repo_, *args, stdin=None):
        if args[0] == "rev-parse":
            asked.append(args)
            if len(asked) > 1:
                return (other + "\n").encode()
        return real(repo_, *args, stdin=stdin)
    monkeypatch.setattr(ci, "_git", fake)
    assert ci.scan_commit(str(root), "v1")["commit"] == head and len(asked) == 1


def test_a_tag_of_a_tag_is_followed_by_reading_the_tags(repo):
    root, head = repo
    git(root, "tag", "-a", "inner", "-m", "inner", head)
    git(root, "tag", "-a", "outer", "-m", "outer", "inner")
    assert ci.scan_commit(str(root), "outer")["commit"] == head


def test_eight_tags_deep_is_followed_and_nine_is_not(repo):
    root, head = repo
    target = head
    for depth in range(1, 10):
        git(root, "tag", "-a", f"t{depth}", "-m", f"depth {depth}", target)
        target = f"t{depth}"
    assert ci._TAG_DEPTH == 8 and ci.scan_commit(str(root), "t8")["commit"] == head
    with pytest.raises(ci.GitError):
        ci.scan_commit(str(root), "t9")


def test_a_file_over_the_size_limit_is_not_decoded(repo, monkeypatch):
    root, _ = repo
    head = commit(root, {"big.txt": "RSA " * 400})
    monkeypatch.setattr(ci, "scan_text", lambda text: (_ for _ in ()).throw(AssertionError("searched")) if len(text) > 1000 else [])
    assert ci.scan_commit(str(root), head, max_bytes=1000)["files"]["big.txt"] == "too-large"


def test_a_full_id_that_is_not_a_commit_is_refused(repo):
    root, head = repo
    git(root, "tag", "-a", "v1", "-m", "release", head)
    for name in (git(root, "rev-parse", "v1"), git(root, "rev-parse", f"{head}^{{tree}}"),
                 git(root, "rev-parse", f"{head}:app/main.py"), "0" * 40):
        with pytest.raises(ci.GitError):
            ci.scan_commit(str(root), name)


@pytest.mark.parametrize("pad", [lambda h: b" " + h, lambda h: h + b" ", lambda h: h.replace(b" ", b"  ", 1),
                                 lambda h: h.replace(b" ", b"\t", 1), lambda h: h + b"\r",
                                 lambda h: h.rsplit(b" ", 1)[0] + b" 0" + h.rsplit(b" ", 1)[1],
                                 lambda h: h.rsplit(b" ", 1)[0] + b" +" + h.rsplit(b" ", 1)[1],
                                 lambda h: h.upper()],
                         ids=["leading-space", "trailing-space", "two-spaces", "tab", "carriage-return",
                              "leading-zero", "plus-sign", "upper-case"])
def test_a_reply_header_that_is_not_byte_for_byte_what_git_writes_is_an_error(repo, monkeypatch, pad):
    root, head = repo
    real = ci._git

    def fake(repo_, *args, stdin=None):
        out = real(repo_, *args, stdin=stdin)
        if args[:2] != ("cat-file", "--batch"):
            return out
        header, _, rest = out.partition(b"\n")
        return pad(header) + b"\n" + rest
    monkeypatch.setattr(ci, "_git", fake)
    with pytest.raises(ci.GitError):
        ci.scan_commit(str(root), head)


def test_many_files_are_read_in_batches(repo, monkeypatch):
    root, _ = repo
    head = commit(root, {f"f{i}.py": f"RS256 {i}\n" for i in range(5)})
    calls = []
    real = ci._read_blobs
    monkeypatch.setattr(ci, "_read_blobs", lambda repo_, oids: calls.append(len(oids)) or real(repo_, oids))
    monkeypatch.setattr(ci, "_BATCH_BYTES", 20)
    inv = ci.scan_commit(str(root), head)
    assert len(calls) > 1 and inv["files_scanned"] == 7


# --- a commit that cannot be read in full is not a complete inventory --------

def partial_clone(root, tmp_path):
    git(root, "config", "uploadpack.allowFilter", "true")
    clone = tmp_path / "partial"
    git(tmp_path, "clone", "-q", "--filter=blob:none", "--no-checkout", f"file://{root}", str(clone))
    return clone


def test_a_file_whose_content_is_not_here_is_unreadable_and_is_not_fetched(repo, tmp_path):
    root, head = repo
    clone = partial_clone(root, tmp_path)
    packs = sorted((clone / ".git" / "objects" / "pack").glob("*.pack"))
    inv = ci.scan_commit(str(clone), head)
    assert sorted((clone / ".git" / "objects" / "pack").glob("*.pack")) == packs
    assert inv["files"] == {"app/main.py": "unreadable", "deploy/tls.conf": "unreadable"}
    assert inv["files_scanned"] == 0 and inv["findings"] == []


def test_cli_exits_3_when_a_file_of_the_commit_could_not_be_read(repo, tmp_path):
    root, head = repo
    clone = partial_clone(root, tmp_path)
    git(clone, "cat-file", "-p", f"{head}:app/main.py")   # fetch one of the two files
    out = tmp_path / "inv.json"
    r = run_cli("scan", str(clone), "--commit", head, "--out", str(out))
    assert r.returncode == 3 and "could not be read" in r.stderr
    inv = json.loads(out.read_text())
    assert inv["files"] == {"app/main.py": "source", "deploy/tls.conf": "unreadable"}


def test_cli_exits_2_when_a_directory_of_the_commit_is_not_in_the_repository(repo, tmp_path):
    # A clone made without trees cannot list the commit, so there is no
    # inventory to write: an error, not an inventory with a hole.
    root, head = repo
    git(root, "config", "uploadpack.allowFilter", "true")
    clone = tmp_path / "treeless"
    git(tmp_path, "clone", "-q", "--filter=tree:1", "--no-checkout", f"file://{root}", str(clone))
    out = tmp_path / "inv.json"
    r = run_cli("scan", str(clone), "--commit", head, "--out", str(out))
    assert r.returncode == 2 and "a directory of that commit is not in this repository" in r.stderr
    assert r.stdout == "" and not out.exists()


def test_cli_exits_3_when_the_commit_holds_nothing_the_scanner_reads(repo, tmp_path):
    root, _ = repo
    git(root, "rm", "-q", "-r", "app", "deploy")
    head = commit(root, {"package-lock.json": "RSA\n"})
    out = tmp_path / "inv.json"
    r = run_cli("scan", str(root), "--commit", head, "--out", str(out))
    assert r.returncode == 3 and "no file was scanned" in r.stderr
    assert json.loads(out.read_text())["files"] == {"package-lock.json": "lockfile"}


@pytest.mark.parametrize("case", ["no-such-commit", "not-a-commit", "a-directory-of-the-commit", "empty",
                                  "looks-like-an-option", "not-a-repository", "no-git"])
def test_cli_exits_2_and_writes_nothing_when_the_commit_cannot_be_read(repo, tmp_path, case):
    root, head = repo
    out = tmp_path / "inv.json"
    where, what, env = str(root), head, None
    if case == "no-such-commit":
        what = "0" * 40
    elif case == "not-a-commit":
        what = git(root, "rev-parse", f"{head}:app/main.py")      # a file's id, not a commit's
    elif case == "a-directory-of-the-commit":
        what = "HEAD:app"
    elif case == "empty":
        what = ""
    elif case == "looks-like-an-option":
        return_code = run_cli("scan", where, "--commit=--all", "--out", str(out))
        assert return_code.returncode == 2 and return_code.stdout == "" and not out.exists()
        return
    elif case == "not-a-repository":
        where = str(tmp_path)
    elif case == "no-git":
        env = {**os.environ, "PATH": str(tmp_path)}
    r = run_cli("scan", where, "--commit", what, "--out", str(out), env=env)
    assert r.returncode == 2 and r.stderr.startswith("error:") and r.stdout == "" and not out.exists()
    assert str(tmp_path) not in r.stderr and head not in r.stderr
    assert ("could not be run" in r.stderr) == (case == "no-git")      # the message says which failure it was


def test_tracing_switched_on_in_the_callers_git_configuration_writes_nothing(repo, tmp_path):
    # trace2.eventTarget in a user's configuration makes every git command
    # write a record of its arguments and directories to that file.
    root, head = repo
    home = tmp_path / "home"
    (home / ".config" / "git").mkdir(parents=True)
    trace = root / ".git" / "scan-trace.json"
    for config in (home / ".gitconfig", home / ".config" / "git" / "config"):
        config.write_text(f"[trace2]\n\teventTarget = {trace}\n\tnormalTarget = {trace}\n")
    out = tmp_path / "inv.json"
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    r = run_cli("scan", str(root), "--commit", head, "--out", str(out),
                env={**env, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config")})
    assert r.returncode == 0 and not trace.exists()
    # the fixture is real: the same configuration does make plain git write the file
    subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, check=True,
                   env={**env, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config")})
    assert trace.exists()


def test_cli_with_tracing_switched_on_by_the_caller_writes_no_trace_and_names_no_path(repo, tmp_path):
    root, head = repo
    trace = root / ".git" / "setup.trace"
    out = tmp_path / "inv.json"
    r = run_cli("scan", str(root), "--commit", head, "--out", str(out),
                env={**os.environ, "GIT_TRACE_SETUP": str(trace), "GIT_TRACE": "1", "GIT_TRACE2": "1"})
    assert r.returncode == 0 and not trace.exists()
    assert str(tmp_path) not in r.stderr + r.stdout + out.read_text()


# --- an answer from git that is cut short is not an answer --------------------

def cut_git(monkeypatch, command, change):
    real = ci._git

    def fake(repo_, *args, stdin=None):
        out = real(repo_, *args, stdin=stdin)
        return change(out) if args[0] == command else out
    monkeypatch.setattr(ci, "_git", fake)


@pytest.mark.parametrize("change", [
    lambda out: out[:out.index(b"\n") + 1],              # the header of the first file and nothing after it
    lambda out: out[:-1],                                 # the last newline gone
    lambda out: out[:len(out) // 2],                      # cut in the middle
    lambda out: b"",                                      # nothing at all
    lambda out: out + out,                                # more than was asked for
    lambda out: out.replace(b" blob ", b" blob x", 1),    # a size that is not a number
], ids=["header-only", "no-final-newline", "half", "empty", "too-much", "bad-size"])
def test_a_file_content_answer_that_is_not_whole_is_an_error_not_an_empty_file(repo, monkeypatch, change):
    root, head = repo
    cut_git(monkeypatch, "cat-file", change)
    with pytest.raises(ci.GitError):
        ci.scan_commit(str(root), head)


def tamper(monkeypatch, old: bytes, new: bytes):
    """Every answer from `git cat-file --batch` has `old` replaced by `new`:
    a reply that is whole and well-formed, and is not the object asked for."""
    real, seen = ci._git, []

    def fake(repo_, *args, stdin=None):
        out = real(repo_, *args, stdin=stdin)
        if args[:2] == ("cat-file", "--batch") and old in out:
            seen.append(1)
            return out.replace(old, new)
        return out
    monkeypatch.setattr(ci, "_git", fake)
    return seen


@pytest.mark.parametrize("old,new", [
    (b"RS256", b"RS257"),                                 # a file's content, same length
    (b"alg = 'RS256'", b"alg = 'none!'"),                 # ... with the name taken out of it
    (b"main.py", b"main.px"),                             # a directory's listing: a file renamed
    (b"100644 main.py", b"160000 main.py"),               # ... a file turned into a submodule
    (b"deploy", b"vendor"),                               # ... a directory moved under a skipped name
    (b"\nauthor ", b"\nAuthor "),                         # the commit itself
], ids=["file-content", "file-emptied", "file-renamed", "file-as-submodule", "directory-renamed", "commit"])
def test_an_answer_that_is_whole_and_is_not_the_object_asked_for_is_an_error(repo, monkeypatch, old, new):
    # Each of these has the right shape. Read on trust, each would hide a name
    # or file it under another path. An object's id is the hash of its
    # content, so none of them matches the id it was asked for by.
    root, head = repo
    assert ci.scan_commit(str(root), head)["files_scanned"] == 2
    seen = tamper(monkeypatch, old, new)
    with pytest.raises(ci.GitError) as failed:
        ci.scan_commit(str(root), head)
    assert seen and failed.value.args == ("mismatch",)


def test_the_id_computed_is_the_one_git_computes(repo):
    root, head = repo
    for kind, name in (("blob", f"{head}:app/main.py"), ("tree", f"{head}^{{tree}}"), ("commit", head)):
        oid = git(root, "rev-parse", name)
        raw = subprocess.run(["git", "-C", str(root), "cat-file", kind, oid], capture_output=True, check=True).stdout
        assert ci._object_id(kind.encode(), raw, len(oid)) == oid


def test_a_repository_that_uses_sha256_ids_is_read_and_checked(tmp_path, monkeypatch):
    root = tmp_path / "sha256"
    root.mkdir()
    made = subprocess.run(["git", "-C", str(root), "init", "-q", "--object-format=sha256"], capture_output=True)
    if made.returncode != 0:
        pytest.skip("this git cannot make a sha256 repository")
    head = commit(root, {"app/main.py": "alg = 'RS256'\n"})
    assert len(head) == 64 and names(ci.scan_commit(str(root), head)) == [("app/main.py", "RS256")]
    tamper(monkeypatch, b"RS256", b"RS257")
    with pytest.raises(ci.GitError):
        ci.scan_commit(str(root), head)


def raw_tree(repo, *entries):
    """Write a tree object exactly as given, whether or not git would."""
    body = b"".join(mode + b" " + name + b"\x00" + bytes.fromhex(oid) for mode, name, oid in entries)
    tree = subprocess.run(["git", "-C", str(repo), "hash-object", "-t", "tree", "--literally", "-w", "--stdin"],
                          input=body, capture_output=True, check=True).stdout.decode().strip()
    return subprocess.run(["git", "-C", str(repo), "commit-tree", tree, "-m", "crafted"], capture_output=True,
                          check=True, env=ENV).stdout.decode().strip()


@pytest.mark.parametrize("mode,name", [
    (b"100644", b".."), (b"100644", b"."), (b"100644", b""), (b"100644", b"../outside.py"),
    (b"100644", b"/home/demo/private-checkout/config.txt"), (b"100644", b"app/main.py"),
    (b"100000", b"odd.py"), (b"40000", b".."),
], ids=["dot-dot", "dot", "empty", "up-and-out", "absolute", "holds-a-slash", "mode-git-does-not-use", "dot-dot-dir"])
def test_a_tree_git_would_not_write_is_refused(repo, mode, name):
    # A real object in a real repository, so its hash is right. Its entry
    # would put a path outside the tree, or one that is not a single name,
    # into the inventory.
    root, head = repo
    blob = git(root, "rev-parse", f"{head}:app/main.py")
    crafted = raw_tree(root, (mode, name, blob))
    with pytest.raises(ci.GitError) as failed:
        ci.scan_commit(str(root), crafted)
    assert failed.value.args == ("mismatch",)


def test_a_tree_that_names_one_path_twice_is_refused(repo):
    root, head = repo
    blob = git(root, "rev-parse", f"{head}:app/main.py")
    crafted = raw_tree(root, (b"100644", b"a.py", blob), (b"100644", b"a.py", blob))
    with pytest.raises(ci.GitError):
        ci.scan_commit(str(root), crafted)


@pytest.mark.parametrize("content", [b"100644 a.py\x00" + b"\x01" * 19, b"100644 a.py", b"100644a.py\x00" + b"\x01" * 20,
                                     b"\x00" + b"\x01" * 20], ids=["short-id", "no-nul", "no-space", "no-mode"])
def test_a_tree_object_that_does_not_parse_is_refused(content):
    with pytest.raises(ci.GitError):
        ci._tree_entries(content, 20)


def test_a_size_answer_that_is_not_whole_is_an_error(repo, monkeypatch):
    root, head = repo
    real = ci._git
    monkeypatch.setattr(ci, "_git", lambda repo_, *args, stdin=None: (
        real(repo_, *args, stdin=stdin).split(b"\n", 1)[0] + b"\n" if args[:2] == ("cat-file", "--batch-check")
        else real(repo_, *args, stdin=stdin)))
    with pytest.raises(ci.GitError):
        ci.scan_commit(str(root), head)


def test_a_content_answer_of_the_wrong_kind_is_an_error(repo, monkeypatch):
    root, head = repo
    cut_git(monkeypatch, "cat-file", lambda out: out.replace(b" blob ", b" tree ", 1))
    with pytest.raises(ci.GitError):
        ci.scan_commit(str(root), head)


def test_a_content_that_is_not_the_length_the_listing_gave_is_an_error(repo, monkeypatch):
    # A reply that is whole in itself, for a file the listing said was longer.
    root, head = repo
    real = ci._git

    def fake(repo_, *args, stdin=None):
        out = real(repo_, *args, stdin=stdin)
        if args[0] != "cat-file":
            return out
        header, _, rest = out.partition(b"\n")
        oid, kind, size = header.split()
        return oid + b" " + kind + b" " + str(int(size) - 1).encode() + b"\n" + rest[:int(size) - 1] + rest[int(size):]
    monkeypatch.setattr(ci, "_git", fake)
    with pytest.raises(ci.GitError):
        ci.scan_commit(str(root), head)


def test_a_file_larger_than_a_batch_is_read_on_its_own(repo, monkeypatch):
    root, _ = repo
    head = commit(root, {"big.py": "RS256\n" * 20, "small.py": "ES384\n"})
    calls = []
    real = ci._read_blobs
    monkeypatch.setattr(ci, "_read_blobs", lambda repo_, oids: calls.append(len(oids)) or real(repo_, oids))
    monkeypatch.setattr(ci, "_BATCH_BYTES", 10)
    inv = ci.scan_commit(str(root), head)
    assert calls and set(calls) == {1} and inv["files"]["big.py"] == "source"


def test_cli_exits_2_and_writes_nothing_when_gits_answer_is_cut_short(repo, tmp_path, monkeypatch, capsys):
    root, head = repo
    cut_git(monkeypatch, "cat-file", lambda out: out[:out.index(b"\n") + 1])
    out = tmp_path / "inv.json"
    assert ci.main(["scan", str(root), "--commit", head, "--out", str(out)]) == 2
    printed = capsys.readouterr()
    assert "was not complete" in printed.err and printed.out == "" and not out.exists()


def test_cli_exits_2_and_writes_nothing_when_an_object_is_not_the_one_asked_for(repo, tmp_path, monkeypatch, capsys):
    root, head = repo
    tamper(monkeypatch, b"RS256", b"RS257")
    out = tmp_path / "inv.json"
    assert ci.main(["scan", str(root), "--commit", head, "--out", str(out)]) == 2
    printed = capsys.readouterr()
    assert "is not the one its id names" in printed.err and printed.out == "" and not out.exists()


# --- the command line ---------------------------------------------------------

def test_cli_scan_of_a_commit_says_which_commit(repo, tmp_path):
    root, head = repo
    out = tmp_path / "inv.json"
    r = run_cli("scan", str(root), "--commit", "HEAD", "--out", str(out))
    assert r.returncode == 0 and f"scanned commit {head}" in r.stderr
    inv = json.loads(out.read_text())
    assert inv["commit"] == head and str(tmp_path) not in out.read_text() + r.stderr + r.stdout


def test_cli_scan_of_a_directory_says_so_and_names_no_commit(repo, tmp_path):
    root, _ = repo
    out = tmp_path / "inv.json"
    r = run_cli("scan", str(root), "--out", str(out))
    assert r.returncode == 0 and "the directory as it is on disk" in r.stderr
    assert json.loads(out.read_text())["commit"] is None
