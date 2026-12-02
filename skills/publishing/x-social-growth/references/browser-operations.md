# Browser operations

Primary path for every X read and write. The API is optional. As of 2026-12-01 the read API returns HTTP 402 (credits depleted) and cold replies to strangers return HTTP 403. Originals that the API still accepts may use it; on 402 or 403, use this path. Do not add a browser-driver script to the account workspace from this skill. Another lane owns that adapter. This file is the contract that adapter, and any agent driving the signed-in browser, must meet.

Do not post from this file. Publishing happens only after the owner approves the exact text (see SKILL.md phase 6).

## Session

Drive the owner's signed-in Chrome through Interceptor. Use a background tab group in its own background window. Infinite scroll only loads in a painted tab, which is why the group has its own window. Read the handle inside a real element whose `aria-label` is exactly `Account menu` (one space) before any write. That element is not an `article`, and it does not contain one. Only its own end tag closes it. A handle elsewhere on the page is not the signed-in account. `data-aria-label`, an HTML comment, raw text, a template, and SVG geometry do not count. HTML inside `foreignObject` does. No menu, or a menu that does not close, means the reader reports the account as unknown. That read is how you look. The click is the Publish section below: `account_verified` true, plus an owner answer the grammar accepts. The page readers do not supply either fact. For the worked example that handle is `@broomva_tech`. Stop if it is a different account.

## What the 2026 web app actually exposes

Probed live on 2026-12-01. The page has no `data-testid` attributes. Search results arrive in the HTML, so a passive network capture does not see them.

Stable hooks:

| What | Hook |
|---|---|
| One post | `article` |
| Identity and time | the status link `/<user>/status/<id>`; created time is the snowflake id |
| Post text | `div[lang]` (the first one in the article is the post) |
| Quoted post | `[data-href]` wrapping the quote |
| Reply, repost, like counts | `[data-engagement-action=reply|retweet|like]` |
| Views | `a[href$=/analytics]` |
| Profile | the text `Follows you`, plus the `/following` and `/verified_followers` links |
| Signed-in account | `[aria-label="Account menu"]` |
| Reply box | `textarea[aria-label="Post your reply"]` and the Reply button in that form |
| New post | `textarea[aria-label="What's happening?"]` and the Post button |

`scripts/x_growth.py` names the write selectors as `REPLY_BOX`, `REPLY_BUTTON`, `NEW_POST_BOX`, `NEW_POST_BUTTON`, and `ACCOUNT_MENU`. `parse-html` reads the table above. `profile_signals` reads the profile row.

## Parse

Save the page HTML to a file and run:

```bash
python3 -I scripts/x_growth.py parse-html <file>
```

If `article` elements are present and none contain a status link, the command exits 1 with `posts rendered but none parsed`. That is a broken read, not an empty search. An empty page with no `article` is an empty result. Void tags (`br`, `img`) stay inside the article; a rendered post the parser drops is the same broken read. An article that never closes is kept and judged by that same rule, not reported as an empty search. SVG geometry is not a post. An article inside `foreignObject` is. A page that parses some articles and not others returns `unparsed` so the leftover can be checked; do not treat a non-zero `unparsed` as success if the target post is the one that failed.

Created time comes from the snowflake (`snowflake_datetime`), not from a rendered "2h" label.

## Publish

The click needs two facts. Neither fact is a result from `signed_in_handle` or `parse_articles`.

1. `account_verified` is true and `signed_in` is the account handle. Record both from the signed-in session. `signed_in_handle` can show what the page reader extracted. It does not set `account_verified`. `verify-publish` does not call it or `parse_articles`.
2. `owner_answer` is the owner's words, unchanged. The grammar in SKILL.md phase 6 must approve `draft_id`. A mark left on a token refuses the whole answer.
3. Refuse a duplicate: the parent id must not already be in the interaction ledger.
4. Type the exact approved text from a file. Do not interpolate it into a shell command.
5. Read the box back. It must equal the approved text, character for character.
6. Click Reply or Post only when `verify-publish` prints `"ok": true` with no live file yet.
7. Find the live post. Check author, parent, and text by passing the live file.

For an original (no parent), the expected file also carries `piece`, `box_text` (read back, required) and `attachments`: `verify-publish` refuses an original without its piece, runs `check-original --ready` on it, and compares the box text with the piece's post and the attachment count with its media (`references/originals.md`).

`verify-publish` encodes steps 1 to 5, and step 7 when a live JSON file is passed. The live file is checked even when the object is empty: `{}` is a miss, not a pass. Exit 1 lists every miss. A miss stops the tick; do not click again with a rewritten text.

Expected file:

```json
{"handle":"<handle>","signed_in":"<handle>","account_verified":true,"owner_answer":"publish D1","draft_id":"D1","draft_ids":["D1"],"parent_id":"<id>","prior_parent_ids":[],"text":"<approved>","box_text":"<what the box shows>"}
```

`account_verified` is the JSON boolean `true`. A matching handle without that boolean is a miss. The gate matches `owner_answer` with the grammar and deletes no character from it.

Live file: `{"author","text","parent_id"}`. An original has an empty `parent_id`.

## Optional API

Use the API only when a call returns a complete body. `judge-envelope` is the one guard: an error envelope (no `data`, with `errors`, `status`, or `title`) and a partial body (`data` and `errors`) both fail. An id lookup may pass `--allow-partial` because a deleted post is reported beside the posts that exist. A 402 body is an error envelope. Do not record outcomes from a partial body. A failed answer check is `unknown`, never `no`.
