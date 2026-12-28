"""Plan greenfield controls and expose an explicit, create-only sandbox adapter."""

from contextlib import ExitStack
from hashlib import sha256
from html import escape
from itertools import islice
import os
import stat
from pathlib import Path

from contracts import (SANDBOX, decode, digest, envelope, fields, plan_revision, raw,
                       require, text, token, validate)
from inventory import LIMIT, _directory, _git_head, _read, collect
from planning import BOOK


PROFILES = {
    "prototype": ("Reproduce one hypothesis and a counterexample.", "Keep the experiment replaceable."),
    "library": ("Import from a clean client.", "Protect exported types and compatibility."),
    "cli": ("Invoke the installed command and inspect output and exit status.", "Own the command interface."),
    "web": ("Complete a browser journey and an adjacent path.", "Separate client and server responsibilities."),
    "service": ("Send a real request and a rejected one.", "Own API validation and persisted effects."),
    "distributed": ("Replay a duplicate message after interruption.", "Identify idempotency keys and message owners."),
    "monorepo": ("Check a reverse dependent after changing a package.", "Own the shared graph and lockfile."),
    "workspace": ("Exercise a separately versioned consumer.", "Pin the revision set and cross-root owners."),
}
SHARED = {"distributed", "monorepo", "workspace"}
TEMPLATES = Path(__file__).resolve().parents[1] / "templates" / "bootstrap"
METADATA = {"README", "README.md", "README.rst", "LICENSE", "LICENSE.md", "LICENSE.txt",
            ".gitignore", ".gitattributes", ".editorconfig"}
FLAGS = ("github", "parallel", "no_release", "bstack")
INTENT = ("profile", "owner", "consumer", "outcome")

# Keep the existing strategy IDs. First actions and their activation conditions
# concern initialization. They are never written back as measured findings.
START = {
    "01": ("Name one observable outcome and its consumer.", "Before the first feature."),
    "02": ("Record a reproduction and a route to appeal triage.", "When outside requests arrive."),
    "03": ("Reserve shared contracts and check disjoint writers.", "Before overlapping work."),
    "04": ("Identify the owner of each mutation and one reverse dependent.", "Before sharing an interface."),
    "05": ("Replace the two failing tests with real consumer checks.", "Before claiming a working feature."),
    "06": ("Review the exact candidate with a counterexample.", "Before integrating another writer's work."),
    "07": ("Isolate cancellation per change and avoid cancelling publication.", "When hosted checks begin."),
    "08": ("Compare checkout, event and landed revisions.", "Before trusting a hosted integration result."),
    "09": ("Reproduce the command in a clean isolated environment.", "Before accepting the first check."),
    "10": ("Rehearse immutable promotion and rollback.", "Before external distribution."),
    "11": ("Join a consumer observation to its revision.", "Before exposing a service to users."),
    "12": ("Keep capacity fixed and record retained outcomes and supervision.", "Before changing concurrency."),
}


def controls(intent):
    profile = intent["profile"]
    required = {"01", "05", "09"}
    if profile != "prototype":
        required.add("04")
    if intent["parallel"] or profile in SHARED:
        required.update(("03", "06"))
    if intent["github"]:
        required.update(("07", "08"))
    if profile in {"service", "distributed", "web"}:
        required.add("11")

    def entry(code):
        action, trigger = START[code]
        if code == "10" and intent["no_release"]:
            state = "inapplicable"
        elif code in required:
            state = "required"
        elif code in {"02", "04", "06"}:
            state = "advisory"
        else:
            state = "dormant"
        recipe = BOOK[code]
        return dict(state=state, first=action, trigger=trigger, strategy=recipe["strategy"],
                    acceptance=recipe["acceptance"], undo=recipe["undo"], retire=recipe["retire"])

    return {code: entry(code) for code in sorted(BOOK)}


def render(intent):
    def template(name):
        return (TEMPLATES / (name + ".txt")).read_text(encoding="utf-8")

    def prose(value):
        return escape(value).replace("|", "&#124;").replace("`", "&#96;")

    exercise, boundary = PROFILES[intent["profile"]]
    checklist = "\n".join("- [ ] " + entry["first"] for entry in controls(intent).values()
                          if entry["state"] == "required")
    # Only approved single-line prose enters Markdown. Never interpolate it into code or CI.
    architecture = f"""# First consumer contract

| Decision | Scope |
|---|---|
| Owner | {intent['owner']} |
| Profile | {intent['profile']} |
| Consumer | {prose(intent['consumer'])} |
| Expected outcome | {prose(intent['outcome'])} |

{boundary} {exercise}

## Open checks

{checklist}

## First verification

Run `python3 -I -B scripts/verify.py` from the project root with Python 3.10+
in a clean sandbox. Replace both deliberate failures in
`tests/test_acceptance.py` with assertions against the supported entry point.
Show that a realistic defect fails and a nearby legitimate input succeeds.
Pin the reviewed candidate before integrating.

## First delivery

Record the affected contract, revision, recovery path, measured supervision
and observed consumer result. Keep pending outcomes unknown. Revisit controls
when writers, consumers or release destinations change.
"""
    files = {"ARCHITECTURE.md": architecture,
             "scripts/verify.py": template("verify.py"),
             "tests/test_acceptance.py": template("acceptance.py")}
    if not intent["bstack"]:
        files["AGENTS.md"] = template("agents.md")
    if intent["github"]:
        files[".github/workflows/verify.yml"] = template("ci.yml")
    return dict(sorted(files.items()))


def fingerprint(data):
    return sha256(data).hexdigest()


def inspect(root, fd, expected):
    """Bounded allowlist, including names the ordinary evidence sampler skips."""
    metadata, seen = {}, {}
    count = 0

    def visit(parent, prefix):
        nonlocal count
        with os.scandir(parent) as it:
            entries = list(islice(it, 65))
        count += len(entries)
        if count > 64:
            return False
        for entry in entries:
            name = entry.name
            path = prefix + name
            if entry.is_symlink():
                return False
            if path == ".git" and entry.is_dir(follow_symlinks=False):
                with _directory(name, parent) as git:
                    metadata[path] = fingerprint(_read(git, "HEAD"))
            elif path in METADATA or path in expected:
                info = entry.stat(follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:
                    return False
                group = metadata if path in METADATA else seen
                group[path] = fingerprint(_read(parent, name))
            elif any(p.startswith(path + "/") for p in expected):
                if not entry.is_dir(follow_symlinks=False):
                    return False
                before = len(seen)
                with _directory(name, parent) as child:
                    if not visit(child, path + "/") or before == len(seen):
                        return False
            else:
                return False
        return True

    if not visit(fd, "") or (seen and seen != expected):
        return "existing", None
    info = os.fstat(fd)
    binding = digest([str(root), info.st_dev, info.st_ino, metadata, _git_head(fd)])
    return ("initialized" if seen else "fresh"), binding


def build_manifest(repo, files, identity):
    task = "ae-bootstrap-" + identity[:16]
    plan = envelope("manifest", task=task, finding="new-project", strategy="first-consumer",
                    target={k: repo[k] for k in ("repo", "base", "policy")}, scope=list(files),
                    objective="Reproduce the starter checks with failing, working and mutated consumers.",
                    effects=SANDBOX, forbidden=["weaken-protections", "publish"],
                    requires=["confirmed-new-project", "approved-scope", "independent-contract"],
                    evidence=["bootstrap:" + identity, "snapshot:" + repo["fingerprint"]],
                    claims=["starter-red", "consumer-replay", "neighbor-preserved", "mutant-refused"],
                    contract="contract:" + task, budget={"attempts": 3, "seconds": 900},
                    undo="Discard the isolated starter or recover only unchanged files created by this operation.",
                    follow_up="Reassess, implement the first real consumer path separately and verify retention.")
    plan["manifest_revision"] = plan_revision(plan)
    return validate(plan)


def propose(root, fd, intent):
    fields(intent, " ".join(INTENT + FLAGS))
    require(all(type(intent[f]) is bool for f in FLAGS), "expected boolean profile options")
    missing = [key for key in INTENT if intent[key] is None]
    for key in INTENT:
        value = intent[key]
        if value is not None:
            require(text(value) and len(value) <= 240, "expected a short single-line " + key)
    require(intent["profile"] is None or intent["profile"] in PROFILES, "unknown profile")
    require(intent["owner"] is None or token(intent["owner"]), "invalid owner")
    files = {} if missing else render(intent)
    hashes = {path: fingerprint(data.encode()) for path, data in files.items()}
    state, binding = inspect(root, fd, hashes)
    if state == "existing":
        return envelope("bootstrap", decision="assess-existing", next="Preserve all paths and run assess.")
    if missing:
        return envelope("bootstrap", decision="needs-intent", missing=missing, profiles=sorted(PROFILES))
    if state == "initialized":
        return envelope("bootstrap", decision="initialized", hashes=hashes, next="Run assess and verify behavior.")
    repo = collect(root)
    require(os.path.samestat(os.fstat(fd), root.stat(follow_symlinks=False)), "root changed")
    require(inspect(root, fd, hashes) == (state, binding), "inputs changed during discovery")
    choices = controls(intent)
    identity = digest([binding, intent, choices, hashes, repo["fingerprint"]])
    return envelope("bootstrap", decision="propose", intent=intent, binding=binding,
                    baseline=dict(first_outcome=None, supervision_seconds=None, retained=None,
                                  concurrency="hold"),
                    capabilities=choices, files=files, hashes=hashes,
                    manifest=build_manifest(repo, files, identity),
                    governance="bstack" if intent["bstack"] else "local",
                    handoff=("Reserve agent instructions for bstack. Review its bootstrap separately."
                             if intent["bstack"] else "Keep instructions local."),
                    verify=["python3", "-I", "-B", "scripts/verify.py"],
                    next="Review the files and reserve an isolated edit. Expect two failing tests.")


def physical(root):
    require(root.is_absolute() and root != Path("/") and os.path.realpath(root, strict=True) == str(root),
            "use an absolute physical project directory below the filesystem root")
    return _directory(root)


def bootstrap(root, intent):
    with physical(root) as fd:
        return propose(root, fd, intent)


def scaffold(root, source, pin):
    """Trusted host adapter. Never take paths, commands or file contents from the packet."""
    data = raw(source)
    require(fingerprint(data) == pin, "missing or mismatched reviewed bootstrap pin")
    packet = decode(data)
    require(packet.get("decision") == "propose", "expected a fresh project proposal")
    with physical(root) as fd:
        plan = propose(root, fd, packet["intent"])
        require(plan == packet and plan["decision"] == "propose", "stale or modified bootstrap proposal")
        with ExitStack() as stack:
            directories = {(): fd}
            for path, content in plan["files"].items():
                parts = Path(path).parts
                for i, name in enumerate(parts[:-1], 1):
                    if parts[:i] not in directories:
                        parent = directories[parts[:i-1]]
                        os.mkdir(name, 0o755, dir_fd=parent)
                        directories[parts[:i]] = stack.enter_context(_directory(name, parent))
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                out = os.open(parts[-1], flags, 0o644, dir_fd=directories[parts[:-1]])
                with os.fdopen(out, "wb") as stream:
                    stream.write(content.encode())
        require(inspect(root, fd, plan["hashes"]) == ("initialized", plan["binding"])
                and os.path.samestat(os.fstat(fd), root.stat(follow_symlinks=False)), "reconcile changed root")
    return envelope("scaffold", created=plan["hashes"], task=plan["manifest"]["task"],
                    next="Check both initial failures in isolation, then reassess.")
