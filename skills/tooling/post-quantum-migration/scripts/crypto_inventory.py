#!/usr/bin/env python3
"""Inventory the cryptography a repository names.

    crypto_inventory.py scan <repository> --commit <commit> [--out NEW_FILE] [--max-bytes N]
    crypto_inventory.py scan <directory> [--out NEW_FILE] [--max-bytes N]
    crypto_inventory.py rules

With --commit the scanner reads that commit's tree and file contents from
git's object store. Nothing is checked out and no file of the working tree is
read, so the inventory is of the commit: every path in its tree is listed in `files`
with what became of it, and the commit's full id is recorded. Without
--commit it reads a directory as it is on disk.

A finding is a LEAD: a place where the text of a file names an algorithm, a
curve, a protocol version or a private-key type. It is produced by pattern
matching, so it cannot see an algorithm chosen at run time, a dependency's
internals, or configuration that lives outside the tree. Read the code before
acting on one.

Only the matched token is recorded, never the line around it, so a secret that
happens to share a line with an algorithm name does not reach the output.

A finding says that a name appears, not what the line does with it. A line
that refuses an algorithm ("OP_NO_TLSv1", "!kRSA", a deny list) names it, and
is listed like any other. This script reports what one tree names; it does
not compare two trees and it does not judge a change.

Exit codes
    scan   0 every file in scope was read, or skipped for a reason the inventory names
           3 incomplete: no file was scanned, or a file or a directory could not
             be read. The inventory is still written.
    any    2 bad usage, a root or a commit that cannot be read, or any failure
             of the tool itself
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
import traceback
from collections import Counter

SCHEMA = "post-quantum-migration/inventory/1"

# A status describes the NAME, not what a line does with it.
CLASSICAL = ("quantum-vulnerable", "legacy-protocol", "pre-pq-protocol")
POST_QUANTUM = ("hybrid", "post-quantum")

# Rules run in this order. A span one rule matched is masked before the next
# rule runs, so "SecP256r1MLKEM768" is one hybrid finding and not also a P-256
# finding, and "ECDSA" is not also a DSA finding. Longer names therefore come
# before the names they contain.
#
# Word breaks. A token that starts with an upper-case letter may follow a
# lower-case one, because that is where a camelCase word starts
# ("SigningMethodRS256", "SHA256withRSA"); it may not follow an upper-case
# letter or a digit ("ERSA"). A token that starts with a lower-case letter may
# not follow any letter or digit ("universal").
#   (rule id, family, category, status, pattern)
_BU = r"(?<![A-Z0-9])"      # before a token that starts in upper case
_BL = r"(?<![A-Za-z0-9])"   # before a token that starts in lower case, or in either case
# The same camelCase break for a rule that ignores case ("useMLKEM768",
# "CurveX25519MLKEM768"): the token starts in upper case and does not follow
# an upper-case letter or a digit, or it follows no letter or digit at all.
_BC = r"(?:(?-i:(?<![A-Z0-9])(?=[A-Z]))|(?<![A-Za-z0-9]))"
_L = r"(?![a-z])"           # not followed by a lower-case letter
_X = r"(?![A-Za-z0-9])"     # not followed by a letter or digit
# ... and the camelCase break after such a token ("X25519MLKEM768Group"): it
# is not followed by a lower-case letter or a digit.
_XC = r"(?-i:(?![a-z0-9]))"
RULES = [
    ("hybrid-tls-group", "ML-KEM hybrid", "key-exchange", "hybrid",
     r"(?i)" + _BC + r"(?:X25519[_-]?MLKEM768|SecP256r1[_-]?MLKEM768|SecP384r1[_-]?MLKEM1024|"
     r"P256[_-]?MLKEM768|P384[_-]?MLKEM1024|X448[_-]?MLKEM1024|"
     r"X25519[_-]?Kyber768(?:Draft00)?)" + _XC),
    ("hybrid-ssh-kex", "ML-KEM or NTRU Prime hybrid", "key-exchange", "hybrid",
     r"(?i)" + _BL + r"(?:mlkem768x25519-sha256|mlkem768nistp256-sha256|mlkem1024nistp384-sha384|"
     r"sntrup761x25519-sha512)(?:@openssh\.com)?" + _X),
    ("hybrid-ssh-signature", "ML-DSA hybrid", "signature", "hybrid",
     r"(?i)" + _BL + r"(?:ssh-)?mldsa44-ed25519" + _X),
    ("ml-kem", "ML-KEM", "key-exchange", "post-quantum",
     r"(?i)" + _BC + r"(?:ML[-_]?KEM(?:[-_]?(?:512|768|1024))?|Kyber(?:512|768|1024)?)" + _XC),
    ("ml-dsa", "ML-DSA", "signature", "post-quantum",
     r"(?i)" + _BC + r"(?:ML[-_]?DSA(?:[-_]?(?:44|65|87))?|Dilithium[235]?)" + _XC),
    ("slh-dsa", "SLH-DSA", "signature", "post-quantum",
     r"(?i)" + _BC + r"(?:SLH[-_]?DSA|SPHINCS\+?)" + _XC),
    ("fn-dsa", "FN-DSA", "signature", "post-quantum",
     r"(?i)" + _BC + r"FN[-_]?DSA" + _XC),
    # Three-letter names get a strict break on both sides: in a base64 blob
    # "HQC" turns up by chance, and it must not count as a protection.
    ("xmss", "XMSS", "signature", "post-quantum",
     r"(?i)" + _BL + r"XMSS(?:MT)?" + _X),
    ("hqc", "HQC", "key-exchange", "post-quantum",
     r"(?i)" + _BL + r"HQC(?:[-_]?(?:128|192|256))?" + _X),
    ("legacy-tls", "TLS 1.1 or older, or SSL", "protocol", "legacy-protocol",
     r"(?i)" + _BL + r"(?:TLS[ _-]?v?1(?:[._-][01](?!\d)|(?![._-]?\d))|TLSv?1[01](?!\d)|Version(?:TLS1[01]|SSL30)|"
     r"TLS[ _-]?VERSION[ _=:\"']{1,5}1(?:[._-][01](?!\d)|(?![._-]?\d))|SSL[ _-]?v?[23](?:[._]?0)?)" + _X),
    ("tls-1.2", "TLS 1.2", "protocol", "pre-pq-protocol",
     r"(?i)" + _BL + r"(?:TLS[ _-]?v?1[._-]2|TLSv?12|VersionTLS12|TLS[ _-]?VERSION[ _=:\"']{1,5}1[._-]2)" + _X),
    ("private-key-block", "private key in the tree", "key-material", "quantum-vulnerable",
     r"-----BEGIN (?:RSA|EC|DSA) PRIVATE KEY-----"),
    ("jwt-alg", "RSA or ECDSA token signature", "token-alg", "quantum-vulnerable",
     _BU + r"(?:RS|PS|ES)(?:256K?|384|512)" + _X),
    ("eddsa", "EdDSA", "signature", "quantum-vulnerable",
     r"(?:" + _BU + r"(?:EdDSA|EDDSA|Ed25519|ED25519|Ed448|ED448)|" + _BL + r"(?:eddsa|ed25519|ed448))" + _L),
    ("ecdsa", "ECDSA", "signature", "quantum-vulnerable",
     r"(?:" + _BU + r"(?:ECDSA|ECDsa|Ecdsa)|" + _BL + r"ecdsa)" + _L),
    ("ecdh", "ECDH", "key-exchange", "quantum-vulnerable",
     # "ssl_ecdh_curve", "ECDHParameters", Node's "ecdhCurve" and
     # "DEFAULT_ECDH_CURVE" are the names of settings that take a group list.
     # The setting is not a use; the groups it lists are.
     r"(?:" + _BU + r"(?:ECDiffieHellman|ECDHE?(?!Parameters|_CURVE|Curve)|Ecdh(?!Curve))|"
     + _BL + r"ecdhe?(?!_curve|Curve))" + _L),
    ("x25519", "X25519 or X448", "key-exchange", "quantum-vulnerable",
     r"(?:" + _BU + r"(?:X25519|Curve25519|X448)|" + _BL + r"(?:x25519|curve25519|x448))" + _L),
    ("named-curve", "NIST, SEC or Brainpool elliptic curve", "public-key", "quantum-vulnerable",
     r"(?:" + _BU + r"P[-_]?(?:224|256|384|521)(?:K1)?|" + _BL + r"p-?(?:224|256|384|521)|"
     + _BL + r"(?i:sec[pt]\d{3}[rk][12]|prime256v1|nistp(?:224|256|384|521)|"
     r"brainpoolp(?:256|384|512)[rt]1))" + _X),
    # "EC" and "DH" alone are too short to match anywhere, so they are read
    # only in the four places that name a key family with them.
    ("key-family-name", "EC or DH key family", "public-key", "quantum-vulnerable",
     r"""(?:getInstance\(\s*["'](?i:EC|DH|XDH|XEC)["']|-algorithm\s+(?i:EC|DH)(?![A-Za-z0-9])|"""
     r"""KEYTYPE_(?:EC|DH)(?![A-Za-z0-9])|["']?kty["']?\s*[:=]\s*["']?(?:EC|OKP)(?![A-Za-z0-9]))"""),
    ("finite-field-dh", "Diffie-Hellman", "key-exchange", "quantum-vulnerable",
     r"(?:" + _BU + r"(?:Diffie[-_ ]?[Hh]ellman(?:-group\d+)?|DHE)|"
     + _BL + r"(?:diffie[-_ ]?[Hh]ellman(?:-group\d+)?|ffdhe\d{4}|dhparams?))" + _X),
    ("dsa", "DSA", "signature", "quantum-vulnerable",
     # ML-DSA, SLH-DSA, FN-DSA, ECDSA and EdDSA are matched and masked above,
     # so a "DSA" that is left after a hyphen ("ALL:-DSA", "-dsa") is DSA.
     r"(?:" + _BU + r"(?:DSA|DSS)(?=[A-Z][a-z])|(?<=_)DSS(?=_)|"
     r"(?:" + _BU + r"DSA|" + _BL + r"(?:dsa|gendsa|ssh-dss))" + _X + r")"),
    ("rsa", "RSA", "public-key", "quantum-vulnerable",
     r"(?:" + _BU + r"(?:RSA|Rsa(?=[A-Z]))|" + _BL + r"(?:rsa|genrsa))" + _L),
]
_COMPILED = [(rid, fam, cat, status, re.compile(pat)) for rid, fam, cat, status, pat in RULES]

# Never read, wherever they sit in the tree: version control, dependency,
# build-output and cache directories.
SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", "node_modules", "vendor", "dist", "build", "target",
    ".venv", "venv", "__pycache__", ".next", ".tox", ".mypy_cache", ".pytest_cache",
})
SKIP_FILES = frozenset({
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb",
    "Cargo.lock", "go.sum", "poetry.lock", "uv.lock", "Gemfile.lock", "composer.lock",
})
# Prose. Findings here are counted apart from those in source. Any other
# ".txt" file is source: CMakeLists.txt and requirements.txt are not prose.
DOC_SUFFIXES = (".md", ".mdx", ".markdown", ".rst", ".adoc", ".asciidoc", ".tex", ".org")
# ... and so are the files projects keep their notes in, with no extension or
# as ".txt". Without this, one line in a CHANGELOG would count as source.
PROSE_NAMES = frozenset({
    "readme", "changelog", "changes", "history", "news", "notes", "todo", "plan", "roadmap",
    "license", "licence", "copying", "notice", "authors", "contributors", "contributing",
})
DEFAULT_MAX_BYTES = 1_000_000


# Every rule above needs one of these fragments to match, so a line without
# any of them is skipped without running the rules. This is only a fast path:
# it must never hide a finding, and a test compares it with the slow path.
_CANDIDATE = re.compile(
    r"(?i)rsa|dsa|dss|ecdh|25519|448|kyber|kem|sntrup|dilithium|sphincs|xmss|hqc|tls|"
    r"ssl[ _-]?v?[23]|private key|[rpe]s(?:256|384|512)|p[-_]?(?:224|256|384|521)|sec[pt]\d|"
    r"prime256|brainpool|getinstance|-algorithm|keytype_|kty|hellman|dhe|dhparam")


def _scan_line(line: str, lineno: int) -> list[dict]:
    """Every rule, in order, over one line."""
    out = []
    masked = line
    for rid, fam, cat, status, rx in _COMPILED:
        hits = list(rx.finditer(masked))
        if not hits:
            continue
        for m in hits:
            out.append({"line": lineno, "col": m.start() + 1, "rule": rid, "family": fam,
                        "category": cat, "status": status, "match": m.group(0)})
        # Mask what this rule consumed so a later rule cannot re-read it.
        masked = rx.sub(lambda m: "\x00" * len(m.group(0)), masked)
    return out


def scan_text(text: str) -> list[dict]:
    """Findings in one file's text. Each is {line, col, rule, family, category, status, match}."""
    if not _CANDIDATE.search(text):
        return []
    out = []
    # Split on "\n" only: str.splitlines() also breaks on form feeds and
    # Unicode separators, which would shift every later line number.
    for lineno, line in enumerate(text.split("\n"), start=1):
        if _CANDIDATE.search(line):
            out.extend(_scan_line(line.rstrip("\r"), lineno))
    return out


def surface_of(rel: str) -> str:
    """"docs" for prose, "source" for everything else."""
    name = rel.rsplit("/", 1)[-1].lower()
    stem, _, extension = name.partition(".")
    if name.endswith(DOC_SUFFIXES) or (stem in PROSE_NAMES and extension in ("", "txt")):
        return "docs"
    return "source"


class _Inventory:
    """Collects findings and what became of every path that was looked at."""

    def __init__(self, max_bytes: int):
        self.max_bytes = max_bytes
        self.findings: list[dict] = []
        self.skipped: Counter = Counter()
        self.files: dict[str, str] = {}

    def skip(self, rel: str | None, reason: str) -> None:
        self.skipped[reason] += 1
        if rel is not None:
            self.files[rel] = reason

    def skip_reason(self, rel: str, size: int | None) -> str | None:
        """Why this path will not be read, judged from its name and size."""
        if rel.rsplit("/", 1)[-1] in SKIP_FILES:
            return "lockfile"
        if size is not None and size > self.max_bytes:
            return "too-large"
        return None

    def add(self, rel: str, raw: bytes) -> None:
        # Text in UTF-32 or UTF-16 is full of NUL bytes, so a byte-order mark
        # is checked before the binary test. UTF-32 first: its little-endian
        # mark begins with the UTF-16 one.
        if raw[:4] in (b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff"):
            text = raw.decode("utf-32", errors="replace")
        elif raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            text = raw.decode("utf-16", errors="replace")
        elif b"\x00" in raw[:8192]:
            self.skip(rel, "binary")
            return
        else:
            text = raw.decode("utf-8-sig", errors="replace")
        surface = surface_of(rel)
        self.files[rel] = surface
        for f in scan_text(text):
            f["path"] = rel
            f["surface"] = surface
            self.findings.append(f)

    def result(self) -> dict:
        self.findings.sort(key=lambda f: (f["path"], f["line"], f["col"], f["rule"]))
        by_status = Counter(f["status"] for f in self.findings if f["surface"] == "source")
        return {
            "schema": SCHEMA,
            "max_bytes": self.max_bytes,
            "files_scanned": sum(1 for state in self.files.values() if state in ("source", "docs")),
            "files_skipped": dict(sorted(self.skipped.items())),
            "summary": {"source": dict(sorted(by_status.items())),
                        "docs": sum(1 for f in self.findings if f["surface"] == "docs")},
            # path -> "source", "docs", or the reason it was not read
            "files": dict(sorted(self.files.items())),
            "findings": self.findings,
        }


def _holds_a_repository(path: str) -> bool:
    """A checkout (it has a ".git") or a bare repository (it is the ".git")."""
    return os.path.lexists(os.path.join(path, ".git")) or (
        os.path.isfile(os.path.join(path, "HEAD")) and os.path.isdir(os.path.join(path, "objects"))
        and os.path.isdir(os.path.join(path, "refs")))


def scan_tree(root: str, max_bytes: int = DEFAULT_MAX_BYTES) -> dict:
    """Inventory of every readable text file under a directory. The directory
    itself may be a symbolic link; a link inside it is not followed.

    Every path in the inventory is relative to that directory, so nothing in it
    says where the directory is. `files_skipped` counts what was not read, by reason. A skipped DIRECTORY (one in SKIP_DIRS, a symlink, a
    nested git repository such as a submodule) counts once whatever it holds, and
    the files under it are not listed in `files`.
    """
    # realpath, not abspath: "link/../repo" names what the system opens, and
    # collapsing ".." in the text first would scan a different directory.
    root = os.path.realpath(root)
    inv = _Inventory(max_bytes)

    def unreadable_directory(err: OSError) -> None:
        inv.skip(None, "unreadable-directory")

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False, onerror=unreadable_directory):
        kept = []
        for d in sorted(dirnames):
            full = os.path.join(dirpath, d)
            not_walked = ("skipped-directory" if d in SKIP_DIRS else "symlink" if os.path.islink(full)
                          else "nested-repository" if _holds_a_repository(full) else None)
            if not_walked is None:
                kept.append(d)
            else:
                inv.skip(None, not_walked)
        dirnames[:] = kept
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if os.path.islink(path):
                inv.skip(rel, "symlink")
                continue
            if name == ".git":                             # a worktree's pointer to its repository
                inv.skip(rel, "version-control")
                continue
            try:
                info = os.stat(path)
                if not stat.S_ISREG(info.st_mode):         # a pipe or a device would block a read
                    inv.skip(rel, "not-a-regular-file")
                    continue
                reason = inv.skip_reason(rel, info.st_size)
                if reason:
                    inv.skip(rel, reason)
                    continue
                with open(path, "rb") as fh:
                    raw = fh.read()
            except OSError:
                inv.skip(rel, "unreadable")
                continue
            inv.add(rel, raw)
    return inv.result()


_GIT_TIMEOUT = 600
_BATCH_BYTES = 32_000_000     # of file content per `git cat-file` call; one file larger than this is a batch of its own


class GitError(Exception):
    """git could not answer. What git printed is not kept: it names paths."""


def _git(repo: str, *args: str, stdin: bytes | None = None) -> bytes:
    # No GIT_* variable of the caller reaches git. Some say where the
    # repository, its index or its objects are (a git hook sets several), one
    # moves the shallow boundary, and the tracing ones write files that name
    # paths. The scan must read the repository it was given and write nothing.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    # A commit id must name that commit's own tree, not one a local
    # `git replace` substituted for it. And in a partial clone, reading must
    # not fetch: a file whose content is not here is reported as unreadable.
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0")
    # Nor does git's configuration outside the repository: a trace target set
    # there makes git write a file, wherever it says, that names paths and
    # arguments. The cost: a repository that git trusts only through a
    # safe.directory line in that configuration is refused.
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    try:
        done = subprocess.run(["git", "-C", repo, *args], capture_output=True, input=stdin,
                              timeout=_GIT_TIMEOUT, env=env)
    except OSError:
        raise GitError("not-run") from None
    except subprocess.SubprocessError:
        raise GitError("timed-out") from None
    if done.returncode != 0:
        raise GitError(args[0])
    return done.stdout


def _read_blobs(repo: str, oids: list[str]) -> dict:
    """Contents of the given blobs, from one `git cat-file --batch`. One that
    is not in the object store is simply absent from the answer.

    The answer is checked against what was asked: one reply per id, in order,
    each content as long as its header says and followed by its newline. An
    answer that is cut short would otherwise read as an empty file.
    """
    out, pos, blobs = _git(repo, "cat-file", "--batch", stdin=("\n".join(oids) + "\n").encode()), 0, {}
    for oid in oids:
        end = out.find(b"\n", pos)
        header = out[pos:end].split() if end >= 0 else []
        pos = end + 1
        if len(header) < 2 or header[0] != oid.encode():
            raise GitError("cat-file")
        if header[1:] == [b"missing"]:
            continue
        if len(header) != 3 or not header[2].isdigit():
            raise GitError("cat-file")
        size = int(header[2])
        if out[pos + size:pos + size + 1] != b"\n":
            raise GitError("cat-file")
        if header[1] != b"blob":                      # only file contents were asked for
            raise GitError("cat-file")
        blobs[oid] = out[pos:pos + size]
        pos += size + 1
    if pos != len(out):
        raise GitError("cat-file")
    return blobs


def _resolve_commit(repo: str, name: str) -> str:
    """The full id of the commit a name stands for. A name that stands for a
    tree or a file ("HEAD:dir", "HEAD^{tree}") is refused. It is resolved
    first and peeled second, by id: with "^{commit}" appended to the name
    itself, "HEAD:dir" would look up a path called "dir^{commit}"."""
    # "-..." git would take for an option. ":" selects by path, in a commit
    # ("HEAD:dir") or in the index (":file"), or searches messages (":/text"):
    # none of them names a commit by what the repository's history holds.
    if name.startswith("-") or ":" in name:
        raise GitError("rev-parse")
    first = _git(repo, "rev-parse", "--verify", "--quiet", name).decode().strip()
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", first):
        raise GitError("rev-parse")
    sha = _git(repo, "rev-parse", "--verify", "--quiet", first + "^{commit}").decode().strip()
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha):
        raise GitError("rev-parse")
    return sha


_FILE_MODES = (b"100644", b"100755", b"100664", b"120000")       # a file, an executable, an old group-writable file, a link
_OBJECT_ID = re.compile(rb"[0-9a-f]{40}|[0-9a-f]{64}")


def _tree_record(record: bytes) -> tuple:
    """One record of `git ls-tree -r -l -z`: "<mode> <type> <id> <size>\\t<path>".

    A file or a link is a blob with a size, or "BAD" where its content is not
    in the object store. A submodule is a commit with mode 160000 and "-" for
    a size. Anything else is not a record git writes, and reading on would
    file a real path under the wrong heading.
    """
    meta, tab, path = record.partition(b"\t")
    fields = meta.split()
    if not tab or not path or len(fields) != 4:
        raise GitError("ls-tree")
    mode, otype, oid, size = fields
    is_file = otype == b"blob" and mode in _FILE_MODES and (size.isdigit() or size == b"BAD")
    is_submodule = otype == b"commit" and mode == b"160000" and size == b"-"
    if not _OBJECT_ID.fullmatch(oid) or not (is_file or is_submodule):
        raise GitError("ls-tree")
    return mode, otype, oid, size, path


def scan_commit(repo: str, commit: str, max_bytes: int = DEFAULT_MAX_BYTES) -> dict:
    """Inventory of one commit, read from git's object store.

    Nothing is checked out, so the working tree plays no part: not a sparse
    checkout, not a filesystem that folds case, not an uncommitted edit, not an
    untracked or ignored file, not a filter that rewrites files on checkout.
    EVERY path in the commit's tree is listed in `files`, read or not, so here
    `files_skipped` counts files, including each one under a skipped directory.
    A symbolic link and a submodule are entries of the tree and are listed,
    not followed. The inventory records the commit's full id.

    A FILE whose content is not in this object store is listed as unreadable.
    A DIRECTORY of the commit that is not here (a partial clone made without
    trees) cannot be listed at all, and that is an error: GitError.
    """
    sha = _resolve_commit(repo, commit)
    inv = _Inventory(max_bytes)
    wanted, seen = [], set()
    # --full-tree: the whole commit, whichever directory of the repository was named.
    listing = _git(repo, "ls-tree", "-r", "-l", "-z", "--full-tree", sha)
    if listing and not listing.endswith(b"\x00"):         # every record ends with a NUL: this one was cut short
        raise GitError("ls-tree")
    for record in listing.split(b"\x00")[:-1]:
        mode, otype, oid, size, path = _tree_record(record)
        # surrogateescape keeps two paths apart that differ only in bytes
        # that are not UTF-8; "replace" would give both the same name.
        rel = path.decode("utf-8", errors="surrogateescape")
        if rel in seen:                               # a tree names each path once
            raise GitError("ls-tree")
        seen.add(rel)
        if mode == b"120000":
            inv.skip(rel, "symlink")
        elif otype != b"blob":
            inv.skip(rel, "submodule")
        elif any(part in SKIP_DIRS for part in rel.split("/")[:-1]):
            inv.skip(rel, "in-skipped-directory")
        else:
            # git gives no size for a file whose content is not in this object
            # store. It is asked for anyway, and comes back as unreadable.
            length = int(size) if size.isdigit() else 0
            reason = inv.skip_reason(rel, length)
            if reason:
                inv.skip(rel, reason)
            else:
                wanted.append((rel, length, oid.decode(), size.isdigit()))
    start = 0
    while start < len(wanted):
        end, total = start, 0
        while end < len(wanted) and (end == start or total + wanted[end][1] <= _BATCH_BYTES):
            total += wanted[end][1]
            end += 1
        batch, start = wanted[start:end], end
        contents = _read_blobs(repo, sorted({oid for _, _, oid, _ in batch}))
        for rel, length, oid, sized in batch:
            if oid not in contents:
                inv.skip(rel, "unreadable")        # not in this object store, e.g. a partial clone
            elif sized and len(contents[oid]) != length:
                raise GitError("cat-file")         # the listing and the content disagree about this file
            else:
                inv.add(rel, contents[oid])
    return dict(inv.result(), commit=sha)


class _Parser(argparse.ArgumentParser):
    """argparse repeats the arguments it rejects. This says only that they were rejected."""

    def error(self, message):
        print("error: bad arguments; run with --help for the usage", file=sys.stderr)
        raise SystemExit(2)


def _size_limit(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def _main(argv: list[str] | None = None) -> int:
    ap = _Parser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="inventory a commit, or a directory as it is on disk")
    s.add_argument("root", help="the repository with --commit, otherwise the directory to read")
    s.add_argument("--commit", help="read this commit from git instead of the files on disk")
    s.add_argument("--out")
    s.add_argument("--max-bytes", type=_size_limit, default=DEFAULT_MAX_BYTES)
    sub.add_parser("rules", help="print the rule table")
    args = ap.parse_args(argv)

    if args.cmd == "rules":
        json.dump([{"rule": r, "family": f, "category": c, "status": s_} for r, f, c, s_, _ in RULES],
                  sys.stdout, indent=2)
        sys.stdout.write("\n")
        sys.stdout.flush()
        return 0

    if args.cmd == "scan":
        if not os.path.isdir(args.root):
            print("error: the root is not a directory", file=sys.stderr)
            return 2
        # Reading a commit needs nothing from the directory but a way in, and
        # git decides that. Reading the directory itself needs to list it.
        if args.commit is None and not os.access(args.root, os.R_OK | os.X_OK):
            print("error: the root cannot be read", file=sys.stderr)
            return 2
        if args.out is not None and os.path.lexists(args.out):
            print("error: --out names something that exists; the scanner does not write over a file",
                  file=sys.stderr)
            return 2
        if args.commit is None:
            inv = dict(scan_tree(args.root, args.max_bytes), commit=None)
        else:
            try:
                inv = scan_commit(args.root, args.commit, args.max_bytes)
            except GitError as failed:
                # Neither the repository nor the commit is repeated.
                reason = {"rev-parse": "git does not know that commit in that repository",
                          "ls-tree": "git could not list every directory of that commit; "
                                     "a clone made without them cannot be inventoried",
                          "cat-file": "git's answer for the contents of the files was not complete",
                          "not-run": "git could not be run",
                          "timed-out": "git did not answer in time",
                          }.get(failed.args[0], f"git {failed.args[0]} failed")
                print(f"error: {reason}", file=sys.stderr)
                return 2
        text = json.dumps(inv, indent=2) + "\n"
        if args.out is not None:                   # an empty name is an error, not "use stdout"
            created = False
            try:
                with open(args.out, "x", encoding="utf-8") as fh:  # "x": never over a file
                    created = True
                    fh.write(text)
            except OSError:
                if created:                        # half an inventory is worse than none, and blocks a retry
                    try:
                        os.unlink(args.out)
                    except OSError:
                        pass
                raise
        else:
            try:
                sys.stdout.write(text)
                sys.stdout.flush()                 # a reader that went away is an error, found here
            except OSError:
                # Python would try the write again on its way out and exit
                # with a status of its own. Nothing more goes to this stream.
                sys.stdout = open(os.devnull, "w")
                print("error: the inventory could not be written to standard output", file=sys.stderr)
                return 2
        src = inv["summary"]["source"]
        classical = sum(src.get(k, 0) for k in CLASSICAL)
        post_quantum = sum(src.get(k, 0) for k in POST_QUANTUM)
        what = f"commit {inv['commit']}" if inv["commit"] else "the directory as it is on disk"
        print(f"scanned {what}: {inv['files_scanned']} file(s); names in source: {classical} classical or legacy, "
              f"{post_quantum} hybrid or post-quantum; {inv['summary']['docs']} in docs; "
              f"skipped {inv['files_skipped'] or 'none'}", file=sys.stderr)
        if inv["files_scanned"] == 0:
            print("error: no file was scanned, so this inventory says nothing", file=sys.stderr)
            return 3
        unread = sum(inv["files_skipped"].get(reason, 0) for reason in ("unreadable", "unreadable-directory"))
        if unread:
            print(f"error: {unread} file(s) or directories could not be read, so this inventory is incomplete",
                  file=sys.stderr)
            return 3
        return 0

    raise ValueError(f"unknown command: {args.cmd}")


def main(argv: list[str] | None = None) -> int:
    # Exit 3 is an answer, so a failure of the tool itself must not use it.
    try:
        return _main(argv)
    except BrokenPipeError:
        sys.stdout = open(os.devnull, "w")         # nothing more can be written to the reader
        return 2
    except Exception as exc:  # noqa: BLE001
        # No message of this tool repeats a path or an argument (the id of the
        # commit it scanned excepted): what it prints is pasted into pull
        # requests. So an exception is named, not quoted.
        frames = traceback.extract_tb(exc.__traceback__)
        where = f" at line {frames[-1].lineno} of {os.path.basename(frames[-1].filename)}" if frames else ""
        print(f"error: {type(exc).__name__}{where}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
