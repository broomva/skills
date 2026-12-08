#!/usr/bin/env python3
"""Inventory the cryptography a repository names, and compare two inventories.

    crypto_inventory.py scan <root> [--out FILE] [--exclude PATTERN ...] [--max-bytes N]
    crypto_inventory.py diff <before.json> <after.json>
    crypto_inventory.py rules

A finding is a LEAD: a place where the text of a file names an algorithm, a
curve, a protocol version or a private-key type. It is produced by pattern
matching, so it cannot see an algorithm chosen at run time, a dependency's
internals, or configuration that lives outside the tree. Read the code before
acting on one.

Only the matched token is recorded, never the line around it, so a secret that
happens to share a line with an algorithm name does not reach the output.

Exit codes
    scan   0 scanned at least one file
           3 scanned no file (nothing was checked, which is not "nothing found")
    diff   0 nothing introduced          1 something introduced
    any    2 bad usage, unreadable input, or any failure of the tool itself
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import sys
from collections import Counter

SCHEMA = "post-quantum-migration/inventory/1"

# Statuses that mean "this still has to move".
NEEDS_MIGRATION = ("quantum-vulnerable", "legacy-protocol", "pre-pq-protocol")
PROTECTED = ("hybrid", "post-quantum")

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
     r"SSL[ _-]?v?[23](?:[._]?0)?)" + _X),
    ("tls-1.2", "TLS 1.2", "protocol", "pre-pq-protocol",
     r"(?i)" + _BL + r"(?:TLS[ _-]?v?1[._-]2|TLSv?12|VersionTLS12)" + _X),
    ("private-key-block", "private key in the tree", "key-material", "quantum-vulnerable",
     r"-----BEGIN (?:RSA|EC|DSA) PRIVATE KEY-----"),
    ("jwt-alg", "RSA or ECDSA token signature", "token-alg", "quantum-vulnerable",
     _BU + r"(?:RS|PS|ES)(?:256K?|384|512)" + _X),
    ("eddsa", "EdDSA", "signature", "quantum-vulnerable",
     r"(?:" + _BU + r"(?:EdDSA|EDDSA|Ed25519|ED25519|Ed448|ED448)|" + _BL + r"(?:eddsa|ed25519|ed448))" + _L),
    ("ecdsa", "ECDSA", "signature", "quantum-vulnerable",
     r"(?:" + _BU + r"(?:ECDSA|ECDsa|Ecdsa)|" + _BL + r"ecdsa)" + _L),
    ("ecdh", "ECDH", "key-exchange", "quantum-vulnerable",
     # "ssl_ecdh_curve" and "ECDHParameters" are the names of settings that
     # take a group list. The setting is not a use; the groups it lists are.
     r"(?:" + _BU + r"(?:ECDiffieHellman|ECDHE?(?!Parameters)|Ecdh)|" + _BL + r"ecdhe?(?!_curve))" + _L),
    ("x25519", "X25519 or X448", "key-exchange", "quantum-vulnerable",
     r"(?:" + _BU + r"(?:X25519|Curve25519|X448)|" + _BL + r"(?:x25519|curve25519|x448))" + _L),
    ("named-curve", "NIST, SEC or Brainpool elliptic curve", "public-key", "quantum-vulnerable",
     r"(?:" + _BU + r"P[-_]?(?:224|256|384|521)(?:K1)?|" + _BL + r"p-?(?:224|256|384|521)|"
     + _BL + r"(?i:sec[pt]\d{3}[rk][12]|prime256v1|nistp(?:224|256|384|521)|"
     r"brainpoolp(?:256|384|512)[rt]1))" + _X),
    # "EC" and "DH" alone are too short to match anywhere, so they are read
    # only in the three places that name a key family with them.
    ("key-family-name", "EC or DH key family", "public-key", "quantum-vulnerable",
     r"""(?:getInstance\(\s*["'](?:EC|DH|XDH|XEC)["']|-algorithm\s+(?:EC|DH)(?![A-Za-z0-9])|"""
     r"""["']?kty["']?\s*[:=]\s*["']?(?:EC|OKP)(?![A-Za-z0-9]))"""),
    ("finite-field-dh", "Diffie-Hellman", "key-exchange", "quantum-vulnerable",
     r"(?:" + _BU + r"(?:Diffie[-_ ]?[Hh]ellman(?:-group\d+)?|DHE)|"
     + _BL + r"(?:diffie[-_ ]?[Hh]ellman(?:-group\d+)?|ffdhe\d{4}|dhparams?))" + _X),
    ("dsa", "DSA", "signature", "quantum-vulnerable",
     r"(?:(?<![A-Z0-9-])(?:DSA|DSS)(?=[A-Z][a-z])|"
     r"(?:(?<![A-Z0-9-])DSA|(?<![A-Za-z0-9-])(?:dsa|gendsa)|" + _BL + r"ssh-dss)" + _X + r")"),
    ("rsa", "RSA", "public-key", "quantum-vulnerable",
     r"(?:" + _BU + r"(?:RSA|Rsa(?=[A-Z]))|" + _BL + r"(?:rsa|genrsa))" + _L),
]
_COMPILED = [(rid, fam, cat, status, re.compile(pat)) for rid, fam, cat, status, pat in RULES]

# A name that is being switched OFF is not a use of it.
#   "ssl.OP_NO_TLSv1_1", "-no_tls1", "no-sslv3"          a no_ or no- prefix
#   "HIGH:!aNULL:!kRSA:!SSLv3"                           "!" in a cipher string
#   "SSLProtocol all -SSLv3 -TLSv1"                      a lone hyphen, for the
#       protocol spellings with a "v" only: "openssl s_client -tls1_2" and
#       "curl --tlsv1.2" select a version, they do not switch it off
_PROTOCOL_RULES = frozenset({"legacy-tls", "tls-1.2"})
_NO_PREFIX = re.compile(r"(?i)(?<![A-Za-z0-9])no[_-]$")
# "!" counts only where a cipher string puts it: after a separator, and with
# the name ending the list item. "if (!RSA_verify(sig))" is a use.
_BANG = re.compile(r"(?:^|[\s:\"',=])![ak]?$")
_ITEM_END = re.compile(r"$|[:\s\"';,]")
_LONE_HYPHEN = re.compile(r"(?:^|[\s,:+(\"'])-$")
# Everything after the key of a deny list names what is refused, so none of it
# is a finding: "jdk.tls.disabledAlgorithms=SSLv3, RSA keySize < 2048", and an
# OpenSSH list that starts with "-", which removes what follows from the default.
_DENY_LIST = re.compile(
    r"(?i)(?:disabled?Algorithms[\"']?\s*[=:,]|"
    r"(?<![A-Za-z])(?:KexAlgorithms|HostKeyAlgorithms|PubkeyAccepted(?:Algorithms|KeyTypes)|"
    r"HostbasedAccepted(?:Algorithms|KeyTypes)|CASignatureAlgorithms)[ \t=]+-)")
# A long unbroken run of base64 or hex is data. Three letters of it will spell
# an algorithm by chance, so the run is blanked before the rules read the line.
_BLOB = re.compile(r"[A-Za-z0-9+/]{64,}")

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
    r"prime256|brainpool|getinstance|-algorithm|kty|hellman|dhe|dhparam")


def _switched_off(rid: str, masked: str, m: re.Match) -> bool:
    before = masked[:m.start()]
    if _NO_PREFIX.search(before):
        return True
    if _BANG.search(before) and _ITEM_END.match(masked, m.end()):
        return True
    hyphen_form = rid in _PROTOCOL_RULES and m.group(0)[3:4] in ("v", "V")
    return hyphen_form and bool(_LONE_HYPHEN.search(before))


def _scan_line(line: str, lineno: int) -> list[dict]:
    """Every rule, in order, over one line."""
    out = []
    masked = _BLOB.sub(lambda m: "\x00" * len(m.group(0)), line)
    deny = _DENY_LIST.search(masked)
    for rid, fam, cat, status, rx in _COMPILED:
        hits = list(rx.finditer(masked))
        if not hits:
            continue
        for m in hits:
            if deny and m.start() >= deny.end():
                continue
            if _switched_off(rid, masked, m):
                continue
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


def _matching_exclude(rel: str, excludes: tuple[str, ...]) -> str | None:
    """The first pattern that covers this path. A pattern with no glob
    character names a file or a directory and everything under it."""
    for pattern in excludes:
        if any(ch in pattern for ch in "*?["):
            if fnmatch.fnmatch(rel, pattern):
                return pattern
        else:
            prefix = pattern.rstrip("/")
            if rel == prefix or rel.startswith(prefix + "/"):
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

    def skip_reason(self, rel: str, size: int | None) -> str | None:
        """Why this path will not be read, judged from its name and size."""
        if rel.rsplit("/", 1)[-1] in SKIP_FILES:
            return "lockfile"
        pattern = _matching_exclude(rel, self.excludes)
        if pattern is not None:
            self.used_excludes.add(pattern)
            return "excluded-by-pattern"
        if size is not None and size > self.max_bytes:
            return "too-large"
        return None

    def add(self, rel: str, raw: bytes) -> None:
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):      # UTF-16 with a byte-order mark is text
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
            "excludes": list(self.excludes),
            "excludes_unmatched": sorted(set(self.excludes) - self.used_excludes),
            "files_scanned": sum(1 for state in self.files.values() if state in ("source", "docs")),
            "files_skipped": dict(sorted(self.skipped.items())),
            "summary": {"source": dict(sorted(by_status.items())),
                        "docs": sum(1 for f in self.findings if f["surface"] == "docs")},
            # path -> "source", "docs", or the reason it was not read
            "files": dict(sorted(self.files.items())),
            "findings": self.findings,
        }


def scan_tree(root: str, max_bytes: int = DEFAULT_MAX_BYTES, excludes: tuple[str, ...] = ()) -> dict:
    """Inventory of every readable text file under a directory.

    `excludes` are recorded in the inventory, and two inventories taken with
    different excludes cannot be compared. `files_skipped` counts what was not
    read, by reason. A skipped DIRECTORY counts once whatever it holds, and
    the files under it are not listed in `files`.
    """
    root = os.path.abspath(root)
    inv = _Inventory(excludes, max_bytes)

    for dirpath, dirnames, filenames in os.walk(
            root, followlinks=False, onerror=lambda _err: inv.skip(None, "unreadable-directory")):
        kept = []
        for d in sorted(dirnames):
            if d in SKIP_DIRS:
                inv.skip(None, "excluded-directory")
            elif os.path.islink(os.path.join(dirpath, d)):
                inv.skip(None, "symlink")
            else:
                kept.append(d)
        dirnames[:] = kept
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if os.path.islink(path):
                inv.skip(rel, "symlink")
                continue
            try:
                reason = inv.skip_reason(rel, os.path.getsize(path))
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
        if kind != "file":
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
    # counted as a multiset. A renamed file therefore reads as introduced in
    # the new path and resolved in the old one; that is deliberate, because the
    # alternative is guessing that two files are the same file.
    return (f["path"], f["rule"], f["match"])


def check_inventory(inv, name: str) -> None:
    ok = (isinstance(inv, dict) and inv.get("schema") == SCHEMA
          and isinstance(inv.get("findings"), list) and isinstance(inv.get("files"), dict)
          and isinstance(inv.get("files_scanned"), int))
    if not ok:
        raise ValueError(f"{name}: not a {SCHEMA} inventory")


def diff_inventories(before: dict, after: dict) -> dict:
    """What changed between two inventories.

    A finding that is gone counts as `resolved`. Each resolved row carries
    `now`: what the later inventory says of that file. "source" means the file
    is still read and the name is gone from it. Anything else means the name
    left WITH its file: "absent" (deleted, renamed, or under a directory the
    scan skips), "docs", or the reason the file is no longer read.
    """
    check_inventory(before, "before")
    check_inventory(after, "after")
    if before.get("excludes", []) != after.get("excludes", []):
        raise ValueError("the two inventories were taken with different excludes")

    def bag(inv, statuses):
        return Counter(_key(f) for f in inv["findings"]
                       if f["surface"] == "source" and f["status"] in statuses)

    def rows(counter):
        return [{"path": p, "rule": r, "match": m, "count": n}
                for (p, r, m), n in sorted(counter.items())]

    b_need, a_need = bag(before, NEEDS_MIGRATION), bag(after, NEEDS_MIGRATION)
    b_prot, a_prot = bag(before, PROTECTED), bag(after, PROTECTED)
    introduced = a_need - b_need
    resolved = rows(b_need - a_need)
    for row in resolved:
        row["now"] = after["files"].get(row["path"], "absent")

    absent = sum(r["count"] for r in resolved if r["now"] == "absent")
    unread = sum(r["count"] for r in resolved if r["now"] not in ("source", "absent"))
    return {
        "schema": "post-quantum-migration/diff/1",
        "counts": {
            "introduced": sum(introduced.values()),
            "resolved": sum(r["count"] for r in resolved),
            "resolved_file_absent": absent,
            "resolved_file_unread": unread,
            "remaining": sum((a_need & b_need).values()),
            "protections_added": sum((a_prot - b_prot).values()),
            "protections_removed": sum((b_prot - a_prot).values()),
        },
        "coverage": {side: {"files_scanned": inv["files_scanned"],
                            "files_skipped": inv.get("files_skipped", {})}
                     for side, inv in (("before", before), ("after", after))},
        "introduced": rows(introduced),
        "resolved": resolved,
        "protections_added": rows(a_prot - b_prot),
        "protections_removed": rows(b_prot - a_prot),
    }


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="inventory a tree")
    s.add_argument("root")
    s.add_argument("--out")
    s.add_argument("--exclude", action="append", default=[], metavar="PATTERN",
                   help="skip a file, a directory, or a glob, relative to root; repeatable")
    s.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    d = sub.add_parser("diff", help="compare two inventories")
    d.add_argument("before")
    d.add_argument("after")
    sub.add_parser("rules", help="print the rule table")
    args = ap.parse_args(argv)

    if args.cmd == "rules":
        json.dump([{"rule": r, "family": f, "category": c, "status": s_} for r, f, c, s_, _ in RULES],
                  sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    if args.cmd == "scan":
        if not os.path.isdir(args.root):
            print(f"error: not a directory: {args.root}", file=sys.stderr)
            return 2
        inv = scan_tree(args.root, args.max_bytes, tuple(args.exclude))
        text = json.dumps(inv, indent=2) + "\n"
        if args.out:
            with open(args.out, "w", encoding="utf-8") as fh:
                fh.write(text)
        else:
            sys.stdout.write(text)
        src = inv["summary"]["source"]
        need = sum(src.get(k, 0) for k in NEEDS_MIGRATION)
        prot = sum(src.get(k, 0) for k in PROTECTED)
        print(f"scanned {inv['files_scanned']} file(s); source findings: {need} to migrate, "
              f"{prot} hybrid or post-quantum; {inv['summary']['docs']} in docs; "
              f"skipped {inv['files_skipped'] or 'none'}", file=sys.stderr)
        for pattern in inv["excludes_unmatched"]:
            print(f"warning: --exclude {pattern!r} matched no file", file=sys.stderr)
        if inv["files_scanned"] == 0:
            print("error: no file was scanned, so this inventory says nothing", file=sys.stderr)
            return 3
        return 0

    result = diff_inventories(_load(args.before), _load(args.after))
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 1 if result["counts"]["introduced"] else 0


def main(argv: list[str] | None = None) -> int:
    # Exit 1 and 3 are answers, so a failure of the tool itself must not use them.
    try:
        return _main(argv)
    except Exception as exc:  # noqa: BLE001
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
