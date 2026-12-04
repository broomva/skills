#!/usr/bin/env python3
"""Deterministic domain-tier classification and tier-scoped standing constraints for P20 v2.

Replaces one-size-fits-all Block 2 constraints (which caused code-gate rules to clash with
prose-only ops/spec PRs in the 2026-12-03 backtest) with minimal, domain-scoped invariants.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

DOMAIN_TIERS: tuple[str, ...] = ("code", "ops", "spec", "knowledge", "general")

CODE_EXTENSIONS = frozenset(
    {
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".rs",
        ".go",
        ".sh",
        ".bash",
        ".zsh",
        ".rb",
        ".c",
        ".cc",
        ".cpp",
        ".h",
        ".hpp",
        ".sql",
    }
)

OPS_PREFIXES = (
    ".github/",
    ".githooks/",
    ".broomva/",
    ".control/",
    "deploy/",
    "ops/",
    "flows/",
    "hooks/",
    "docs/runbooks/",
)
OPS_EXACT = frozenset({"Makefile", "Dockerfile", "docker-compose.yml", "docker-compose.yaml"})

SPEC_PREFIXES = (
    "docs/specs/",
    "docs/plans/",
    "docs/adrs/",
    "docs/superpowers/",
    "intent/",
)

KNOWLEDGE_PREFIXES = (
    "research/",
    "docs/references/",
    "docs/notes/",
    "docs/research/",
    "docs/reports/",
    "docs/audits/",
    "posts/",
)
KNOWLEDGE_EXACT = frozenset({"docs/knowledge-index.md"})

TIER_CONSTRAINTS: dict[str, tuple[str, ...]] = {
    "code": (
        "Privacy: Never leak private local home/checkout paths, credentials, tokens, or private CRM/client data into tracked artifacts.",
        "Fail-closed error handling: Security, validation, and gate code must fail closed on missing, malformed, or failing subprocess/IO inputs unless an intentional fail-open boundary is explicitly declared in Block 3.",
        "Shell & CI safety: Shell scripts and CI steps must propagate failures (no unguarded pipe masking like `cmd | tee` without `pipefail`) and safely quote paths that may contain spaces.",
        "Behavioral correctness: Changed code must satisfy its stated Block 1 intent without breaking existing callers, schemas, or contracts.",
    ),
    "ops": (
        "Privacy: Never leak private local home paths, credentials, or secrets into tracked workflows, loop prompts, or control files.",
        "Safe automation boundaries: Workflows, hooks, and autonomous-loop instructions must preserve declared merge/safety shields and must not silently treat failed probes or git diffs as clean/empty.",
        "Cross-surface consistency: Workflow triggers, Makefile targets, scripts, and documented runbook steps must agree on file paths, flags, and exit semantics.",
    ),
    "spec": (
        "Privacy: Never leak private local filesystem paths, credentials, or private CRM/client data into tracked specifications.",
        "Internal & factual consistency: Architecture choices, metrics, tables, and requirements must agree across all sections of the spec and match any cited files or data.",
        "Evidence honesty: Clearly distinguish observed measurements from hypotheses or projections, and state sample-size or methodological limits.",
    ),
    "knowledge": (
        "Privacy: Never publish private local home paths, personal credentials, PII, or private CRM/client/tenant identifiers into tracked knowledge entities, their evidence, or docs/knowledge-index.md.",
        "Source soundness: Captured evidence files must match the exact files and claims cited by the page.",
        "Claims trace to sources: Every factual statement, confidence label, and primary-source attribution must restate a file carried by the change or a cited source at the exact place cited; never present unverified inferences as verified facts.",
        "Quotes & context fidelity: No quote may be trimmed, stitched, or placed beside another so that it implies what its source does not say.",
        "Numbers recompute: Every figure, count, heading, table, and ratio stated on the page must match its cited source when recomputed by hand.",
        "Gaps disclosed: What was not read, not measured, or not verified must be stated explicitly rather than left for the reader to assume.",
    ),
    "general": (
        "Privacy: Never leak private local paths, secrets, or private CRM/client data into tracked artifacts.",
        "Intent & internal consistency: The change must fulfill its stated Block 1 intent without internal contradictions.",
        "Evidence honesty: Distinguish verified observations from unverified assumptions.",
    ),
}


def _classify_single_path(path: str) -> str:
    norm = path.strip()
    while norm.startswith("./"):
        norm = norm[2:]
    if not norm:
        return "general"
    name = Path(norm).name
    suffix = Path(norm).suffix.lower()

    if norm.startswith(OPS_PREFIXES) or name in OPS_EXACT:
        return "ops"
    if norm.startswith(("scripts/", "packages/", "tools/", "tests/", "test/", "schemas/")) or suffix in CODE_EXTENSIONS:
        return "code"
    if norm.startswith(SPEC_PREFIXES) or suffix == ".html":
        return "spec"
    if norm.startswith(KNOWLEDGE_PREFIXES) or norm in KNOWLEDGE_EXACT:
        return "knowledge"
    return "general"


def touched_domain_tiers(changed_files: Iterable[str]) -> list[str]:
    """Return all canonical domain tiers touched by `changed_files`, in precedence order."""
    tiers = {_classify_single_path(p) for p in changed_files if isinstance(p, str) and p.strip()}
    ordered = [t for t in DOMAIN_TIERS if t in tiers]
    return ordered if ordered else ["general"]


def classify_domain_tier(changed_files: Iterable[str]) -> str:
    """Classify a PR's changed file list into one canonical P20 v2 primary domain tier.

    Precedence when a PR spans multiple surfaces: code > ops > spec > knowledge > general.
    """
    return touched_domain_tiers(changed_files)[0]


def constraints_for_tier(domain_tier: str) -> str:
    """Return formatted Block 2 standing constraints scoped strictly to `domain_tier`."""
    tier = domain_tier.strip().lower()
    if tier not in TIER_CONSTRAINTS:
        raise ValueError(f"unknown domain_tier {domain_tier!r} (expected one of {list(DOMAIN_TIERS)})")
    return chr(10).join(f"- {line}" for line in TIER_CONSTRAINTS[tier])


def constraints_for_files(changed_files: Iterable[str]) -> str:
    """Return deduplicated union of Block 2 constraints for every domain tier touched by `changed_files`."""
    tiers = touched_domain_tiers(changed_files)
    seen_prefixes: set[str] = set()
    lines: list[str] = []
    if len(tiers) > 1:
        surface_list = ", ".join(tiers)
        lines.append(
            f"- Privacy: Never leak private local home/checkout paths, credentials, tokens, PII, or private CRM/client/tenant identifiers into any tracked artifact ({surface_list} surfaces)."
        )
        seen_prefixes.add("privacy")
    for tier in tiers:
        for rule in TIER_CONSTRAINTS[tier]:
            key = rule.split(":", 1)[0].strip().lower()
            if key in seen_prefixes or (len(tiers) > 1 and key.startswith("privacy")):
                continue
            seen_prefixes.add(key)
            lines.append(f"- {rule}")
    return chr(10).join(lines)
