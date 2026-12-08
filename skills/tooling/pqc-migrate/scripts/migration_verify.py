#!/usr/bin/env python3
"""Write the receipt that says whether a migration step is verified.

    # in a git repository: both inventories are taken from commits
    migration_verify.py --base-ref origin/main [--head-ref HEAD] \\
        --test-cmd "make test" [--test-cmd ...] [--probe HOST[:PORT] ...] \\
        [--exclude GLOB ...] [--allow-no-progress] [--out receipt.json]

    # anywhere else: inventories written earlier by crypto_inventory.py
    migration_verify.py --before before.json --after after.json --test-cmd ...

The tool runs every test command and every probe itself and records what it
observed. With --base-ref it also takes both inventories itself, from the two
commits. With --before/--after it reads inventories the caller supplies, and
the receipt says so under `inventory_source`.

Verdicts and exit codes
    PASS (0)        nothing introduced, no protection removed, at least one
                    finding resolved (or --allow-no-progress), every test
                    command exited 0 and every probe passed
    FAIL (1)        any of those conditions was observed to be false
    UNVERIFIED (3)  nothing failed, but something was not checked: no test
                    command was given, a probe could not determine an answer,
                    or tracked files differ from the head commit. Not a pass.
    usage (2)       bad arguments, an unreadable inventory or an unknown ref
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crypto_inventory  # noqa: E402
import tls_probe  # noqa: E402

SCHEMA = "pqc-migrate/receipt/1"
EXIT = {"PASS": 0, "FAIL": 1, "UNVERIFIED": 3}


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, timeout=120)


def resolve_ref(ref: str) -> str:
    r = _git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    if r.returncode != 0:
        raise ValueError(f"not a commit: {ref}")
    return r.stdout.decode().strip()


def inventory_at(commit: str, excludes: tuple[str, ...] = ()) -> dict:
    """Inventory of the tracked files of one commit, read through `git archive`."""
    r = _git("archive", "--format=tar", commit)
    if r.returncode != 0:
        raise ValueError(f"git archive failed for {commit}: {r.stderr.decode().strip()}")
    tmp = tempfile.mkdtemp(prefix="pqc-migrate-")
    try:
        with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tar:
            if hasattr(tarfile, "data_filter"):
                tar.extractall(tmp, filter="data")
            else:  # Python before 3.11.4; the archive comes from this repository
                tar.extractall(tmp)
        return crypto_inventory.scan_tree(tmp, excludes=excludes)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def tree_differs_from(commit: str) -> bool:
    """Whether the tracked files in the working tree differ from this commit.

    The test commands run on the working tree, so the receipt is only about
    `commit` when the two are the same.
    """
    return _git("diff", "--quiet", commit, "--").returncode != 0


def run_command(cmd: str, timeout: float) -> dict:
    """Run one test command through the shell and record only its outcome."""
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"command": cmd, "exit_code": None, "outcome": "timed out"}
    return {"command": cmd, "exit_code": r.returncode,
            "outcome": "passed" if r.returncode == 0 else "failed",
            "output_bytes": len(r.stdout) + len(r.stderr)}


def decide(diff: dict, commands: list[dict], probes: list[dict],
           allow_no_progress: bool, extra_gaps: list[str] | None = None) -> tuple[str, list[str]]:
    """Verdict and reasons from observations. Pure: no I/O."""
    c = diff["counts"]
    failures, gaps = [], list(extra_gaps or [])
    if c["introduced"]:
        failures.append(f"{c['introduced']} finding(s) introduced")
    if c["protections_removed"]:
        failures.append(f"{c['protections_removed']} hybrid or post-quantum use(s) removed")
    if not c["resolved"] and not allow_no_progress:
        failures.append("no finding was resolved")
    for cmd in commands:
        if cmd["outcome"] != "passed":
            failures.append(f"test command {cmd['outcome']}: {cmd['command']}")
    for p in probes:
        if p["verdict"] == "fail":
            failures.append(f"probe failed: {p['target']}: {p['reason']}")
        elif p["verdict"] != "pass":
            gaps.append(f"probe could not determine: {p['target']}: {p['reason']}")
    if not commands:
        gaps.append("no test command was run")
    if failures:
        return "FAIL", failures + gaps
    if gaps:
        return "UNVERIFIED", gaps
    return "PASS", []


def _digest(inventory: dict) -> str:
    blob = json.dumps(inventory, sort_keys=True).encode()
    return "sha256:" + hashlib.sha256(blob).hexdigest()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base-ref", help="commit the migration started from")
    ap.add_argument("--head-ref", default="HEAD", help="migrated commit (default HEAD)")
    ap.add_argument("--before", help="inventory file, when not using --base-ref")
    ap.add_argument("--after", help="inventory file, when not using --base-ref")
    ap.add_argument("--test-cmd", action="append", default=[])
    ap.add_argument("--probe", action="append", default=[])
    ap.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                    help="with --base-ref: skip paths matching this glob in both inventories")
    ap.add_argument("--allow-no-progress", action="store_true")
    ap.add_argument("--timeout", type=float, default=1800.0)
    ap.add_argument("--probe-timeout", type=float, default=20.0)
    ap.add_argument("--openssl", default="openssl")
    ap.add_argument("--out")
    args = ap.parse_args(argv)

    from_git = bool(args.base_ref)
    if from_git == bool(args.before or args.after) or (not from_git and not (args.before and args.after)):
        print("error: give either --base-ref, or both --before and --after", file=sys.stderr)
        return 2

    gaps: list[str] = []
    try:
        if from_git:
            base, head = resolve_ref(args.base_ref), resolve_ref(args.head_ref)
            excludes = tuple(args.exclude)
            before, after = inventory_at(base, excludes), inventory_at(head, excludes)
            source = {"kind": "git", "base": base, "head": head, "excludes": sorted(set(excludes))}
            if tree_differs_from(head):
                gaps.append("tracked files differ from the head commit, so the tests ran on something else")
        else:
            with open(args.before, encoding="utf-8") as fh:
                before = json.load(fh)
            with open(args.after, encoding="utf-8") as fh:
                after = json.load(fh)
            source = {"kind": "supplied by caller"}
        diff = crypto_inventory.diff_inventories(before, after)
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    commands = [run_command(c, args.timeout) for c in args.test_cmd]
    probes = [tls_probe.probe(t, None, args.probe_timeout, args.openssl) for t in args.probe]
    verdict, reasons = decide(diff, commands, probes, args.allow_no_progress, gaps)
    receipt = {
        "schema": SCHEMA,
        "verdict": verdict,
        "reasons": reasons,
        "written_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "inventory_source": source,
        "inventories": {"before": _digest(before), "after": _digest(after)},
        "diff": diff["counts"],
        "introduced": diff["introduced"],
        "resolved": diff["resolved"],
        "protections_removed": diff["protections_removed"],
        "commands": commands,
        "probes": [{k: p.get(k) for k in ("target", "verdict", "reason", "handshake", "notes")}
                   for p in probes],
    }
    text = json.dumps(receipt, indent=2) + "\n"
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
    sys.stdout.write(text)
    print(verdict + "".join(f"\n  - {r}" for r in reasons), file=sys.stderr)
    return EXIT[verdict]


if __name__ == "__main__":
    sys.exit(main())
