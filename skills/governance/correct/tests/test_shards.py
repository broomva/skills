#!/usr/bin/env python3
"""The eight mutation jobs CI runs, together, run every entry of tests/mutate_correct.py once.

What CI runs is main() with --shard K/8 for each K; a job's own count cannot say this (eight
copies of one shard pass it). This is its own step in CI and not a case of test_correct.py:
the mutation runner runs test_correct.py on mutated copies, and main() refuses a copy whose
text no longer holds an entry's anchor, so as a case there it would fail for every mutant
and let the runner count a change no test notices as killed.

Run: python3 -I tests/test_shards.py   (prints "every entry reaches one job of eight")
"""
import contextlib
import io
import subprocess
import sys
import unittest.mock
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
import mutate_correct  # noqa: E402

reached: list[str] = []


def record(_snapshot, _target, mutant):
    reached.append(mutant[0])
    return mutant[0], "killed"


green = subprocess.CompletedProcess([], 0, "", "")
with unittest.mock.patch.object(mutate_correct, "run", record), \
        unittest.mock.patch.object(mutate_correct.subprocess, "run", return_value=green), \
        contextlib.redirect_stdout(io.StringIO()):
    for k in range(1, 9):
        status = mutate_correct.main(["--shard", f"{k}/8"])
        if status != 0:
            sys.exit(f"--shard {k}/8 exited {status}")
everything = [m[0] for m in mutate_correct.MUTANTS + mutate_correct.VENDORED_MUTANTS]
if len(set(everything)) != len(everything):
    sys.exit("two entries share a name, so reaching each once cannot be told by name")
if sorted(reached) != sorted(everything):
    missing = sorted(set(everything) - set(reached))
    twice = sorted({n for n in reached if reached.count(n) > 1})
    sys.exit(f"the eight jobs do not run every entry once: {len(missing)} never, {len(twice)} more than once")
print("every entry reaches one job of eight")
