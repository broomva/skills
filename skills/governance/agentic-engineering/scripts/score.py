"""Replay categorical agreement on the fixed development set. Never qualifies a live judge."""

from collections import defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contracts import decode, envelope, raw, require, unique


def score(cases, labels):
    by_id = {key: risk for key, risk, _, _ in cases}
    refs = unique((key, (diagnosis, decision, strategy, grade))
                  for key, diagnosis, decision, strategy, grade in labels["reference"])
    actual = unique((key, (diagnosis, decision, strategy, grade))
                    for key, diagnosis, decision, strategy, grade in labels["observed"])
    require(len(by_id) == len(cases) and refs.keys() == by_id.keys()
            and actual.keys() <= refs.keys() and refs, "incomplete reference or unknown case")
    groups = defaultdict(lambda: dict(cases=0, classification=0, grading=0, missing=0, both=0))
    for key, ref in refs.items():
        risk = by_id[key]
        group = groups["/".join([risk, ref[1], ref[-1]])]
        row = actual.get(key)
        group["cases"] += 1
        group["classification"] += int(row is not None and row[:3] == ref[:3])
        group["grading"] += int(row is not None and row[-1] == ref[-1])
        group["missing"] += int(row is None)
        group["both"] += int(ref == row)
    floors = labels["judge"]
    passing = len(groups) == 12 and all(
        stats["both"] / stats["cases"] >= floors["critical_floor" if key.startswith("critical/")
                                                  else "agreement_floor"]
        for key, stats in groups.items())
    rate = sum(group["both"] for group in groups.values()) / len(refs)
    return envelope("calibration", agreement=rate, groups=groups,
                    pilot_matches=passing and rate == floors["agreement_measured"]["value"],
                    promotion="unqualified")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1] / "evals"
    result = score(json.loads(raw(root / "calibration.json")), decode(raw(root / "labels.json")))
    print(json.dumps(result, sort_keys=True))
    sys.exit(0 if result["pilot_matches"] else 3)
