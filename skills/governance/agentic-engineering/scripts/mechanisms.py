"""Static signatures for investigation. Never evaluate shell, expressions or target code."""

import re


def cancellation(config, events):
    """Recognize just the constant group and the exact predicate for a PR."""
    setting = config.get("concurrency")
    if "pull_request" not in events or not isinstance(setting, dict):
        return False
    cancel = setting.get("cancel-in-progress")
    if cancel is not True and not (isinstance(cancel, str) and re.fullmatch(
            r"\s*\$\{\{\s*github\.event_name\s*==\s*'pull_request'\s*\}\}\s*", cancel)):
        return False
    group = setting.get("group")
    if not isinstance(group, str) or not group.strip():
        return False
    fixed = re.sub(r"\$\{\{\s*github\.(?:workflow|repository|event_name)\s*\}\}", "fixed", group)
    return bool(re.fullmatch(r"[\w ./:-]+", fixed))


def sensitive(name, job):
    """Abstain on environments, opaque calls, and deployment operations."""
    operation = r"(?<![a-z0-9])(?:deploy(?:ment)?|publish|release|terraform)(?![a-z0-9])"
    if "environment" in job or "uses" in job or re.search(operation, name, re.I):
        return True
    for step in job["steps"]:
        action = str(step.get("uses", ""))
        if (re.search(operation + "|upload-pages|build-push-action", action, re.I)
                or re.match(r"\s*(deploy|publish|release)\b", str(step.get("name", "")), re.I)
                or re.search(r"\b(deploy|publish|terraform|docker push)\b", str(step.get("with", {})), re.I)):
            return True
        for line in str(step.get("run", "")).splitlines():
            # A dry-run option in untrusted shell text cannot rule out a publication.
            if not line.lstrip().startswith("#") and re.search(
                    operation + r"|\b(?:docker|git)\s+push\b|\bgh\s+api\b", line, re.I):
                return True
    return False


def test_body(command):
    """A minimal grammar. Exclude interpolation, substitution and additional work."""
    value = command.strip()
    if re.fullmatch(r"""(?:echo[ \t]+(?:"[\w .,!?-]*"|'[\w .,!?-]*'|[\w.-]+)[ \t]*(?:&&|;)[ \t]*)?"""
                    r"(?:true|:|exit[ \t]+0);?", value):
        return "empty"
    if (re.fullmatch(r"(?:echo [^\n]+ && )?exit [1-9][0-9]*;?", value)
            or re.fullmatch(r"""node\s+-e\s+["']console\.error\([^\n]*\);\s*process\.exit\([1-9]\);?["']""", value)):
        return "refusal"
    return "configured"


# Match the invocation position, not a tool mentioned in a printed message.
_COMMAND = re.compile(
    r"^(?:(?:[A-Za-z_]\w*=\S+|xvfb-run -a|source [\w./-]+ &&|python3? -m)\s+)*"
    r"(?:(?:npm|pnpm|yarn|bun)(?: --dir [\w./-]+)?(?: run)? (?:test|validate|verify|vitest)"
    r"|node --test|cargo (?:\+[\w.-]+ )?test"
    r"|cargo nextest run|dotnet test|go test|make (?:test|check)|(?:\./)?mvnw? [\w -]*\b(?:verify|test)"
    r"|(?:uv run [\w -]*\b)?(?:pytest|tox)|nox -s tests)(?:\b|:)"
)


def verification(command):
    return any(_COMMAND.match(line.strip()) for line in command.splitlines())


def local_script(command, step, job, config):
    """Link a single literal package invocation. Never evaluate shell state or script bodies."""
    if "\n" in command.strip():
        return None
    match = re.fullmatch(r"(?:npm|pnpm|yarn|bun) (?:run )?([\w:-]+)", command.strip())
    if not match or not verification(command):
        return None
    directory = step.get("working-directory")
    if directory is None:
        for owner in (job, config):
            defaults = owner.get("defaults")
            run = defaults.get("run") if isinstance(defaults, dict) else None
            if isinstance(run, dict) and "working-directory" in run:
                directory = run["working-directory"]
                break
    if directory is None or directory in (".", "./"):
        return "package.json", match[1]
    if isinstance(directory, str) and re.fullmatch(r"(?:\./)?[\w-]+(?:/[\w-]+)*", directory):
        return directory.removeprefix("./") + "/package.json", match[1]
    return None


def policy(text, note):
    """Corroborate source markers. A source rule alone cannot establish activation."""
    if (re.search(r"(?m)^labels_blocking_approval\s*=\s*\[", text)
            and re.search(r"(?m)^min_ci_time\s*=\s*[1-9]\d*\b", text)):
        note("08", "merge-holds", "Approval holds and minimum CI time are declared. Check the active merge service.")
    if all(re.search(pattern, text, re.I) for pattern in
           (r"\bevidence\b", r"problem|reproduction", r"missing.?sections|require.?sections", r"pull.?request")):
        note("01", "submission-proof", "A PR rule checks problem and evidence fields. Replay an accepted claim independently.")
    if re.search(r"attestation", text, re.I) and "modified_files" in text and "body.includes(" in text:
        note("06", "change-attestation", "A rule checks PR attestations for modified files. Confirm the asserted work.")


def workflow(config, events, note, link, trace):
    concurrency = config.get("concurrency")
    if isinstance(concurrency, dict):
        group = str(concurrency.get("group", ""))
        if "pull_request" in events and "github.event.pull_request.number" in group:
            note("07", "pr-key", "The concurrency key references the PR number. Check independent and superseding pushes.")
        if (concurrency.get("cancel-in-progress") is False and re.search(r"nightly|channel|stable", group, re.I)
                and re.search(r"release|publish", str(config.get("name", "")), re.I)):
            note("10", "channel-order", "A release group distinguishes channels and disables active cancellation. Replay reverse completion.")
    for job in config["jobs"].values():
        if "uses" in job:
            link(job["uses"])
            continue
        for step in job["steps"]:
            command = step.get("run", "")
            if isinstance(command, str) and verification(command):
                script_call = local_script(command, step, job, config)
                if script_call:
                    trace(*script_call)
                note("05", "verification-command", "A workflow invokes test or validation tooling. Check its consumer and executed count.")
            args = step.get("with")
            script = args.get("script", "") if isinstance(args, dict) else ""
            if not isinstance(script, str):
                continue
            if ("issues" in events and isinstance(args, dict) and "output-schema" in args
                    and "duplicate" in str(args.get("prompt", "")).lower()):
                note("02", "duplicate-suggestion", "An issue job requests structured duplicate suggestions. Sample incorrect matches.")
            if "pull_request" not in events and "pull_request_target" not in events:
                continue
            if ("budget" in str(job.get("env", "")).lower() and "labels" in str(job.get("env", ""))
                    and isinstance(command, str) and "HEAD^1" in command and "exit 1" in command):
                note("04", "budget-comparison", "A budget check compares the first parent with a label exception. Exercise new keys and increases.")
            if re.search(r"""state\s*:\s*['"]closed['"]""", script):
                if "event.label.name" in str(job.get("if", "")):
                    note("02", "label-closure", "A PR label triggers closure logic. Audit author exceptions and appeals.")
                if re.search(r"permission", script, re.I) and re.search(r"allowlist|approved", script, re.I):
                    note("02", "contributor-admission", "A PR rule checks permissions and approved contributors before closure. Test both routes.")


def references(config, child):
    """Literal command arguments or working directories, scoped to one child."""
    for job in config["jobs"].values():
        for step in job.get("steps", []):
            if step.get("working-directory") in (child, "./" + child):
                return True
            run = step.get("run", "")
            if not isinstance(run, str):
                continue
            for line in run.splitlines():
                words = line.split()
                if not words or words[0] not in ("node", "python", "python3", "bun", "pnpm", "npm", "cd", "make"):
                    continue
                for token in words[1:]:
                    value = token.removeprefix("./")
                    if value == child or (value.startswith(child + "/") and ".." not in value.split("/")):
                        return True
    return False
