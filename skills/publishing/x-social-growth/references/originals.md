# Originals

An original is a post the account writes on its own, not a reply. On the worked example, the owner set the rule on 2026-12-02, after declining two originals built from pull requests:

> "i want to stop creating original tweets that reference pull requests, thats awful and does not provide any value. If we want to do original, it needs to be providing value end to end, a whole idea, with multimedia, a whole demo, a whole guide, not just mentioning stuff about PRs nobody is interested."

So an original is a **piece**. A reader gets something whole from it without clicking anything: an idea worked through, a demo they can watch, or a guide they can follow. It carries media. It never references a pull request, and it never announces a merge or a release. The work behind it can be in a repository. The post is about what the reader gets, not about the change.

## What a piece is

A piece is a folder in `originals_dir` (parameter file), one per piece, named `YYYY-MM-DD-<slug>`:

```
piece.json        manifest (below)
post.txt          the main post, in the owner's voice, no link
self-reply.txt    optional: exactly one full https:// link to the guide, demo page or repo, never a pull request
media/            the images, GIF or video the post carries
```

`piece.json`:

```json
{
  "value": "guide",
  "reader_gets": "One sentence: what a reader can do or understand after this piece.",
  "post": "post.txt",
  "self_reply": "self-reply.txt",
  "media": [{"path": "media/1.png", "alt": "What the image shows, for screen readers"}]
}
```

- `value` is `guide`, `demo` or `idea`. A piece that is none of the three is not ready.
- `reader_gets` is the test the piece is built against. Write it first.
- Media: up to 4 images, or one GIF or video. Images need alt text. Files must be real PNG, JPEG, WebP, GIF, MP4 or MOV files under the X upload limits.
- `review`: `by` (who reviewed the whole piece, non-blank), when, `verdict` (`PASS` to be ready), `record` (an `https://` link to the review itself, not a bare site, or a `t3-thread://` link), and `digest` (the value `check-original` printed for the reviewed piece). `--ready` requires all four. The review looks at the media itself: the gate only matches file signatures.
- `status`: `draft`, `ready`, or `published` with its `url`. The tick reads it; the gate does not.

## The three kinds

- **Guide.** Steps a reader can follow today, each one shown (a screenshot, a terminal capture, a diagram). Example shape: "how I cut a rules file to what a check cannot enforce", with the before and after and the script.
- **Demo.** A short video or GIF of the thing working, cut so that something changes in the first second and the result is visible without sound. Video goes through the content pipeline's verification (layout and timing metrics, then a retention review by a different provider) before it reaches the owner.
- **Idea.** One mechanism worked end to end, with a picture that makes it obvious: the problem in a concrete case, the mechanism, what it costs, where it fails. Not a teaser for a link.

## The gate

Every input the commands read (`piece.json`, the post and self-reply files, the media, `verify-publish`'s expected and live files, the parameter file, a draft on stdin) passes one reader and one schema first (`read_json_object`, `read_text_input`, `piece_schema_problems`, `validate_expected`, `validate_live`). A malformed input is a reported problem or a clean exit message, never a traceback and never a pass; `tests/test_x_growth.py::Boundary` fuzzes every field.

```bash
python3 -I scripts/x_growth.py check-original [--ready] --config <params.json> <piece folder>
```

It prints `{"ok", "problems", "digest"}` and exits 1, naming each fix, when:

- `piece.json`, the post or the media is missing, or cannot be read (invalid JSON or UTF-8 is reported, not raised), or `piece.json` is a link;
- the post, the self-reply or a media file resolves outside the piece folder (symlinks are followed);
- a media file is not png, jpg, webp, gif, mp4 or mov, is empty, unreadable or over the limit (5 MB images, 15 MB GIF, 512 MB video), or does not start with its format's signature (PNG, JPEG, GIF, `RIFF....WEBP`, or an `ftyp` box for MP4/MOV). This is a header heuristic: it reads 16 bytes and proves neither that the file decodes nor that an MP4/MOV holds a video stream. A video piece is measured by the content verification loop (layout and timing metrics, then a retention review by a different provider) before it reaches the owner;
- the same file is attached twice, an image has no alt text (a non-blank string), alt text breaks the pull request rule below, there are more than 4 images, or a GIF or video is mixed with anything else (the desktop composer's rule; mobile allows mixing);
- the self-reply does not carry exactly one full `https://` link with a real host, standing alone between spaces (straight quotes, brackets and closing punctuation around it are fine), with an ASCII host and port, `/` or `?` before any path, and a path of only letters, digits and `. _ ~ % / ? # = & + -`; or another word holds `://` or `www.`, or the rest holds a bare host or an email address (write the link out in full, on its own). This is an authoring lint for ordinary mistakes, not a guard against a crafted text: it does not match X's own link parser, and some hosts get past the bare-host pattern (BRO-4312). Carlos's approval of the exact text and the cross-provider review are what stop a second destination;
- a path or alt text is not valid text (a NUL byte, a lone surrogate);
- `value` is not guide, demo or idea, or `reader_gets` is not a string of 40 characters or more. That is a shape check only; it cannot tell whether the sentence is true;
- the post fails `check-draft --kind original` (the voice rules, a link in the main text, and the pull request rule);
- the post, the self-reply or `reader_gets` references a pull request (a pull URL, `owner/repo#N`, `PR#12` or `pr #42`, "pull request", the word "PR" in any case, or any `#<number>`), announces a merge or a release ("we merged", "merged into main", "v1.2 is out", "acabo de publicar", "lo fusioné"), or names a version of one of the account's `own_projects` as a whole name ("in bstack 0.56.1"; `my-bstack 0.56.1` is not bstack). That last rule is our extension of the owner's, and it fails closed: a version as a prerequisite ("In bstack 0.56.1, start with ...") is refused too; write "the current bstack". A version of someone else's tool ("In Python 3.12.1, ...") passes, and so do ordinary uses of merge ("the CSVs were merged by customer ID"). The gate fails closed on two shapes, so rephrase them: any `#<number>` is refused, also a list number ("#3 of this list"; write "number 3") and a digit-only colour (`#123456`; a hex colour with a letter, `#1a2b3c`, passes), and the word "PR" is refused wherever it stands, also in unrelated uses ("PR 2");
- with `--ready`: `review.verdict` is not `PASS`, the review names no reviewer (`by`) or record (`record`), or `review.digest` is missing or differs from the current digest. The digest covers `value`, `reader_gets`, the media list (paths, order and alt text) and the bytes of the post, the self-reply and every media file, so a change to any of them needs a new review.

A pattern only catches the obvious cases, and the shape checks cannot judge value. Whether the piece gives value on its own is judged by a cross-provider review of the whole piece (post, media and self-reply together) against `reader_gets`, and then by the owner. The review records the printed digest in `review.digest`.

## Where originals come from

Not from the tick. A guide or a demo needs media made and checked, which does not fit inside a reply tick. The tick's job for originals is small:

1. If a piece in `originals_dir` passes `check-original --ready`, offer it at the morning review (at most `max_originals_per_day`).
2. Otherwise offer no original. Do not draft one from recently merged work to fill the slot.
3. At most once a week (the Friday digest), pitch one or two pieces for the owner to choose: the kind, `reader_gets`, the media plan, and the source (an idea from the queue, a problem the owner solved, a thread that kept coming up). Building a chosen piece is its own task, outside the tick.

Good sources for a piece: an idea from the idea queue that was filed by `/checkit` and turned into a working change; a failure the account's owner actually hit and fixed, told as a guide; a recurring question in the threads the account replies to.
