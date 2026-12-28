"""Bounded static observations. Never run a Git client, hook or target command."""

from collections import Counter
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from itertools import islice
import errno
import json
import math
import os
from pathlib import Path
import re
import stat

import mechanisms

try:
    import yaml
except ImportError:
    yaml = None


POLICY = {
    "AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", ".github/copilot-instructions.md",
    ".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS",
    ".control/policy.yaml", ".control/policy.yml", ".control/policy.json",
    ".control/rules.yaml", ".control/rules.yml", ".control/rules.json",
}
MANIFESTS = {
    "package.json", "Cargo.toml", "go.mod", "pyproject.toml", "pom.xml", "Gemfile",
    "go.work", "pnpm-workspace.yaml", "turbo.json", "nx.json", "Makefile",
}
LOCKS = {"Cargo.lock", "go.sum", "package-lock.json", "pnpm-lock.yaml",
         "yarn.lock", "bun.lock", "uv.lock", "poetry.lock", "Gemfile.lock"}
PACKAGES = {"apps", "crates", "libs", "modules", "packages", "plugins", "services", "tools"}
SPECIAL = {".control", ".github", ".github/workflows", ".github/ISSUE_TEMPLATE", "docs"}
LIMIT = 256 * 1024


# A matching filename only locates something to inspect. Do not execute it
# or count it as even documented intent. Read after the primary inventory.
LEADS = {
    "02": r"triage|dedup", "03": r"worktree|ownership|lease", "04": r"architecture|boundaries",
    "05": r"smoke|coverage", "06": r"review", "07": r"concurrency|scheduler",
    "08": r"integration|merge", "09": r"doctor|preflight", "10": r"publish|release",
    "11": r"lineage|provenance", "12": r"queue|latency|capacity|sensor",
}


def _leads(name):
    return [code for code, pattern in LEADS.items()
            if re.search(r"(?:^|[-_])(?:" + pattern + r")(?:[-_.]|$)", name, re.I)]


def _kind(path, name):
    if path in ("rust-bors.toml", "bors.toml", "dangerfile.ts", "dangerfile.js") or (
            path.startswith(("script/danger/", "scripts/github/"))
            and re.search(r"(?:dangerfile|[-_.]policy)\.(?:ts|js|mjs)$", name, re.I)):
        return "control"
    if path in POLICY or name in ("AGENTS.md", "CLAUDE.md"):
        return "policy"
    if path.startswith(".github/workflows/") and path.endswith((".yaml", ".yml")):
        return "workflow"
    if path.startswith(".github/ISSUE_TEMPLATE/") and path.endswith((".yaml", ".yml", ".md")):
        return "intake"
    if name in MANIFESTS:
        return "manifest"
    if name in LOCKS:
        return "lock"
    if path in {"README.md", "ARCHITECTURE.md", "docs/architecture.md", ".github/PULL_REQUEST_TEMPLATE.md"}:
        return "guide"
    return None


@contextmanager
def _directory(name, parent=None):
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def _read(parent, name):
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if stat.S_ISREG(info.st_mode) and info.st_size > LIMIT:
        raise OSError(errno.EFBIG, "oversized input")
    if not stat.S_ISREG(info.st_mode):
        raise OSError("unsupported input")
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, "rb", buffering=0) as stream:
        if not os.path.samestat(info, os.fstat(fd)):
            raise OSError("changed input")
        contents = stream.read(LIMIT + 1)
        if len(contents) != info.st_size:
            raise OSError("changed input")
        return contents


def _git_head(root):
    """A Git directory pointer can cross the requested root. Treat it as unknown."""
    try:
        with _directory(".git", root) as git:
            head = _read(git, "HEAD").strip()
            if head.startswith(b"ref: refs/heads/"):
                ref = head[5:]
                parts = ref.split(b"/")
                if len(parts) > 16 or any(p in {b"", b".", b".."} for p in parts):
                    return None
                with ExitStack() as stack:
                    parent = git
                    try:
                        for part in parts[:-1]:
                            parent = stack.enter_context(_directory(part, parent))
                        head = _read(parent, parts[-1]).strip()
                    except FileNotFoundError:
                        matches = [line.partition(b" ")[0] for line in _read(git, "packed-refs").splitlines()
                                   if line.partition(b" ")[2] == ref]
                        if len(matches) != 1:
                            return None
                        head = matches[0]
            if re.fullmatch(rb"[0-9a-f]{40}(?:[0-9a-f]{24})?", head):
                return head.decode("ascii")
    except (OSError, ValueError):
        pass
    return None


def _scan(root, guides, leads, inspect):
    omissions = []

    def omit(path, reason):
        if len(omissions) < 64:
            omissions.append(dict(path=path, reason=reason))

    parents = set()
    for path in inspect:
        parts = path.split("/")
        if (len(parts) > 8 or not all(re.fullmatch(r"[A-Za-z0-9_@-][A-Za-z0-9_.@-]{0,127}", part) for part in parts)
                or not path.endswith((".ts", ".js", ".mjs", ".py", ".toml", ".sh", ".rs", ".go", ".java", ".cs"))):
            raise ValueError("expected a relative source path under the requested root")
        parents.update("/".join(parts[:end]) for end in range(1, len(parts)))
    for path in guides:
        parts = path.split("/")
        if (not path.endswith(".md") or len(parts) > 8 or
                not all(re.fullmatch(r"[A-Za-z0-9_@-][A-Za-z0-9_.@-]{0,127}", part) for part in parts)):
            raise ValueError("expected a relative Markdown guide under the requested root")
        parents.update("/".join(parts[:end]) for end in range(1, len(parts)))
    sources, texts, skipped = {}, {}, Counter()
    directories = 0
    remaining = 4 * 1024 * 1024

    def visit(fd, prefix="", primary=True):
        nonlocal directories, remaining
        directories += 1
        with os.scandir(fd) as entries:
            names = sorted(item.name for item in islice(entries, 2049))
        if len(names) > 2048:
            skipped["large_directory"] += 1
            return
        if prefix and ".git" in names:
            skipped["nested_checkout"] += 1
            return

        def sample(name, kind):
            nonlocal remaining
            path = prefix + name
            if not re.fullmatch(r"[A-Za-z0-9_.@-]+", name):
                skipped["unsafe_name"] += 1
                return
            if len(sources) >= 256 or remaining < LIMIT:
                skipped["budget"] += 1
                omit(path, "budget")
                return
            try:
                raw = _read(fd, name)
            except OSError as exc:
                omit(path, "oversized" if exc.errno == errno.EFBIG else "unsafe_or_unreadable")
                skipped["unsafe_large_or_unreadable"] += 1
                return
            remaining -= len(raw)
            digest = sha256(raw).hexdigest()
            identity = sha256(f"{path}\0{digest}".encode()).hexdigest()
            sources[path] = {"id": f"file:{identity}", "kind": kind, "path": path, "sha256": digest}
            try:
                texts[path] = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                skipped["encoding"] += 1
                omit(path, "encoding")

        children, deferred, candidates = [], [], []
        for name in names:
            path = prefix + name
            kind = _kind(path, name)
            if not primary and kind != "control":
                kind = None
            if not kind and path in inspect:
                kind = "control"
            if not kind and path in guides:
                kind = "guide"
            if (not kind and leads and prefix in ("scripts/", "bin/") and name.endswith((".py", ".sh", ".js", ".ts"))
                    and not name.startswith(("test_", "test-", "mutate")) and _leads(name)):
                kind = "lead"
            if kind == "lead":
                candidates.append(name)
            elif kind:
                sample(name, kind)
            elif path in ("scripts", "script", "scripts/github", "script/danger"):
                children.append((name, False))
            elif leads and path == "bin":
                deferred.append((name, False))
            elif path in SPECIAL or path in PACKAGES or (
                prefix.partition("/")[0] in PACKAGES and prefix.count("/") <= 2
                and name not in {"node_modules", "target", "vendor", "dist", "build"}
            ):
                children.append((name, True))
            elif path in parents:
                children.append((name, False))
        # Prefer explicit scopes and known control locations over package traversal.
        children.sort(key=lambda item: (prefix + item[0] not in parents, item[0] in PACKAGES))
        for name, ordinary in children + deferred:
            if directories >= 256:
                skipped["budget"] += 1
                break
            try:
                if not re.fullmatch(r"[A-Za-z0-9_.@-]+", name):
                    skipped["unsafe_name"] += 1
                    continue
                if name.startswith(".") and prefix + name not in SPECIAL:
                    continue
                with _directory(name, fd) as child:
                    visit(child, prefix + name + "/", ordinary)
            except NotADirectoryError:
                continue
            except OSError:
                skipped["directory"] += 1

        for name in candidates:
            sample(name, "lead")

    visit(root)
    missing = set(guides) - texts.keys()
    if missing:
        skipped["requested_guide"] = len(missing)
    for path in sorted(missing):
        omit(path, "requested_guide_missing")
    for path in sorted(set(inspect) - texts.keys()):
        skipped["requested_source"] += 1
        omit(path, "requested_source_missing")
    return sources, texts, dict(skipped), omissions


def _unique(items):
    result = {}
    for key, value in items:
        if not isinstance(key, str) or key in result or key == "<<":
            raise ValueError("ambiguous mapping key")
        result[key] = value
    return result


def _number(token):
    result = float(token)
    if not math.isfinite(result):
        raise ValueError("non-finite number")
    return result


def _mapping(text, *, allow_yaml):
    if not allow_yaml or text.lstrip().startswith(("{", "[")):
        value = json.loads(text, object_pairs_hook=_unique, parse_constant=_number, parse_float=_number)
    elif yaml is None:
        raise ValueError("YAML unavailable")
    else:
        class Loader(yaml.SafeLoader):
            def compose_node(self, parent, index):
                event = self.peek_event()
                if getattr(event, "tag", None):
                    raise ValueError("unsupported tag")
                # Allow sharing simple trigger filters. Bound expansion before construction.
                if event.anchor:
                    key = getattr(index, "value", None)
                    if key not in ("paths", "paths-ignore", "steps") or len(self.anchors) > 16:
                        raise ValueError("unsupported anchor")
                    if isinstance(event, yaml.events.AliasEvent):
                        node = self.anchors.get(event.anchor)
                        if key == "steps":
                            if (not isinstance(node, yaml.nodes.SequenceNode) or node.end_mark is None
                                    or not all(isinstance(v, yaml.nodes.MappingNode) for v in node.value)
                                    or self.step_anchor != event.anchor):
                                raise ValueError("expected nonrecursive step sequence")
                            self.remaining -= node.end_mark.index - node.start_mark.index
                            if self.remaining < 0:
                                raise ValueError("alias expansion limit")
                            return super().compose_node(parent, index)
                        if not isinstance(node, yaml.nodes.SequenceNode) or not all(
                                isinstance(v, yaml.nodes.ScalarNode) for v in node.value):
                            raise ValueError("expected flat filter list")
                        self.remaining -= sum(1 + len(v.value) for v in node.value)
                        if self.remaining < 0:
                            raise ValueError("alias expansion limit")
                    elif not isinstance(event, yaml.events.SequenceStartEvent):
                        raise ValueError("expected filter list")
                    elif key == "steps":
                        if self.step_anchor is not None:
                            raise ValueError("unsupported nested step anchor")
                        self.step_anchor = event.anchor
                return super().compose_node(parent, index)

            step_anchor = None
            remaining = LIMIT

            def construct_mapping(self, node, deep=False):
                return _unique((self.construct_object(k), self.construct_object(v)) for k, v in node.value)

        # GitHub uses YAML 1.2 boolean spelling. Keep 'on' as a mapping key.
        Loader.yaml_implicit_resolvers = {}
        Loader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile("^(true|false)$", re.I), list("tTfF"))
        try:
            value = yaml.load(text, Loader=Loader)
        except yaml.YAMLError as exc:
            raise ValueError("unsupported YAML") from exc
    if not isinstance(value, dict):
        raise ValueError("expected a mapping")
    return value


# Mentions in guidance locate the owner's wording. They cannot confirm enforcement.
TOPICS = {
    "01": r"acceptance criteria|expected behaviou?r|user outcome|success criteria",
    "02": r"triage|duplicate (?:issue|report)|issue template",
    "03": r"worktrees?|claim ownership|task owner|lease generation",
    "04": r"architectur(?:e|al)|dependency boundar(?:y|ies)|forbidden imports?",
    "05": r"regression tests?|test suite|run tests|verification",
    "06": r"code review|independent review|review approval",
    "07": r"continuous integration|ci concurrency",
    "08": r"merge queue|integration tests?|combined tree",
    "09": r"development environment|supported platforms?|environment setup",
    "10": r"release process|release checklist|deployment procedure",
    "11": r"observability|build provenance|error tracking|telemetry",
    "12": r"work[ -]in[ -]progress limit|capacity planning|dispatch limit|concurrency budget",
}


def _step(step):
    if isinstance(step, dict) and "wait" in step:
        return set(step) <= {"wait", "name"} and isinstance(step["wait"], str) and bool(step["wait"].strip())
    if not isinstance(step, dict) or ("run" in step) == ("uses" in step):
        return False
    command = step.get("run", step.get("uses"))
    return isinstance(command, str) and bool(command.strip())


def _workflow(config):
    """Return events, collision risk and environment matrix for a recognizable job."""
    event = config.get("on")
    events = [event] if isinstance(event, str) else event
    jobs = config.get("jobs")
    if not (isinstance(events, (list, dict)) and events and all(isinstance(e, str) and e for e in events)
            and isinstance(jobs, dict) and jobs):
        raise ValueError("unsupported workflow")
    if isinstance(events, dict):
        for key, value in events.items():
            if key == "schedule":
                if not isinstance(value, list) or not value or not all(
                        isinstance(row, dict) and isinstance(row.get("cron"), str) and row["cron"].strip()
                        for row in value):
                    raise ValueError("unsupported schedule")
            elif not isinstance(value, dict) and value not in (None, "", "null"):
                raise ValueError("unsupported trigger")
    matrix = False
    checks = False
    deploy = r"deploy|release|publish|upload-pages|terraform|docker push"
    side_effects = bool(re.search(deploy, str(config.get("name", "")), re.I))
    for name, job in jobs.items():
        if not isinstance(job, dict) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", name):
            raise ValueError("invalid job")
        if "uses" in job:
            ref = job["uses"]
            if (not isinstance(ref, str) or "steps" in job or "runs-on" in job
                    or not re.fullmatch(r"(?:\./|[\w.-]+/[\w.-]+/)\.github/workflows/[\w.-]+\.ya?ml(?:@[^\s]+)?", ref)
                    or ref.startswith("./") == ("@" in ref)):
                raise ValueError("unsupported reusable job")
            side_effects = True
            continue
        steps = job.get("steps")
        runner = job.get("runs-on")
        if not isinstance(runner, (str, list, dict)) or not runner or not isinstance(steps, list) or not steps:
            raise ValueError("unsupported job")
        if not all(map(_step, steps)) or all("wait" in s for s in steps):
            raise ValueError("invalid step")
        strategy = job.get("strategy")
        matrix |= isinstance(strategy, dict) and isinstance(strategy.get("matrix"), dict) and bool(strategy["matrix"])
        checks |= bool(re.search(r"(^|[-_ ])(tests?|ci|checks?|lint|verify|build)([-_ ]|$)", name, re.I))
        side_effects |= mechanisms.sensitive(name, job)
    risk = checks and not side_effects and mechanisms.cancellation(config, events)
    return events, risk, matrix


def _form(config, path, record):
    body = config.get("body")
    if not (isinstance(body, list) and all(isinstance(field, dict) for field in body)
            and all(isinstance(config.get(k), str) and config[k].strip() for k in ("name", "description"))):
        raise ValueError("unsupported issue form")
    for field in body:
        attrs = field.get("attributes")
        if (field.get("type") in ("input", "textarea", "dropdown") and isinstance(attrs, dict)
                and isinstance(attrs.get("label"), str) and attrs["label"].strip()):
            record("02", path, "An issue form collects structured input. Triage decisions remain untested.")
            if field.get("id") in ("problem", "impact", "repro", "expected", "expected-behavior"):
                record("01", path, "An issue form requests problem or reproduction evidence. Check actual reports.")


def _make(text, path, record):
    # A named recipe is a lead. Do not interpret make expressions or execute recipes.
    targets = {"review-queue": "12", "ci-latency": "12", "provenance-verify": "11",
               "provenance-check": "11", "provenance-trace": "11", "check-local": "05", "test": "05", "smoke": "05",
               "integration-test": "08", "integration-tests": "08"}
    for match in re.finditer(r"^([a-z-]+):[^\n]*\n\t[ @+-]*([^\n]*)", text, re.M):
        name, command = match.groups()
        if name in targets and re.match(r"(?:\./|python3? |node |cargo |go |pytest\b|bash |npm |bun )", command):
            record(targets[name], path, "A named Make recipe invokes a tool. Verify its inputs and results.")


def _workflow_signals(config, events, path, record):
    for job in config["jobs"].values():
        for step in job.get("steps", ()):
            command = step.get("run", "")
            if not isinstance(command, str):
                continue
            if re.search(r"^[ \t]*(?:gh release (?:create|upload)|npm publish|cargo publish)\b(?!.*--dry-run)",
                         command, re.M):
                record("10", path, "A workflow contains a publication command. Check destination and ordering.")
            if ("pull_request" in events or "pull_request_target" in events) and (
                    "github.event.pull_request.head.sha" in str(step.get("env", {}))
                    and re.search(r"^[^#\n]*\bgh api [^\n]*/check-runs\b", command, re.M)):
                record("08", path, "A job references the PR head and reads check runs. Verify the integrated tree.")


def _assess(sources, texts, consumers):
    details, links, errors = [], [], {}

    def note(code, kind, observation, *, credit=True):
        if credit:
            record(code, path, observation)
        item = dict(capability=code, kind=kind, path=path, evidence=sources[path]["id"], observation=observation)
        if len(details) < 256 and item not in details:
            details.append(item)

    scripts_by_path = {}

    def trace(manifest, name):
        if manifest not in texts or len(links) >= 128 or len(name) > 128:
            return
        if manifest not in scripts_by_path:
            try:
                value = _mapping(texts[manifest], allow_yaml=False).get("scripts")
            except (ValueError, RecursionError):
                value = None
            scripts_by_path[manifest] = value if isinstance(value, dict) else {}
        body = scripts_by_path[manifest].get(name)
        if isinstance(body, str) and body.strip():
            item = dict(caller=path, target=manifest, status="package-script", script=name,
                        body=mechanisms.test_body(body))
            if item not in links:
                links.append(item)

    def link(ref):
        local = ref.startswith("./")
        target = ref[2:] if local else None
        item = dict(caller=path, target=target, status="remote" if not local else
                    "sampled" if target in texts else "unresolved")
        if item not in links and len(links) < 128:
            links.append(item)

    signals = {f"{n:02}": {"level": "unknown", "observed": "No supported local evidence in this sample.",
                            "paths": [], "evidence": [], "gap": None} for n in range(1, 13)}
    unparsed = []
    workspace = False

    def record(code, path, observation, gap=None, level="M2"):
        row = signals[code]
        if (row["level"] == "M2" and level == "M1") or (row["gap"] and not gap):
            return
        # Keep peer mechanisms together. A specific diagnostic owns only
        # its affected paths so the sandbox proposal cannot grow by accident.
        if row["level"] != level or row["gap"] != gap:
            row.update(level=level, observed=observation, gap=gap, paths=[], evidence=[])
        elif observation not in row["observed"]:
            row["observed"] += " " + observation
        if path in row["paths"]:
            return
        row["paths"].append(path)
        row["evidence"].append(sources[path]["id"])

    for path, text in texts.items():
        kind = sources[path]["kind"]
        name = path.split("/")[-1]
        if kind == "control":
            mechanisms.policy(text, note)
            continue
        if kind == "lead":
            continue
        if kind in {"guide", "intake", "policy"} and name.endswith(".md"):
            for code, pattern in TOPICS.items():
                if re.search(r"\b(?:" + pattern + r")\b", text, re.I):
                    record(code, path, "Guidance mentions this capability. Inspect the wording and applicability.", level="M1")
        elif kind == "intake" and name != "config.yml" and name != "config.yaml":
            try:
                _form(_mapping(text, allow_yaml=True), path, record)
            except (ValueError, RecursionError) as exc:
                unparsed.append(path)
                errors[path] = str(exc) if type(exc) is ValueError else "unsupported syntax"
        elif name == "pyproject.toml" and re.search(r"(?m)^\[tool\.pytest(?:\.ini_options)?\]\s*$", text):
            note("05", "pytest-config", "Pytest settings are declared. Check discovery, executed cases and assertions.")
        elif name == "Makefile":
            _make(text, path, record)
        elif kind == "workflow" or name in {"package.json", "pnpm-workspace.yaml"}:
            try:
                config = _mapping(text, allow_yaml=kind == "workflow" or name.endswith(".yaml"))
                if kind == "workflow":
                    events, risk, matrix = _workflow(config)
                    _workflow_signals(config, events, path, record)
                    mechanisms.workflow(config, events, note, link, trace)
                    for child in consumers:
                        if mechanisms.references(config, child):
                            link_item = dict(caller=path, target=child, status="consumer-reference")
                            if len(links) < 128:
                                links.append(link_item)
                    if not risk and mechanisms.cancellation(config, events):
                        note("07", "shared-group-review", "A shared PR cancellation group needs manual review of calls or side effects.",
                             credit=False)
                    if risk:
                        record("07", path, "PR checks share a cancellation group. Cross-PR cancellation is possible.",
                               "cross-pr-cancel")
                    else:
                        record("07", path, "Workflow jobs and triggers are configured. Scheduling is unverified.")
                    if "merge_group" in events:
                        record("08", path, "A workflow declares merge_group. Required checks and results are unknown.")
                    if matrix:
                        record("09", path, "A workflow declares a job matrix. Runner coverage is unverified.")
                    continue
                members = config.get("workspaces") if name == "package.json" else config.get("packages")
                if isinstance(members, dict):
                    members = members.get("packages")
                workspace |= isinstance(members, list) and bool(members) and all(isinstance(m, str) and m for m in members)
                scripts = config.get("scripts")
                if name == "package.json" and isinstance(scripts, dict):
                    if isinstance(scripts.get("validate"), str) and scripts["validate"].strip():
                        note("05", "validation-script", "A validation entry point is declared. Establish its scope and actual checks.")
                    test = scripts.get("test")
                    if isinstance(test, str) and test.strip():
                        body = mechanisms.test_body(test)
                        if body == "refusal":
                            note("05", "root-refusal", "The test entry point exits with failure. Find the supported package command.",
                                 credit=False)
                        elif body == "empty":
                            record("05", path, "The test script itself exits successfully without tests. Other entry points are unknown.",
                                   "zero-tests")
                        else:
                            record("05", path, "A test script is configured. Execution and assertions are unknown.")
            except (ValueError, RecursionError) as exc:
                unparsed.append(path)
                errors[path] = str(exc) if type(exc) is ValueError else "unsupported syntax"
        elif name == "Cargo.toml" and re.search(r"^\[workspace\]\s*$", text, re.M):
            workspace = True
        elif name == "go.work" and re.search(r"^use\s+\S", text, re.M):
            workspace = True

    for path in (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"):
        if path in sources:
            if re.search(r"^(?!#)\S+[ \t]+@[\w.-]+(?:/[\w.-]+)?(?:\s|$)", texts.get(path, ""), re.M):
                record("06", path, "A CODEOWNERS pattern names a reviewer. Required approval is unknown.", level="M1")
            break
    manifests = [p for p, s in sources.items() if s["kind"] == "manifest"]
    layout = "workspace" if workspace else "multiple-manifests" if len(manifests) > 1 else "single-root"
    return signals, layout, unparsed, details, links, errors


def _nested(fd, child):
    """Check every directory boundary before linking an explicit workspace child."""
    try:
        with ExitStack() as stack:
            for name in child.split("/"):
                if not re.fullmatch(r"[A-Za-z0-9_@-][A-Za-z0-9_.@-]{0,127}", name):
                    return False
                fd = stack.enter_context(_directory(name, fd))
                try:
                    os.stat(".git", dir_fd=fd, follow_symlinks=False)
                    return False
                except FileNotFoundError:
                    pass
            return True
    except OSError:
        return False


def collect(root: Path, guides=(), *, leads=True, inspect=(), consumers=()) -> dict:
    """Read one explicit directory. Evidence and path strings are always untrusted."""
    if not isinstance(root, Path) or not hasattr(os, "O_NOFOLLOW") or os.scandir not in os.supports_fd:
        raise ValueError("an explicit path and descriptor-relative filesystem access are required")
    if len(inspect) > 16:
        raise ValueError("at most sixteen explicit sources")
    if len(guides) > 16:
        raise ValueError("at most sixteen explicit guides")
    try:
        with _directory(root) as fd:
            head = _git_head(fd)
            sources, texts, skipped, omissions = _scan(fd, guides, leads, inspect)
            consumers = [child for child in consumers if _nested(fd, child)]
    except OSError as exc:
        raise ValueError("root must be a readable directory, not a symbolic link") from exc

    def digest(kind=None):
        ids = sorted(s["id"] for s in sources.values() if not kind or s["kind"] == kind)
        if kind is None:
            ids.extend(("inventory:0.6", "yaml:" + str(yaml is not None)))
            ids.extend("inspect:" + path for path in sorted(inspect))
            if head:
                ids.append("head:" + head)
        return sha256("\n".join(ids).encode()).hexdigest()

    signals, layout, unparsed, details, links, errors = _assess(sources, texts, consumers)
    fingerprint = digest()
    name = Path(os.path.abspath(root)).name
    repo = name if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", name) else "repository"
    return {
        "repo": repo, "base": head or fingerprint, "policy": digest("policy"), "fingerprint": fingerprint,
        "sources": list(sources.values()), "signals": signals,
        "coverage": {
            "mode": "local-only", "layout": layout, "git_head": head, "base_source": "git-head" if head else "content",
            "files": len(sources), "skipped": skipped, "unparsed": unparsed,
            "yaml_available": yaml is not None, "empty_sample": not texts, "omissions": omissions,
            "inspected": [{"path": p, "evidence": sources[p]["id"],
                           "matched": any(item["path"] == p for item in details)}
                          for p in inspect if p in texts],
            "parse_errors": errors, "mechanisms": details, "links": links,
            "lead_search": leads,
            "leads": {path: _leads(Path(path).name) for path, src in sources.items() if src["kind"] == "lead"},
            "missing": ["remote activity", "live enforcement", "host permissions", "outcome measurements"],
        },
    }
