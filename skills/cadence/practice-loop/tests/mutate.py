"""Check that the suite detects regressions in consent, counts and review windows."""

from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
source = (root / "scripts/practice.py").read_text()
mutations = [
    ('if not state["watch_date"]:', "if False:"),
    ('args.label == state["pattern"]', "True"),
    ('state["count"] == 2', 'state["count"] == 1'),
    ('(state.get("suggested") or "") < stamp', "True"),
    ('state.get("watch_date") != stamp', "False"),
    ('mode="stopped"', 'mode="active"'),
    ("sum(values) if values else None", "sum(values)"),
    ('summary(state["days"], 22)', 'summary(state["days"], 23)'),
]
with TemporaryDirectory() as tmp:
    copy = Path(tmp)
    (copy / "scripts").mkdir()
    shutil.copytree(root / "tests", copy / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    for before, after in mutations:
        if source.count(before) != 1:
            raise SystemExit(f"Update mutation target {before}")
        (copy / "scripts/practice.py").write_text(source.replace(before, after))
        run = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"],
                             cwd=copy, capture_output=True, text=True, timeout=30)
        if run.returncode != 1 or "FAIL:" not in run.stderr:
            raise SystemExit(f"Mutation survived or suite errored at {before}\n{run.stderr}")
print(f"Detected all {len(mutations)} mutations")
