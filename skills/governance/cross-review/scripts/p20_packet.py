#!/usr/bin/env python3
"""Mechanical Neutral Review Packet generator & verifier for Cross-Review (P20) v2.

Implements BRO-4309 ("text is output, not a format to parse back"):
- Reads byte-exact diffs directly from git (`--no-ext-diff --no-textconv --no-color
  --no-renames`) for either a single commit (`--commit <sha>`) or a full PR range
  (`--base <base> --head <head>`).
- Records complete `changed_files` (never truncated even when diff > max_bytes)
  and emits a structured JSON sidecar (`--meta-out` / `--write-meta`) holding all
  machine-read fields (`commit_sha`, `base_sha`, `artifact_ref`, `domain_tier`,
  `mode`, `changed_files`, `blocks`, `packet_sha256`).
- `verify <meta.json> <packet.txt>` rebuilds the packet from git + structured
  metadata and checks byte-for-byte equality and `packet_sha256`, removing any
  need for downstream tools to parse Markdown headers.

Usage:
  python3 -I scripts/p20_packet.py build --commit <sha> --domain-tier code --out pkt.txt --meta-out pkt.meta.json
  python3 -I scripts/p20_packet.py build --base origin/main --head HEAD --domain-tier ops --out pkt.txt --meta-out pkt.meta.json
  python3 -I scripts/p20_packet.py verify pkt.meta.json pkt.txt
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def _load_gate() -> Any:
    spec = importlib.util.spec_from_file_location("p20_v2_gate", HERE / "p20_v2_gate.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_GATE = _load_gate()
DOMAIN_TIERS = _GATE.DOMAIN_TIERS
compute_packet_sha256_bytes = _GATE.compute_packet_sha256_bytes

PACKET_META_SCHEMA_VERSION = 2
MODES = frozenset({"framed", "unframed"})
INTENT_SOURCES = frozenset({"commit_subject", "exogenous_ticket", "exogenous_pr_body"})
COMMIT_SUBJECT_PREFIX = "[Sourced from commit subject — no external ticket text supplied]"

# Strip ambient repository-selection git env vars so `-C repo` always governs.
STRIPPED_GIT_ENV_KEYS = frozenset(
    {
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
    }
)


class PacketError(Exception):
    """Structured fail-closed error for packet construction and verification."""


def _clean_git_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in STRIPPED_GIT_ENV_KEYS}


def _run_git(repo: Path, args: list[str]) -> bytes:
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "core.abbrev=9",
            "-c",
            "diff.algorithm=myers",
            "-c",
            "diff.mnemonicPrefix=false",
            "-c",
            "diff.noprefix=false",
            "-c",
            "core.quotepath=true",
            *args,
        ],
        capture_output=True,
        env=_clean_git_env(),
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise PacketError(f"git {' '.join(args)} failed (rc={proc.returncode}): {err}")
    return proc.stdout


def resolve_commit_sha(repo: Path, ref: str) -> str:
    if not ref or not ref.strip():
        raise PacketError("git ref must be non-empty")
    out = _run_git(repo, ["rev-parse", "--verify", f"{ref}^{{commit}}"])
    return out.decode("utf-8").strip()


def read_commit_subject(repo: Path, sha: str) -> str:
    out = _run_git(repo, ["show", "-s", "--format=%s", sha])
    return out.decode("utf-8", errors="replace").strip()


def read_changed_files(
    repo: Path,
    head_sha: str,
    *,
    base_sha: str | None = None,
    paths: list[str] | None = None,
) -> list[str]:
    if base_sha is not None:
        cmd = ["diff", "--name-only", "--no-renames", f"{base_sha}...{head_sha}"]
    else:
        cmd = ["show", "--format=", "--name-only", "--no-renames", head_sha]
    if paths:
        cmd.append("--")
        cmd.extend(paths)
    raw = _run_git(repo, cmd).decode("utf-8", errors="replace")
    files = sorted({line.strip() for line in raw.splitlines() if line.strip()})
    if not files:
        scope = f" for paths {paths}" if paths else ""
        ref_desc = f"{base_sha}...{head_sha}" if base_sha else head_sha
        raise PacketError(f"revision {ref_desc} touched no files{scope}")
    return files


def read_diff_bytes(
    repo: Path,
    head_sha: str,
    *,
    base_sha: str | None = None,
    paths: list[str] | None = None,
) -> bytes:
    if base_sha is not None:
        cmd = [
            "diff",
            "--patch",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            "--no-renames",
            f"{base_sha}...{head_sha}",
        ]
    else:
        cmd = [
            "show",
            "--format=",
            "--patch",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            "--no-renames",
            head_sha,
        ]
    if paths:
        cmd.append("--")
        cmd.extend(paths)
    raw = _run_git(repo, cmd)
    if not raw.strip():
        scope = f" for paths {paths}" if paths else ""
        ref_desc = f"{base_sha}...{head_sha}" if base_sha else head_sha
        raise PacketError(f"revision {ref_desc} produced an empty diff{scope}")
    return raw


def truncate_diff_bytes(raw: bytes, max_bytes: int) -> tuple[str, bool, int]:
    """Decode UTF-8 diff bytes, trimming cleanly at a UTF-8 boundary if over max_bytes.

    Non-UTF-8 bytes are replaced with U+FFFD rather than silently dropped.
    Returns (text, was_truncated, original_byte_len).
    """
    if max_bytes <= 0:
        raise PacketError("max_bytes must be a positive integer")
    total = len(raw)
    if total <= max_bytes:
        return raw.decode("utf-8", errors="replace"), False, total
    end = max_bytes
    lead = max_bytes - 1
    while lead >= 0 and lead > max_bytes - 4 and (raw[lead] & 0xC0) == 0x80:
        lead -= 1
    if lead >= 0 and (raw[lead] & 0xC0) != 0x80:
        b0 = raw[lead]
        if b0 < 0x80:
            seq_len = 1
        elif 0xC2 <= b0 <= 0xDF:
            seq_len = 2
        elif 0xE0 <= b0 <= 0xEF:
            seq_len = 3
        elif 0xF0 <= b0 <= 0xF4:
            seq_len = 4
        else:
            seq_len = 1
        if lead + seq_len > max_bytes:
            end = lead
    clipped = raw[:end].decode("utf-8", errors="replace")
    nl = chr(10)
    footer = (
        f"{nl}... [TRUNCATED at {end} of {total} bytes — "
        f"see Changed files manifest above; do not assume omitted lines are clean]{nl}"
    )
    return clipped + footer, True, total


def build_packet_bytes(
    *,
    repo: Path,
    commit: str | None = None,
    base: str | None = None,
    head: str | None = None,
    domain_tier: str,
    mode: str = "framed",
    artifact_ref: str | None = None,
    paths: list[str] | None = None,
    intent: str | None = None,
    intent_source: str = "exogenous_ticket",
    constraints: str | None = None,
    choices: str | None = None,
    receipts: str | None = None,
    unverified: str | None = None,
    max_bytes: int = 24000,
) -> tuple[bytes, dict[str, Any]]:
    """Build a deterministic packet and return (raw_bytes, structured_metadata)."""
    if domain_tier not in DOMAIN_TIERS:
        raise PacketError(f"domain_tier must be one of {sorted(DOMAIN_TIERS)}")
    if mode not in MODES:
        raise PacketError(f"mode must be one of {sorted(MODES)}")

    has_commit = commit is not None
    has_range = base is not None or head is not None
    if has_commit and has_range:
        raise PacketError("pass either commit or base+head, not both")
    if not has_commit and not (base is not None and head is not None):
        raise PacketError("pass either --commit or both --base and --head")

    base_sha: str | None = None
    if has_commit:
        assert commit is not None
        full_sha = resolve_commit_sha(repo, commit)
        diff_label = "git show"
    else:
        assert base is not None and head is not None
        base_sha = resolve_commit_sha(repo, base)
        full_sha = resolve_commit_sha(repo, head)
        diff_label = f"git diff {base_sha[:9]}...{full_sha[:9]}"

    short_sha = full_sha[:9]
    if artifact_ref and artifact_ref.strip():
        ref_label = artifact_ref.strip()
    elif base_sha is not None:
        ref_label = f"{repo.name}@{base_sha[:9]}...{short_sha}"
    else:
        ref_label = f"{repo.name}@{short_sha}"

    changed_files = read_changed_files(repo, full_sha, base_sha=base_sha, paths=paths)
    raw_diff = read_diff_bytes(repo, full_sha, base_sha=base_sha, paths=paths)
    diff_text, truncated, diff_bytes = truncate_diff_bytes(raw_diff, max_bytes=max_bytes)

    blocks: dict[str, dict[str, str]] = {}
    lines: list[str] = []
    nl = chr(10)
    files_manifest = nl.join(f"- `{p}`" for p in changed_files)

    if mode == "framed":
        if intent_source not in INTENT_SOURCES:
            raise PacketError(
                f"invalid intent_source {intent_source!r} (expected one of {sorted(INTENT_SOURCES)})"
            )
        if intent and intent.strip():
            if intent_source == "commit_subject":
                raise PacketError(
                    "explicit intent cannot be supplied when intent_source == 'commit_subject'"
                )
            if COMMIT_SUBJECT_PREFIX in intent:
                raise PacketError(
                    "reserved commit_subject prefix cannot be used when intent_source != 'commit_subject'"
                )
            intent_block = intent.strip()
            resolved_intent_source = intent_source
        else:
            intent_block = f"{COMMIT_SUBJECT_PREFIX} {read_commit_subject(repo, full_sha)}"
            resolved_intent_source = "commit_subject"
        constraints_block = constraints.strip() if constraints and constraints.strip() else "- None declared."
        choices_block = choices.strip() if choices and choices.strip() else "- None declared."
        receipts_block = receipts.strip() if receipts and receipts.strip() else "- None recorded."
        unverified_block = unverified.strip() if unverified and unverified.strip() else "- None declared."

        blocks = {
            "intent": {"source": resolved_intent_source, "text": intent_block},
            "constraints": {"source": "policy_standing", "text": constraints_block},
            "choices": {"source": "author_declared", "text": choices_block},
            "receipts": {"source": "mechanical_receipt", "text": receipts_block},
            "unverified": {"source": "author_declared", "text": unverified_block},
        }

        header_lines = [
            f"# Neutral Review Packet ({domain_tier})",
            "",
            f"- **Artifact ref:** `{ref_label}`",
            f"- **Commit SHA:** `{full_sha}`",
        ]
        if base_sha is not None:
            header_lines.append(f"- **Base SHA:** `{base_sha}`")
        header_lines.extend(
            [
                f"- **Domain tier:** `{domain_tier}`",
                "- **Packet mode:** `framed`",
                f"- **Diff bytes:** `{diff_bytes}` (`truncated={str(truncated).lower()}`)",
                "",
                "## Changed Files Manifest",
                files_manifest,
                "",
                "## 1. Exogenous Intent (`T`)",
                intent_block,
                "",
                "## 2. Standing Constraints",
                constraints_block,
                "",
                "## 3. Silent Choices Made (No Advocacy)",
                choices_block,
                "",
                "## 4. Mechanical Receipts Already Green",
                receipts_block,
                "",
                "## 5. Unverified Remainder",
                unverified_block,
                "",
                f"## Verbatim Artifact Diff (`{diff_label}`)",
                "```diff",
                diff_text.rstrip(nl),
                "```",
                "",
            ]
        )
        lines.extend(header_lines)
    else:
        header_lines = [
            f"# Unframed Artifact Diff ({domain_tier})",
            "",
            f"- **Artifact ref:** `{ref_label}`",
            f"- **Commit SHA:** `{full_sha}`",
        ]
        if base_sha is not None:
            header_lines.append(f"- **Base SHA:** `{base_sha}`")
        header_lines.extend(
            [
                f"- **Domain tier:** `{domain_tier}`",
                "- **Packet mode:** `unframed`",
                f"- **Diff bytes:** `{diff_bytes}` (`truncated={str(truncated).lower()}`)",
                "",
                "## Changed Files Manifest",
                files_manifest,
                "",
                "```diff",
                diff_text.rstrip(nl),
                "```",
                "",
            ]
        )
        lines.extend(header_lines)

    packet_bytes = nl.join(lines).encode("utf-8")
    digest = compute_packet_sha256_bytes(packet_bytes)
    meta: dict[str, Any] = {
        "schema_version": PACKET_META_SCHEMA_VERSION,
        "artifact_ref": ref_label,
        "commit_sha": full_sha,
        "base_sha": base_sha,
        "domain_tier": domain_tier,
        "mode": mode,
        "paths": list(paths) if paths else [],
        "changed_files": changed_files,
        "blocks": blocks,
        "diff_bytes": diff_bytes,
        "truncated": truncated,
        "max_bytes": max_bytes,
        "packet_bytes": len(packet_bytes),
        "packet_sha256": digest,
    }
    return packet_bytes, meta


def verify_packet_against_meta(repo: Path, meta_path: Path, packet_path: Path) -> dict[str, Any]:
    """Rebuild packet bytes from structured meta JSON + git and assert byte-for-byte equality."""
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise PacketError(f"cannot parse metadata {meta_path}: {exc}") from exc
    if not isinstance(meta, dict):
        raise PacketError(f"metadata {meta_path} must be a JSON object")
    if meta.get("schema_version") != PACKET_META_SCHEMA_VERSION:
        raise PacketError(
            f"metadata schema_version must be {PACKET_META_SCHEMA_VERSION} (got {meta.get('schema_version')!r})"
        )
    if not packet_path.is_file():
        raise PacketError(f"packet file not found: {packet_path}")

    disk_bytes = packet_path.read_bytes()
    disk_sha = compute_packet_sha256_bytes(disk_bytes)
    if disk_sha != meta.get("packet_sha256"):
        raise PacketError(
            f"disk packet sha256 ({disk_sha}) != metadata packet_sha256 ({meta.get('packet_sha256')})"
        )

    blocks = meta.get("blocks") or {}
    if not isinstance(blocks, dict):
        raise PacketError("metadata.blocks must be an object")

    def _blk_text(key: str) -> str | None:
        entry = blocks.get(key)
        if not isinstance(entry, dict):
            return None
        t = entry.get("text")
        return t if isinstance(t, str) else None

    intent_src = "exogenous_ticket"
    if isinstance(blocks.get("intent"), dict) and isinstance(blocks["intent"].get("source"), str):
        intent_src = blocks["intent"]["source"]

    # Finding #5: when intent was sourced from commit_subject, never trust sidecar text;
    # regenerate directly from git so invented text labeled commit_subject fails closed.
    rebuild_intent = None if intent_src == "commit_subject" else _blk_text("intent")

    base_sha = meta.get("base_sha")
    rebuilt_bytes, rebuilt_meta = build_packet_bytes(
        repo=repo,
        commit=None if base_sha else meta.get("commit_sha"),
        base=base_sha if base_sha else None,
        head=meta.get("commit_sha") if base_sha else None,
        domain_tier=str(meta.get("domain_tier", "")),
        mode=str(meta.get("mode", "")),
        artifact_ref=meta.get("artifact_ref"),
        paths=meta.get("paths") or None,
        intent=rebuild_intent,
        intent_source=intent_src,
        constraints=_blk_text("constraints"),
        choices=_blk_text("choices"),
        receipts=_blk_text("receipts"),
        unverified=_blk_text("unverified"),
        max_bytes=int(meta.get("max_bytes", 24000)),
    )
    if rebuilt_bytes != disk_bytes:
        raise PacketError(
            f"rebuilt packet bytes ({rebuilt_meta['packet_sha256']}) do not match disk packet ({disk_sha})"
        )
    if intent_src == "commit_subject" and meta.get("mode") == "framed":
        recorded_intent = _blk_text("intent")
        expected_intent = rebuilt_meta["blocks"]["intent"]["text"]
        if recorded_intent != expected_intent:
            raise PacketError("metadata.blocks.intent.text does not match git commit_subject")
    if rebuilt_meta["changed_files"] != meta.get("changed_files"):
        raise PacketError("metadata.changed_files does not match git changed files")
    return rebuilt_meta


def _read_optional_text(inline: str | None, file_path: str | None) -> str | None:
    if inline is not None and file_path is not None:
        raise PacketError("pass either inline text or --*-file, not both")
    if file_path is not None:
        try:
            return Path(file_path).read_text(encoding="utf-8")
        except OSError as exc:
            raise PacketError(f"cannot read {file_path}: {exc}") from exc
    return inline


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mechanical P20 v2 Review Packet generator & verifier")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_build = sub.add_parser("build", help="Generate a framed or unframed review packet from git")
    p_build.add_argument("--repo", default=".", help="Path to git repository (default: .)")
    p_build.add_argument("--commit", default=None, help="Single commit ref or SHA")
    p_build.add_argument("--base", default=None, help="Base ref/SHA for PR range diff (requires --head)")
    p_build.add_argument("--head", default=None, help="Head ref/SHA for PR range diff (requires --base)")
    p_build.add_argument("--domain-tier", required=True, choices=sorted(DOMAIN_TIERS))
    p_build.add_argument("--mode", default="framed", choices=sorted(MODES))
    p_build.add_argument("--artifact-ref", default=None, help="Explicit artifact_ref label")
    p_build.add_argument("--paths", nargs="*", default=None, help="Optional path filter")
    p_build.add_argument("--intent", default=None)
    p_build.add_argument("--intent-file", default=None)
    p_build.add_argument("--intent-source", default="exogenous_ticket", choices=sorted(INTENT_SOURCES))
    p_build.add_argument("--constraints", default=None)
    p_build.add_argument("--constraints-file", default=None)
    p_build.add_argument("--choices", default=None)
    p_build.add_argument("--choices-file", default=None)
    p_build.add_argument("--receipts", default=None)
    p_build.add_argument("--receipts-file", default=None)
    p_build.add_argument("--unverified", default=None)
    p_build.add_argument("--unverified-file", default=None)
    p_build.add_argument("--max-bytes", type=int, default=24000)
    p_build.add_argument("--out", default=None, help="Write packet bytes to this file (else stdout)")
    p_build.add_argument("--meta-out", default=None, help="Write structured sidecar metadata JSON to this file")

    p_ver = sub.add_parser("verify", help="Verify a packet file by rebuilding it from structured metadata + git")
    p_ver.add_argument("--repo", default=".", help="Path to git repository (default: .)")
    p_ver.add_argument("meta", help="Path to structured .meta.json sidecar")
    p_ver.add_argument("packet", help="Path to packet .txt file")

    args = parser.parse_args(argv)

    if args.cmd == "build":
        try:
            intent = _read_optional_text(args.intent, args.intent_file)
            constraints = _read_optional_text(args.constraints, args.constraints_file)
            choices = _read_optional_text(args.choices, args.choices_file)
            receipts = _read_optional_text(args.receipts, args.receipts_file)
            unverified = _read_optional_text(args.unverified, args.unverified_file)
            packet_bytes, meta = build_packet_bytes(
                repo=Path(args.repo).resolve(),
                commit=args.commit,
                base=args.base,
                head=args.head,
                domain_tier=args.domain_tier,
                mode=args.mode,
                artifact_ref=args.artifact_ref,
                paths=args.paths,
                intent=intent,
                intent_source=args.intent_source,
                constraints=constraints,
                choices=choices,
                receipts=receipts,
                unverified=unverified,
                max_bytes=args.max_bytes,
            )
        except PacketError as exc:
            print(json.dumps({"error": str(exc)}, indent=2), file=sys.stderr)
            return 2

        if args.out:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(packet_bytes)
            meta["out"] = str(out_path)
        else:
            sys.stdout.buffer.write(packet_bytes)

        if args.meta_out:
            meta_path = Path(args.meta_out)
            meta_path.parent.mkdir(parents=True, exist_ok=True)
            meta_to_write = {k: v for k, v in meta.items() if k != "out"}
            meta_path.write_text(json.dumps(meta_to_write, indent=2) + chr(10), encoding="utf-8")
            meta["meta_out"] = str(meta_path)

        if args.out:
            print(json.dumps(meta, indent=2))
        return 0

    if args.cmd == "verify":
        try:
            rebuilt_meta = verify_packet_against_meta(
                Path(args.repo).resolve(),
                Path(args.meta),
                Path(args.packet),
            )
        except PacketError as exc:
            print(json.dumps({"verified": False, "error": str(exc)}, indent=2), file=sys.stderr)
            return 2
        print(json.dumps({"verified": True, "packet_sha256": rebuilt_meta["packet_sha256"]}, indent=2))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
