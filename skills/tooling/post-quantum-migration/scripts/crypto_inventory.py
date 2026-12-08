#!/usr/bin/env python3
"""Inventory the cryptography a repository names.

    crypto_inventory.py scan <root> [--out NEW_FILE] [--exclude PATTERN ...] [--max-bytes N]
    crypto_inventory.py rules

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
    any    2 bad usage, a root that cannot be read, or any failure of the tool itself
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
RULES = [
    ("hybrid-tls-group", "ML-KEM hybrid", "key-exchange", "hybrid",
     r"(?i)" + _BC + r"(?:X25519[_-]?MLKEM768|SecP256r1[_-]?MLKEM768|SecP384r1[_-]?MLKEM1024|"
     r"P256[_-]?MLKEM768|P384[_-]?MLKEM1024|X448[_-]?MLKEM1024|"
     r"X25519[_-]?Kyber768(?:Draft00)?)" + _X),
    ("hybrid-ssh-kex", "ML-KEM or NTRU Prime hybrid", "key-exchange", "hybrid",
     r"(?i)" + _BL + r"(?:mlkem768x25519-sha256|mlkem768nistp256-sha256|mlkem1024nistp384-sha384|"
     r"sntrup761x25519-sha512)(?:@openssh\.com)?" + _X),
    ("hybrid-ssh-signature", "ML-DSA hybrid", "signature", "hybrid",
     r"(?i)" + _BL + r"(?:ssh-)?mldsa44-ed25519" + _X),
    ("ml-kem", "ML-KEM", "key-exchange", "post-quantum",
     r"(?i)" + _BC + r"(?:ML[-_]?KEM(?:[-_]?(?:512|768|1024))?|Kyber(?:512|768|1024)?)" + _X),
    ("ml-dsa", "ML-DSA", "signature", "post-quantum",
     r"(?i)" + _BC + r"(?:ML[-_]?DSA(?:[-_]?(?:44|65|87))?|Dilithium[235]?)" + _X),
    ("slh-dsa", "SLH-DSA", "signature", "post-quantum",
     r"(?i)" + _BC + r"(?:SLH[-_]?DSA|SPHINCS\+?)" + _X),
    ("fn-dsa", "FN-DSA", "signature", "post-quantum",
     r"(?i)" + _BC + r"FN[-_]?DSA" + _X),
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


def _matching_exclude(rel: str, excludes: tuple[str, ...]) -> str | None:
    """The first pattern that covers this path. A pattern names a file, or a
    directory and everything under it; one with a glob character is also
    tried as a glob, so a literal "app/[id]" still works. A glob covers a
    path when it matches the path or any directory above it."""
    parts = rel.split("/")
    paths = ["/".join(parts[:n]) for n in range(1, len(parts) + 1)]
    for pattern in excludes:
        prefix = pattern.rstrip("/")
        if prefix in paths:
            return pattern
        if any(ch in pattern for ch in "*?[") and any(fnmatch.fnmatch(path, prefix) for path in paths):
            return pattern
    return None


def _outside_the_tree(pattern: str) -> bool:
    """An exclude is relative to the scanned directory. An absolute path or one
    with ".." names something else, and would put a local path in the inventory."""
    return (pattern.startswith(("/", "\\", "~")) or re.match(r"[A-Za-z]:[\\/]", pattern) is not None
            or ".." in pattern.replace("\\", "/").split("/"))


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
        return {
            "schema": SCHEMA,
            "excludes": list(self.excludes),
            "excludes_unmatched": sorted(set(self.excludes) - self.used_excludes),
            "max_bytes": self.max_bytes,
            "files_scanned": sum(1 for state in self.files.values() if state in ("source", "docs")),
            "files_skipped": dict(sorted(self.skipped.items())),
            "summary": {"source": dict(sorted(by_status.items())),
                        "docs": sum(1 for f in self.findings if f["surface"] == "docs")},
            # path -> "source", "docs", or the reason it was not read
            "files": dict(sorted(self.files.items())),
            "findings": self.findings,
        }


def scan_tree(root: str, max_bytes: int = DEFAULT_MAX_BYTES, excludes: tuple[str, ...] = ()) -> dict:
    """Inventory of every readable text file under a directory. The directory
    itself may be a symbolic link; a link inside it is not followed.

    `excludes` are recorded in the inventory. `files_skipped` counts what was not
    read, by reason. A skipped DIRECTORY (one in SKIP_DIRS, a symlink, a
    nested git repository such as a submodule) counts once whatever it holds, and
    the files under it are not listed in `files`.
    """
    root = os.path.abspath(root)
    inv = _Inventory(excludes, max_bytes)

    def unreadable_directory(err: OSError) -> None:
        # A directory the caller excluded is not a read failure, whatever is in it.
        rel = os.path.relpath(err.filename, root).replace(os.sep, "/") if err.filename else ""
        inv.skip(None, "excluded-by-pattern" if rel and inv.excluded(rel) else "unreadable-directory")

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
            print("error: the root is not a directory", file=sys.stderr)
            return 2
        if not os.access(args.root, os.R_OK | os.X_OK):
            print("error: the root cannot be read", file=sys.stderr)
            return 2
        if any(_outside_the_tree(pattern) for pattern in args.exclude):
            # The pattern is not echoed: it may be a path on this machine.
            print("error: --exclude takes a path or a glob relative to the scanned directory, without '..'",
                  file=sys.stderr)
            return 2
        if args.out and os.path.lexists(args.out):
            print("error: --out names something that exists; the scanner does not write over a file",
                  file=sys.stderr)
            return 2
        # "./src" means "src": paths in the inventory carry no "./".
        excludes = tuple(re.sub(r"^(?:\./+)+", "", pattern) for pattern in args.exclude)
        inv = scan_tree(args.root, args.max_bytes, excludes)
        text = json.dumps(inv, indent=2) + "\n"
        if args.out:
            with open(args.out, "x", encoding="utf-8") as fh:      # "x": never over a file
                fh.write(text)
        else:
            sys.stdout.write(text)
            sys.stdout.flush()                     # a reader that went away is an error, found here
        src = inv["summary"]["source"]
        classical = sum(src.get(k, 0) for k in CLASSICAL)
        post_quantum = sum(src.get(k, 0) for k in POST_QUANTUM)
        print(f"scanned {inv['files_scanned']} file(s); names in source: {classical} classical or legacy, "
              f"{post_quantum} hybrid or post-quantum; {inv['summary']['docs']} in docs; "
              f"skipped {inv['files_skipped'] or 'none'}", file=sys.stderr)
        for pattern in inv["excludes_unmatched"]:
            print(f"warning: --exclude {pattern!r} matched no file", file=sys.stderr)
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
        # No message of this tool repeats a path: its output is pasted into pull
        # requests. An OSError's text names the file, so only its reason is printed.
        reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else exc
        print(f"error: {type(exc).__name__}: {reason}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
