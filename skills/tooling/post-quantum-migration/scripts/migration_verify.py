#!/usr/bin/env python3
"""Write the receipt that says whether the names in a repository moved the
right way between two commits, and whether an endpoint negotiates a
post-quantum key exchange.

    migration_verify.py --base-ref origin/main [--head-ref HEAD] \\
        (--probe HOST[:PORT] ... | --no-probe "why there is no endpoint") \\
        [--exclude PATTERN ...] [--max-bytes N] [--openssl PATH] [--out receipt.json] \\
        [--allow-kept-classical] [--allow-removal] [--allow-no-progress]

Run it inside a git repository. It checks two things itself and records what
it observed:

- Both inventories are taken from the two commits, reading every tracked file
  from the object store, whatever directory the tool is started in. The
  comparison starts from the merge base of the two refs, so a base branch
  that has moved on gives the branch no credit for changes it never made.
- Every probe is a handshake with the endpoint named.

It does NOT run the project's tests. Whether the migrated commit still works
is the project's own test run to answer, in the place that ties a test run to
a commit: its CI. A receipt is one of two things a migration step needs; the
other is that run, green, on the same commit.

Verdicts and exit codes
    PASS (0)        none of the failures below, and nothing left unchecked
    FAIL (1)        something was observed to be wrong: a finding introduced,
                    a protection removed, no progress in a complete
                    comparison, a probe that negotiated something classical
    UNVERIFIED (3)  nothing failed, but something was not checked: a probe
                    with no answer, a file read on one side only, a claim
                    below that was not made. Not a pass.
    error (2)       bad arguments, an unknown ref, not a git repository, or
                    any failure of the tool itself. Never a verdict.

Four options each make one claim the tool cannot check, and the receipt
records them:
    --no-probe REASON        the change has no endpoint to handshake with
    --allow-kept-classical   every classical name on a line this change added
                             or edited is accounted for (a fallback kept on
                             purpose, not a new use)
    --allow-removal          what this change removed was removed on purpose and
                             leaves nothing weaker: a deleted file, a use nothing
                             replaces, a switch-off that is no longer there
    --allow-no-progress      the step is meant to change nothing the scanner sees
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crypto_inventory  # noqa: E402
import tls_probe  # noqa: E402

SCHEMA = "post-quantum-migration/receipt/1"
EXIT = {"PASS": 0, "FAIL": 1, "UNVERIFIED": 3}
GIT_TIMEOUT = 600

# Variables that tell git WHERE the repository, its index or its objects are.
# Inherited from the caller (a git hook sets several), they would point the
# tool at something other than the repository it was started in.
_GIT_LOCATION_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                      "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_PREFIX")


def _git(top: str, *args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in _GIT_LOCATION_VARS}
    return subprocess.run(["git", "-C", top, *args], capture_output=True, input=stdin,
                          timeout=GIT_TIMEOUT, env=env)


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
    r = _git(top, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    if r.returncode != 0:
        raise ValueError(f"not a commit: {ref}")
    return r.stdout.decode().strip()


def merge_base(top: str, base: str, head: str) -> str:
    """The commit the comparison starts from.

    When `base` is an ancestor of `head` this is `base`. When the base branch
    has moved on, it is where the two parted: otherwise the branch would be
    credited with undoing whatever the base branch added since.
    """
    r = _git(top, "merge-base", base, head)
    if r.returncode != 0 or not r.stdout.strip():
        raise ValueError("the base and head commits share no history, so there is nothing to compare")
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


def inventory_at(top: str, commit: str, excludes: tuple[str, ...] = (),
                 max_bytes: int = crypto_inventory.DEFAULT_MAX_BYTES) -> tuple[dict, dict]:
    """Inventory of one commit, and the object id of each of its paths.

    Read from the object store, not from `git archive`, so an `export-ignore`
    attribute cannot hide a file and nothing is written to disk.
    """
    entries = tree_entries(top, commit)
    inventory = crypto_inventory.scan_blobs(entries, lambda oids: read_blobs(top, oids),
                                            max_bytes=max_bytes, excludes=excludes)
    return inventory, {path: oid for path, _, oid, _ in entries}


def renames(top: str, base: str, head: str) -> dict:
    """old path -> new path, for every file git recognises as renamed."""
    r = _git(top, "diff", "--name-status", "-M", "-z", base, head)
    if r.returncode != 0:
        raise ValueError("git diff --name-status failed")
    fields = [f.decode("utf-8", errors="replace") for f in r.stdout.split(b"\x00") if f]
    moved, i = {}, 0
    while i < len(fields):
        if fields[i][:1] in ("R", "C"):            # status, old path, new path
            if fields[i][:1] == "R":
                moved[fields[i + 1]] = fields[i + 2]
            i += 3
        else:                                      # status, path
            i += 2
    return moved


def moved_into_the_scan(before: dict, after: dict, base_oids: dict, head_oids: dict,
                        renamed: dict) -> set:
    """Head files the scan reads that held the same content, or were renamed
    from a file, that the scan did NOT read at the base.

    `git mv vendor/client.cfg client.cfg` writes nothing new. The names in the
    file were there before, unseen, so they are not a protection added and not
    a finding introduced: they cannot be compared at all.
    """
    unread_at_base = {path for path, state in before["files"].items() if state not in ("source", "docs")}
    unseen_content = {base_oids[path] for path in unread_at_base if path in base_oids}
    came_from = {new: old for old, new in renamed.items()}
    return {path for path, state in after["files"].items()
            if state == "source" and path not in before["files"]
            and (head_oids.get(path) in unseen_content or came_from.get(path) in unread_at_base)}


def moved_out_of_the_scan(resolved: list[dict], base_oids: dict, head_oids: dict,
                          head_files: dict, renamed: dict) -> list[str]:
    """Files whose findings went away because the file now sits where the scan
    does not count it: the same content under another path, or a path git
    recognises as a rename of it. No option waives this."""
    where = defaultdict(list)
    for path, oid in head_oids.items():
        if base_oids.get(path) != oid:             # only a path this change wrote can be a move's target
            where[oid].append(path)
    moved = []
    for path in sorted({row["path"] for row in resolved if row["now"] == "absent"}):
        candidates = set(where.get(base_oids.get(path), []))
        if path in renamed:
            candidates.add(renamed[path])
        for new in sorted(candidates):
            if head_files.get(new) != "source":
                moved.append(f"{path} -> {new} ({head_files.get(new)})")
    return moved


_HUNK = re.compile(rb"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.M)


def changed_lines(top: str, old_oid: str, new_oid: str):
    """Line ranges of the new blob that the change added or edited, or None
    when git gives no line diff (a file it treats as binary)."""
    r = _git(top, "diff", "-U0", "--no-color", "--no-ext-diff", "--no-textconv", old_oid, new_oid)
    hunks = _HUNK.findall(r.stdout)
    if r.returncode not in (0, 1) or not hunks:
        return None
    return [range(int(start), int(start) + (int(count) if count else 1)) for start, count in hunks]


def classical_on_changed_lines(top: str, after: dict, base_oids: dict, head_oids: dict) -> list[dict]:
    """Classical names on lines this change added or edited, in files that
    existed before.

    The inventory counts names per file, so a use that replaces another use of
    the same name in the same file does not change the count. This lists what
    the count cannot show. A new file is not listed: its names are "introduced".
    """
    by_path = defaultdict(list)
    for f in after["findings"]:
        if f["surface"] == "source" and f["status"] in crypto_inventory.NEEDS_MIGRATION:
            by_path[f["path"]].append(f)
    rows = []
    for path, findings in sorted(by_path.items()):
        old, new = base_oids.get(path), head_oids.get(path)
        if old is None or old == new:
            continue
        ranges = changed_lines(top, old, new)
        rows += [{"path": path, "line": f["line"], "rule": f["rule"], "match": f["match"]}
                 for f in findings if ranges is None or any(f["line"] in r for r in ranges)]
    return rows


def changed_while_too_large(after: dict, base_oids: dict, head_oids: dict) -> list[str]:
    """Files too large to read at the head whose content is not the base's.

    The inventories alone show a file that is newly too large. Only the object
    ids show one that was too large before and has changed since.
    """
    return sorted(path for path, state in after["files"].items()
                  if state == "too-large" and base_oids.get(path) != head_oids.get(path))


def decide(diff: dict, probes: list[dict], allow_no_progress: bool = False,
           extra_gaps: list[str] | None = None, allow_removal: bool = False,
           no_probe: str | None = None, allow_kept_classical: bool = False) -> tuple[str, list[str]]:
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
    for p in probes:
        if p["verdict"] == "fail":
            failures.append(f"probe failed: {p['target']}: {p['reason']}")
        elif p["verdict"] != "pass":
            gaps.append(f"probe could not determine: {p['target']}: {p['reason']}")

    gaps += crypto_inventory.coverage_gaps(diff)
    if not (c["resolved"] or c["protections_added"]) and not allow_no_progress:
        # "Nothing moved" is an observation only when everything was read.
        # With a file unread or not comparable, progress is unknown instead.
        if gaps:
            gaps.append("no progress was seen in what could be compared")
        else:
            failures.append("nothing was resolved and nothing hybrid or post-quantum was added")
    if c["resolved_file_absent"] and not allow_removal:
        gaps.append(f"{c['resolved_file_absent']} finding(s) went away with their file, which was "
                    "deleted, renamed or moved out of the scan; --allow-removal if it was meant to go")
    if c["resolved"] and not c["protections_added"] and not allow_removal:
        gaps.append("classical uses were removed and nothing hybrid or post-quantum was added; "
                    "--allow-removal if this step only removes")
    if c["switch_offs_removed"] and not allow_removal:
        gaps.append(f"{c['switch_offs_removed']} switch-off(s) of a classical name or an old protocol "
                    "are gone (see `switch_offs_removed`); --allow-removal if what replaces them "
                    "is at least as strict")
    if c["classical_on_changed_lines"] and not allow_kept_classical:
        gaps.append(f"{c['classical_on_changed_lines']} classical name(s) sit on lines this change added "
                    "or edited (see `classical_on_changed_lines`): a fallback kept on purpose, or a new "
                    "use. --allow-kept-classical once the pull request accounts for each")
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
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].replace("\n", " "))
    ap.add_argument("--base-ref", help="commit or branch the migration started from")
    ap.add_argument("--head-ref", default="HEAD", help="migrated commit (default HEAD)")
    ap.add_argument("--probe", action="append", default=[], metavar="HOST[:PORT]")
    ap.add_argument("--no-probe", metavar="REASON",
                    help="why the change has no endpoint to probe; recorded in the receipt")
    ap.add_argument("--exclude", action="append", default=[], metavar="PATTERN",
                    help="skip a file, a directory or a glob in both inventories")
    ap.add_argument("--max-bytes", type=int, default=crypto_inventory.DEFAULT_MAX_BYTES,
                    help="the largest file the scan reads")
    ap.add_argument("--allow-kept-classical", action="store_true")
    ap.add_argument("--allow-removal", action="store_true")
    ap.add_argument("--allow-no-progress", action="store_true")
    ap.add_argument("--probe-timeout", type=float, default=20.0)
    ap.add_argument("--openssl", default="openssl")
    ap.add_argument("--out")
    args = ap.parse_args(argv)

    if not args.base_ref:
        return _usage("--base-ref is required: the commit or branch the migration started from")
    if args.no_probe is not None and (args.probe or not args.no_probe.strip()):
        return _usage("--no-probe needs a reason, and cannot be combined with --probe")
    if args.probe_timeout <= 0:
        return _usage("--probe-timeout must be greater than zero")
    for target in args.probe:
        tls_probe.parse_target(target)             # a bad target is an error, not a verdict
    if args.probe:
        tls_probe.require_runnable(args.openssl)   # so is an openssl that cannot be started

    gaps: list[str] = []
    warnings: list[str] = []
    top = toplevel()
    named_base, head = resolve_ref(top, args.base_ref), resolve_ref(top, args.head_ref)
    base = merge_base(top, named_base, head)
    if base != named_base:
        warnings.append(f"{args.base_ref} is not an ancestor of the head commit; compared from "
                        f"their merge base {base[:12]}")
    excludes = tuple(args.exclude)
    before, base_oids = inventory_at(top, base, excludes, args.max_bytes)
    after, head_oids = inventory_at(top, head, excludes, args.max_bytes)
    warnings += [f"--exclude {p!r} matched no file in either commit"
                 for p in after["excludes_unmatched"] if p in before["excludes_unmatched"]]
    if _git(top, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        warnings.append("the working tree has uncommitted changes; they are not in the head commit, "
                        "so they are not in this receipt")

    renamed = renames(top, base, head)
    diff = crypto_inventory.diff_inventories(
        before, after, moved_into_the_scan(before, after, base_oids, head_oids, renamed))
    moved = moved_out_of_the_scan(diff["resolved"], base_oids, head_oids, after["files"], renamed)
    if moved:
        gaps.append("moved, not removed: " + "; ".join(moved))
    diff["files_too_large"] = sorted(set(diff["files_too_large"])
                                     | set(changed_while_too_large(after, base_oids, head_oids)))
    diff["counts"]["files_too_large"] = len(diff["files_too_large"])
    kept = classical_on_changed_lines(top, after, base_oids, head_oids)
    diff["counts"]["classical_on_changed_lines"] = len(kept)

    probes = [tls_probe.probe(t, None, args.probe_timeout, args.openssl) for t in args.probe]
    verdict, reasons = decide(diff, probes, args.allow_no_progress, gaps,
                              args.allow_removal, args.no_probe, args.allow_kept_classical)
    live = bool(probes) and all(p["verdict"] == "pass" for p in probes)
    receipt = {
        "schema": SCHEMA,
        "verdict": verdict,
        # What a PASS rests on. Names in files show the text moved; only a
        # handshake shows what a deployment negotiates. Neither is a test run.
        "evidence": "names and a live handshake" if live else "names only",
        "not_checked": "the project's tests: this tool does not run them",
        "reasons": reasons,
        "warnings": warnings,
        "written_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "inventory_source": {"kind": "git", "base": base, "head": head,
                             "excludes": sorted(set(excludes)), "max_bytes": args.max_bytes},
        "inventories": {"before": _digest(before), "after": _digest(after)},
        "coverage": diff["coverage"],
        "waivers": {"no_probe": args.no_probe, "allow_kept_classical": args.allow_kept_classical,
                    "allow_removal": args.allow_removal, "allow_no_progress": args.allow_no_progress},
        "diff": diff["counts"],
        "introduced": diff["introduced"],
        "resolved": diff["resolved"],
        "protections_added": diff["protections_added"],
        "protections_removed": diff["protections_removed"],
        "switch_offs_removed": diff["switch_offs_removed"],
        "files_no_longer_read": diff["files_no_longer_read"],
        "files_newly_read": diff["files_newly_read"],
        "files_unreadable": diff["files_unreadable"],
        "files_too_large": diff["files_too_large"],
        "classical_on_changed_lines": kept,
        "probes": [{k: p.get(k) for k in ("target", "verdict", "reason", "handshake", "offered", "notes")}
                   for p in probes],
    }
    text = json.dumps(receipt, indent=2) + "\n"
    # The file is written first: if it cannot be, nothing has been printed
    # that a caller could read as a verdict.
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
    sys.stdout.write(text)
    headline = f"PASS ({receipt['evidence']}; tests not run by this tool)" if verdict == "PASS" else verdict
    print(headline + "".join(f"\n  - {r}" for r in reasons)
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
