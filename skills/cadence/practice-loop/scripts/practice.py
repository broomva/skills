"""One private, calendar-based practice experiment. No background activity."""

import argparse
from datetime import date
import fcntl
import json
import os
from pathlib import Path
from statistics import mean
from tempfile import NamedTemporaryFile


ACTIONS = {
    "detour": "Park the idea for 48 hours and return to today's outcome.",
    "outsource": "Try one sentence from memory before asking for an answer.",
    "overcommit": "Name one task this commitment would displace.",
}
METRICS = ("opened", "resolved", "explanations", "interactions", "pressure")
MINUTES = ("focus", "recall", "away")
FIELDS = METRICS + MINUTES + ("presented",)


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start", allow_abbrev=False)
    start.add_argument("pattern", choices=ACTIONS)
    start.add_argument("--focus-goal", type=int, default=45)
    start.add_argument("--recall-goal", type=int, default=30)
    commands.add_parser("watch").add_argument("mode", choices=("on", "off"))
    commands.add_parser("observe").add_argument("label", choices=ACTIONS)
    report = commands.add_parser("checkin", allow_abbrev=False)
    for field in FIELDS:
        report.add_argument("--" + field, type=int)
    report.add_argument("--clear", choices=FIELDS)
    for command in ("status", "review", "pause", "resume", "stop"):
        commands.add_parser(command)
    args = parser.parse_args(argv)
    if args.command == "start" and not all(1 <= n <= 1440 for n in (args.focus_goal, args.recall_goal)):
        raise ValueError("Choose 1 to 1440 minutes per block.")
    return args


def summary(days, first):
    result = {}
    for field in FIELDS:
        rows = (days.get(str(n), {}) for n in range(first, first + 7))
        values = [row[field] for row in rows if field in row]
        data = {"days": len(values), "mean": round(mean(values), 2) if values else None}
        if field != "pressure":
            data["total"] = sum(values) if values else None
        result[field] = data
    return result


def validate_row(row):
    if not isinstance(row, dict) or not row or set(row).difference(FIELDS):
        raise ValueError("Invalid daily report.")
    for field, value in row.items():
        low, high = {"pressure": (1, 5), "presented": (0, 1)}.get(
            field, (0, 1440 if field in MINUTES else 9999)
        )
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"Use {low} to {high} for {field}.")


def load_run(path):
    state = json.loads(path.read_text())
    required = {"start", "pattern", "mode", "focus_goal", "recall_goal", "days",
                "watch_date", "count"}
    if not isinstance(state, dict) or set(state) - {"suggested"} != required:
        raise ValueError("Invalid run format.")
    start = date.fromisoformat(state["start"])
    for stamp in (state["watch_date"], state.get("suggested")):
        if stamp is not None and not 0 <= (date.fromisoformat(stamp) - start).days < 30:
            raise ValueError("Invalid watcher date.")
    count = state["count"]
    if (state["pattern"] not in ACTIONS or state["mode"] not in ("active", "paused", "stopped")
            or type(count) is not int or not 0 <= count <= 2
            or (count and not state["watch_date"])
            or (state["watch_date"] and state["mode"] != "active")
            or (count == 2 and state.get("suggested") != state["watch_date"])):
        raise ValueError("Invalid run or watcher state.")
    for goal in (state["focus_goal"], state["recall_goal"]):
        if type(goal) is not int or not 1 <= goal <= 1440:
            raise ValueError("Invalid block length.")
    days = state["days"]
    if not isinstance(days, dict) or set(days).difference(map(str, range(1, 31))):
        raise ValueError("Invalid report dates.")
    for row in days.values():
        validate_row(row)
    return state


def checkin(days, key, args):
    updates = {k: getattr(args, k) for k in FIELDS if getattr(args, k) is not None}
    if not updates and not args.clear:
        raise ValueError("Supply at least one daily total or --clear FIELD.")
    if args.clear in updates:
        raise ValueError("Clear a field separately from setting it.")
    if updates:
        validate_row(updates)
    row = {**days.get(key, {}), **updates}
    row.pop(args.clear, None)
    if row:
        days[key] = row
    else:
        days.pop(key, None)


def transition(state, args, today):
    command = args.command
    if command == "start":
        state.update(start=today.isoformat(), pattern=args.pattern, mode="active",
                     focus_goal=args.focus_goal, recall_goal=args.recall_goal, days={},
                     watch_date=None, count=0)
    elif not state:
        raise ValueError("No run. Start only with the participant's consent.")

    day = (today - date.fromisoformat(state["start"])).days + 1
    key = str(day)
    stamp = today.isoformat()
    if state.get("watch_date") != stamp or not 1 <= day <= 30:
        state.update(watch_date=None, count=0)
    if command == "stop":
        state.update(mode="stopped", watch_date=None, count=0)
    elif command == "watch" and args.mode == "off":
        state.update(watch_date=None, count=0)
    elif command in ("status", "review"):
        pass
    elif not 1 <= day <= 30 or state["mode"] == "stopped":
        raise ValueError("Outside an active run. Use review.")
    elif command == "resume" and state["mode"] == "paused":
        state["mode"] = "active"
    elif state["mode"] != "active" or command == "resume":
        raise ValueError("Check status before continuing.")
    elif command == "pause":
        state.update(mode="paused", watch_date=None, count=0)
    elif command == "watch":
        state["watch_date"] = stamp
    elif command == "observe":
        if not state["watch_date"]:
            raise ValueError("Watcher off. Separate permission required today.")
        if args.label == state["pattern"] and (state.get("suggested") or "") < stamp:
            state["count"] += 1
            if state["count"] == 2:
                state["suggested"] = stamp
                return {"observed": args.label, "count": 2, "suggestion": ACTIONS[args.label]}
        return {"suggestion": None}
    elif command == "checkin":
        checkin(state["days"], key, args)

    mode = state["mode"]
    if mode != "stopped" and not 1 <= day <= 30:
        mode = "complete" if day > 30 else "before start"
    result = dict(mode=mode, day=day, pattern=state["pattern"],
                  focus_goal=state["focus_goal"], recall_goal=state["recall_goal"],
                  watching=bool(state["watch_date"]), today=state["days"].get(key, {}))
    if command == "review":
        result.update(reports=state["days"], first_1_7=summary(state["days"], 1),
                      last_22_28=summary(state["days"], 22))
    return result


def run(argv=None, today=None):
    args = parse(argv)
    folder = Path.home() / ".practice-loop"
    if folder.is_symlink() or any((p / ".git").exists()
                                  for p in (folder.resolve(), *folder.resolve().parents)):
        raise ValueError("Use a private home outside Git.")
    if args.command == "start":
        folder.mkdir(mode=0o700, exist_ok=True)
    elif not folder.exists():
        raise ValueError("No run. Start only with the participant's consent.")
    if folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o077:
        raise ValueError("Private directory required (mode 0700).")

    path = folder / "run.json"
    with os.fdopen(os.open(folder / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600),
                   "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.is_symlink() or (path.exists() and (
            not path.is_file() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077
        )):
            raise ValueError("Use a private regular file (mode 0600).")
        if args.command == "start" and path.exists():
            raise ValueError("A run already exists. Use status or review.")
        state = load_run(path) if path.exists() else {}
        result = transition(state, args, today or date.today())
        if args.command not in ("status", "review"):
            output = NamedTemporaryFile("w", dir=folder, delete=False)
            try:
                with output:
                    json.dump(state, output)
                os.replace(output.name, path)
            finally:
                Path(output.name).unlink(missing_ok=True)
        return result


if __name__ == "__main__":
    try:
        print(json.dumps(run(), indent=2))
    except (ValueError, OSError, KeyError, TypeError) as error:
        raise SystemExit(str(error)) from None
