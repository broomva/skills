#!/usr/bin/env -S python3 -E -B
"""correct.py — set a repository up with a rule registry, and replay it.

  correct.py init   [--root DIR] [--dry-run] [--force] [--pack FILE]...
      Give a repository its registry: the registry file with one proven rule
      (branch first), that rule's enforcer and its fixtures under scripts/, a
      governance policy file if there is none, and the hook entry in
      .claude/settings.json. Then replay the registry and exit with the replay's
      status. A repository that already has a registry gets nothing written and
      is replayed the same way. A repository whose existing gates and hooks have
      no row yet exits 1 and lists them. --pack FILE adds a pack's rows to the
      registry init writes: a pack is the rows that prove hooks some other tool
      installed, shipped by that tool.
      init installs nothing for a pack; it only records and replays its rows.
      On a repository that already has a registry, --pack changes nothing and
      init says which of the pack's rows that registry holds.
  correct.py status [--root DIR] [--pack FILE]...
      Read the repository's registry without replaying it: say whether its
      version is one this copy replays, how many rows it has, and which of each pack's
      rows and hooks_not_rules entries it lacks or holds differently. Starts no
      hook and writes nothing in the repository (no bytecode either; a Python
      whose own startup imports something may write some: run it with -B).
  correct.py check  [--root DIR] [runner options ...]
      Replay every row against its real enforcer (scripts/rules_check.py in this
      skill): --ci, --json, --markdown, --only ID ..., --base REF, --replay-only.
  correct.py canary [--root DIR] [canary options ...]
      The real-harness canary (scripts/rules_canary.py in this skill).

This file lives in the skill, not in the repository it sets up: call it by its
path in the skill's directory. The repository is --root, else $RULES_CHECK_ROOT,
else the git checkout the current directory is in. The runner and the canary run
from this skill's directory, outside the repository they judge; the enforcers
and the registry rows are the repository's own files.

Exit codes: 0 done and the replay passed (for status: the registry holds every
pack named); 1 the replay failed; 3 (init --pack on a repository that has a
registry, and status --pack) the registry lacks part of a pack that was named,
and for init the replay passed; 2 the command
could not run (no repository, no registry for check, git or PyYAML missing, a
registry of a version this copy does not replay, an unreadable settings file,
a file init would have to overwrite, a path that leaves the repository). On 2,
init has written nothing unless it says which files it wrote, and a replay that
could not run comes after those writes, so they stay; when the link
that creates the registry answers with an error, the registry is not among the
files it lists and may be there all the same. A dry run on a
repository without a registry lists what would be written and is refused
wherever the real run is refused before it tries a write; it tries none, so it
cannot say that one will fail, nor whether the replay will pass afterwards. On
a repository with a registry it is the same run as the real one.
"""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import site
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE.parent / "assets" / "templates"

# status promises to write nothing in the repository, and a skill can be installed inside
# one: no bytecode from this process (its own imports, PyYAML's) or from the probe below.
sys.dont_write_bytecode = True
# Appended, not prepended: the stdlib keeps precedence under -I.
sys.path.append(str(HERE))
from governance_paths import DIRS, governance_file  # noqa: E402

# What init copies into the repository's scripts/. The hook is the enforcer; it imports
# governance_paths. The registry's cases build their state with rules_fixtures, which
# imports rules_case_data. The runner looks for the fixtures at {root}/scripts/.
ENFORCER = "branch-first-hook.py"
SCRIPT_FILES = (ENFORCER, "governance_paths.py", "rules_fixtures.py", "rules_case_data.py")
EXECUTABLE = {ENFORCER, "rules_fixtures.py"}
HOOK_COMMAND = f'"$CLAUDE_PROJECT_DIR"/scripts/{ENFORCER}'
HOOK_GROUP = {
    "matcher": "Write|Edit|MultiEdit|NotebookEdit",
    "hooks": [{"type": "command", "command": HOOK_COMMAND, "timeout": 10}],
}
POLICY = (
    "# The governance policy. `gates.hard` lists the hard gates; a gate with a `pattern`\n"
    "# needs a row in rules.yaml (`policy_gate:`) that proves it. Written by `correct.py init`.\n"
    "gates:\n"
    "  hard: []\n"
)

Write = tuple[Path, bytes, bool]  # (path, content, executable)


class Refused(Exception):
    """The command cannot run; the message names what to do."""


def git_toplevel(cwd: Path) -> Path | None:
    try:
        proc = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
                              capture_output=True, text=True, check=False)
    except OSError as exc:
        raise Refused(f"git could not be run ({exc}); the commands need git on PATH") from exc
    return Path(proc.stdout.strip()).resolve() if proc.returncode == 0 and proc.stdout.strip() else None


def split_root(argv: list[str]) -> tuple[str | None, list[str]]:
    """(what --root names or None, the arguments without it). --root DIR or --root=DIR, anywhere."""
    rest: list[str] = []
    named: str | None = None
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--root":
            if i + 1 >= len(argv):
                raise Refused("--root needs a directory")
            named = argv[i + 1]
            i += 2
            continue
        if arg.startswith("--root="):
            named = arg.split("=", 1)[1]
        else:
            rest.append(arg)
        i += 1
    return named, rest


def resolve_root(named: str | None) -> Path:
    """The repository: what --root named, else $RULES_CHECK_ROOT, else the checkout of the current directory."""
    named = named or os.environ.get("RULES_CHECK_ROOT")
    if named:
        try:
            root = Path(named).expanduser().resolve()
            there = root.is_dir()
        except RuntimeError as exc:  # ~user for a user this machine does not have
            raise Refused(f"{named}: {exc}") from exc
        except OSError as exc:  # a folder on the way that cannot be entered (Python 3.12 raises)
            raise Refused(f"{named} could not be looked at ({exc})") from exc
        if not there:
            raise Refused(f"{root} is not a directory")
        return root
    top = git_toplevel(Path.cwd())
    if top is None:
        raise Refused("not inside a git checkout; run it from the repository or pass --root DIR")
    return top


# A venv can disable the user site. Preserve the existing fallback after its
# own packages, just as the registry runner does.
YAML_PROBE = ("import site, sys; "
              "sys.path.append(site.getusersitepackages()) if sys.prefix != sys.base_prefix else None; "
              "import yaml")


def need_yaml() -> None:
    """The runner and the canary need PyYAML, found through normal site initialization. Checked before init writes anything: a repository set up and then
    not replayable has an enforcer installed and nothing that says whether it holds."""
    proc = subprocess.run([sys.executable, "-E", "-B", "-c", YAML_PROBE], cwd=HERE, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise Refused(f"PyYAML is not importable by {sys.executable}; install it "
                      "(python3 -m pip install --user pyyaml) and run the command again. Nothing written.")


def yaml_module():
    """PyYAML, found the way the runner finds it. need_yaml() has already said whether it is there."""
    # Older callers explicitly start correct.py with -I. Keep their user-site lookup.
    if (sys.flags.isolated or sys.prefix != sys.base_prefix) and site.getusersitepackages() not in sys.path:
        sys.path.append(site.getusersitepackages())
    import yaml  # noqa: PLC0415
    return yaml


# The registry versions this copy of the runner replays. A registry written for a later
# version may carry fields this runner would ignore, and a row it ignores part of can pass
# without being checked; so an unknown version is refused, not replayed.
REGISTRY_VERSIONS = (1,)


def need_registry(root: Path, args: list[str], flag: bool = False) -> None:
    """A registry exists and is a version this copy of the skill replays. With `flag` (the
    runner, which takes --registry FILE), the file named there is the registry; it is read the
    way the runner reads it, relative to the current directory. The canary takes no such
    option and always reads the repository's own registry."""
    named = None
    for i, arg in enumerate(args if flag else []):
        option, eq, value = arg.partition("=")
        # The runner's parser takes any unambiguous start of the option (--reg, --regis ...).
        if len(option) >= len("--reg") and "--registry".startswith(option):
            named = value if eq else (args[i + 1] if i + 1 < len(args) else "")
    if named == "":
        raise Refused("--registry needs a file, and got none")
    registry = Path(named).expanduser().absolute() if named else governance_file(root, "rules.yaml")
    if not registry.is_file():
        raise Refused(f"there is no registry at {registry}" + ("; run init first" if not named else
                      " (--registry is read relative to the current directory, as the runner reads it)"))
    replayable(registry)


def replayable(registry: Path) -> dict:
    """The file is YAML, and a registry of a version this copy of the skill replays. Returns
    the mapping it holds."""
    yaml = yaml_module()
    try:
        text = registry.read_text(encoding="utf-8")
        data = yaml.safe_load(text)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise Refused(f"{registry} is not readable YAML ({exc})") from exc
    version = data.get("version") if isinstance(data, dict) else None
    if type(version) is not int or version not in REGISTRY_VERSIONS:  # 1, not 1.0 and not true
        raise Refused(f"{registry} says `version: {version!r}`, and this copy of the skill replays "
                      f"version {' or '.join(map(str, REGISTRY_VERSIONS))}. Update the skill, or correct "
                      "the registry's `version:`.")
    return data


CRASHED = 70
# A tool is started through these lines so that an error it does not handle can be told from
# its own exit 1 ("a row did not hold"): a Python traceback ends with 1 as well, and so does a
# tool that stops with a message before it replays anything (`raise SystemExit("...")`, as
# the runner does for a registry it refuses). Both are "could not run". A reader that closed
# the pipe (`check --json | head`) is not such an error, and ends the tool as it did.
REFUSED = 71
# Keep relative CLI arguments rooted at the caller while excluding the implicit
# current-directory import entry that Python adds for -c.
RUN_TOOL = f"""import sys
if sys.path[:1] == [""]:
    del sys.path[0]
import runpy, traceback
sys.argv = sys.argv[1:]
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
except SystemExit as stop:
    if not isinstance(stop.code, str):
        raise
    print(stop.code, file=sys.stderr)
    sys.exit({REFUSED})
except BrokenPipeError:
    raise
except Exception:
    traceback.print_exc()
    sys.exit({CRASHED})
"""


def run_tool(script: str, root: Path, args: list[str]) -> int:
    env = dict(os.environ, RULES_CHECK_ROOT=str(root))
    sys.stdout.flush()  # what this command printed so far comes before the tool's own output
    sys.stderr.flush()
    # -B: the runner's own imports write no bytecode beside a copy of the skill installed in the repository.
    status = subprocess.run([sys.executable, "-E", "-B", "-c", RUN_TOOL, str(HERE / script), *args],
                            env=env, check=False).returncode
    if status == REFUSED:  # the tool said why, and replayed nothing
        return 2
    if status == CRASHED:
        # The runner has no schema for a row: a value of the wrong kind stops it where it is read.
        print(f"\ncorrect: {script} stopped on an error it does not handle; the traceback is above. The "
              "replay did not finish: this is not a failed row, and the command could not run (exit 2). The "
              "usual cause is a registry row with a value of the wrong kind, a word where a mapping or a "
              "list goes; the last lines of the traceback show the read that failed.", file=sys.stderr)
        return 2
    return status


PACK_KEYS = {"pack", "registry_version", "rules", "hooks_not_rules"}
PACK_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
PACK_NOT_WHOLE = 3  # init: the registry exists, replays, and lacks part of a pack named with --pack


def take_packs(args: list[str]) -> tuple[list[str], list[str]]:
    """(the files named with --pack FILE or --pack=FILE, the remaining arguments)."""
    named: list[str] = []
    rest: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--pack":
            named.append(args[i + 1] if i + 1 < len(args) else "")
            i += 2
            continue
        if arg.startswith("--pack="):
            named.append(arg.partition("=")[2])
        else:
            rest.append(arg)
        i += 1
    if "" in named:
        raise Refused("--pack needs a file")
    return named, rest


def pack_loader(yaml):  # noqa: ANN001, ANN201 - the lazily imported module, and a class made from it
    """PyYAML's safe loader, held to what a pack is: plain data. Every key of every mapping is
    a string, is given once, and is written out. Left alone PyYAML merges what it is given
    without a word: of a key given twice it keeps the last (a pack with two `rules:` blocks
    would lose a block of rows), `0` and `false` are one key to it, and a merge key (`<<`)
    is dropped where a key of the same name follows."""
    class PlainKeys(yaml.SafeLoader):
        def construct_mapping(self, node, **how):  # noqa: ANN001, ANN003, ANN202
            seen: set = set()
            for key_node, _value in (node.value if isinstance(node, yaml.MappingNode) else ()):
                refuse = None
                if key_node.tag == "tag:yaml.org,2002:merge":
                    refuse = "a pack does not use merge keys (`<<`); write the keys out"
                else:
                    key = self.construct_object(key_node, deep=True)
                    if not isinstance(key, str):
                        refuse = f"the key `{key}` is not a string (quote it if a word was meant)"
                    elif key in seen:
                        refuse = f"the key `{key}` is given twice in one mapping"
                    else:
                        seen.add(key)
                if refuse:
                    raise yaml.constructor.ConstructorError(None, None, refuse, key_node.start_mark)
            return super().construct_mapping(node, **how)
    return PlainKeys


def same(a: object, b: object) -> bool:
    """Equal, and of the same kind all the way down. Python holds False == 0 and 1 == 1.0; YAML
    and the JSON a hook is sent do not."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        keys = {(type(k), k) for k in a}
        return keys == {(type(k), k) for k in b} and all(same(v, b[k]) for k, v in a.items())
    if isinstance(a, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


def written_out(yaml, data: object) -> str:  # noqa: ANN001
    """As YAML with every value written where it is used. PyYAML writes a value that is used
    twice as an anchor and aliases, and names the first anchor of every dump `id001`: two
    packs dumped into one registry would then share a name."""
    class Plain(yaml.SafeDumper):
        def ignore_aliases(self, data):  # noqa: ANN001, ANN202
            return True
    return yaml.dump(data, Dumper=Plain, sort_keys=False, width=110, allow_unicode=True)


def pack_path(given: str) -> Path:
    """Where a --pack argument points. `~user` with no such user is not a path (RuntimeError)."""
    try:
        return Path(given).expanduser().absolute()
    except (OSError, RuntimeError) as exc:
        raise Refused(f"--pack {given} is not a path this run can read ({exc})") from exc


def load_pack(path: Path) -> dict:
    """A pack file, checked. A pack is data another tool ships for the hooks IT installs:
    {pack: name, registry_version: N, rules: [rows], hooks_not_rules: {script: why}}. Anything
    else in the file is refused, because a key init does not carry over (hosts, retired ...)
    would be dropped without a word."""
    yaml = yaml_module()
    try:
        # Inside the guard: on Python 3.12 the look itself raises for a folder that cannot be entered.
        if not path.is_file():
            raise Refused(f"there is no pack at {path}")
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=pack_loader(yaml))  # noqa: S506 - a SafeLoader
    # ValueError: PyYAML builds a date from `2026-11-31` and Python refuses the day.
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise Refused(f"{path} is not readable YAML ({exc})") from exc
    if not isinstance(data, dict):
        raise Refused(f"{path} is not a pack: it is not a mapping")
    unknown = sorted(set(data) - PACK_KEYS)  # every key is a string: the loader refused the rest
    if unknown:
        raise Refused(f"{path} has key(s) a pack does not carry: {', '.join(unknown)} "
                      f"(a pack has {', '.join(sorted(PACK_KEYS))})")
    if not isinstance(data.get("pack"), str):
        raise Refused(f"{path} does not name itself (`pack: <name>`)")
    # The name goes into a comment line of the registry, so it is one plain word.
    if not PACK_NAME.fullmatch(data["pack"]):
        raise Refused(f"{path}: the pack name {data['pack']!r} is not a plain name "
                      "(letters, digits, `.`, `_` and `-`, starting with a letter or digit)")
    version = data.get("registry_version")
    if type(version) is not int or version not in REGISTRY_VERSIONS:
        raise Refused(f"{path} says `registry_version: {version!r}`, and this copy of the skill writes "
                      f"registry version {' or '.join(map(str, REGISTRY_VERSIONS))}")
    rules = data.get("rules")
    if not isinstance(rules, list) or not rules or not all(
            isinstance(r, dict) and isinstance(r.get("id"), str) and r["id"].strip() for r in rules):
        raise Refused(f"{path}: `rules` is not a list of rows that each have an `id`")
    for row in rules:
        problem = row_shape(row)
        if problem:
            raise Refused(f"{path}: the row `{row['id']}` cannot be replayed: {problem}")
    not_rules = data.get("hooks_not_rules", {})
    if not isinstance(not_rules, dict) or not all(
            k.strip() and isinstance(v, str) and v.strip() for k, v in not_rules.items()):
        raise Refused(f"{path}: `hooks_not_rules` is not a mapping of hook script to the reason it enforces no rule")
    return data


def row_shape(row: dict) -> str | None:
    """What is wrong with the shape of a pack row, or None. The fields checked are the ones
    below and no others: `level`, `enforcer` and its `registered`, `proofs`, `controls`,
    `known_misses`, `covers_hooks`, `target`, `hosts`, `occurrences`. With one of these wrong
    a row does not fail its replay, it can stop the runner, and by then init has written the
    registry. This is not a schema of the registry: a wrong kind of value in any other field,
    or inside a case, can still stop the runner, and run_tool then says so. Whether a
    well-shaped row holds is the replay's to say."""
    if not (isinstance(row.get("level"), str) and row["level"].strip()):
        return "`level` is not a word (hook, test, gap ...)"
    # A field that is written and left empty (`proofs:` with nothing after it) is there, and
    # is null: not the mapping or the list it should be. Only a field that is absent passes.
    enforcer = row.get("enforcer")
    if "enforcer" in row and not isinstance(enforcer, dict):
        return "`enforcer` is not a mapping (`path:` and `registered:`)"
    if isinstance(enforcer, dict) and "registered" in enforcer and not isinstance(enforcer["registered"], dict):
        return "`enforcer.registered` is not a mapping (`event:`, `tools:`, `scope:`)"
    for key in ("proofs", "controls", "known_misses"):
        if key in row and not (isinstance(row[key], list) and all(isinstance(c, dict) for c in row[key])):
            return f"`{key}` is not a list of cases"
    if "covers_hooks" in row and not (isinstance(row["covers_hooks"], list)
                                      and all(isinstance(h, str) for h in row["covers_hooks"])):
        return "`covers_hooks` is not a list of hook names"
    if "target" in row and not isinstance(row["target"], dict):
        return "`target` is not a mapping (`level:` and `mechanism:`)"
    if "hosts" in row and not (isinstance(row["hosts"], list) and all(isinstance(h, str) for h in row["hosts"])):
        return "`hosts` is not a list of host group names"
    if "occurrences" in row and not isinstance(row["occurrences"], list):
        return "`occurrences` is not a list"
    return None


def hook_name(script: str) -> str:
    """One hook command, however it is spaced: the runner splits a hook's command on whitespace."""
    return " ".join(script.split())


def packs_agree(packs: list[tuple[Path, dict]]) -> None:
    """Refused when the packs given cannot all go into one registry: a row id that is in two of
    them, or twice in one, or a hook two of them give different reasons. Asked before init
    looks for a registry. On a registry that exists the two rows would otherwise be listed as
    rows that differ, to be copied by hand, and copying either would make the other differ."""
    seen: dict[str, Path] = {}
    reasons: dict[str, tuple[str, Path]] = {}
    for path, pack in packs:
        for row in pack["rules"]:
            if row["id"] in seen:
                where = "twice in this pack" if seen[row["id"]] == path else f"in two packs (the other is {seen[row['id']]})"
                raise Refused(f"{path}: the row id `{row['id']}` is {where}; a row id is in one pack, once")
            seen[row["id"]] = path
        for script, why in (pack.get("hooks_not_rules") or {}).items():
            name = hook_name(script)
            given, where = reasons.get(name, (why, path))
            if given != why:
                other = "this pack gives it under another spacing" if where == path else "another pack gives"
                raise Refused(f"{path}: `hooks_not_rules` gives {script} a reason {other} differently")
            reasons[name] = (why, path)


def registry_with_packs(packs: list[tuple[Path, dict]]) -> bytes:
    """The starter registry with each pack's rows after its own row. The starter is kept byte
    for byte (its header is the field reference a reader starts from); the packs' rows and
    their `hooks_not_rules` are appended as YAML. The result is read back and compared, whole
    document against whole document (the starter's keys unchanged, its rows followed by every
    pack row value for value, the merged `hooks_not_rules`), before it is returned: what init
    writes is what was asked for, or init refuses."""
    template = (TEMPLATES / "rules.yaml").read_bytes()
    yaml = yaml_module()
    starter = yaml.safe_load(template)
    ids = [r["id"] for r in starter["rules"]]
    not_rules: dict[str, str] = {}
    text = template.decode("utf-8")
    for path, pack in packs:
        for row in pack["rules"]:
            if row["id"] in ids:
                raise Refused(f"{path}: the row id `{row['id']}` is the id of a row of the starter registry; "
                              "rename it in the pack")
        not_rules.update(pack.get("hooks_not_rules") or {})
        text += (f"# Rows from the pack `{pack['pack']}` ({path.name}), added by `correct.py init --pack`.\n"
                 + written_out(yaml, pack["rules"]))
    if not_rules:
        text += ("# Hooks registered on an event that could block, which enforce no rule (from the packs above).\n"
                 + written_out(yaml, {"hooks_not_rules": not_rules}))
    try:
        back = yaml.safe_load(text)
    except yaml.YAMLError:
        back = None
    expected = dict(starter, rules=starter["rules"] + [row for _path, pack in packs for row in pack["rules"]])
    if not_rules:
        # A starter with a `hooks_not_rules` of its own would lose it to the one appended (YAML
        # keeps the last of two keys): what is expected back holds both, so that is refused.
        expected["hooks_not_rules"] = dict(not_rules, **(starter.get("hooks_not_rules") or {}))
    if back != expected:
        raise Refused("the registry with the packs' rows does not read back as written; nothing written "
                      "(this is a defect in correct.py or in the starter registry's layout)")
    return text.encode("utf-8")


def pack_report(registry: Path, data: dict, packs: list[tuple[Path, dict]]) -> tuple[list[str], bool]:
    """What an existing registry, read by the caller as `data`, holds of each pack: (lines to
    print, all of every pack present).

    init never edits a registry that exists, so a pack that came later, or a newer copy of one,
    is not in it. Saying nothing would leave two silent states: hooks no row owns (the replay
    names those) and rows the tool has since added for hooks already owned (nothing names
    those). A row counts as present when the registry has a row with its id and the same
    content; a `hooks_not_rules` entry when the registry has the script with the same reason."""
    rules = data.get("rules")
    if not isinstance(rules, list):
        # Not a failed row: nothing was replayed. The command could not run on this file.
        raise Refused(f"{registry} does not read as a registry (a mapping whose `rules` is a list); "
                      "nothing written and nothing replayed")
    # Every scalar id, as the runner counts them: `id: 4147` twice is the same refusal.
    ids = [r.get("id") for r in rules if isinstance(r, dict) and isinstance(r.get("id"), (str, int, float))]
    twice = sorted({str(i) for i in ids if ids.count(i) > 1})
    if twice:
        # The runner refuses such a registry too; which of the two rows a pack's would be
        # compared with is the order they are written in.
        raise Refused(f"{registry} holds the row id {', '.join(twice)} more than once; a row id is in a "
                      "registry once, and nothing is compared or replayed until it is")
    rows = {r["id"]: r for r in rules if isinstance(r, dict) and isinstance(r.get("id"), str)}
    held = data.get("hooks_not_rules") if isinstance(data.get("hooks_not_rules"), dict) else {}
    # Every (command, reason) the registry gives, the command by its words. A list of pairs, not
    # a mapping: a registry edited by hand can hold one command under two spellings with two
    # reasons, and a mapping would keep whichever came last.
    held = [(hook_name(s), why) for s, why in held.items() if isinstance(s, str)]
    lines, whole = [], True
    for path, pack in packs:
        missing = [r["id"] for r in pack["rules"] if r["id"] not in rows]
        differ = [r["id"] for r in pack["rules"] if r["id"] in rows and not same(rows[r["id"]], r)]
        hooks = [s for s, why in (pack.get("hooks_not_rules") or {}).items() if (hook_name(s), why) not in held]
        if not (missing or differ or hooks):
            lines.append(f"  pack   {pack['pack']}: all {len(pack['rules'])} row(s) are in this registry")
            continue
        whole = False
        lines.append(f"  pack   {pack['pack']} ({path}) is NOT all in this registry:")
        if missing:
            lines.append(f"           row(s) missing: {', '.join(missing)}")
        if differ:
            lines.append(f"           row(s) that differ from the pack: {', '.join(differ)}")
        if hooks:
            lines.append(f"           hooks_not_rules missing or with another reason: {', '.join(hooks)}")
    if not whole:
        lines.append("  init does not edit a registry that exists: copy what is listed from the pack file by "
                     "hand, or keep your own rows for those hooks and read this as a difference, not a defect.")
    return lines, whole


def governance_dir(root: Path) -> Path:
    """Where a new registry goes: beside the policy file, else an existing governance directory."""
    policy = governance_file(root, "policy.yaml")
    if policy.exists():
        return policy.parent
    for name in DIRS:
        if (root / name).is_dir():
            return root / name
    return root / DIRS[-1]


def enforcer_entry(settings: dict, settings_path: Path) -> bool:
    """True when the settings already hold the group init writes, value for value; False when
    nothing in them mentions the enforcer. Anything else that mentions it is refused.

    init does not read an entry and decide whether it would run the hook. Three review rounds
    found that reading wrong three ways (a substring, a matcher on fewer tools, a `type` that
    is not a command), each time as "kept" here and "not registered" in the replay. Equality
    with what init itself writes needs no judgment, and the replay judges everything else."""
    hooks = settings.setdefault("hooks", {})
    if not isinstance(hooks, dict) or not isinstance(hooks.setdefault("PreToolUse", []), list):
        raise Refused(f"{settings_path}: `hooks.PreToolUse` is not a list; fix it, then run init again")
    groups = hooks["PreToolUse"]
    for group in groups:  # the shape only: a settings file the harness would reject loads no hook at all
        entries = group.get("hooks") if isinstance(group, dict) else None
        if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
            raise Refused(f"{settings_path}: a `hooks.PreToolUse` entry is not {{matcher, hooks: [...]}}; "
                          "fix it, then run init again")
    others = [g for g in groups if g != HOOK_GROUP]
    if f"scripts/{ENFORCER}" in json.dumps(others):
        raise Refused(f"{settings_path} already mentions scripts/{ENFORCER} under `hooks.PreToolUse` in a "
                      "form other than the entry init writes. Nothing written. init recognises only its "
                      "own entry and does not judge whether another one runs the hook. Remove that entry "
                      "and run init again (init then writes its own), or keep yours, write the registry "
                      "row by hand and run `check`.")
    return len(others) != len(groups)


def plan(root: Path, packs: list[tuple[Path, dict]] | None = None) -> tuple[list[Write], list[str], list[str]]:
    """(files to write, files left as they are, conflicts). The registry is the LAST write:
    its presence is what marks a repository as set up, so a run that stops early leaves a
    repository the next run still treats as not set up."""
    writes: list[Write] = []
    kept: list[str] = []
    conflicts: list[str] = []

    for name in SCRIPT_FILES:
        target = root / "scripts" / name
        content = (HERE / name).read_bytes()
        if not target.exists():
            writes.append((target, content, name in EXECUTABLE))
        elif target.is_file() and target.read_bytes() == content:
            if name in EXECUTABLE and not os.access(target, os.X_OK):
                writes.append((target, content, True))  # the same bytes, made executable
            else:
                kept.append(f"scripts/{name} (already this version)")
        else:
            conflicts.append(f"scripts/{name} exists and differs from the skill's copy")
            writes.append((target, content, name in EXECUTABLE))

    gov = governance_dir(root)
    policy = governance_file(root, "policy.yaml")
    if policy.exists() and not policy.is_file():
        raise Refused(f"{policy.relative_to(root)} exists and is not a regular file; nothing written")
    if policy.exists():
        kept.append(f"{policy.relative_to(root)} (yours; the replay reads its gates.hard)")
    else:
        writes.append((gov / "policy.yaml", POLICY.encode(), False))

    settings_path = root / ".claude" / "settings.json"
    settings: dict = {}
    if settings_path.is_file():
        try:
            settings = json.loads(settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise Refused(f"{settings_path} is not readable JSON ({exc}); fix it, then run init again") from exc
        if not isinstance(settings, dict):
            raise Refused(f"{settings_path} is not a JSON object; fix it, then run init again")
    if enforcer_entry(settings, settings_path):
        kept.append(".claude/settings.json (it has the entry init writes; the replay says whether the harness runs it)")
    else:
        settings["hooks"]["PreToolUse"].append(HOOK_GROUP)
        try:  # their characters, as they wrote them
            data = (json.dumps(settings, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        except UnicodeEncodeError:  # a lone surrogate has no UTF-8 form; it can only stay escaped
            data = (json.dumps(settings, indent=2) + "\n").encode("ascii")
        writes.append((settings_path, data, False))

    writes.append((gov / "rules.yaml", registry_with_packs(packs or []), False))
    return writes, kept, conflicts


def blocked(root: Path, writes: list[Write]) -> list[str]:
    """Why a planned write cannot land where it is planned. Checked for every file before any is
    written: a path that goes through a symlink would write outside the repository (or into a
    file the repository does not own), and a file where a directory must go would stop the run
    after some files were already written."""
    out: list[str] = []
    for path, _content, _exe in writes:
        rel = path.relative_to(root)
        if path.is_symlink():
            out.append(f"{rel} is a symlink; init writes only regular files inside the repository")
            continue
        if path.exists() and not path.is_file():
            out.append(f"{rel} exists and is not a regular file")
            continue
        if path.exists() and not os.access(path, os.W_OK):
            out.append(f"{rel} is read-only; init does not replace a file marked read-only")
            continue
        nearest = True  # the deepest directory that exists is where the file or its folders get made
        for parent in rel.parents:  # from the file's own directory up to the repository itself
            at, name = root / parent, ("the repository's top directory" if parent == Path(".") else f"{parent}/")
            if parent != Path(".") and at.is_symlink():
                out.append(f"{parent}/ is a symlink; init writes only inside the repository ({rel})")
                break
            if at.exists() and not at.is_dir():
                out.append(f"{parent} is a file, and {rel} needs it to be a directory")
                break
            if at.is_dir():
                if not os.access(at, (os.W_OK | os.X_OK) if nearest else os.X_OK):
                    out.append(f"{name} is not writable ({rel})")
                    break
                nearest = False
    return sorted(set(out))


class NotCreated(Exception):
    """write_file was asked for a new file and the link that creates it did not answer yes.
    `left` is the temporary file's name if removing it answered with an error other than that
    it was already gone, else None."""

    left: str | None = None


class Taken(NotCreated):
    """The link answered that the name is taken. What is there is kept."""


class NotLinked(NotCreated):
    """The link answered with any other error. The message is that error."""


def write_file(path: Path, content: bytes, executable: bool, new: bool = False) -> str | None:
    """Whole or not at all: the content goes to a temporary file beside the target, which then
    replaces it, so an interrupted run never leaves a half-written settings file.

    With `new`, the target must not exist, and is never replaced: the finished temporary file
    is linked to the target's name, which the filesystem does in one step and refuses when
    the name is taken (Taken). There is no other way in: any other error from the link is
    NotLinked. The link's answer is taken as given: nothing looks at the name before the link
    or after it. link(2) can answer with an error for a link it made (its BUGS section), so
    NotLinked does not mean the file is not there, and no caller says it does.

    The answer is settled before the temporary file is removed, and a removal that answers
    with an error does not change it: the temporary name is returned (written) or carried by
    the exception as `left`, for the caller to say. When the removal succeeds, or the temporary
    file is already gone, that value is None."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # A file that is replaced keeps its own permissions (a settings file kept private stays
    # private); a new one gets what the caller's umask allows, as any created file would. The
    # hook is executable for its owner, and for whoever else may already read it.
    umask = os.umask(0)
    os.umask(umask)
    mode = (path.stat().st_mode & 0o777) if not new and path.is_file() else 0o666 & ~umask
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
    failed: NotCreated | None = None
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
        os.chmod(tmp, mode | 0o100 | ((mode & 0o044) >> 2) if executable else mode)
        if new:
            try:
                os.link(tmp, path)
            except FileExistsError:
                failed = Taken(str(path))
            except OSError as exc:
                failed = NotLinked(str(exc))
        else:
            os.replace(tmp, path)
            return None
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    left = None
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    except OSError:
        left = tmp
    if failed:
        failed.left = left
        raise failed
    return left


def say_left(folder: Path, left: str | None) -> None:
    if left:
        print(f"correct init: removing this run's temporary file {folder / Path(left).name} answered with an "
              "error.", file=sys.stderr, flush=True)


def replay(root: Path, wrote: bool, registry: Path | None = None) -> int:
    """Run the runner and say what its status means. With `registry`, the runner is told which
    file to replay; without, it finds the repository's registry itself."""
    if registry:
        print(f"\ncorrect init: replaying the registry at {registry}\n")
    else:
        print("\ncorrect init: replaying the registry (correct.py check)\n")
    status = run_tool("rules_check.py", root, ["--registry", str(registry)] if registry else [])
    if status == 0 and wrote:
        print("\ncorrect init: done. The starter rule is installed and its proofs and controls replay.\n"
              "  - Commit the new files on a branch. In CI run this skill's correct.py with:\n"
              "      check --ci --base origin/main\n"
              "  - The starter row is replayed, not yet certified on the real harness: replace its\n"
              "    `canary: {none, ticket}` ticket with one of yours, or write canary cases and run\n"
              "    `correct.py canary run`.")
    # What follows is about a replay that exits 1. A runner that could not run (exit 2) has said
    # why itself, and init adds nothing to it. Neither line names a repair: what did not hold
    # is in the replay's output, and init does not know its cause.
    elif status == 1 and wrote:
        print(f"\ncorrect init: the files are written, and the replay exits {status}; its output is above.",
              file=sys.stderr)
    elif status == 1:
        print(f"\ncorrect init: the replay exits {status}; its output is above. init does not change a "
              "registry that is there, so it does not repair one either.", file=sys.stderr)
    return status


def on_registry(root: Path, registry: Path, data: dict, packs: list[tuple[Path, dict]],
                named: bool = False) -> int:
    """init on a registry that is there, which the caller has read (what it holds): compare it
    with the packs, replay it, write none of the files init manages. With packs, or after a
    collision, the runner is told this file's name; otherwise it finds the repository's registry
    itself, as `check` does. The comparison and the replay are two reads of the file: a change
    made to it in between can make them disagree, and init does not look for one; a named pipe
    put there in between makes the runner wait for a writer, as `check` does on such a path."""
    whole = True
    if packs:
        lines, whole = pack_report(registry, data, packs)
        print("\n".join(lines))
    status = replay(root, wrote=False, registry=registry if named or packs else None)
    # A replay that passes with a pack row absent is not the state the caller asked for.
    return PACK_NOT_WHOLE if status == 0 and not whole else status


def registry_file(root: Path) -> tuple[Path, os.stat_result | None]:
    """governance_file's answer for the registry, except that a governance folder that cannot be
    looked into is refused: Path.exists() answers False for it on some Pythons, and the registry
    of the next folder would be answered for."""
    for d in DIRS:
        candidate = root / d / "rules.yaml"
        try:
            found = candidate.stat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as exc:
            raise Refused(f"the repository's registry could not be looked for ({exc})") from exc
        return candidate, found
    return root / DIRS[-1] / "rules.yaml", None


def status(root: Path, args: list[str]) -> int:
    """What the repository's registry holds, read and not replayed: no hook is started and
    nothing is written in the repository. Exit 0 when it holds all of every pack named, 3 when it lacks part of
    one, 2 when there is no registry this copy can read."""
    pack_files, args = take_packs(args)
    if args:
        raise Refused(f"status does not take {' '.join(args)}")
    need_yaml()
    packs = [(path, load_pack(path)) for path in map(pack_path, pack_files)]
    packs_agree(packs)
    registry, found = registry_file(root)
    if found is None:
        raise Refused(f"there is no registry at {registry}; run init first")
    if not stat.S_ISREG(found.st_mode):
        # A folder, a pipe, a device: reading one would fail, or wait for a writer forever.
        raise Refused(f"{registry} is not a file; a registry is one")
    data = replayable(registry)
    lines, whole = pack_report(registry, data, packs)
    print(f"correct status: {registry.relative_to(root)} is a registry of version {data['version']} with "
          f"{len(data['rules'])} row(s). Not replayed: correct.py check replays it.")
    if lines:
        print("\n".join(lines))
    return 0 if whole else PACK_NOT_WHOLE


def init(root: Path, args: list[str]) -> int:
    pack_files, args = take_packs(args)
    unknown = [a for a in args if a not in ("--dry-run", "--force")]
    if unknown:
        raise Refused(f"init does not take {' '.join(unknown)}")
    dry, force = "--dry-run" in args, "--force" in args
    if git_toplevel(root) != root:
        raise Refused(f"{root} is not the top of a git checkout; run init at the repository root")
    need_yaml()  # also on a dry run: it reports what the real run would do, and that run would stop here
    # Read before anything else: a file that is not a pack is refused whether or not a registry exists.
    packs = [(path, load_pack(path)) for path in map(pack_path, pack_files)]
    packs_agree(packs)
    # With packs init says whether the registry holds them, so it looks as status does: a
    # governance folder it cannot look into is refused, not passed over for the other one.
    if packs:
        # The one look decides: a folder whose permissions change after it is not looked at again.
        registry, found = registry_file(root)
        there, a_file = found is not None, found is not None and stat.S_ISREG(found.st_mode)
    else:
        registry = governance_file(root, "rules.yaml")
        there, a_file = registry.exists(), registry.is_file()
    if there and not a_file:
        raise Refused(f"{registry.relative_to(root)} exists and is not a regular file; nothing written")
    if there:
        # Set up already. Nothing is written, and the answer is still the replay's: a registry
        # that exists and does not hold is not a success. That is true of a dry run too: with
        # nothing to write, the dry run and the real run are the same run.
        print(f"correct init: {registry.relative_to(root)} exists, so this repository already has a "
              "registry. Nothing written."
              + (" A pack is added only to a registry init writes, so --pack changes nothing here."
                 if packs else ""))
        # Read first: a registry this skill does not read is compared with no pack.
        return on_registry(root, registry, replayable(registry), packs)

    try:
        writes, kept, conflicts = plan(root, packs)
        stops = blocked(root, writes)
    except OSError as exc:
        raise Refused(f"could not read the repository's current state ({exc}); nothing written") from exc
    if stops:
        raise Refused("nothing written. " + "; ".join(stops))
    if conflicts and not force:
        for line in conflicts:
            print(f"correct init: {line}", file=sys.stderr)
        print("correct init: nothing written. Move those files aside, or pass --force to replace them "
              "with the skill's copies.", file=sys.stderr)
        return 2
    for path, _content, _exe in writes:
        print(f"  {'would write' if dry else 'write'}  {path.relative_to(root)}")
    for path, pack in packs:
        print(f"  pack   {pack['pack']}: {len(pack['rules'])} row(s) from {path}")
    for line in kept:
        print(f"  keep   {line}")
    if dry:
        print("correct init: dry run, nothing written.")
        return 0
    done: list[str] = []
    # The registry this run writes is the plan's last write. Its path is the plan's, not the
    # one looked at above: the look says where a registry would be FOUND, and with an empty
    # new-style folder that is the old folder, while the plan writes into the new one.
    target = writes[-1][0]
    for path, content, executable in writes:
        if path == target:
            # The registry is written last: the hook and its settings entry are in place now,
            # whatever happens to the registry's write or to a replay.
            hook_notice()
        try:
            # The registry is created, never replaced. It was not there when this run looked;
            # if another init has published one since, that one stands, whatever is in it.
            left = write_file(path, content, executable, new=path == target)
        except NotCreated as why:
            say_left(target.parent.relative_to(root), why.left)
            name, before = target.relative_to(root), f"Written before it: {', '.join(done) or 'nothing'}."
            if isinstance(why, NotLinked):
                raise Refused(f"the link that creates {name} answered with an error ({why}). A registry may "
                              f"be at that name all the same: this run did not look. {before} The starter "
                              "hook and its settings entry are in place.") from why
            print(f"correct init: the link that creates {name} answered that the name is taken. What is "
                  f"there is kept. {before}", flush=True)
            try:
                a_file = stat.S_ISREG(os.stat(target).st_mode)
            except FileNotFoundError:  # a link to nothing
                a_file = False
            except OSError as unreadable:
                raise Refused(f"what is at {name} could not be read ({unreadable}).") from why
            if not a_file:
                raise Refused(f"there is no regular file at {name}.") from why
            # This file, at this name, from here on: read here, and the runner is told its name
            # (another governance folder may hold a registry too).
            return on_registry(root, target, replayable(target), packs, named=True)
        except OSError as exc:
            raise Refused(f"could not write {path.relative_to(root)} ({exc}). Written before it: "
                          f"{', '.join(done) or 'nothing'}. The registry is written last and was not "
                          "written, so the repository is not set up; fix the cause and run init again."
                          ) from exc
        done.append(str(path.relative_to(root)))
        say_left(path.parent.relative_to(root), left)
    # With packs the runner is told the file init wrote: a registry another process puts in the
    # other governance folder meanwhile would otherwise be replayed in its place.
    return replay(root, wrote=True, registry=target if packs else None)


def hook_notice() -> None:
    """Said once the starter hook and its settings entry are in place, before the registry is
    written and so before any replay (run_tool flushes what was printed before it starts the
    runner): a caller that stops a slow replay, or an init whose registry cannot be written,
    has already been told. It says what init did, not what the harness will do: settings can
    keep the harness from running the hook (disableAllHooks), and a replay is what finds that."""
    print("correct init: the starter rule's hook is in place and registered in this repository's settings. "
          "Where the harness runs it, an edit on main or master in this repository is refused (files git "
          "ignores aside); work on a "
          "branch. A replay of the registry checks the registration.", flush=True)


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0 if argv else 2
    command, rest = argv[0], argv[1:]
    if command not in ("init", "check", "canary", "status"):
        print(f"correct: unknown command {command!r}; it takes init, check, canary or status", file=sys.stderr)
        return 2
    try:
        # The arguments are read once. --root and its value come out first, and only what is left
        # is searched for --help: a --root whose directory is missing takes the next word as its
        # value with or without --help, and is refused as not a directory. (Round 3 looked for
        # --help first and parsed --root second; `check --root --help` then ran the checker on
        # the current directory.)
        named, rest = split_root(rest)
        if named == "":
            raise Refused("--root needs a directory, and got an empty value")
        tool = "rules_check.py" if command == "check" else "rules_canary.py"
        if "-h" in rest or "--help" in rest:
            if command in ("init", "status"):
                print(__doc__)
                return 0
            need_yaml()  # the tools import it before they parse their arguments
            # No repository has been resolved here, so the tool is handed --help and nothing
            # else of the caller's: whatever was typed beside it, the tool can only print.
            return run_tool(tool, Path.cwd(), ["run", "--help"] if tool == "rules_canary.py" and "run" in rest
                            else ["--help"])
        root = resolve_root(named)
        if command == "init":
            return init(root, rest)
        if command == "status":
            return status(root, rest)
        need_yaml()
        need_registry(root, rest, flag=command == "check")
        return run_tool(tool, root, rest)
    except Refused as exc:
        print(f"correct {command}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
