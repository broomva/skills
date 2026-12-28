"""Agentic engineering CLI. Use python3 -I -B to isolate imports from the target."""

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import bootstrap
import composition
import flow
import measurement
import planning
import refresh
import runtime
from contracts import (LIMIT, VerificationError, decode, digest, envelope, issue, message, raw, require,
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
    for op in ("bootstrap", "scaffold", "discover", "collect", "assess", "refresh", "plan", "compose",
               "shadow", "flow", "milestone", "validate", "statement", "start", "next", "record", "status", "verify", "issue", "measure", "compare"):
        cmd = sub.add_parser(op, allow_abbrev=False)
        if op in ("bootstrap", "scaffold"):
            cmd.add_argument("--root", type=Path, required=True, help="physical project directory")
            if op == "bootstrap":
                cmd.add_argument("--profile", choices=sorted(bootstrap.PROFILES))
                for name in ("owner", "consumer", "outcome"):
                    cmd.add_argument("--" + name)
                for name in bootstrap.FLAGS:
                    cmd.add_argument("--" + name.replace("_", "-"), action="store_true")
            else:
                cmd.add_argument("--input", required=True, help="independently pinned proposal file")
        elif op in ("discover", "collect", "assess", "refresh"):
            group = cmd.add_mutually_exclusive_group()
            group.add_argument("--root", type=Path, action="append", help="one root per repository")
            cmd.add_argument("--no-leads", action="store_true", help="omit script leads for a narrow baseline")
            cmd.add_argument("--inspect", action="append", default=[], help="reviewed relative source for static investigation")
            cmd.add_argument("--guide", action="append", default=[], help="additional relative Markdown guide")
            if op == "refresh":
                cmd.add_argument("--packet", required=True, help="pinned private host export")
                cmd.add_argument("--assessment-only", action="store_true", help="emit input for plan")
            if op == "assess":
                group.add_argument("--input", help="frozen inventory")
                cmd.add_argument("--events", help="read-only probe responses from the host")
                cmd.add_argument("--facts", help="scoped observations supplied by the operator")
        else:
            cmd.add_argument("--input", required=True, help="JSON file, or - for standard input")
        if op == "milestone":
            cmd.add_argument("--step", required=True, choices=flow.TRIAL)
            cmd.add_argument("--previous", help="preceding accepted output, omitted on the first step")
        if op == "compose":
            cmd.add_argument("--select", required=True)
            cmd.add_argument("--context", required=True)
        if op == "plan":
            cmd.add_argument("--select", help="one finding ID, e.g. demo/07")
            cmd.add_argument("--scope", action="append", help="reviewed relative path, repeatable")
            cmd.add_argument("--owner")
            cmd.add_argument("--live", action="store_true", help="propose host delivery")
            cmd.add_argument("--manifest-only", action="store_true")
        if op in ("issue", "start", "next", "record", "status", "verify"):
            cmd.add_argument("--manifest", required=True)
            if op not in ("issue", "verify"):
                cmd.add_argument("--store", type=Path, required=True)
            if op in ("verify", "record"):
                cmd.add_argument("--receipt", type=Path)
    return p


def run(args):
    op = args.op
    if op == "bootstrap":
        intent = {key: getattr(args, key) for key in bootstrap.INTENT + bootstrap.FLAGS}
        return bootstrap.bootstrap(args.root, intent)
    if op == "scaffold":
        return bootstrap.scaffold(args.root, args.input, os.environ.get("AE_BOOTSTRAP_SHA256"))
    if op in ("discover", "collect", "assess", "refresh"):
        if op == "refresh":
            require(args.root, "refresh requires explicit live roots")
            result = refresh.imported(lambda: planning.freeze(args.root, args.guide, inspect=args.inspect, leads=not args.no_leads),
                                      args.packet)
            return result["assessment"] if args.assessment_only else result
        if op == "assess" and args.input:
            require(not args.guide and not args.inspect and not args.no_leads, "set sampling options when collecting the inventory")
            inventory = read(args.input)
        else:
            inventory = planning.freeze(args.root or [Path.cwd()], args.guide, inspect=args.inspect, leads=not args.no_leads)
        if op == "assess":
            require([args.input, args.facts, args.events].count("-") <= 1, "use stdin once")
            return planning.assess(inventory, read(args.facts) if args.facts else None,
                                   read(args.events) if args.events else None)
        return inventory
    if op == "issue":
        require(args.input != "-" and args.manifest != "-", "use protected replay and manifest files")
        return issue(validate(read(args.manifest)), args.input)
    data = read(args.input)
    if op == "compose":
        require(args.context != "-" or args.input != "-", "use stdin once")
        return composition.compose(data, args.select, read(args.context))
    if op in ("flow", "milestone"):
        path = Path(args.input)
        definition = flow.definition(data, path)
        if op == "flow":
            return definition
        needs = definition["nodes"][args.step]["needs"]
        require(bool(needs) == bool(args.previous), "expected exactly the declared predecessor")
        previous = {key: {"outputs": read(args.previous)} for key in needs}
        return flow.milestone(path.resolve().parent, digest(data), args.step, previous)
    if op == "shadow":
        return flow.shadow(planning.plan(data))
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
