#!/usr/bin/env python3
"""Report what the names of cryptography in a repository did between two commits.

    inventory_delta.py --base-ref origin/main [--head-ref HEAD] \\
        [--exclude PATTERN ...] [--max-bytes N] [--out report.json]

Run it inside a git repository. It reads every tracked file of both commits
from the object store, whatever directory it is started in, and compares from
the merge base of the two refs, so a base branch that has moved on gives the
branch no credit for changes it never made.

This is a REPORT about names in text. It is not a verdict on a migration. It
cannot see what a name does: a setting loaded from a file the scan does not
read, an algorithm chosen at run time, a server's real configuration. Whether
a migration worked is shown by the project's tests, by a handshake with the
deployed endpoint (`tls_probe.py`), and by a person reading this report.

Result and exit codes
    CLEAN (0)    no classical name added, no hybrid or post-quantum name
                 gone, and nothing in the report that needs a reader
    WORSE (1)    a classical name was added, or a hybrid or post-quantum name
                 is gone, in a file both commits let the scan read
    REVIEW (3)   neither of those, but the report lists things a reader has
                 to settle: a classical name on a changed line, a file that
                 could not be compared, a file added or changed where the scan
                 does not read, a name that left with its file, a refusal of a
                 classical name that appeared or disappeared
    error (2)    bad arguments, an unknown ref, not a git repository, or any
                 failure of the tool itself. Never a result.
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

SCHEMA = "post-quantum-migration/delta/1"
EXIT = {"CLEAN": 0, "WORSE": 1, "REVIEW": 3}
GIT_TIMEOUT = 600
WHAT_THIS_IS = ("A comparison of names in text between two commits. It does not run tests, does not "
                "contact any server, and cannot see what a name does at run time.")

# Variables that tell git WHERE the repository, its index or its objects are.
# Inherited from the caller (a git hook sets several), they would point the
# tool at something other than the repository it was started in.
_GIT_LOCATION_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                      "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_PREFIX")


def _git(top: str, *args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in _GIT_LOCATION_VARS}
    # A commit id must name that commit's own tree, not one a local
    # `git replace` substituted for it. And in a partial clone, reading must
    # not fetch: a blob that is not here is reported as unreadable instead.
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1")
    return subprocess.run(["git", "-C", top, *args], capture_output=True, input=stdin,
                          timeout=GIT_TIMEOUT, env=env)


def toplevel() -> str:
    """Root of the repository the current directory is in."""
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
    """The commit the comparison starts from: `base` when it is an ancestor of
    `head`, otherwise where the two parted."""
    r = _git(top, "merge-base", base, head)
    if r.returncode != 0 or not r.stdout.strip():
        raise ValueError("the base and head commits share no history, so there is nothing to compare")
    return r.stdout.decode().strip()


def tree_entries(top: str, commit: str) -> tuple[list[tuple], dict]:
    """(path, size, object id, kind) for every tracked entry of a commit, and
    each path's file mode."""
    r = _git(top, "ls-tree", "-r", "-l", "-z", commit)
    if r.returncode != 0:
        raise ValueError(f"git ls-tree failed for {commit}: {r.stderr.decode(errors='replace').strip()}")
    entries, modes = [], {}
    for record in r.stdout.split(b"\x00"):
        if not record:
            continue
        meta, _, path = record.partition(b"\t")
        mode, otype, oid, size = meta.split()
        kind = "symlink" if mode == b"120000" else "submodule" if otype == b"commit" else "file"
        # surrogateescape keeps two paths that differ only in bytes that are
        # not UTF-8 apart; "replace" would turn both into the same name.
        entries.append((path.decode("utf-8", errors="surrogateescape"),
                        int(size) if size.isdigit() else 0, oid.decode(), kind))
        modes[entries[-1][0]] = mode.decode()
    return entries, modes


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
                 max_bytes: int = crypto_inventory.DEFAULT_MAX_BYTES) -> tuple[dict, dict, dict]:
    """Inventory of one commit, the object id of each of its paths, and each
    path's file mode.

    Read from the object store, not from `git archive`, so an `export-ignore`
    attribute cannot hide a file and nothing is written to disk.
    """
    entries, modes = tree_entries(top, commit)
    inventory = crypto_inventory.scan_blobs(entries, lambda oids: read_blobs(top, oids),
                                            max_bytes=max_bytes, excludes=excludes)
    return inventory, {path: oid for path, _, oid, _ in entries}, modes


def renames(top: str, base: str, head: str) -> tuple[dict, bool]:
    """(old path -> new path for every file git recognises as renamed, and
    whether renames with edits could be looked for).

    Finding a rename that was also edited means reading both files. Where
    their contents are not present, as in a partial clone, git cannot, and
    only exact renames (same content, new path) are recognised.
    """
    r, similar = _git(top, "diff", "--name-status", "-M", "-z", base, head), True
    if r.returncode != 0:
        r, similar = _git(top, "diff", "--name-status", "-M100%", "-z", base, head), False
    if r.returncode != 0:
        raise ValueError("git diff --name-status failed")
    fields = [f.decode("utf-8", errors="surrogateescape") for f in r.stdout.split(b"\x00") if f]
    moved, i = {}, 0
    while i < len(fields):
        if fields[i][:1] in ("R", "C"):            # status, old path, new path
            if fields[i][:1] == "R":
                moved[fields[i + 1]] = fields[i + 2]
            i += 3
        else:                                      # status, path
            i += 2
    return moved, similar


_READ = ("source", "docs")


def same_files(before: dict, after: dict, renamed: dict) -> dict:
    """old -> new for a rename between two paths the scan reads as source, so
    the file is compared with itself."""
    return {old: new for old, new in renamed.items()
            if before["files"].get(old) == "source" and after["files"].get(new) == "source"}


def changed_but_not_read(after: dict, base_oids: dict, head_oids: dict,
                         base_modes: dict, head_modes: dict) -> list[dict]:
    """Files this change added or changed that the scan does not read.

    One plain rule in place of guessing where content went: whatever was
    written to a place the scan does not look (a `vendor` directory, a
    lockfile, a binary, a file over the size limit, a link, a submodule) is
    listed, and a reader looks at it. "Changed" includes a change of file mode
    alone, such as a binary made executable. A path the caller excluded is
    left out: that was the caller's choice, and the report records the excludes.
    """
    def identity(oids, modes, path):
        return oids.get(path), modes.get(path)

    return [{"path": path, "state": state} for path, state in sorted(after["files"].items())
            if state not in _READ and state != "excluded-by-pattern"
            and identity(base_oids, base_modes, path) != identity(head_oids, head_modes, path)]


_HUNK = re.compile(rb"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.M)


def changed_lines(top: str, old_oid: str, new_oid: str):
    """Line ranges of the new blob that the change added or edited, or None
    when git gives no line diff (a file it treats as binary, such as UTF-16
    text; every line then counts as changed)."""
    # --inter-hunk-context=0: a repository setting can merge two hunks and
    # with them the unchanged line in between.
    r = _git(top, "diff", "-U0", "--inter-hunk-context=0", "--no-color", "--no-ext-diff", "--no-textconv",
             old_oid, new_oid)
    hunks = _HUNK.findall(r.stdout)
    if r.returncode not in (0, 1) or not hunks:
        return None
    return [range(int(start), int(start) + (int(count) if count else 1)) for start, count in hunks]


def classical_on_changed_lines(top: str, after: dict, base_oids: dict, head_oids: dict,
                               same_file: dict, skip: set) -> list[dict]:
    """Classical names on lines this change added or edited, in files that
    existed before.

    The comparison counts names per file, so a use that replaces another use
    of the same name in the same file does not change the count. This lists
    what the count cannot show. A new file is not listed: its names are added.
    """
    came_from = {new: old for old, new in same_file.items()}
    by_path = defaultdict(list)
    for f in after["findings"]:
        if f["surface"] == "source" and f["status"] in crypto_inventory.NEEDS_MIGRATION \
                and f["path"] not in skip:
            by_path[f["path"]].append(f)
    rows = []
    for path, findings in sorted(by_path.items()):
        old, new = base_oids.get(came_from.get(path, path)), head_oids.get(path)
        if old is None or old == new:
            continue
        ranges = changed_lines(top, old, new)
        rows += [{"path": path, "line": f["line"], "rule": f["rule"], "match": f["match"]}
                 for f in findings if ranges is None or any(f["line"] in r for r in ranges)]
    return rows


def _digest(inventory: dict) -> str:
    blob = json.dumps(inventory, sort_keys=True).encode()
    return "sha256:" + hashlib.sha256(blob).hexdigest()


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base-ref", help="commit or branch the migration started from")
    ap.add_argument("--head-ref", default="HEAD", help="migrated commit (default HEAD)")
    ap.add_argument("--exclude", action="append", default=[], metavar="PATTERN",
                    help="skip a file, a directory or a glob in both inventories")
    ap.add_argument("--max-bytes", type=int, default=crypto_inventory.DEFAULT_MAX_BYTES,
                    help="the largest file the scan reads")
    ap.add_argument("--out")
    args = ap.parse_args(argv)

    if not args.base_ref:
        print("error: --base-ref is required: the commit or branch the migration started from",
              file=sys.stderr)
        return 2

    warnings: list[str] = []
    top = toplevel()
    named_base, head = resolve_ref(top, args.base_ref), resolve_ref(top, args.head_ref)
    base = merge_base(top, named_base, head)
    if base != named_base:
        warnings.append(f"{args.base_ref} is not an ancestor of the head commit; compared from "
                        f"their merge base {base[:12]}")
    excludes = tuple(args.exclude)
    before, base_oids, base_modes = inventory_at(top, base, excludes, args.max_bytes)
    after, head_oids, head_modes = inventory_at(top, head, excludes, args.max_bytes)
    warnings += [f"--exclude {p!r} matched no file in either commit"
                 for p in after["excludes_unmatched"] if p in before["excludes_unmatched"]]

    renamed, looked_for_edited_renames = renames(top, base, head)
    if not looked_for_edited_renames:
        warnings.append("file contents are not all present here, so only exact renames were recognised; "
                        "a file renamed and edited shows as one file gone and one added")
    same_file = same_files(before, after, renamed)
    comparison = crypto_inventory.compare(before, after, same_file)
    skipped = {row["path"] for row in comparison["review"]["not_comparable"]}
    comparison["review"]["changed_but_not_read"] = changed_but_not_read(
        after, base_oids, head_oids, base_modes, head_modes)
    comparison["review"]["classical_on_changed_lines"] = classical_on_changed_lines(
        top, after, base_oids, head_oids, same_file, skipped)

    verdict = crypto_inventory.verdict_of(comparison)
    report = {
        "schema": SCHEMA,
        "result": verdict,
        "what_this_is": WHAT_THIS_IS,
        "warnings": warnings,
        "written_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": {"base": base, "head": head, "excludes": sorted(set(excludes)),
                   "max_bytes": args.max_bytes, "renamed": same_file},
        "inventories": {"before": _digest(before), "after": _digest(after)},
        "coverage": comparison["coverage"],
        "worse": comparison["worse"],
        "review": comparison["review"],
        "info": comparison["info"],
    }
    text = json.dumps(report, indent=2) + "\n"
    # The file first, then stdout, then the one-line result: if either write
    # fails, nothing has been printed that a caller could read as a result.
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
    sys.stdout.write(text)
    sys.stdout.flush()
    counts = {name: len(rows) for group in ("worse", "review") for name, rows in report[group].items() if rows}
    print(f"{verdict}" + "".join(f"\n  - {name}: {n}" for name, n in counts.items())
          + "".join(f"\n  warning: {w}" for w in warnings), file=sys.stderr)
    return EXIT[verdict]


def main(argv: list[str] | None = None) -> int:
    # Exit 1 means WORSE and exit 3 means REVIEW, so a failure of the tool
    # itself must be neither.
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
