#!/usr/bin/env python3
"""Inventory the cryptography a repository names.

    crypto_inventory.py scan <root> [--out FILE] [--exclude PATTERN ...] [--max-bytes N]
    crypto_inventory.py rules

A finding is a LEAD: a place where the text of a file names an algorithm, a
curve, a protocol version or a private-key type. It is produced by pattern
matching, so it cannot see an algorithm chosen at run time, a dependency's
internals, or configuration that lives outside the tree. Read the code before
acting on one.

Only the matched token is recorded, never the line around it, so a secret that
happens to share a line with an algorithm name does not reach the output.

This script reports what one tree names. Comparing two commits is
`inventory_delta.py`'s job, which reads them from git and can tell a file that
was moved, renamed or changed from one that was not.

Exit codes
    scan   0 scanned at least one file
           3 scanned no file (nothing was checked, which is not "nothing found")
    any    2 bad usage, unreadable input, or any failure of the tool itself
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import stat
import sys
from collections import Counter

SCHEMA = "post-quantum-migration/inventory/1"

# Statuses that mean "this still has to move".
NEEDS_MIGRATION = ("quantum-vulnerable", "legacy-protocol", "pre-pq-protocol")
PROTECTED = ("hybrid", "post-quantum")
# A name that the text switches OFF. It is recorded, with the rule's own status
# under "of", but it is neither a use nor a protection.
SWITCHED_OFF = "switched-off"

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
_L = r"(?![a-z])"           # not followed by a lower-case letter
_X = r"(?![A-Za-z0-9])"     # not followed by a letter or digit
RULES = [
    ("hybrid-tls-group", "ML-KEM hybrid", "key-exchange", "hybrid",
     r"(?i)" + _BL + r"(?:X25519[_-]?MLKEM768|SecP256r1[_-]?MLKEM768|SecP384r1[_-]?MLKEM1024|"
     r"P256[_-]?MLKEM768|P384[_-]?MLKEM1024|X448[_-]?MLKEM1024|"
     r"X25519[_-]?Kyber768(?:Draft00)?)" + _X),
    ("hybrid-ssh-kex", "ML-KEM or NTRU Prime hybrid", "key-exchange", "hybrid",
     r"(?i)" + _BL + r"(?:mlkem768x25519-sha256|mlkem768nistp256-sha256|mlkem1024nistp384-sha384|"
     r"sntrup761x25519-sha512)(?:@openssh\.com)?"),
    ("hybrid-ssh-signature", "ML-DSA hybrid", "signature", "hybrid",
     r"(?i)" + _BL + r"(?:ssh-)?mldsa44-ed25519" + _X),
    ("ml-kem", "ML-KEM", "key-exchange", "post-quantum",
     r"(?i)" + _BL + r"(?:ML[-_]?KEM(?:[-_]?(?:512|768|1024))?|Kyber(?:512|768|1024)?)" + _X),
    ("ml-dsa", "ML-DSA", "signature", "post-quantum",
     r"(?i)" + _BL + r"(?:ML[-_]?DSA(?:[-_]?(?:44|65|87))?|Dilithium[235]?)" + _X),
    ("slh-dsa", "SLH-DSA", "signature", "post-quantum",
     r"(?i)" + _BL + r"(?:SLH[-_]?DSA|SPHINCS\+?)" + _X),
    ("fn-dsa", "FN-DSA", "signature", "post-quantum",
     r"(?i)" + _BL + r"FN[-_]?DSA" + _X),
    # Three-letter names get a strict break on both sides: in a base64 blob
    # "HQC" turns up by chance, and it must not count as a protection.
    ("xmss", "XMSS", "signature", "post-quantum",
     r"(?i)" + _BL + r"XMSS(?:MT)?" + _X),
    ("hqc", "HQC", "key-exchange", "post-quantum",
     r"(?i)" + _BL + r"HQC(?:[-_]?(?:128|192|256))?" + _X),
    ("legacy-tls", "TLS 1.1 or older, or SSL", "protocol", "legacy-protocol",
     r"(?i)" + _BL + r"(?:TLS[ _-]?v?1(?:[._-][01](?!\d)|(?![._-]?\d))|TLSv?1[01](?!\d)|Version(?:TLS1[01]|SSL30)|"
     r"TLS[ _-]?VERSION[ _=:\"']{1,3}1(?:[._][01](?!\d)|(?![._]?\d))|SSL[ _-]?v?[23](?:[._]?0)?)" + _X),
    ("tls-1.2", "TLS 1.2", "protocol", "pre-pq-protocol",
     r"(?i)" + _BL + r"(?:TLS[ _-]?v?1[._-]2|TLSv?12|VersionTLS12|TLS[ _-]?VERSION[ _=:\"']{1,3}1[._]2)" + _X),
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
    # only in the three places that name a key family with them.
    ("key-family-name", "EC or DH key family", "public-key", "quantum-vulnerable",
     r"""(?:getInstance\(\s*["'](?i:EC|DH|XDH|XEC)["']|-algorithm\s+(?i:EC|DH)(?![A-Za-z0-9])|"""
     r"""KEYTYPE_(?:EC|DH)(?![A-Za-z0-9])|["']?kty["']?\s*[:=]\s*["']?(?:EC|OKP)(?![A-Za-z0-9]))"""),
    ("finite-field-dh", "Diffie-Hellman", "key-exchange", "quantum-vulnerable",
     r"(?:" + _BU + r"(?:Diffie[-_ ]?[Hh]ellman(?:-group\d+)?|DHE)|"
     + _BL + r"(?:diffie[-_ ]?[Hh]ellman(?:-group\d+)?|ffdhe\d{4}|dhparams?))" + _X),
    ("dsa", "DSA", "signature", "quantum-vulnerable",
     r"(?:(?<![A-Z0-9-])(?:DSA|DSS)(?=[A-Z][a-z])|(?<=_)DSS(?=_)|"
     r"(?:(?<![A-Z0-9-])DSA|(?<![A-Za-z0-9-])(?:dsa|gendsa)|" + _BL + r"ssh-dss)" + _X + r")"),
    ("rsa", "RSA", "public-key", "quantum-vulnerable",
     r"(?:" + _BU + r"(?:RSA|Rsa(?=[A-Z]))|" + _BL + r"(?:rsa|genrsa))" + _L),
]
_COMPILED = [(rid, fam, cat, status, re.compile(pat)) for rid, fam, cat, status, pat in RULES]

# A name that is being switched OFF is not a use of it. Each form below is
# scoped to the item it switches off and no further, because an exemption that
# reaches past its item hides whatever real use follows on the same line.
#
#   "ssl.OP_NO_TLSv1_1", "-no_tls1", "no-sslv3", "disable_mlkem"
#       a no / disable / without prefix, on the name it is attached to
#   "HIGH:!aNULL:!ECDHE-RSA-AES128-SHA"
#       "!" in a cipher string: that one item. It must follow ":" or a quote
#       and end at a list separator, which is where a cipher string puts it.
#       "if (!RSA_verify(sig))" and "ok := !rsaEnabled;" are uses.
#   "SSLProtocol all -SSLv3", "Protocol=-TLSv1.2", "Groups = X25519MLKEM768:-X25519"
#       a lone hyphen, for the protocol spellings with a "v", for group and
#       curve names, and for any hybrid or post-quantum name.
#       "openssl s_client -tls1_2" and "curl --tlsv1.2" SELECT a version.
#   "jdk.tls.disabledAlgorithms=SSLv3, RSA keySize < 2048"
#       the value of a deny list, up to a quote, a ";", a closing bracket or
#       the next option. "{disabledAlgorithms: [], algorithm: RSA}" is a use.
#   "KexAlgorithms -diffie-hellman-group1-sha1,ssh-rsa"
#       an OpenSSH list that starts with "-": that one list
_PROTOCOL_RULES = frozenset({"legacy-tls", "tls-1.2"})
_GROUP_RULES = frozenset({"x25519", "named-curve"})      # names a group list removes with "-"
_OFF_PREFIX = re.compile(r"(?i)(?<![A-Za-z0-9])(?:no|disabled?|without)[_-]$")
_LONE_HYPHEN = re.compile(r"(?:^|[\s,:+(\"'=])-$")
_OFF_SPANS = (
    re.compile(r"(?<=[:\"'])!(?P<off>[A-Za-z0-9_+@-]+)(?=\s*$|[:\"';,])"),
    re.compile(r"(?i)disabled?Algorithms[\"']?\s*[=:,]\s*[\"']?(?P<off>.*?)(?=$|[\"';)\]}]|\s--?[A-Za-z])"),
    re.compile(r"(?i)(?<![A-Za-z])(?:KexAlgorithms|HostKeyAlgorithms|PubkeyAccepted(?:Algorithms|KeyTypes)|"
               r"HostbasedAccepted(?:Algorithms|KeyTypes)|CASignatureAlgorithms)[ \t=]+(?P<off>-[^\s\"']*)"),
)
_WINDOW = 24      # how far back a prefix can reach; keeps a long line linear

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
# Prose. Findings here are reported but do not count in a diff. Any other
# ".txt" file is source: CMakeLists.txt and requirements.txt are not prose.
DOC_SUFFIXES = (".md", ".mdx", ".markdown", ".rst", ".adoc", ".asciidoc", ".tex", ".org")
# ... and so are the files projects keep their notes in, with no extension or
# as ".txt". Without this, one line in a CHANGELOG would count as a protection.
PROSE_NAMES = frozenset({
    "readme", "changelog", "changes", "history", "news", "notes", "todo", "plan", "roadmap",
    "license", "licence", "copying", "notice", "authors", "contributors", "contributing",
})
DEFAULT_MAX_BYTES = 1_000_000
_CHUNK_BYTES = 32_000_000


# Every rule above needs one of these fragments to match, so a line without
# any of them is skipped without running the rules. This is only a fast path:
# it must never hide a finding, and a test compares it with the slow path.
_CANDIDATE = re.compile(
    r"(?i)rsa|dsa|dss|ecdh|25519|448|kyber|kem|sntrup|dilithium|sphincs|xmss|hqc|tls|"
    r"ssl[ _-]?v?[23]|private key|[rpe]s(?:256|384|512)|p[-_]?(?:224|256|384|521)|sec[pt]\d|"
    r"prime256|brainpool|getinstance|-algorithm|keytype_|kty|hellman|dhe|dhparam")


def _switched_off(rid: str, status: str, masked: str, m: re.Match, spans: list) -> bool:
    if any(start <= m.start() and m.end() <= end for start, end in spans):
        return True
    before = masked[max(0, m.start() - _WINDOW):m.start()]
    if _OFF_PREFIX.search(before):
        return True
    hyphen_form = (status in PROTECTED or rid in _GROUP_RULES
                   or m.group(0).lower().startswith("ffdhe")        # a group; "-dhparam" is an option
                   or (rid in _PROTOCOL_RULES and m.group(0)[3:4] in ("v", "V")))
    return hyphen_form and bool(_LONE_HYPHEN.search(before))


def _scan_line(line: str, lineno: int) -> list[dict]:
    """Every rule, in order, over one line."""
    out = []
    masked = line
    spans = None
    for rid, fam, cat, status, rx in _COMPILED:
        hits = list(rx.finditer(masked))
        if not hits:
            continue
        if spans is None:
            spans = [m.span("off") for pattern in _OFF_SPANS for m in pattern.finditer(line)]
        for m in hits:
            finding = {"line": lineno, "col": m.start() + 1, "rule": rid, "family": fam,
                       "category": cat, "status": status, "match": m.group(0)}
            if _switched_off(rid, status, masked, m, spans):
                finding.update(status=SWITCHED_OFF, of=status)
            out.append(finding)
        # Mask what this rule consumed so a later rule cannot re-read it.
        masked = rx.sub(lambda m: "\x00" * len(m.group(0)), masked)
    return out


def scan_text(text: str) -> list[dict]:
    """Findings in one file's text. Each is {line, col, rule, family, category, status, match};
    a name that is being switched off has status "switched-off" and the rule's own status under "of"."""
    if not _CANDIDATE.search(text):
        return []
    out = []
    # Split on "\n" only: str.splitlines() also breaks on form feeds and
    # Unicode separators, which would shift every later line number.
    for lineno, line in enumerate(text.split("\n"), start=1):
        if _CANDIDATE.search(line):
            out.extend(_scan_line(line.rstrip("\r"), lineno))
    return out


def _matching_exclude(rel: str, excludes: tuple[str, ...]) -> str | None:
    """The first pattern that covers this path. A pattern names a file, or a
    directory and everything under it; one with a glob character is also
    tried as a glob, so a literal "app/[id]" still works."""
    for pattern in excludes:
        prefix = pattern.rstrip("/")
        if rel == prefix or rel.startswith(prefix + "/"):
            return pattern
        if any(ch in pattern for ch in "*?[") and fnmatch.fnmatch(rel, pattern):
            return pattern
    return None


def surface_of(rel: str) -> str:
    """"docs" for prose, "source" for everything else."""
    name = rel.rsplit("/", 1)[-1].lower()
    stem, _, extension = name.partition(".")
    if name.endswith(DOC_SUFFIXES) or (stem in PROSE_NAMES and extension in ("", "txt")):
        return "docs"
    return "source"


class _Inventory:
    """Collects findings and what became of every path that was looked at."""

    def __init__(self, excludes: tuple[str, ...], max_bytes: int):
        self.excludes = tuple(sorted(set(excludes)))
        self.max_bytes = max_bytes
        self.findings: list[dict] = []
        self.skipped: Counter = Counter()
        self.files: dict[str, str] = {}
        self.used_excludes: set[str] = set()

    def skip(self, rel: str | None, reason: str) -> None:
        self.skipped[reason] += 1
        if rel is not None:
            self.files[rel] = reason

    def excluded(self, rel: str) -> bool:
        """Whether the caller excluded this path. Asked before any other
        reason, so an exclude covers a lockfile, a link or a file under a
        skipped directory like any other path."""
        matching = [pattern for pattern in self.excludes if _matching_exclude(rel, (pattern,))]
        self.used_excludes.update(matching)        # every pattern that covers it, not only the first
        return bool(matching)

    def skip_reason(self, rel: str, size: int | None) -> str | None:
        """Why this path will not be read, judged from its name and size."""
        if self.excluded(rel):
            return "excluded-by-pattern"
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
        by_status.pop(SWITCHED_OFF, None)
        switched_off = sum(1 for f in self.findings
                           if f["surface"] == "source" and f["status"] == SWITCHED_OFF)
        return {
            "schema": SCHEMA,
            "excludes": list(self.excludes),
            "excludes_unmatched": sorted(set(self.excludes) - self.used_excludes),
            "max_bytes": self.max_bytes,
            "files_scanned": sum(1 for state in self.files.values() if state in ("source", "docs")),
            "files_skipped": dict(sorted(self.skipped.items())),
            "summary": {"source": dict(sorted(by_status.items())), "switched_off": switched_off,
                        "docs": sum(1 for f in self.findings if f["surface"] == "docs")},
            # path -> "source", "docs", or the reason it was not read
            "files": dict(sorted(self.files.items())),
            "findings": self.findings,
        }


def scan_tree(root: str, max_bytes: int = DEFAULT_MAX_BYTES, excludes: tuple[str, ...] = ()) -> dict:
    """Inventory of every readable text file under a directory.

    `excludes` are recorded in the inventory, and two inventories taken with
    different excludes cannot be compared. `files_skipped` counts what was not
    read, by reason. A skipped DIRECTORY (one in SKIP_DIRS, a symlink, a
    nested repository such as a submodule) counts once whatever it holds, and
    the files under it are not listed in `files`.
    """
    root = os.path.abspath(root)
    inv = _Inventory(excludes, max_bytes)

    def unreadable_directory(err: OSError) -> None:
        # A directory the caller excluded is not a read failure, whatever is in it.
        rel = os.path.relpath(err.filename, root).replace(os.sep, "/") if err.filename else ""
        pattern = _matching_exclude(rel, inv.excludes)
        if pattern is None:
            inv.skip(None, "unreadable-directory")
        else:
            inv.used_excludes.add(pattern)
            inv.skip(None, "excluded-by-pattern")

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False, onerror=unreadable_directory):
        kept = []
        for d in sorted(dirnames):
            full = os.path.join(dirpath, d)
            not_walked = ("excluded-directory" if d in SKIP_DIRS else "symlink" if os.path.islink(full)
                          else "nested-repository" if os.path.lexists(os.path.join(full, ".git")) else None)
            if not_walked is None:
                kept.append(d)
            elif inv.excluded(os.path.relpath(full, root).replace(os.sep, "/")):
                inv.skip(None, "excluded-by-pattern")      # the caller's exclude comes first
            else:
                inv.skip(None, not_walked)
        dirnames[:] = kept
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if inv.excluded(rel):
                inv.skip(rel, "excluded-by-pattern")
                continue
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


def scan_blobs(entries, read, max_bytes: int = DEFAULT_MAX_BYTES, excludes: tuple[str, ...] = ()) -> dict:
    """Inventory of files given as (path, size, key, kind) entries.

    `kind` is "file", "symlink" or "submodule". Only files are read, through
    `read(keys) -> {key: bytes}`, in batches, and only those the name and size
    rules let through. This scans a git commit without checking it out. Every
    entry is listed in `files`, so here `files_skipped` counts FILES, including
    each one under a skipped directory.
    """
    inv = _Inventory(excludes, max_bytes)
    wanted = []
    for rel, size, key, kind in sorted(entries):
        if inv.excluded(rel):
            inv.skip(rel, "excluded-by-pattern")           # before any other reason
        elif kind != "file":
            inv.skip(rel, kind)
        elif any(part in SKIP_DIRS for part in rel.split("/")[:-1]):
            inv.skip(rel, "in-excluded-directory")
        else:
            reason = inv.skip_reason(rel, size)
            if reason:
                inv.skip(rel, reason)
            else:
                wanted.append((rel, size, key))
    while wanted:
        batch, total = [], 0
        while wanted and (not batch or total + wanted[0][1] <= _CHUNK_BYTES):
            batch.append(wanted.pop(0))
            total += batch[-1][1]
        contents = read(sorted({key for _, _, key in batch}))
        for rel, _, key in batch:
            if key in contents:
                inv.add(rel, contents[key])
            else:
                inv.skip(rel, "unreadable")
    return inv.result()


def _key(f: dict) -> tuple:
    # Line numbers move when a file is edited, so identity is where and what,
    # counted as a multiset. Case and separators are ignored, so respelling a
    # name that stays ("x25519" to "X25519") is not one use gone and one added.
    return (f["path"], f["rule"], re.sub(r"[\s_.-]", "", f["match"]).lower())


def check_inventory(inv, name: str) -> None:
    ok = (isinstance(inv, dict) and inv.get("schema") == SCHEMA
          and isinstance(inv.get("findings"), list) and isinstance(inv.get("files"), dict)
          and isinstance(inv.get("files_scanned"), int) and isinstance(inv.get("max_bytes"), int))
    if not ok:
        raise ValueError(f"{name}: not a {SCHEMA} inventory")


_READ = ("source", "docs")


def compare(before: dict, after: dict, renamed: dict | None = None) -> dict:
    """What the names in two inventories say changed. A report, not a verdict
    on the change: it compares names in text, file by file.

    `renamed` maps an old path to its new one, so a renamed file is compared
    with itself (only git can tell).

    A file takes part only when both inventories read it, or when it exists on
    one side only. A file read on one side and skipped on the other (grown
    past the size limit, turned binary, replaced by a link) is listed under
    `not_comparable` and its names are left out: a name that appears or
    vanishes there is a change in what was READ, not in what was written.

    The result sorts what it found into three groups:
      worse    a classical name added, or a hybrid or post-quantum name gone
               from a file that is still there and still read
      review   things a reader has to settle (see `review_items`), among
               them any name that left together with its file
      info     classical names gone from a file that is still read, and
               hybrid or post-quantum names added
    """
    check_inventory(before, "before")
    check_inventory(after, "after")
    if before.get("excludes", []) != after.get("excludes", []):
        raise ValueError("the two inventories were taken with different excludes")
    if before["max_bytes"] != after["max_bytes"]:
        raise ValueError("the two inventories were taken with different size limits (--max-bytes)")
    renamed = dict(renamed or {})
    bf = {renamed.get(path, path): state for path, state in before["files"].items()}
    af = after["files"]

    skip = {}
    for path in sorted(set(bf) & set(af)):
        b, a = bf[path], af[path]
        if "unreadable" not in (b, a) and (b in _READ) != (a in _READ):
            skip[path] = {"before": b, "after": a, "why": "read on one side only"}
    for path in sorted(set(bf) | set(af)):
        sides = [side for side, files in (("before", bf), ("after", af)) if files.get(path) == "unreadable"]
        if sides:
            skip[path] = {"before": bf.get(path, "absent"), "after": af.get(path, "absent"),
                          "why": f"could not be read ({' and '.join(sides)})"}

    spelled = {}          # key -> the spelling to show for it

    def bag(inv, wanted, rename=None):
        counter = Counter()
        for f in inv["findings"]:
            path = (rename or {}).get(f["path"], f["path"])
            if f["surface"] == "source" and wanted(f) and path not in skip:
                key = _key({**f, "path": path})
                counter[key] += 1
                spelled.setdefault(key, f["match"])
        return counter

    def rows(counter):
        return [{"path": key[0], "rule": key[1], "match": spelled[key], "count": n}
                for key, n in sorted(counter.items())]

    def classical(f):
        return f["status"] in NEEDS_MIGRATION

    def protected(f):
        return f["status"] in PROTECTED

    def refused(f):            # a classical name or an old protocol that is switched off
        return f["status"] == SWITCHED_OFF and f.get("of") in NEEDS_MIGRATION

    b_classical, a_classical = bag(before, classical, renamed), bag(after, classical)
    b_protected, a_protected = bag(before, protected, renamed), bag(after, protected)
    b_refused, a_refused = bag(before, refused, renamed), bag(after, refused)

    gone = b_classical - a_classical
    protection_gone = b_protected - a_protected
    # A name whose file is no longer there did not necessarily go anywhere:
    # the file may have been moved to where the scan does not read. That is a
    # question for a reader, whichever kind of name it is.
    with_file = Counter({key: n for key, n in (gone + protection_gone).items() if key[0] not in af})
    unreadable_directories = [f"{side}: {n}" for side, inv in (("before", before), ("after", after))
                              for n in [(inv.get("files_skipped") or {}).get("unreadable-directory", 0)] if n]
    empty = [side for side, inv in (("before", before), ("after", after)) if inv["files_scanned"] == 0]
    return {
        "schema": "post-quantum-migration/comparison/1",
        "coverage": {side: {"files_scanned": inv["files_scanned"],
                            "files_skipped": inv.get("files_skipped", {})}
                     for side, inv in (("before", before), ("after", after))},
        "worse": {
            "classical_added": rows(a_classical - b_classical),
            "protections_removed": rows(protection_gone - with_file),
        },
        "review": {
            # Names that left together with their file: deleted on purpose,
            # or still in use from somewhere the scan does not read?
            "removed_with_file": rows(with_file),
            # A refusal of a classical name that is gone: did something at
            # least as strict replace it?
            "switch_offs_removed": rows(b_refused - a_refused),
            # A new refusal: is it really one? The scanner recognises the
            # form, not the meaning.
            "switch_offs_added": rows(a_refused - b_refused),
            "not_comparable": [{"path": path, **detail} for path, detail in sorted(skip.items())],
            "unreadable_directories": unreadable_directories,
            "inventory_read_no_file": empty,
        },
        "info": {
            "classical_removed": rows(gone - with_file),
            "classical_remaining": sum((a_classical & b_classical).values()),
            "protections_added": rows(a_protected - b_protected),
        },
    }


def review_items(comparison: dict) -> int:
    """How many things in a comparison a reader has to settle."""
    return sum(len(v) for v in comparison["review"].values())


def verdict_of(comparison: dict) -> str:
    """WORSE, REVIEW or CLEAN. None of them says a migration is correct."""
    if comparison["worse"]["classical_added"] or comparison["worse"]["protections_removed"]:
        return "WORSE"
    return "REVIEW" if review_items(comparison) else "CLEAN"


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="inventory a tree")
    s.add_argument("root")
    s.add_argument("--out")
    s.add_argument("--exclude", action="append", default=[], metavar="PATTERN",
                   help="skip a file, a directory, or a glob, relative to root; repeatable")
    s.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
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
            print(f"error: not a directory: {args.root}", file=sys.stderr)
            return 2
        if not os.access(args.root, os.R_OK | os.X_OK):
            print(f"error: cannot read the directory: {args.root}", file=sys.stderr)
            return 2
        inv = scan_tree(args.root, args.max_bytes, tuple(args.exclude))
        text = json.dumps(inv, indent=2) + "\n"
        if args.out:
            with open(args.out, "w", encoding="utf-8") as fh:
                fh.write(text)
        else:
            sys.stdout.write(text)
            sys.stdout.flush()                     # a reader that went away is an error, found here
        src = inv["summary"]["source"]
        need = sum(src.get(k, 0) for k in NEEDS_MIGRATION)
        prot = sum(src.get(k, 0) for k in PROTECTED)
        print(f"scanned {inv['files_scanned']} file(s); source findings: {need} to migrate, "
              f"{prot} hybrid or post-quantum, {inv['summary']['switched_off']} switched off; "
              f"{inv['summary']['docs']} in docs; "
              f"skipped {inv['files_skipped'] or 'none'}", file=sys.stderr)
        for pattern in inv["excludes_unmatched"]:
            print(f"warning: --exclude {pattern!r} matched no file", file=sys.stderr)
        if inv["files_scanned"] == 0:
            print("error: no file was scanned, so this inventory says nothing", file=sys.stderr)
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
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
