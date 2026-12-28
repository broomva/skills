"""Offline acceptance checks on the published development corpus. No fetching or execution."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contracts import require
import planning


def sample(root, revision=None):
    require(root.absolute() == root.resolve(strict=True), "use a physical directory")
    inventory = planning.freeze([root])
    repo = inventory["repos"][0]
    if revision:
        require(repo["coverage"]["git_head"] == revision, "unexpected or unresolved HEAD at " + root.name)
    report = planning.assess(inventory)
    require(all(w["decision"] == "investigate" and "manifest" not in w for w in planning.plan(report)["work"]),
            "unexpected baseline experiment at " + root.name)
    return repo


def measure(sources):
    path = Path(__file__).resolve().parents[1] / "evals/field.json"
    corpus = json.loads(path.read_bytes())
    counts = Counter()
    results = []
    for item in corpus:
        root = sources / item["directory"]
        repo = sample(root, item["revision"])
        coverage = repo["coverage"]
        require(coverage["yaml_available"], "field acceptance requires PyYAML 6")
        for group in ("root", "module", "example"):
            for child in ([""] if group == "root" else item.get(group, [])):
                data = sample(root / child) if child else repo
                levels = Counter(r["level"] for r in data["signals"].values())
                counts[group] += 1
                results.append(dict(directory=str((root / child).relative_to(sources)), levels=dict(levels),
                                    unparsed=len(data["coverage"]["unparsed"])))
        if "verification" in item:
            evidence = {(m["kind"], m["path"]) for m in coverage["mechanisms"]}
            check = item["verification"]
            matched = (("verification-command", check) in evidence and check in repo["signals"]["05"]["paths"])
            counts["verification"] += int(matched)
            if "control" in item:
                counts["controls"] += int(tuple(item["control"]) in evidence)
    expected = dict(root=21, module=15, example=25, verification=19, controls=7)
    return dict(counts=dict(counts), expected=expected, matched=dict(counts) == expected, targets=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path, help="trusted parent of clean checkouts laid out as evals/field.json")
    try:
        result = measure(parser.parse_args().sources)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["matched"] else 1)
