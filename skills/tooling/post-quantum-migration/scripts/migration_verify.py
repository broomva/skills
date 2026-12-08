#!/usr/bin/env python3
"""Write the receipt that says whether a migration step is verified.

    # in a git repository: both inventories are taken from commits
    migration_verify.py --base-ref origin/main [--head-ref HEAD] \\
        --test-cmd "make test" [--test-cmd ...] \\
        (--probe HOST[:PORT] ... | --no-probe "why there is no endpoint") \\
        [--exclude PATTERN ...] [--allow-removal] [--allow-no-progress] [--out receipt.json]

    # anywhere else: inventories written earlier by crypto_inventory.py
    migration_verify.py --before before.json --after after.json --test-cmd ... --no-probe ...

The tool runs every test command and every probe itself and records what it
observed. With --base-ref it also takes both inventories itself, reading every
tracked file of the two commits from the object store, whatever directory it
is started in. With --before/--after it reads inventories the caller supplies,
and the receipt says so under `inventory_source`.

Verdicts and exit codes
    PASS (0)        nothing introduced, no protection removed, something
                    resolved or a protection added, every resolved finding in
                    a file that is still read, every test command exited 0,
                    every probe passed
    FAIL (1)        one of those was observed to be false
    UNVERIFIED (3)  nothing failed, but something was not checked. Not a pass.
    error (2)       bad arguments, an unknown ref, an unreadable inventory, or
                    any failure of the tool itself. Never a verdict.

Three options waive one rule each, and the receipt records them:
    --no-probe REASON    the change has no endpoint to handshake with
    --allow-removal      classical uses were removed on purpose: a file was
                         deleted, or nothing hybrid or post-quantum replaced them
    --allow-no-progress  the step is meant to change nothing the scanner sees
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import subprocess
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crypto_inventory  # noqa: E402
import tls_probe  # noqa: E402

SCHEMA = "post-quantum-migration/receipt/1"
EXIT = {"PASS": 0, "FAIL": 1, "UNVERIFIED": 3}
GIT_TIMEOUT = 600


def _git(top: str, *args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", top, *args], capture_output=True, input=stdin,
                          timeout=GIT_TIMEOUT)


def toplevel() -> str:
    """Root of the repository the current directory is in.

    Every git call runs from here, so the receipt covers the whole repository
    and not the subdirectory the tool happened to be started in.
    """
    r = _git(".", "rev-parse", "--show-toplevel")
    if r.returncode != 0:
        raise ValueError("not inside a git repository")
    return r.stdout.decode().rstrip("\n")


def resolve_ref(top: str, ref: str) -> str:
    if ref.startswith("-"):
        raise ValueError(f"not a commit: {ref}")
    r = _git(top, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    if r.returncode != 0:
        raise ValueError(f"not a commit: {ref}")
    return r.stdout.decode().strip()


def tree_entries(top: str, commit: str) -> list[tuple]:
    """(path, size, object id, kind) for every tracked entry of a commit."""
    r = _git(top, "ls-tree", "-r", "-l", "-z", commit)
    if r.returncode != 0:
        raise ValueError(f"git ls-tree failed for {commit}: {r.stderr.decode(errors='replace').strip()}")
    entries = []
    for record in r.stdout.split(b"\x00"):
        if not record:
            continue
        meta, _, path = record.partition(b"\t")
        mode, otype, oid, size = meta.split()
        kind = "symlink" if mode == b"120000" else "submodule" if otype == b"commit" else "file"
        entries.append((path.decode("utf-8", errors="replace"),
                        int(size) if size.isdigit() else 0, oid.decode(), kind))
    return entries


def read_blobs(top: str, oids: list[str]) -> dict:
    """Contents of the given blobs, read in one `git cat-file --batch`."""
    r = _git(top, "cat-file", "--batch", stdin=("\n".join(oids) + "\n").encode())
    if r.returncode != 0:
        raise ValueError(f"git cat-file failed: {r.stderr.decode(errors='replace').strip()}")
    out, pos, blobs = r.stdout, 0, {}
    while pos < len(out):
        end = out.index(b"\n", pos)
        header = out[pos:end].split()
        pos = end + 1
        if len(header) == 3:                      # "<oid> <type> <size>"; "<oid> missing" has two
            size = int(header[2])
            if header[1] == b"blob":
                blobs[header[0].decode()] = out[pos:pos + size]
            pos += size + 1
    return blobs


def inventory_at(top: str, commit: str, excludes: tuple[str, ...] = ()) -> tuple[dict, dict]:
    """Inventory of one commit, and the object id of each of its paths.

    Read from the object store, not from `git archive`, so an `export-ignore`
    attribute cannot hide a file and nothing is written to disk.
    """
    entries = tree_entries(top, commit)
    inventory = crypto_inventory.scan_blobs(entries, lambda oids: read_blobs(top, oids),
                                            excludes=excludes)
    return inventory, {path: oid for path, _, oid, _ in entries}


def tree_differs_from(top: str, commit: str) -> bool:
    """Whether the tracked files in the working tree differ from this commit.

    The test commands run on the working tree, so the receipt is only about
    `commit` when the two are the same.
    """
    code = _git(top, "diff", "--quiet", commit, "--").returncode
    if code not in (0, 1):
        raise ValueError(f"git diff failed for {commit}")
    return code == 1


def moved_out_of_the_scan(resolved: list[dict], base_oids: dict, head_oids: dict,
                          head_files: dict) -> list[str]:
    """Files whose findings went away because the same content now sits where
    the scan does not count it. No option waives this."""
    where = defaultdict(list)
    for path, oid in head_oids.items():
        where[oid].append(path)
    moved = []
    for path in sorted({row["path"] for row in resolved if row["now"] == "absent"}):
        for new in sorted(where.get(base_oids.get(path), [])):
            if head_files.get(new) != "source":
                moved.append(f"{path} -> {new} ({head_files.get(new)})")
    return moved


def run_command(cmd: str, timeout: float) -> dict:
    """Run one test command through the shell and record only its outcome."""
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"command": cmd, "exit_code": None, "outcome": "timed out"}
    return {"command": cmd, "exit_code": r.returncode,
            "outcome": "passed" if r.returncode == 0 else "failed",
            "output_bytes": len(r.stdout) + len(r.stderr)}


def decide(diff: dict, commands: list[dict], probes: list[dict], allow_no_progress: bool = False,
           extra_gaps: list[str] | None = None, allow_removal: bool = False,
           no_probe: str | None = None) -> tuple[str, list[str]]:
    """Verdict and reasons from observations. Pure: no I/O.

    A failure is something observed to be wrong. A gap is something that was
    not checked. Any failure is FAIL; otherwise any gap is UNVERIFIED.
    """
    c = diff["counts"]
    failures, gaps = [], list(extra_gaps or [])
    if c["introduced"]:
        failures.append(f"{c['introduced']} finding(s) introduced")
    if c["protections_removed"]:
        failures.append(f"{c['protections_removed']} hybrid or post-quantum use(s) removed")
    if not (c["resolved"] or c["protections_added"]) and not allow_no_progress:
        failures.append("nothing was resolved and nothing hybrid or post-quantum was added")
    for cmd in commands:
        if cmd["outcome"] != "passed":
            failures.append(f"test command {cmd['outcome']}: {cmd['command']}")
    for p in probes:
        if p["verdict"] == "fail":
            failures.append(f"probe failed: {p['target']}: {p['reason']}")
        elif p["verdict"] != "pass":
            gaps.append(f"probe could not determine: {p['target']}: {p['reason']}")

    for side in ("before", "after"):
        if diff["coverage"][side]["files_scanned"] == 0:
            gaps.append(f"the {side} inventory read no file, so the comparison says nothing")
    if c["resolved_file_unread"]:
        gaps.append(f"{c['resolved_file_unread']} finding(s) are gone only because their file is "
                    "no longer read as source; see `now` on each resolved row")
    if c["resolved_file_absent"] and not allow_removal:
        gaps.append(f"{c['resolved_file_absent']} finding(s) went away with their file, which was "
                    "deleted, renamed or moved out of the scan; --allow-removal if it was meant to go")
    if c["resolved"] and not c["protections_added"] and not allow_removal:
        gaps.append("classical uses were removed and nothing hybrid or post-quantum was added; "
                    "--allow-removal if this step only removes")
    if not commands:
        gaps.append("no test command was run")
    if not probes and not no_probe:
        gaps.append("no endpoint was probed; --probe HOST, or --no-probe REASON when there is none")
    if failures:
        return "FAIL", failures + gaps
    if gaps:
        return "UNVERIFIED", gaps
    return "PASS", []


def _digest(inventory: dict) -> str:
    blob = json.dumps(inventory, sort_keys=True).encode()
    return "sha256:" + hashlib.sha256(blob).hexdigest()


def _usage(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 2


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base-ref", help="commit the migration started from")
    ap.add_argument("--head-ref", default="HEAD", help="migrated commit (default HEAD)")
    ap.add_argument("--before", help="inventory file, when not using --base-ref")
    ap.add_argument("--after", help="inventory file, when not using --base-ref")
    ap.add_argument("--test-cmd", action="append", default=[])
    ap.add_argument("--probe", action="append", default=[], metavar="HOST[:PORT]")
    ap.add_argument("--no-probe", metavar="REASON",
                    help="why the change has no endpoint to probe; recorded in the receipt")
    ap.add_argument("--exclude", action="append", default=[], metavar="PATTERN",
                    help="with --base-ref: skip a file, a directory or a glob in both inventories")
    ap.add_argument("--allow-removal", action="store_true")
    ap.add_argument("--allow-no-progress", action="store_true")
    ap.add_argument("--timeout", type=float, default=1800.0)
    ap.add_argument("--probe-timeout", type=float, default=20.0)
    ap.add_argument("--openssl", default="openssl")
    ap.add_argument("--out")
    args = ap.parse_args(argv)

    from_git = bool(args.base_ref)
    if from_git == bool(args.before or args.after) or (not from_git and not (args.before and args.after)):
        return _usage("give either --base-ref, or both --before and --after")
    if any(not c.strip() for c in args.test_cmd):
        return _usage("--test-cmd is empty; an empty command proves nothing")
    if args.no_probe is not None and (args.probe or not args.no_probe.strip()):
        return _usage("--no-probe needs a reason, and cannot be combined with --probe")
    if args.exclude and not from_git:
        return _usage("--exclude applies with --base-ref; with --before/--after the excludes "
                      "are already part of the inventories")
    for target in args.probe:
        tls_probe.parse_target(target)             # a bad target is an error, not a verdict

    gaps: list[str] = []
    warnings: list[str] = []
    if from_git:
        top = toplevel()
        base, head = resolve_ref(top, args.base_ref), resolve_ref(top, args.head_ref)
        excludes = tuple(args.exclude)
        before, base_oids = inventory_at(top, base, excludes)
        after, head_oids = inventory_at(top, head, excludes)
        source = {"kind": "git", "base": base, "head": head, "excludes": sorted(set(excludes)),
                  "tests_ran_in": os.path.relpath(os.getcwd(), top)}
        if tree_differs_from(top, head):
            gaps.append("tracked files differ from the head commit, so the tests ran on something else")
        warnings += [f"--exclude {p!r} matched no file in either commit"
                     for p in after["excludes_unmatched"] if p in before["excludes_unmatched"]]
    else:
        with open(args.before, encoding="utf-8") as fh:
            before = json.load(fh)
        with open(args.after, encoding="utf-8") as fh:
            after = json.load(fh)
        source = {"kind": "supplied by caller"}
    diff = crypto_inventory.diff_inventories(before, after)
    if from_git:
        moved = moved_out_of_the_scan(diff["resolved"], base_oids, head_oids, after["files"])
        if moved:
            gaps.append("moved, not removed: " + "; ".join(moved))

    commands = [run_command(c, args.timeout) for c in args.test_cmd]
    probes = [tls_probe.probe(t, None, args.probe_timeout, args.openssl) for t in args.probe]
    verdict, reasons = decide(diff, commands, probes, args.allow_no_progress, gaps,
                              args.allow_removal, args.no_probe)
    receipt = {
        "schema": SCHEMA,
        "verdict": verdict,
        "reasons": reasons,
        "warnings": warnings,
        "written_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "inventory_source": source,
        "inventories": {"before": _digest(before), "after": _digest(after)},
        "coverage": diff["coverage"],
        "waivers": {"no_probe": args.no_probe, "allow_removal": args.allow_removal,
                    "allow_no_progress": args.allow_no_progress},
        "diff": diff["counts"],
        "introduced": diff["introduced"],
        "resolved": diff["resolved"],
        "protections_added": diff["protections_added"],
        "protections_removed": diff["protections_removed"],
        "commands": commands,
        "probes": [{k: p.get(k) for k in ("target", "verdict", "reason", "handshake", "offered", "notes")}
                   for p in probes],
    }
    text = json.dumps(receipt, indent=2) + "\n"
    sys.stdout.write(text)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
    print(verdict + "".join(f"\n  - {r}" for r in reasons)
          + "".join(f"\n  warning: {w}" for w in warnings), file=sys.stderr)
    return EXIT[verdict]


def main(argv: list[str] | None = None) -> int:
    # Exit 1 means FAIL and exit 3 means UNVERIFIED, so a failure of the tool
    # itself must be neither.
    try:
        return _main(argv)
    except Exception as exc:  # noqa: BLE001
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
