# Lessons

Each one is a failure that already happened, and the place the skill makes it structural.

## Pronouns were inferred from names

A subagent wrote he or she because the name looked like one. Person pages and drafts about a person use the name or they/them unless the profile states pronouns. `check-draft --pronouns unset` and `pronoun_problems` flag he, she, him, his, her, él, and ella when no pronouns are stated.

## Review the merge-base diff from a detached checkout

A review that runs inside the writer's tree, or diffs against a dirty worktree, comments on other agents' files. Review the branch in a separate checkout, scoped to the diff from the merge-base with the default branch. The writer does not grade their own pass; a different provider does (cross-review).

## Unknown is not no

An outcome check that fails, times out, or comes back partial used to be stored as "the author did not answer". `outcome_answered` keeps a failed or uncovered check as `unknown`. A recorded answer of `yes` stays `yes`. `no` is only a completed check inside the search window that found nothing.

Follows use the follower list, not that function. The id is `yes` when it is in the list, `no` when the list is complete and the id is absent (an unfollow), and `unknown` when the list is incomplete, even if an earlier row said `yes`. `author_summary` must not collapse that `unknown` into `no`. Merging two copies of the same reply still lets `yes` win, so do not send a partial outcome through `record-replies`.

## Partial API bodies

A body with both `data` and `errors` is not a success, and an error envelope (402 credits depleted included) is not an empty timeline. `judge_envelope` is the only guard. Callers do not re-implement it. Id lookups may allow a partial body because a deleted post is listed beside the ones that exist. Nothing is written from an incomplete read.

## External text in a shell string

A draft or an idea that contains `$(...)` or a backtick used to run when the command was built with the text inside quotes. Drafts and ideas are written to files. `check-draft` and `idea-add --idea-file` read the file. The tests include a command substitution that must not execute.

## A refusal does not name an approval

`approved_drafts` is one grammar. It lowercases, treats a comma as a separator, and collapses whitespace. It deletes no other character. A token is a draft id or an allowlisted word, or the answer approves nothing. `D1`, `D1 and D3`, `publish D1`, and `all replies` approve. `Do not publish D1`, `D1 is rejected`, `cannot publish D1`, `D1 looks good`, `publish D1?`, `publish D1!`, and `D1.` approve nothing. The mark stays on the token, so the question, the bang, and the period fail for the same reason. The draft id inside that sentence is not an authorization. Ask again.

## The readers do not authorize a click

`preclick_gate` authorizes a click only when `account_verified` is true, `signed_in` equals the account, and the owner answer matches the grammar for that draft. `signed_in_handle` and `parse_articles` are readers. The gate does not call them, and a handle they return is not `account_verified`. `verify-publish` runs that gate before it checks the live post.

## The account menu is the only account

A handle in the timeline is not the signed-in account. `signed_in_handle` reads a real element whose `aria-label` is exactly `Account menu`, one space. `Account  menu` does not match. An article is a post, so it is not the menu, and neither is an element that contains an article. Only that element's own end tag closes it. A different tag at the same depth does not. `data-aria-label`, an HTML comment, raw text, a template, and SVG geometry do not count. HTML inside `foreignObject` does. A missing or unclosed menu means the account is unknown.

## An empty live check is a miss

`verify-publish` with a live file of `{}` fails. Skipping the check because the object is empty would accept a post with no author, parent, or text.

## A void tag stays inside the article

`<br>` and `<img>` do not close the article. A rendered post the parser drops is a broken read, the same as posts that render and none of them parse. An article that never closes is kept. If it had a status link, that link is the post. If it did not, the read fails loud. It is not an empty search. Markup inside `script`, `style`, `textarea`, `title`, `template`, or a comment is not a rendered post. SVG geometry is not either. HTML inside `foreignObject` is.

## Both sides, not a slogan

The voice move is to keep the tension. The agent habit is to collapse it into "It's not X, it's Y". The linter rejects that shape in English and in Spanish, including curly apostrophes. A self-reply may carry a link. A reply and an original may not. File names (`CLAUDE.md`, `next.config.js`) are not links.

## An original that reports a pull request has no value for the reader

The worked example's ticks drafted originals from whatever had merged in the last 48 hours: "the fix in bstack 0.56.1 asks Git itself", with the PR in a self-reply. The owner declined two in two days and said an original must give value end to end: a whole idea, a demo or a guide, with multimedia, never a mention of PRs nobody is interested in. `check-draft --kind original` now refuses a pull request reference, a merge or release announcement, and "in <tool> 1.2.3"; `check-original` refuses a piece with no media, no declared kind or no `reader_gets`. Both declined drafts are test cases. Originals come from built pieces, not from the merge log.
