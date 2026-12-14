#!/usr/bin/env python3
"""Check prospective public content. Diagnostics omit inputs, paths and matched values."""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
EMAIL = r"(?<![\w.+-])[\w.+-]+@([\w-]+(?:\.[\w-]+)+)"
RECORD_FIELD = r"(?:^\s*(?:-\s+)?|[{,]\s*)[\"']?"
FIELD_VALUE = r"[\s`'\"*]*[:=][\s`'\"]*"
EMAIL_FIELD = r"e[ _-]?mail(?:[ _-]+address)?"
RECORD_ID_FIELD = r"(?:ssn|social[ _-]+security[ _-]+number)"
CONTACT = (
    rf"(?:\b(?:private|personal|client|customer|patient|employee)[ _-]+|{RECORD_FIELD})"
    + EMAIL_FIELD + FIELD_VALUE + EMAIL
)
EXAMPLE_DOMAINS = {"example.com", "example.org", "example.net", "example.test", "example.invalid"}
RULES = {
    "private-key": re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"),
    "private-workspace-path": re.compile(
        r"(?:^|[\s/`'\"(])(?:crm|personal|work/clients)/"
        r"(?![\s`'\")]|(?:sample|example|synthetic)(?:[-/_.]|$))[\w.-]+",
        re.IGNORECASE,
    ),
    "private-repository": re.compile(
        r"\b(?:private|internal|client|customer|employer)[ _-]+(?:repo|repository)"
        r"[\s`'\"*]*[:=][\s`'\"]*(?:https://[^/\s]+/)?[\w.-]+/[\w.-]+",
        re.IGNORECASE,
    ),
    "private-home-path": re.compile(
        r"/(?:Users|home)/(?!user/|username/|example/|runner/)[\w.-]+/"
        r"(?:\.ssh|\.aws|\.gnupg|\.config|\.local|Library)(?:/|\b)",
    ),
    "private-record": re.compile(
        rf"(?:\b(?:patient|customer|employee)[ _-]+(?:record[ _-]+)?|{RECORD_FIELD})"
        + RECORD_ID_FIELD + FIELD_VALUE + r"(?:\d{3}-\d{2}-\d{4}|\d{9})\b",
        re.IGNORECASE,
    ),
}
PRIVATE_FILE = re.compile(
    rb"(?:^|/)(?:\.env(?:\.(?:local|production|development)(?:\.local)?)?"
    rb"|id_(?:rsa|ed25519)|credentials\.json)$"
)
PRIVATE_CONTACT = re.compile(CONTACT, re.IGNORECASE)
PUBLICATION_EMAIL = re.compile(EMAIL, re.IGNORECASE)
GITHUB_SSH_REMOTE = re.compile(
    r"(?:(?<=ssh://)git@github\.com/|(?<![\w.+-])git@github\.com:)"
    r"[\w.-]+/[\w.-]+(?=$|[^\w./-])",
    re.IGNORECASE,
)
PUBLIC_METADATA_DOMAINS = EXAMPLE_DOMAINS | {"users.noreply.github.com"}
MAX_TEXT_BYTES = 8 * 1024 * 1024


class ScanError(Exception):
    """A scan could not complete or its inputs were unsupported."""


def git(*args, data=None):
    return subprocess.run(
        ["git", "--no-replace-objects", *args],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
    ).stdout


def oid(value):
    if not OID.fullmatch(value):
        raise ScanError
    return value


def is_zero(value):
    return set(oid(value)) == {"0"}


class Scanner:
    def __init__(self):
        inventory = os.environ.get("PUBLICATION_PRIVATE_TERMS_FILE")
        self.terms = (
            tuple(s.strip().casefold() for s in Path(inventory).read_text().splitlines()
                  if s.strip() and not s.lstrip().startswith("#"))
            if inventory else ()
        )
        if any(len(term) < 6 for term in self.terms):
            raise ScanError
        self.findings = 0
        self.seen_blobs = set()

    def text(self, content, label, *, publication_text=False):
        contacts = PUBLICATION_EMAIL if publication_text else PRIVATE_CONTACT
        public_domains = PUBLIC_METADATA_DOMAINS if publication_text else EXAMPLE_DOMAINS
        for line_number, line in enumerate(content.splitlines(), 1):
            rules = [name for name, pattern in RULES.items() if pattern.search(line)]
            contact_text = GITHUB_SSH_REMOTE.sub(" ", line) if publication_text else line
            if any(match[1].casefold() not in public_domains for match in contacts.finditer(contact_text)):
                rules.append("private-contact")
            if self.terms and any(term in line.casefold() for term in self.terms):
                rules.append("private-inventory")
            for rule in rules:
                self.report(rule, label, line_number)

    def report(self, rule, label, line_number):
        self.findings += 1
        if self.findings <= 40:
            print(f"Publication blocked [{rule}] in {label}, line {line_number}.", file=sys.stderr)

    def bytes(self, data, label, *, publication_text=False):
        if len(data) > MAX_TEXT_BYTES:
            raise ScanError
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = data.decode("utf-16", "replace")
        else:
            text = data.decode("utf-8-sig", "replace")
        self.text(text, label, publication_text=publication_text)

    def changes(self, raw):
        entries = raw.split(b"\0")
        if entries.pop() or len(entries) % 2:
            raise ScanError
        for header, path in zip(entries[::2], entries[1::2]):
            parts = header.split()
            first_mode = parts[0] if parts else b""
            parents = len(first_mode) - len(first_mode.lstrip(b":"))
            if not parents or len(parts) != 2 * parents + 3:
                raise ScanError
            mode, blob = parts[parents], parts[-2].decode("ascii")
            if mode == b"000000":
                continue
            blob = oid(blob)
            label = f"Git object {blob[:12]}"
            self.bytes(path, f"path for {label}")
            if PRIVATE_FILE.search(path):
                self.report("private-config-file", f"path for {label}", 1)
            if mode == b"160000" or blob in self.seen_blobs:
                continue
            self.seen_blobs.add(blob)
            self.blob(blob, label)

    def blob(self, blob, label):
        # Read at most one byte more than the text limit. A NUL in the
        # prefix identifies ordinary binary assets, which require review.
        cmd = ["git", "--no-replace-objects", "cat-file", "blob", blob]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            data = proc.stdout.read(MAX_TEXT_BYTES + 1)
            if len(data) > MAX_TEXT_BYTES:
                if b"\0" in data[:8192] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
                    proc.terminate()
                    return
                proc.terminate()
                raise ScanError
            if proc.wait():
                raise ScanError
        self.bytes(data, label)

    def staged(self):
        self.changes(git("diff", "--cached", "--raw", "-z", "--no-renames", "--no-abbrev"))

    def commits(self, tips, excluded):
        revisions = [oid(tip) for tip in tips] + [f"^{oid(tip)}" for tip in excluded]
        if not tips:
            return
        if git("rev-parse", "--is-shallow-repository").strip() != b"false":
            raise ScanError
        data = ("\n".join(revisions) + "\n").encode("ascii")
        for commit in git("rev-list", "--stdin", data=data).decode("ascii").splitlines():
            label = f"commit {oid(commit)[:12]}"
            self.bytes(git("show", "-s", "--format=%B", commit, "--"),
                       f"{label} message", publication_text=True)
            # Combined diffs inspect merge resolutions without replaying paths
            # inherited unchanged from one of the merge parents.
            self.changes(git("diff-tree", "--no-commit-id", "--root", "-c", "-r",
                             "--raw", "-z", "--no-renames", "--no-abbrev", commit, "--"))

    def push(self, remote_url, raw_updates):
        tips = []
        for update in raw_updates.splitlines():
            _local_ref, local_sha, remote_ref, _remote_sha = update.split()
            if is_zero(local_sha):
                continue
            self.text(remote_ref, "outgoing Git ref", publication_text=True)
            tip = local_sha
            kind = git("cat-file", "-t", tip).strip()
            while kind == b"tag":
                tag = git("cat-file", "tag", tip)
                headers, _, message = tag.partition(b"\n\n")
                self.bytes(headers, "annotated tag headers")
                self.bytes(message, "annotated tag message", publication_text=True)
                target = headers.partition(b"\n")[0]
                if not target.startswith(b"object "):
                    raise ScanError
                tip = oid(target.removeprefix(b"object ").decode("ascii"))
                kind = git("cat-file", "-t", tip).strip()
            if kind != b"commit":
                raise ScanError
            tips.append(tip)
        if tips:
            # Exclude only commits the receiving server currently advertises and
            # Git can traverse locally. A stale tracking branch cannot hide a commit.
            refs = git("ls-remote", "--", remote_url).splitlines()
            advertised = b"".join(f"{oid(ref.split()[0].decode('ascii'))}\n".encode()
                                  for ref in refs if ref)
            known = git("cat-file", "--batch-check", data=advertised).splitlines()
            excluded = [result.split()[0].decode("ascii") for result in known
                        if result.split()[1:2] == [b"commit"]]
            self.commits(tips, excluded)

    def pull_request(self, event_path):
        pr = json.loads(event_path.read_bytes())["pull_request"]
        for field in ("title", "body"):
            self.text(pr[field] or "", f"PR {field}", publication_text=True)
        self.text(pr["head"]["ref"], "PR source branch", publication_text=True)
        self.commits([pr["head"]["sha"]], [pr["base"]["sha"]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser("text", help="scan a publication draft on stdin")
    commands.add_parser("staged", help="scan the Git index")
    commands.add_parser("commit-message").add_argument("file", type=Path)
    commands.add_parser("pre-push").add_argument("remote_url")
    commands.add_parser("pull-request").add_argument("event", type=Path)
    args = parser.parse_args()
    try:
        guard = Scanner()
        if args.mode == "text":
            guard.bytes(sys.stdin.buffer.read(MAX_TEXT_BYTES + 1), "publication draft", publication_text=True)
        elif args.mode == "staged":
            guard.staged()
        elif args.mode == "commit-message":
            guard.bytes(args.file.read_bytes(), "commit message", publication_text=True)
        elif args.mode == "pre-push":
            guard.push(args.remote_url, sys.stdin.read())
        else:
            guard.pull_request(args.event)
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, TypeError, ScanError):
        print("Publication check could not complete. Verify the Git history, inputs and private inventory locally.",
              file=sys.stderr)
        return 2
    if guard.findings:
        print(f"Publication check found {guard.findings} issue(s). Review the original locally.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
