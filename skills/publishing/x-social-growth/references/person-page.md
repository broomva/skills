# Person page

Path: `<person_dir>/<slug>.md`. The slug is the public name, or the handle when the name is unknown. One page per author we draft for.

Public sources only: the profile, the posts, public repos, and public sites. State what they said, with the link. No guesses about motive, private life, or employer internals.

## Privacy

- Professional information only: what they build, positions they argue in public, and our exchanges. Never location, family, health, politics, religion, or anything personal, even when they post it.
- Pronouns: the person's name, or they/them, unless the profile states pronouns. Never infer them from a name.
- Never link a page whose sources are CRM records, and never link a persona, finance, or health entity. A public builder can share a name with a private contact. Check before linking.
- Retention: delete the page when the person asks, or when the owner says so at a Friday digest for a page with no interaction in `dormant_days` (90 in the worked example).
- Erasure removes the page and every link to it, the dossier folder, the ledger rows that tie replies to the person (the posts stay on X), and the name in digests and in the idea ledger (replace with `[removed]`). Then scan file contents and file names for the identifiers, fixed strings only, from a file. Both scans must find nothing. Git history stays until the owner decides to rewrite it. `erasure-plan` prints this inventory and deletes nothing.

## When to rewrite

`person-page` reports `needs_full_read`. That is true when there is no page, no `dossier_read`, or the date is `stale_days` or older. Changing `updated` for a short note does not reset the clock. A fresh page still gets a look at their last few posts when the page is more than three days old.

Every claim on the page is in the saved dossier JSON or has its own cited URL.

## Scoring

Computed from the page, for the account's entity lint. Do not guess.

- Novelty: 3 for a new page, 1 for an update.
- Specificity: 1 below 3 cited positions, 2 for 3 to 5, 3 for 6 or more.
- Relevance: 0 with no entity of ours linked, 1 for one adjacent link, 2 for two or more, 3 when the page bears on an active initiative.

## Template

```markdown
---
id: "person/<slug>"
title: "<Name>"
type: person
status: entity
x_handle: "<handle>"
affiliation: "<what they state in public>"
role: "<what they state in public>"
core_claim: "<who they are and why they matter here, 140 characters or fewer>"
created: "YYYY-MM-DD"
updated: "YYYY-MM-DD"
dossier_read: "YYYY-MM-DD"
sources:
  - type: social
    url: "https://x.com/<handle>"
    extraction_date: "YYYY-MM-DD"
    note: "Profile, recent original posts, our replies, their answers."
scoring:
  raw_score: <sum>
  novelty: <0-3>
  specificity: <0-3>
  relevance: <0-3>
  pass: heuristic
  promoted_by: "x-social-growth"
  promoted_at: "YYYY-MM-DD"
  blog_candidate: false
  priority: medium
related:
  - "[[<entity of ours they touch>]]"
tags: []
---

# <Name> (`@<handle>`)

## Identity
Who they are and what they build, from their profile and posts.

## Positions they hold
- **<topic>:** what they argue, in one or two lines, with the post link and date.

## Where they meet our work
Which of our public entities, repos, or initiatives their work touches.

## Interaction notes
Qualitative notes only. Counts live in the interaction ledger. For each exchange: what we replied about, whether they answered, and what they said, with the link. End with one next touchpoint: a shared public interest, not a persuasion tactic.
```
