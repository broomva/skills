#!/usr/bin/env python3
"""The eight mutation jobs CI runs, together, run every entry of tests/mutate_correct.py once.

What CI runs is main() with --shard K/8 for each K; a job's own count cannot say this (eight
copies of one shard pass it). This is its own step in CI and not a case of test_correct.py:
the mutation runner runs test_correct.py on mutated copies, and main() refuses a copy whose
text no longer holds an entry's anchor, so as a case there it would fail for every mutant
and let the runner count a change no test notices as killed.

Run: python3 -I tests/test_shards.py   (prints "every entry reaches one job of the workflow's 8")
"""
import contextlib
import io
import re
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


# The jobs are the workflow's, read from it: a job dropped from its matrix drops its share.
WORKFLOW = Path(__file__).resolve().parents[4] / ".github" / "workflows" / "test-correct.yml"
if not WORKFLOW.is_file():
    sys.exit(f"no workflow at {WORKFLOW}; run this from the skills repository")
import site  # noqa: E402
sys.path.append(site.getusersitepackages())
import yaml  # noqa: E402
job = yaml.safe_load(WORKFLOW.read_text())["jobs"]["mutation"]
# A job or step that may be skipped, or whose failure is ignored, does not run its share for
# the gate: the job, and the step that runs tests/mutate_correct.py, have neither key.
steps = [step for step in job["steps"] if "tests/mutate_correct.py" in step.get("run", "")]
if len(steps) != 1:
    sys.exit(f"the mutation job has {len(steps)} steps that run tests/mutate_correct.py; this check reads one")
for where, block in (("job", job), ("step that runs it", steps[0])):
    for key in ("if", "continue-on-error"):
        if key in block:
            sys.exit(f"the mutation {where} has `{key}`; every shard must run and count")
matrix = job["strategy"]["matrix"]
# Only a plain list of shards: `include`, `exclude` or another key would change the jobs
# GitHub runs without changing the list read here.
if set(matrix) != {"shard"}:
    sys.exit(f"the mutation matrix holds {sorted(set(matrix) - {'shard'})} besides `shard`; "
             "this check reads only a plain list of shards")
shards = matrix["shard"]
found = sorted({int(m) for step in job["steps"] for m in re.findall(r"--shard \$\{\{ matrix\.shard \}\}/(\d+)", step.get("run", ""))})
if len(found) != 1:
    sys.exit(f"the mutation step names no single shard count: {found}")
n = found[0]
if sorted(shards) != sorted(set(shards)) or not all(isinstance(k, int) and 1 <= k <= n for k in shards):
    sys.exit(f"the matrix {shards} is not a set of shards of {n}")
green = subprocess.CompletedProcess([], 0, "", "")
with unittest.mock.patch.object(mutate_correct, "run", record), \
        unittest.mock.patch.object(mutate_correct.subprocess, "run", return_value=green), \
        contextlib.redirect_stdout(io.StringIO()):
    for k in shards:
        status = mutate_correct.main(["--shard", f"{k}/{n}"])
        if status != 0:
            sys.exit(f"--shard {k}/{n} exited {status}")
everything = [m[0] for m in mutate_correct.MUTANTS + mutate_correct.VENDORED_MUTANTS]
if len(set(everything)) != len(everything):
    sys.exit("two entries share a name, so reaching each once cannot be told by name")
if sorted(reached) != sorted(everything):
    missing = sorted(set(everything) - set(reached))
    twice = sorted({n for n in reached if reached.count(n) > 1})
    sys.exit(f"the workflow's {len(shards)} jobs do not run every entry once: {len(missing)} never, {len(twice)} more than once")
print(f"every entry reaches one job of the workflow's {len(shards)}")
