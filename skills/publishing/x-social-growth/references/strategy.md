# Strategy

Targeting, reply craft, relationship memory, idea compounding, and what has been measured. The account's playbook (parameter `playbook`) holds the watch list and the pillar mix. This file holds the rules that transferred.

## Targeting

Reply where a technical observation will still be read.

- Prefer builder threads in the account's topics over celebrity piles. The worked example's topics are agent harnesses, `CLAUDE.md` / `AGENTS.md`, control and verification, MCP, and coding agents in production, in English and in Spanish.
- Morning window and afternoon window come from the parameter file. The worked example uses under 18 hours in the morning and 6 to 12 hours in the afternoon.
- Thread size is an open owner decision on the worked example (BRO-4269). A public reply-agent guide skips threads above about 50 replies and reports that huge accounts did not produce follow-backs. The worked example's playbook still aims at threads of about 5 to 150 replies. Keep the playbook's cap until the owner changes it. Do not copy "let's connect" or follow-for-follow posts. Those gather mutual follows, not a topic audience. The mechanism worth keeping is: smaller accounts that answer, threads where the reply is still visible, and a per-reply record of whether they answered or followed.
- Skip politics, religion, giveaways, personal drama, and posts about AI reply bots, unless the owner has said otherwise.
- One original a day at most, and only when a whole piece is ready: a guide, a demo or an idea worked end to end, with media (`references/originals.md`). Never a post about a pull request, a merge or a release; the owner declined two of those on 2026-12-01 and 2026-12-02 and set the rule. No link in the main post; the link is a self-reply, and it never points at a pull request.
- Match the parent's language. The worked example aims at about three quarters English and one quarter Spanish.

## Reply craft

Read the voice entity before drafting. The moves that hold on X:

1. Use a control or physics mechanism when it is exact. Do not force one.
2. Hold both sides. The banned shape is "It's not X, it's Y" (and the Spanish forms the linter names). "No es solo X, sino Y" is not that shape; it keeps the first side.
3. Name the uncertainty, then commit.
4. Define the assumption the thread is standing on.
5. Start from one concrete artifact, then widen.
6. One narrowing question beats a lecture.
7. Say what breaks for a real user.

Owner rule, 2026-11-29: the human edge is above the code. In posts about jobs, learning, or what to practise, the scarce skill is problem framing, architecture, and judgment. Verification still matters as system design. Do not pitch "read every diff" as the skill worth practising when the owner has rejected that frame.

Length: the worked example's replies run long because the voice wants the mechanism. A public guide's top replies were short (median about 70 characters). Testing a short variant beside the long one is an open decision, not a new default.

Singular first person for shipping. Fully corrected spelling in both languages. Words the owner uses for taste: cool, neat, solid, elegant. Cut copy that any agent could have written about any product.

## Relationships

Every author we draft for gets a person page. Re-read it when `dossier_read` is missing or `stale_days` old (14 in the example). Template and privacy rules: `references/person-page.md`.

Counts (impressions, likes, answered, follows) live in the interaction ledger, not in the page. `unknown` is a failed check. It is retried. It is not "no".

Friday: flag pages with no interaction for `dormant_days` (90). Delete only when the person asks or the owner says so at that digest. `erasure-plan` lists the stores. It does not delete them.

## Ideas

Score each idea before it is written down. Check the knowledge graph and the idea ledger first; an exact duplicate is refused.

| | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| Novelty | already an entity | new evidence for an entity | new framing of something we hold | not in the graph |
| Specificity | vague | names a pattern | claim with a mechanism | a change we could make today |
| Relevance | unrelated | adjacent | bears on an active initiative or repo | unblocks an open question |

Sum of 7 or more (the parameter `checkit_threshold`) dispatches `/checkit` the same day. There is no cap. The idempotency key is the idea id in the child title. Below 7, the idea waits for the Friday digest.

## Metrics

Track, per reply, impressions, likes, whether the author answered, and whether they follow. A weekly row (followers, original and reply impression averages, posts and replies in the window, a note on which move worked) goes in the metrics ledger. Drop a format that gets zero replies for two weeks. Keep what earns a reply from a builder or a profile visit.

The ledger cannot show which reply earned a follow if answered and follows are only weekly totals. Record them per reply.

## Measured on the worked example

Public X behaviour of `@broomva_tech`. No private contacts.

| When | What |
|---|---|
| 2026-11-24 | About 86 followers. Recent replies earned on the order of 5x the impressions of originals. |
| 2026-11-26 | Voice pass published. Originals still start near zero reach at this size. |
| 2026-11-29 | Followers about 86 to 91. In a 7-day window, 36 third-party replies, median length 287 characters. Parent threads of 50 replies or fewer: median impressions 24 (n=22). Larger threads: median 8 (n=14); the higher mean was one reply. Not a follow-back measurement. |
| 2026-11-30 afternoon tick | Interaction ledger: 46 replies, 4 authors answered, 0 authors following. |

Small n. Do not treat the guide's 33 to 1,316 follower story as a target. It is one self-reported account, and most of those follow-backs came from "let's connect" posts.
