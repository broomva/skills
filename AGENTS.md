# broomva/skills

A public monorepo of Agent Skills. Each skill is `skills/<category>/<name>/SKILL.md`, with scripts,
references and tests where it needs them. `README.md` is the map and `CONTRIBUTING.md` holds the rules for adding,
versioning and releasing a skill.

## Making a change

- Read the skill's own `SKILL.md` first, then its tests and the workflow in `.github/workflows/` that
  runs them, where it has them.
- For work of several steps, write a section in `PLANS.md` before coding (scope, constraints, milestones,
  verification) and update it at each checkpoint and major decision.
- The root has no build and no `make`. Run the tests of the skill you changed as its workflow does, or
  directly when no workflow runs them.
- After any change to a skill, run from the root:

```bash
python3 scripts/lint_skill_md.py
python3 scripts/lint_skill_catalog.py
python3 scripts/lint_skill_versions.py
python3 scripts/build_plugin_marketplace.py --check   # without --check it rewrites the manifests
python3 skills/governance/checkable/scripts/checkable.py index --require-roster
```

## What the files do not say

- A merge to `main` publishes: `npx skills add broomva/skills` serves the default branch. Agents on the
  owner's machines run some of these skills, so a change to a gate or a hook script reaches live sessions.
- There is no `SKILL.md` at the root or at a category folder. Where `CONTRIBUTING.md` describes one at
  the root, `README.md` is the current layout.
- A fix to a skill lands here, not in an installed copy or in a project that uses it.
- The plugin manifests in `.claude-plugin/`, `.agents/plugins/` and `.codex-plugin/` are generated. Do
  not edit them by hand.

## Boundaries

- Everything here is public, its history included. No client, employer or personal data, no private
  paths, and no credentials, in files, fixtures, commits or pull requests.
- Start every branch from the current `main`. Never push or merge a branch or clone whose history does
  not descend from it.
- A skill stands alone. It must not need a private repository or one person's machine to work.
- Delivery is a branch and a pull request. The `Merge Gate` check waits for the other checks.

## Public contribution preflight

- Run the [publication checks](docs/publication-preflight.md) before pushing or
  creating or editing public GitHub text. Inspect the exact outgoing title, body,
  comments, release notes and attachments, including bot inputs.
- Use fictional fixtures and public references. Keep private terms in the
  authorized local inventory. Replace sensitive text at its source and rerun
  the check before sending. Review images and attachments before uploading.
