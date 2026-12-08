#!/usr/bin/env python3
"""Inventory the cryptography a repository names, and compare two inventories.

    crypto_inventory.py scan <root> [--out FILE] [--exclude GLOB ...] [--max-bytes N]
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
    scan   0 scanned at least one file   2 usage or unreadable root
           3 scanned no file (nothing was checked, which is not "nothing found")
    diff   0 nothing introduced          1 something introduced   2 usage
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import sys
from collections import Counter

SCHEMA = "pqc-migrate/inventory/1"

# Statuses that mean "this still has to move".
NEEDS_MIGRATION = ("quantum-vulnerable", "legacy-protocol", "pre-pq-protocol")
PROTECTED = ("hybrid", "post-quantum")

# Rules run in this order. A span one rule matched is masked before the next
# rule runs, so "SecP256r1MLKEM768" is one hybrid finding and not also a P-256
# finding, and "ECDSA" is not also a DSA finding. Longer names therefore come
# before the names they contain.
#   (rule id, family, category, status, pattern)
_B = r"(?<![A-Za-z0-9])"   # not preceded by a letter or digit
_L = r"(?![a-z])"          # not followed by a lower-case letter
_X = r"(?![A-Za-z0-9])"    # not followed by a letter or digit
RULES = [
    ("hybrid-tls-group", "ML-KEM hybrid", "key-exchange", "hybrid",
     r"(?i)" + _B + r"(?:X25519MLKEM768|SecP256r1MLKEM768|SecP384r1MLKEM1024|"
     r"X448MLKEM1024|X25519Kyber768(?:Draft00)?)" + _X),
    ("hybrid-ssh-kex", "ML-KEM or NTRU Prime hybrid", "key-exchange", "hybrid",
     r"(?i)" + _B + r"(?:mlkem768x25519-sha256|sntrup761x25519-sha512)(?:@openssh\.com)?"),
    ("hybrid-ssh-signature", "ML-DSA hybrid", "signature", "hybrid",
     r"(?i)" + _B + r"(?:ssh-)?mldsa44-ed25519" + _X),
    ("ml-kem", "ML-KEM", "key-exchange", "post-quantum",
     r"(?i)" + _B + r"(?:ML[-_]?KEM(?:[-_]?(?:512|768|1024))?|Kyber(?:512|768|1024)?)" + _X),
    ("ml-dsa", "ML-DSA", "signature", "post-quantum",
     r"(?i)" + _B + r"(?:ML[-_]?DSA(?:[-_]?(?:44|65|87))?|Dilithium[235]?)" + _X),
    ("slh-dsa", "SLH-DSA", "signature", "post-quantum",
     r"(?i)" + _B + r"(?:SLH[-_]?DSA|SPHINCS\+?)" + _X),
    ("fn-dsa", "FN-DSA", "signature", "post-quantum",
     _B + r"FN[-_]?DSA" + _X),
    ("xmss", "XMSS", "signature", "post-quantum",
     _B + r"XMSS" + _L),
    ("hqc", "HQC", "key-exchange", "post-quantum",
     _B + r"HQC" + _L),
    ("legacy-tls", "TLS 1.1 or older, or SSL", "protocol", "legacy-protocol",
     r"(?i)" + _B + r"(?:TLS[ _]?v?1(?:[._][01])?(?![._]?\d)|TLS1[01](?!\d)|VersionTLS1[01]|SSLv[23])" + _X),
    ("tls-1.2", "TLS 1.2", "protocol", "pre-pq-protocol",
     r"(?i)" + _B + r"(?:TLS[ _]?v?1[._]2|TLS12|VersionTLS12)" + _X),
    ("private-key-block", "private key in the tree", "key-material", "quantum-vulnerable",
     r"-----BEGIN (?:RSA|EC|DSA) PRIVATE KEY-----"),
    ("jwt-alg", "RSA or ECDSA token signature", "token-alg", "quantum-vulnerable",
     _B + r"(?:RS|PS|ES)(?:256|384|512)" + _X),
    ("eddsa", "EdDSA", "signature", "quantum-vulnerable",
     _B + r"(?:EdDSA|eddsa|EDDSA|Ed25519|ed25519|ED25519|Ed448|ed448)" + _L),
    ("ecdsa", "ECDSA", "signature", "quantum-vulnerable",
     _B + r"(?:ECDSA|ecdsa|Ecdsa)" + _L),
    ("ecdh", "ECDH", "key-exchange", "quantum-vulnerable",
     _B + r"(?:ECDHE?|ecdhe?|Ecdh)" + _L),
    ("x25519", "X25519 or X448", "key-exchange", "quantum-vulnerable",
     _B + r"(?:X25519|x25519|Curve25519|curve25519|X448|x448)" + _L),
    ("named-curve", "NIST or SEC elliptic curve", "public-key", "quantum-vulnerable",
     _B + r"(?:[Pp]-?(?:256|384|521)|sec[pP](?:256|384|521)r1|secp256k1|prime256v1|nistp(?:256|384|521))" + _X),
    ("finite-field-dh", "Diffie-Hellman", "key-exchange", "quantum-vulnerable",
     _B + r"(?:[Dd]iffie[-_ ]?[Hh]ellman(?:-group\d+)?|DHE|ffdhe\d{4})" + _X),
    ("dsa", "DSA", "signature", "quantum-vulnerable",
     r"(?<![A-Za-z0-9_-])(?:DSA|dsa|ssh-dss)" + _X),
    ("rsa", "RSA", "public-key", "quantum-vulnerable",
     _B + r"(?:RSA|rsa|Rsa(?=[A-Z]))" + _L),
]
_COMPILED = [(rid, fam, cat, status, re.compile(pat)) for rid, fam, cat, status, pat in RULES]

SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", "node_modules", "vendor", "dist", "build", "target",
    ".venv", "venv", "__pycache__", ".next", ".tox", ".mypy_cache", ".pytest_cache",
})
SKIP_FILES = frozenset({
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb",
    "Cargo.lock", "go.sum", "poetry.lock", "uv.lock", "Gemfile.lock", "composer.lock",
})
DOC_SUFFIXES = (".md", ".mdx", ".rst", ".txt", ".adoc")
DEFAULT_MAX_BYTES = 1_000_000


def scan_text(text: str) -> list[dict]:
    """Findings in one file's text. Each is {line, rule, family, category, status, match}."""
    out = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        masked = line
        for rid, fam, cat, status, rx in _COMPILED:
            for m in rx.finditer(masked):
                out.append({"line": lineno, "col": m.start() + 1, "rule": rid, "family": fam,
                            "category": cat, "status": status, "match": m.group(0)})
            # Mask what this rule consumed so a later rule cannot re-read it.
            masked = rx.sub(lambda m: "\x00" * len(m.group(0)), masked)
    return out


def _is_binary(head: bytes) -> bool:
    return b"\x00" in head


def scan_tree(root: str, max_bytes: int = DEFAULT_MAX_BYTES, excludes: tuple[str, ...] = ()) -> dict:
    """Inventory of every readable text file under root.

    `excludes` are glob patterns matched against the path relative to root.
    They are recorded in the inventory, and two inventories taken with
    different excludes cannot be compared.
    """
    root = os.path.abspath(root)
    excludes = tuple(sorted(set(excludes)))
    findings: list[dict] = []
    skipped = Counter()
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        kept = []
        for d in sorted(dirnames):
            if d in SKIP_DIRS:
                skipped["excluded-directory"] += 1
            elif os.path.islink(os.path.join(dirpath, d)):
                skipped["symlink"] += 1
            else:
                kept.append(d)
        dirnames[:] = kept
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if name in SKIP_FILES:
                skipped["lockfile"] += 1
                continue
            if any(fnmatch.fnmatch(rel, pattern) for pattern in excludes):
                skipped["excluded-by-pattern"] += 1
                continue
            if os.path.islink(path):
                skipped["symlink"] += 1
                continue
            try:
                size = os.path.getsize(path)
                if size > max_bytes:
                    skipped["too-large"] += 1
                    continue
                with open(path, "rb") as fh:
                    raw = fh.read()
            except OSError:
                skipped["unreadable"] += 1
                continue
            if _is_binary(raw[:8192]):
                skipped["binary"] += 1
                continue
            scanned += 1
            surface = "docs" if name.lower().endswith(DOC_SUFFIXES) else "source"
            for f in scan_text(raw.decode("utf-8", errors="replace")):
                f["path"] = rel
                f["surface"] = surface
                findings.append(f)
    findings.sort(key=lambda f: (f["path"], f["line"], f["col"], f["rule"]))
    by_status = Counter(f["status"] for f in findings if f["surface"] == "source")
    return {
        "schema": SCHEMA,
        "excludes": list(excludes),
        "files_scanned": scanned,
        "files_skipped": dict(sorted(skipped.items())),
        "summary": {"source": dict(sorted(by_status.items())),
                    "docs": sum(1 for f in findings if f["surface"] == "docs")},
        "findings": findings,
    }


def _key(f: dict) -> tuple:
    # Line numbers move when a file is edited, so identity is where and what,
    # counted as a multiset. A renamed file therefore reads as introduced in
    # the new path and resolved in the old one; that is deliberate, because the
    # alternative is guessing that two files are the same file.
    return (f["path"], f["rule"], f["match"])


def diff_inventories(before: dict, after: dict) -> dict:
    for name, inv in (("before", before), ("after", after)):
        if inv.get("schema") != SCHEMA:
            raise ValueError(f"{name}: not a {SCHEMA} inventory")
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
    introduced, resolved = a_need - b_need, b_need - a_need
    return {
        "schema": "pqc-migrate/diff/1",
        "counts": {
            "introduced": sum(introduced.values()),
            "resolved": sum(resolved.values()),
            "remaining": sum((a_need & b_need).values()),
            "protections_added": sum((a_prot - b_prot).values()),
            "protections_removed": sum((b_prot - a_prot).values()),
        },
        "introduced": rows(introduced),
        "resolved": rows(resolved),
        "protections_added": rows(a_prot - b_prot),
        "protections_removed": rows(b_prot - a_prot),
    }


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="inventory a tree")
    s.add_argument("root")
    s.add_argument("--out")
    s.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                   help="skip paths matching this glob (relative to root); repeatable")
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
        if inv["files_scanned"] == 0:
            print("error: no file was scanned, so this inventory says nothing", file=sys.stderr)
            return 3
        return 0

    try:
        result = diff_inventories(_load(args.before), _load(args.after))
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 1 if result["counts"]["introduced"] else 0


if __name__ == "__main__":
    sys.exit(main())
