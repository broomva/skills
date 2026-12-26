"""Agentic engineering CLI. Use python3 -I -B to isolate imports from the target."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import measurement
import planning
import runtime
from contracts import (LIMIT, VerificationError, decode, envelope, message, raw, require,
                       statement, validate, verifier)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def read(path):
    data = sys.stdin.buffer.read(LIMIT + 1) if path == "-" else raw(path)
    require(0 < len(data) <= LIMIT, "missing or oversized input")
    return decode(data)


def parser():
    p = Parser(description=__doc__)
    sub = p.add_subparsers(dest="op", required=True)
    for op in ("discover", "collect", "assess", "plan", "validate", "statement",
               "start", "next", "record", "status", "verify", "measure", "compare"):
        cmd = sub.add_parser(op, allow_abbrev=False)
        if op in ("discover", "collect", "assess"):
            group = cmd.add_mutually_exclusive_group()
            group.add_argument("--root", type=Path, action="append", help="one root per repository")
            if op == "assess":
                group.add_argument("--input", help="frozen inventory")
                cmd.add_argument("--facts", help="scoped observations supplied by the operator")
        else:
            cmd.add_argument("--input", required=True, help="JSON file, or - for standard input")
        if op == "plan":
            cmd.add_argument("--select", help="one finding ID, e.g. demo/07")
            cmd.add_argument("--scope", action="append", help="reviewed relative path, repeatable")
            cmd.add_argument("--owner")
            cmd.add_argument("--live", action="store_true", help="propose host delivery")
            cmd.add_argument("--manifest-only", action="store_true")
        if op in ("start", "next", "record", "status", "verify"):
            cmd.add_argument("--manifest", required=True)
            if op != "verify":
                cmd.add_argument("--store", type=Path, required=True)
            if op in ("verify", "record"):
                cmd.add_argument("--receipt", type=Path)
    return p


def run(args):
    op = args.op
    if op in ("discover", "collect", "assess"):
        if op == "assess" and args.input:
            inventory = read(args.input)
        else:
            inventory = planning.freeze(args.root or [Path.cwd()])
        if op == "assess":
            return planning.assess(inventory, read(args.facts) if args.facts else None)
        return inventory
    data = read(args.input)
    if op == "plan":
        plan = planning.plan(data, args.select, args.scope, args.live, args.owner)
        if args.manifest_only:
            require(args.select and "manifest" in plan["work"][0],
                    "select a finding with a bounded experiment or confirmed repair")
            return plan["work"][0]["manifest"]
        return plan
    if op == "validate":
        return validate(data)
    if op == "statement":
        return statement(data)
    if op == "measure":
        return envelope("measurement", **measurement.measure(data))
    if op == "compare":
        return envelope("comparison", **measurement.compare(data))
    manifest = validate(read(args.manifest))
    check = verifier(getattr(args, "receipt", None))
    if op == "verify":
        message(data, "verify", "candidate owner stage proof")
        return envelope("verified", **check(manifest, data["candidate"], data["proof"],
                                            data["stage"], data["owner"]))
    if args.store.is_symlink() or (args.store.exists() and not args.store.is_file()):
        raise ValueError("expected a regular journal in a trusted directory")
    return runtime.run(op, args.store, manifest, data, check)


def main():
    try:
        out = run(parser().parse_args())
        print(json.dumps(out, ensure_ascii=True, sort_keys=True, allow_nan=False))
        return 0
    except VerificationError as exc:
        status, reason, detail = 3, "unverified", str(exc)
    except (OSError, sqlite3.Error) as exc:
        status, reason, detail = 4, "unavailable", type(exc).__name__
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError, IndexError) as exc:
        status, reason = 2, "invalid"
        detail = str(exc)[:240] if isinstance(exc, ValueError) else "invalid message shape"
    print(f"{reason}: {detail}", file=sys.stderr)
    print(json.dumps(envelope("error", reason=reason, detail=detail)))
    return status


if __name__ == "__main__":
    sys.exit(main())
