#!/usr/bin/env python3
"""Contracts for the x-social-growth skill. No network."""
import datetime as dt
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import x_growth as xg  # noqa: E402

SCRIPT = ROOT / "scripts" / "x_growth.py"
ME = "broomva_tech"


def _cfg(tmp: pathlib.Path) -> pathlib.Path:
    people = tmp / "people"
    people.mkdir()
    payload = {
        "handle": ME,
        "root": str(tmp),
        "interactions": "interactions.csv",
        "ideas": "ideas.csv",
        "person_dir": "people",
        "dossier_dir": "dossiers",
        "stale_days": 14,
        "checkit_threshold": 7,
    }
    path = tmp / "growth.json"
    path.write_text(json.dumps(payload))
    return path


class Voice(unittest.TestCase):
    BAD = {
        "em dash": ("Gates matter \u2014 a lot.", "reply"),
        "not X, it's Y": ("It's not a model problem, it's a harness problem.", "reply"),
        "hook": ("Here's why the eval failed.", "original"),
        "praise": ("Great point! Totally.", "reply"),
        "filler": ("This is a game changer for agents.", "reply"),
        "link in reply": ("See https://github.com/broomva/bstack for the gate.", "reply"),
        "curly not X": ("It\u2019s not a model problem; it\u2019s a harness problem.", "reply"),
        "es contrast": ("No es un problema de modelo, es un problema de harness.", "reply"),
        "es praise": ("Buen punto: el contexto importa.", "reply"),
        "www": ("El c\u00f3digo est\u00e1 en www.example.com/repo", "reply"),
        "bare domain": ("Docs at broomva.tech/docs for the details.", "original"),
        "expanded contrast": ("It is not a model problem; it is a harness problem.", "reply"),
        "uncommon tld": ("See docs.example.xyz for the gate.", "reply"),
        "es sino": ("No es un problema de modelo sino de harness.", "reply"),
        "es se trata": ("No se trata de velocidad. Se trata de control.", "reply"),
        "not about": ("This isn't about speed. It's about control.", "original"),
    }

    def test_each_banned_form_is_caught(self):
        for name, (text, kind) in self.BAD.items():
            with self.subTest(name):
                self.assertTrue(xg.check_draft(text, kind), name)

    def test_clean_drafts_pass(self):
        ok = [
            ("I want strict gates on irreversible actions, and at the same time I do not want the server deciding my risk tolerance.", "reply"),
            ("Code, tests and the kernel details are here: https://github.com/broomva/bstack", "self-reply"),
            ("Rules in CLAUDE.md and AGENTS.md drift; next.config.js and Node.js are file names, not links.", "reply"),
            ("Ese punto evita uno de los fallos m\u00e1s silenciosos con agentes: un verde que nunca ejecut\u00f3 la superficie.", "reply"),
            ("Creo que lo que cambi\u00f3 no es solo la barra para escribir c\u00f3digo, sino qu\u00e9 significa aportar criterio desde el d\u00eda uno.", "reply"),
        ]
        for text, kind in ok:
            with self.subTest(text[:40]):
                self.assertEqual(xg.check_draft(text, kind), [])

    def test_file_is_not_executed(self):
        with tempfile.TemporaryDirectory() as d:
            marker = pathlib.Path(d) / "pwned"
            draft = pathlib.Path(d) / "draft.txt"
            draft.write_text(f"Gates matter $(touch {marker}) and `touch {marker}` too.")
            out = subprocess.run(
                [sys.executable, "-I", str(SCRIPT), "check-draft", "--kind", "reply", str(draft)],
                capture_output=True, text=True,
            )
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            self.assertFalse(marker.exists())

    def test_unset_pronouns_are_flagged(self):
        page = "She builds verification tools and her notes are public."
        self.assertTrue(xg.pronoun_problems(page, ""))
        self.assertEqual(xg.pronoun_problems(page, "she/her"), [])
        self.assertEqual(xg.check_draft("They ship the gate in public.", "reply", pronouns="unset"), [])


class Ideas(unittest.TestCase):
    def test_score_threshold_and_title(self):
        self.assertEqual(xg.idea_score(3, 2, 2), 7)
        self.assertEqual(xg.CHECKIT_THRESHOLD, 7)
        with self.assertRaises(ValueError):
            xg.idea_score(4, 0, 0)
        self.assertEqual(xg.checkit_title("I0007"), "checkit I0007")
        self.assertTrue(xg.should_dispatch("running", "pending"))
        self.assertFalse(xg.should_dispatch("running", "task-1"))

    def test_reserve_dedupe_and_transitions(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "ideas.csv"
            created = xg.idea_add(
                p, source_url="https://twitter.com/a/status/1?s=20", author="@a",
                idea="Typed gates", novelty=3, specificity=2, relevance=2, target="stack",
            )
            stored = xg.read_csv(p, xg.IDEA_FIELDS)
            self.assertEqual(stored[0]["source_url"], "https://x.com/a/status/1")
            other = xg.idea_add(
                p, source_url="https://twitter.com/a/status/1?s=20", author="@a",
                idea="A different idea on the same post", novelty=1, specificity=1, relevance=1,
                target="stack",
            )
            self.assertEqual(other["idea_id"], "I0002")
            self.assertEqual((created["status"], created["run_checkit"], created["dispatch_title"]),
                             ("running", True, "checkit I0001"))
            with self.assertRaises(SystemExit):
                xg.idea_add(
                    p, source_url="https://x.com/b/status/2", author="b", idea="Typed gates",
                    novelty=1, specificity=1, relevance=1, target="stack",
                )
            recorded = xg.idea_set(p, "I0001", "running", ref="task-1")
            self.assertEqual(recorded["checkit_ref"], "task-1")
            with self.assertRaises(SystemExit):
                xg.idea_set(p, "I0001", "running", ref="task-2")
            filed = xg.idea_set(p, "I0001", "filed", ref="https://github.com/o/r/pull/1")
            self.assertEqual(filed["status"], "filed")
            with self.assertRaises(SystemExit):
                xg.idea_set(p, "I0001", "dismissed", note="too late")

    def test_dismissal_needs_a_reason_and_keeps_shell_text(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "ideas.csv"
            idea_file = pathlib.Path(d) / "idea.txt"
            idea_file.write_text("Score gates by $(whoami) literally\n")
            cfg = _cfg(pathlib.Path(d))
            out = subprocess.run(
                [sys.executable, "-I", str(SCRIPT), "idea-add", "--config", str(cfg),
                 "--source-url", "https://x.com/a/status/1", "--author", "a",
                 "--idea-file", str(idea_file), "--novelty", "1", "--specificity", "1",
                 "--relevance", "1", "--target", "stack"],
                capture_output=True, text=True,
            )
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertFalse((pathlib.Path(d) / "pwned").exists())
            with self.assertRaises(SystemExit):
                xg.idea_set(p, "I0001", "dismissed", note="")
            row = xg.idea_set(p, "I0001", "dismissed", note="already an entity")
            self.assertEqual(row["idea"], "Score gates by $(whoami) literally")

    def test_ids_skip_gaps(self):
        self.assertEqual(xg.next_idea_id([{"idea_id": "I0001"}, {"idea_id": "I0007"}]), "I0008")

    def test_below_threshold_stays_queued(self):
        with tempfile.TemporaryDirectory() as d:
            created = xg.idea_add(
                pathlib.Path(d) / "q.csv", source_url="https://x.com/a/status/9", author="a",
                idea="A small note", novelty=1, specificity=1, relevance=2, target="skills",
            )
            self.assertEqual((created["score"], created["status"], created["run_checkit"]), (4, "queued", False))


class Outcomes(unittest.TestCase):
    def test_unknown_never_becomes_no(self):
        self.assertEqual(xg.outcome_answered("", False, True), "unknown")
        self.assertEqual(xg.outcome_answered("", False, False), "no")
        self.assertEqual(xg.outcome_answered("yes", False, True), "yes")
        self.assertEqual(xg.outcome_answered("unknown", False, False, covered=False), "unknown")
        self.assertEqual(xg.outcome_answered("no", False, False, covered=False), "no")

    def test_apply_keeps_failed_checks_unknown(self):
        rows = [{
            "reply_id": "1", "replied_at": "2099-01-01T00:00:00Z", "author": "ada",
            "author_id": "200", "author_answered": "", "author_follows": "",
        }]
        got = xg.apply_outcomes(rows, {
            "answered_ids": [],
            "unchecked_ids": ["1"],
            "follower_ids": [],
            "followers_complete": False,
            "metrics": {"1": {"impressions": 5, "likes": 1}},
        }, dt.datetime(2099, 1, 2, tzinfo=dt.timezone.utc))
        self.assertEqual(got[0]["author_answered"], "unknown")
        self.assertEqual(got[0]["author_follows"], "unknown")
        self.assertEqual(got[0]["impressions"], "5")
        # A previous yes is an unfollow only when this follower list is complete.
        rows[0]["author_follows"] = "yes"
        partial = xg.apply_outcomes(rows, {
            "answered_ids": [], "unchecked_ids": [], "follower_ids": [],
            "followers_complete": False,
        }, dt.datetime(2099, 1, 2, tzinfo=dt.timezone.utc))
        self.assertEqual(partial[0]["author_follows"], "unknown")
        gone = xg.apply_outcomes(rows, {
            "answered_ids": [], "unchecked_ids": [], "follower_ids": [],
            "followers_complete": True,
        }, dt.datetime(2099, 1, 2, tzinfo=dt.timezone.utc))
        self.assertEqual(gone[0]["author_follows"], "no")

    def test_yes_wins_across_duplicate_rows(self):
        no = {"reply_id": "1", "replied_at": "t", "author_answered": "no", "author_follows": "no"}
        yes = {"reply_id": "1", "replied_at": "t", "author_answered": "yes", "author_follows": "yes"}
        rows, added = xg.merge_new([no, yes], [])
        self.assertEqual((len(rows), added, rows[0]["author_answered"], rows[0]["author_follows"]), (1, 0, "yes", "yes"))

    def test_merge_fills_gaps_and_sorts(self):
        old = {"reply_id": "1", "replied_at": "2026-11-29T10:00:00Z", "author_answered": "yes", "parent_replies_at_sync": ""}
        new = {"reply_id": "1", "replied_at": "2026-11-29T10:00:00Z", "parent_replies_at_sync": "12"}
        other = {"reply_id": "2", "replied_at": "2026-11-28T10:00:00Z"}
        rows, added = xg.merge_new([old], [new, other])
        self.assertEqual(added, 1)
        self.assertEqual([r["reply_id"] for r in rows], ["2", "1"])
        self.assertEqual(rows[1]["parent_replies_at_sync"], "12")
        self.assertEqual(rows[1]["author_answered"], "yes")


class Ledger(unittest.TestCase):
    def test_header_and_width_are_refused(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "f.csv"
            p.write_text("reply_id,whatever\n1,2\n")
            with self.assertRaises(SystemExit):
                xg.read_csv(p, xg.INTERACTION_FIELDS)
            q = pathlib.Path(d) / "ideas.csv"
            q.write_text(",".join(xg.IDEA_FIELDS) + "\nonly,three,cells\n")
            with self.assertRaises(SystemExit):
                xg.read_csv(q, xg.IDEA_FIELDS)

    def test_atomic_write_round_trips_lf(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "f.csv"
            xg.write_csv(p, xg.IDEA_FIELDS, [{"idea_id": "I0001", "idea": 'a, b "c"'}])
            self.assertNotIn(b"\r", p.read_bytes())
            self.assertEqual(xg.read_csv(p, xg.IDEA_FIELDS)[0]["idea"], 'a, b "c"')


class Classify(unittest.TestCase):
    def test_missing_parent_is_unresolved_not_dropped(self):
        posts = [
            {"id": "1", "text": "hi", "created_at": "t", "lang": "en", "in_reply_to": "p1",
             "parent": {"id": "p1", "author_id": "200", "author": "ada", "reply_count": 3}},
            {"id": "2", "text": "self", "in_reply_to": "own", "parent": {"id": "own", "author_id": "100", "author": ME}},
            {"id": "3", "text": "original"},
            {"id": "4", "text": "gone", "in_reply_to": "missing", "parent": None},
        ]
        rows, unresolved = xg.classify_replies(posts, "100", ME)
        self.assertEqual([r["reply_id"] for r in rows], ["1"])
        self.assertEqual(unresolved, ["4"])
        self.assertEqual(rows[0]["parent_url"], "https://x.com/ada/status/p1")


class Pages(unittest.TestCase):
    def test_full_read_is_due_at_fourteen_days(self):
        today = dt.date(2026, 12, 14)
        self.assertTrue(xg.needs_full_read("", today, 14))
        self.assertTrue(xg.needs_full_read("2026-11-30", today, 14))
        self.assertFalse(xg.needs_full_read("2026-12-01", today, 14))

    def test_updated_does_not_reset_dossier_read(self):
        text = '---\nupdated: "2026-12-13"\ndossier_read: "2026-11-30"\n---\n'
        self.assertEqual(xg.dossier_read(text), "2026-11-30")

    def test_person_page_command_for_any_handle(self):
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            cfg = _cfg(root)
            page = root / "people" / "ada.md"
            page.write_text('---\nx_handle: "ada"\ndossier_read: "2000-01-01"\n---\nThey build tools.\n')
            due = xg.person_page_status(root / "people", "@ada", dt.date.today(), 14)
            missing = xg.person_page_status(root / "people", "bev", dt.date.today(), 14)
            self.assertTrue(due["needs_full_read"])
            self.assertEqual(due["dossier_read"], "2000-01-01")
            self.assertEqual(missing["page"], "")
            self.assertTrue(missing["needs_full_read"])
            self.assertTrue(cfg.exists())

    def test_dormant_at_ninety_days(self):
        self.assertTrue(xg.is_dormant("2026-08-01T00:00:00Z", dt.date(2026, 11, 30), 90))
        self.assertFalse(xg.is_dormant("2026-11-01T00:00:00Z", dt.date(2026, 11, 30), 90))


class Envelope(unittest.TestCase):
    def test_one_guard(self):
        partial = {"data": [{"id": "1"}], "errors": [{"title": "Not Found"}]}
        with self.assertRaises(xg.IncompleteResponse):
            xg.judge_envelope(partial)
        self.assertEqual(xg.judge_envelope(partial, allow_partial=True), partial)
        with self.assertRaises(xg.IncompleteResponse):
            xg.judge_envelope({"title": "CreditsDepleted", "status": 402})


class Browser(unittest.TestCase):
    HTML = """
    <div>
      <button aria-label="Account menu"><span>@broomva_tech</span></button>
      <article>
        <a href="/ada/status/2125032033072103862">time</a>
        <div lang="en">A public note about gates.</div>
        <div data-engagement-action="reply"><span>3</span></div>
        <div data-engagement-action="retweet"><span>1</span></div>
        <div data-engagement-action="like"><span>4</span></div>
        <a href="/ada/status/2125032033072103862/analytics">12</a>
        <div data-href="/bev/status/99">quoted</div>
      </article>
      <article><div>composer chrome</div></article>
    </div>
    """

    def test_parse_status_text_counts_and_quote(self):
        got = xg.parse_articles(self.HTML)
        self.assertEqual(got["articles"], 2)
        self.assertEqual(got["unparsed"], 1)
        post = got["parsed"][0]
        self.assertEqual(post["status_id"], "2125032033072103862")
        self.assertEqual(post["author"], "ada")
        self.assertEqual(post["text"], "A public note about gates.")
        self.assertEqual(post["lang"], "en")
        self.assertEqual(post["reply_count"], "3")
        self.assertEqual(post["like_count"], "4")
        self.assertEqual(post["views"], "12")
        self.assertIn("/bev/status/99", post["quoted_href"])
        created = xg.snowflake_datetime(post["status_id"])
        self.assertEqual(created.date().isoformat(), "2026-11-24")

    def test_rendered_but_unparsed_fails_loud(self):
        with self.assertRaises(xg.ParseError):
            xg.parse_articles("<article><div>no status link</div></article>")
        self.assertEqual(xg.parse_articles("<div>empty search</div>"), {"articles": 0, "parsed": [], "unparsed": 0})

    def test_void_tag_keeps_the_rendered_article(self):
        html = '<article><a href="/user/status/123">time</a><div lang="en">one<br>two</div></article>'
        got = xg.parse_articles(html)
        self.assertEqual(got["articles"], 1)
        self.assertEqual(got["parsed"][0]["status_id"], "123")
        self.assertEqual(got["parsed"][0]["text"], "one two")
        slash = html.replace("<br>", "<br/>")
        self.assertEqual(xg.parse_articles(slash)["parsed"][0]["text"], "one two")
        img = '<article><a href="/user/status/7">t</a><div lang="en">see<img src="x"> this</div></article>'
        self.assertEqual(xg.parse_articles(img)["parsed"][0]["text"], "see this")
        with self.assertRaises(xg.ParseError):
            xg.parse_articles('<article><div lang="en">one<br>two</div></article>')

    def test_unclosed_article_is_not_an_empty_search(self):
        got = xg.parse_articles('<article><a href="/user/status/123">time</a>')
        self.assertEqual(got["articles"], 1)
        self.assertEqual(got["parsed"][0]["status_id"], "123")
        with self.assertRaises(xg.ParseError):
            xg.parse_articles("<article><div>no status and no close")
        script = '<script><article><a href="/user/status/123">time</a></article></script>'
        comment = '<!-- <article><a href="/user/status/123">time</a></article> -->'
        self.assertEqual(xg.parse_articles(script), {"articles": 0, "parsed": [], "unparsed": 0})
        self.assertEqual(xg.parse_articles(comment), {"articles": 0, "parsed": [], "unparsed": 0})
        both = script + '<article><a href="/user/status/7">time</a><div lang="en">kept</div>'
        got_both = xg.parse_articles(both)
        self.assertEqual(got_both["articles"], 1)
        self.assertEqual(got_both["parsed"][0]["status_id"], "7")
        self.assertEqual(got_both["parsed"][0]["text"], "kept")
        hidden = '<template><article><a href="/user/status/123">time</a></article></template>'
        self.assertEqual(xg.parse_articles(hidden), {"articles": 0, "parsed": [], "unparsed": 0})
        icon = (
            '<article><a href="/user/status/123">time</a>'
            '<div lang="en">one<svg><path d="M0"></path></svg> two</div></article>'
        )
        self.assertEqual(xg.parse_articles(icon)["parsed"][0]["text"], "one two")
        foreign = (
            '<svg><foreignObject><article><a href="/user/status/123">time</a>'
            '</article></foreignObject></svg>'
        )
        got_foreign = xg.parse_articles(foreign)
        self.assertEqual(got_foreign["articles"], 1)
        self.assertEqual(got_foreign["parsed"][0]["status_id"], "123")
        self.assertEqual(xg.parse_articles('<svg><path d="M0"></path></svg>'), {"articles": 0, "parsed": [], "unparsed": 0})

    def test_profile_and_account_menu(self):
        html = self.HTML + '<a href="/ada/following">f</a><a href="/ada/verified_followers">v</a> Follows you'
        signals = xg.profile_signals(html)
        self.assertEqual(signals["signed_in"], ME)
        self.assertTrue(signals["follows_you"])
        self.assertTrue(signals["has_following_link"])
        self.assertTrue(signals["has_verified_followers_link"])
        self.assertEqual(xg.signed_in_handle("<article>Reply to @expected</article>"), "")
        page = '<article>Reply to @expected</article><button aria-label="Account menu"><span>@owner</span></button>'
        self.assertEqual(xg.signed_in_handle(page), "owner")
        fake = '<article data-aria-label="Account menu">Reply to @expected</article>'
        self.assertEqual(xg.signed_in_handle(fake), "")
        comment = '<!-- <button aria-label="Account menu"><span>@expected</span></button> -->'
        self.assertEqual(xg.signed_in_handle(comment), "")
        self.assertEqual(
            xg.signed_in_handle('<article aria-label="Account menu">Reply to @expected</article>'),
            "",
        )
        self.assertEqual(
            xg.signed_in_handle('<div aria-label="Account menu"><article>Reply to @expected</article></div>'),
            "",
        )
        self.assertEqual(
            xg.signed_in_handle('<script><button aria-label="Account menu"><span>@expected</span></button></script>'),
            "",
        )
        self.assertEqual(
            xg.signed_in_handle('<template><button aria-label="Account menu"><span>@expected</span></button></template>'),
            "",
        )
        self.assertEqual(
            xg.signed_in_handle('<svg><button aria-label="Account menu"><span>@expected</span></button></svg>'),
            "",
        )
        self.assertEqual(
            xg.signed_in_handle('<button aria-label="Account  menu"><span>@owner</span></button>'),
            "",
        )
        self.assertEqual(
            xg.signed_in_handle('<div><button aria-label="Account menu"><span>@owner</span></div>'),
            "",
        )
        foreign_menu = (
            '<svg><foreignObject><button aria-label="Account menu">'
            '<span>@owner</span></button></foreignObject></svg>'
        )
        self.assertEqual(xg.signed_in_handle(foreign_menu), "owner")
        self.assertEqual(
            xg.signed_in_handle('<textarea><button aria-label="Account menu"><span>@expected</span></button></textarea>'),
            "",
        )
        self.assertEqual(
            xg.signed_in_handle('<button aria-label="Account menu"><span>@expected</span>'),
            "",
        )
        nested = (
            '<div aria-label="Account menu"><article>Reply to @expected</article></div>'
            '<button aria-label="Account menu"><span>@owner</span></button>'
        )
        self.assertEqual(xg.signed_in_handle(nested), "owner")
        self.assertEqual(
            xg.signed_in_handle('<div aria-label="Account menu"><span>@owner</span></div>'),
            "owner",
        )

    def test_selectors_live_in_the_browser_reference(self):
        text = (ROOT / "references" / "browser-operations.md").read_text()
        for needle in (xg.REPLY_BOX, xg.NEW_POST_BOX, xg.ACCOUNT_MENU, "data-engagement-action", "div[lang]", "data-href"):
            self.assertIn(needle, text)


def _click(signed_in, handle, parent, prior, text, box, **overrides):
    facts = {
        "owner_answer": "publish D1",
        "draft_id": "D1",
        "draft_ids": ["D1"],
        "account_verified": True,
    }
    facts.update(overrides)
    return xg.preclick_gate(signed_in, handle, parent, prior, text, box, **facts)


class Publish(unittest.TestCase):
    def test_preclick_refuses_wrong_account_duplicate_and_drift(self):
        problems = _click("other", ME, "p1", {"p1"}, "exact", "exact")
        self.assertTrue(any("account" in p for p in problems))
        self.assertTrue(any("duplicate" in p for p in problems))
        drift = _click(ME, ME, "p2", set(), "exact", "exact ")
        self.assertTrue(any("box" in p for p in drift))
        self.assertEqual(_click(ME, "@" + ME, "p2", set(), "exact", "exact"), [])

    def test_click_needs_exact_approval_and_verified_account(self):
        menu = '<button aria-label="Account menu"><span>@owner</span></button>'
        self.assertEqual(xg.signed_in_handle(menu), "owner")
        unverified = _click("owner", "owner", "p2", set(), "exact", "exact", account_verified=False)
        self.assertTrue(any("not verified" in p for p in unverified))
        questioned = _click("owner", "owner", "p2", set(), "exact", "exact", owner_answer="publish D1?")
        self.assertTrue(any("does not approve" in p for p in questioned))
        shouted = _click("owner", "owner", "p2", set(), "exact", "exact", owner_answer="publish D1!")
        self.assertTrue(any("does not approve" in p for p in shouted))
        other_draft = _click("owner", "owner", "p2", set(), "exact", "exact", draft_id="D2", draft_ids=["D1", "D2"])
        self.assertTrue(any("does not approve" in p for p in other_draft))

        def boom(*_args, **_kwargs):
            raise AssertionError("publish path consulted a reader")

        menu_reader = xg.signed_in_handle
        article_reader = xg.parse_articles
        xg.signed_in_handle = boom
        xg.parse_articles = boom
        try:
            self.assertEqual(_click("owner", "owner", "p2", set(), "exact", "exact"), [])
            self.assertTrue(_click("owner", "owner", "p2", set(), "exact", "exact", account_verified=False))
        finally:
            xg.signed_in_handle = menu_reader
            xg.parse_articles = article_reader

    def test_live_post_must_match_author_parent_and_text(self):
        self.assertEqual(xg.verify_live(ME, "exact", "p2", {"author": ME, "text": "exact", "parent_id": "p2"}), [])
        bad = xg.verify_live(ME, "exact", "p2", {"author": "other", "text": "nope", "parent_id": "p9"})
        self.assertEqual(len(bad), 3)

    def test_empty_live_file_does_not_pass(self):
        with tempfile.TemporaryDirectory() as d:
            expected = pathlib.Path(d) / "expected.json"
            live = pathlib.Path(d) / "live.json"
            expected.write_text(json.dumps({"handle": "owner", "signed_in": "owner", "text": "Exact"}))
            live.write_text("{}")
            out = subprocess.run(
                [sys.executable, "-I", str(SCRIPT), "verify-publish", str(expected), str(live)],
                capture_output=True, text=True,
            )
            self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
            payload = json.loads(out.stdout)
            self.assertFalse(payload["ok"])
            self.assertTrue(payload["problems"])
            live.write_text(json.dumps({"author": "owner", "text": "Exact", "parent_id": ""}))
            scraped = subprocess.run(
                [sys.executable, "-I", str(SCRIPT), "verify-publish", str(expected), str(live)],
                capture_output=True, text=True,
            )
            self.assertEqual(scraped.returncode, 1, scraped.stdout + scraped.stderr)
            self.assertIn("not verified", scraped.stdout)
            expected.write_text(json.dumps({
                "handle": "owner",
                "signed_in": "owner",
                "account_verified": True,
                "owner_answer": "publish D1",
                "draft_id": "D1",
                "draft_ids": ["D1"],
                "text": "Exact",
                "parent_id": "9",
            }))
            live.write_text(json.dumps({"author": "owner", "text": "Exact", "parent_id": "9"}))
            ok = subprocess.run(
                [sys.executable, "-I", str(SCRIPT), "verify-publish", str(expected), str(live)],
                capture_output=True, text=True,
            )
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            expected.write_text(json.dumps({
                "handle": "owner",
                "signed_in": "owner",
                "account_verified": "true",
                "owner_answer": "publish D1!",
                "draft_id": "D1",
                "draft_ids": ["D1"],
                "text": "Exact",
            }))
            marked = subprocess.run(
                [sys.executable, "-I", str(SCRIPT), "verify-publish", str(expected), str(live)],
                capture_output=True, text=True,
            )
            self.assertEqual(marked.returncode, 1, marked.stdout + marked.stderr)
            self.assertIn("not verified", marked.stdout)
            self.assertIn("does not approve", marked.stdout)

    def test_one_original_a_day(self):
        self.assertTrue(xg.original_cap_reached(["2026-11-30"], "2026-11-30"))
        self.assertFalse(xg.original_cap_reached(["2026-11-29"], "2026-11-30"))


class Approval(unittest.TestCase):
    def test_named_drafts_and_only_those(self):
        self.assertEqual(xg.approved_drafts("D1, D3", ["D1", "D2", "D3"]), ["D1", "D3"])
        self.assertEqual(xg.approved_drafts("all replies", ["D1", "D2"]), ["D1", "D2"])
        self.assertIsNone(xg.approved_drafts("ok, but tweak the second", ["D1", "D2"]))
        self.assertIsNone(xg.approved_drafts("D1 but fix the typo", ["D1"]))
        self.assertIsNone(xg.approved_drafts("Do not publish D1", ["D1"]))
        self.assertIsNone(xg.approved_drafts("no publiques D1", ["D1"]))
        self.assertIsNone(xg.approved_drafts("D1 is rejected", ["D1"]))
        self.assertIsNone(xg.approved_drafts("D1 rechazado", ["D1"]))
        self.assertIsNone(xg.approved_drafts("cannot publish D1", ["D1"]))
        self.assertIsNone(xg.approved_drafts("D1 is disapproved", ["D1"]))
        self.assertIsNone(xg.approved_drafts("D1 looks good", ["D1"]))
        self.assertIsNone(xg.approved_drafts("publish D1?", ["D1", "D3"]))
        self.assertIsNone(xg.approved_drafts("¿publico D1?", ["D1"]))
        self.assertIsNone(xg.approved_drafts("publish D1!", ["D1"]))
        self.assertIsNone(xg.approved_drafts("D1.", ["D1"]))
        self.assertIsNone(xg.approved_drafts('"D1"', ["D1"]))
        self.assertIsNone(xg.approved_drafts("publish D1\uff1f", ["D1"]))
        self.assertEqual(xg.approved_drafts("D1,", ["D1"]), ["D1"])
        self.assertEqual(xg.approved_drafts("publish D1", ["D1", "D2"]), ["D1"])
        self.assertEqual(xg.approved_drafts("D1 and D3", ["D1", "D2", "D3"]), ["D1", "D3"])
        self.assertEqual(xg.approved_drafts("D1 y D3", ["D1", "D2", "D3"]), ["D1", "D3"])
        self.assertEqual(xg.approved_drafts("publica D1", ["D1"]), ["D1"])
        self.assertEqual(xg.approved_drafts("publish all", ["D1", "D2"]), ["D1", "D2"])


class Erasure(unittest.TestCase):
    def test_plan_names_every_store_and_deletes_nothing(self):
        plan = xg.erasure_plan(
            handle="@ada", slug_name="ada", user_id="200",
            person_dir="research/entities/person", dossier_dir="research/imported-documents/x-dossiers",
            interactions="docs/playbooks/x-interactions.csv", ideas="docs/playbooks/x-idea-queue.csv",
            digests="docs/playbooks/x-digests", domains=["example.com"],
        )
        self.assertIn("research/entities/person/ada.md", plan["delete_paths"])
        self.assertEqual(plan["redact_author_to"]["token"], "[removed]")
        self.assertIn("crm", plan["never_link"])
        self.assertIn("@ada", plan["identifiers"])
        self.assertIn("example.com", plan["identifiers"])


class Authors(unittest.TestCase):
    def test_summary_counts(self):
        rows = [
            {"author": "ada", "replied_at": "2026-11-28", "author_answered": "no", "author_follows": "no"},
            {"author": "ada", "replied_at": "2026-11-29", "author_answered": "yes", "author_follows": "yes"},
            {"author": "bev", "replied_at": "2026-11-27", "author_answered": "no", "author_follows": "no"},
        ]
        s = xg.author_summary(rows)
        self.assertEqual(s[0]["author"], "ada")
        self.assertEqual((s[0]["replies"], s[0]["answered"], s[0]["follows"]), (2, 1, "yes"))
        self.assertEqual(s[1]["follows"], "no")
        unknown = xg.author_summary([
            {"author": "cy", "replied_at": "2026-11-27", "author_answered": "unknown", "author_follows": "unknown"},
            {"author": "cy", "replied_at": "2026-11-28", "author_answered": "no", "author_follows": "no"},
        ])
        self.assertEqual(unknown[0]["follows"], "unknown")


OWN = ("bstack", "broomva/skills", "maestro")


class Originals(unittest.TestCase):
    """Owner rule 2026-12-02: an original is a whole piece (idea, demo or guide)
    with media, and never references a pull request. The declined drafts below
    are the two the owner turned down on 2026-12-02 (BRO-4301)."""

    DECLINED_EN = (
        'Our setup doctor said "pre-commit hook wired" on machines where Git would never run it. '
        "The check looked for the file and a marker string inside it.\n\n"
        "The fix in bstack 0.56.1 asks Git itself: `git rev-parse --git-path hooks/pre-commit` "
        "names the path Git will execute, and the doctor passes only when that path is our hook."
    )
    DECLINED_ES = (
        'El doctor de nuestra configuración decía "pre-commit hook wired" en máquinas donde Git '
        "nunca lo iba a ejecutar.\n\nEn bstack 0.56.1 el doctor le pregunta a Git: "
        "`git rev-parse --git-path hooks/pre-commit` devuelve la ruta que Git va a ejecutar."
    )
    DECLINED_SELF_REPLY = (
        "The doctor and installer change, with the test that replays both cases: "
        "https://github.com/broomva/bstack/pull/165"
    )
    PR_FORMS = {
        "pull url": "Details: github.com/acme/tool/pull/42",
        "pull url with query": "See github.com/acme/tool/pull/42?diff=split for it.",
        "owner/repo#N": "This landed as acme/tool#42 last night.",
        "PR#N": "PR#12 makes the doctor ask Git.",
        "PR-N": "PR-12 makes the doctor ask Git.",
        "#N beside a merge": "Shipped in #1545, with tests.",
        "pull request": "The pull request adds a doctor check.",
        "PR": "This PR makes the doctor ask Git.",
        "we merged": "We merged a doctor that asks Git which hook runs.",
        "just shipped": "I just shipped the new installer.",
        "merged into main": "This was merged into main.",
        "release is out": "v0.56.1 is out.",
        "own project version": "The doctor in maestro 0.9 now asks Git.",
        "es acabo de": "Acabo de publicar el nuevo instalador.",
        "es mergeamos": "Ayer mergeamos el cambio del doctor.",
        "es fusioné": "Ayer lo fusioné.",
        "lowercase pr #N": "See pr #42 for the patch.",
        "lowercase pr": "The implementation is in the pr from yesterday.",
        "double-spaced pull request": "The pull  request adds a doctor check.",
        "own project as prerequisite (fails closed)": "In bstack 0.56.1, start with the doctor.",
        "wrapped #N": "Landed\n#1545 adds lockfile checks.",
        "landed colon": "Landed: #1545",
        "merged as": "Merged as #1545.",
        "list number (fails closed)": "Compare the details in #3 of this list.",
        "digit-only colour (fails closed)": "Color #123456 is the accent.",
    }
    # Real prose with no PR: approved replies from 2026-12-02, and guide text
    # that an over-wide rule refused in review.
    CONTROLS = (
        "I have seen the same pull in rule files for coding agents. A list of things never to do "
        "reads like a setpoint, but the only thing measuring against it is the model that is writing.",
        "Un script que devuelve 0 cuando falla es peor que uno ruidoso, porque el agente lee el "
        "silencio como éxito.",
        "Claude Code v2.1.333 reads REVIEW.md from the default branch, so a branch cannot loosen its own review.",
        "Lesson number 1 from a year of agent logs: two-thirds of sessions ended without a commit.",
        "Compare the details in number 3 of this list.",
        "In Python 3.12.1, create a virtual environment before you install anything.",
        "Set the accent to #1a2b3c and keep the contrast above 4.5.",
        "OpenPR and a product requirements doc (PRD) are different tools.",
        "The two CSVs were merged by customer ID.",
        "Before you merge! Colour #a1b2c3 is the accent we use.",
        "my-bstack 0.56.1 is a fork with its own changelog.",
    )

    def test_declined_originals_fail_in_both_languages(self):
        self.assertTrue(xg.check_draft(self.DECLINED_EN, "original", own_projects=OWN))
        self.assertTrue(xg.check_draft(self.DECLINED_ES, "original", own_projects=OWN))
        self.assertTrue(xg.pr_problems(self.DECLINED_SELF_REPLY))

    def test_each_pr_form_is_caught(self):
        for name, text in self.PR_FORMS.items():
            with self.subTest(name):
                self.assertTrue(xg.check_draft(text, "original", own_projects=OWN), name)

    def test_controls_pass(self):
        for text in self.CONTROLS:
            with self.subTest(text[:30]):
                self.assertEqual(xg.check_draft(text, "original", own_projects=OWN), [])

    def test_project_names_match_whole_names_only(self):
        self.assertTrue(xg.pr_problems("We moved to .NET 9.0 last week.", (".NET",)))
        self.assertEqual(xg.pr_problems("We moved to ASP.NET 9.0 last week.", (".NET",)), [])

    def test_a_version_of_someone_elses_tool_is_not_release_news(self):
        self.assertEqual(xg.pr_problems("In bstack 0.56.1, open the doctor.", ()), [])
        self.assertTrue(xg.pr_problems("In bstack 0.56.1, open the doctor.", OWN))

    def test_replies_keep_their_rules(self):
        # The PR rule binds originals; a reply that mentions a PR is judged by the voice rules only.
        self.assertEqual(xg.check_draft("Is that PR going into the default branch too?", "reply"), [])

    def test_hash_number_names_its_fix(self):
        msg = xg.pr_problems("#12 lesson: distrust the check that never fails.")[0]
        self.assertIn("number 3", msg)

    def test_error_names_the_fix(self):
        msg = xg.check_draft(self.DECLINED_EN, "original", own_projects=OWN)[0]
        self.assertIn("whole idea, a demo or a guide", msg)


# A real 1x1 PNG (IHDR, IDAT, IEND), not a bare signature.
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x00\x00\x00\x00:~\x9bU"
       b"\x00\x00\x00\nIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82")
MP4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 64
WAV = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 64


class OriginalPiece(unittest.TestCase):
    def _piece(self, tmp: pathlib.Path, **over) -> pathlib.Path:
        d = tmp / "piece"
        (d / "media").mkdir(parents=True)
        (d / "post.txt").write_text(
            "Most agent rule files grow by addition. I pruned ours by asking which line a check "
            "could enforce instead, and the file shrank by a third. Here is the method, step by step."
        )
        (d / "self-reply.txt").write_text("The full guide, with the scripts: https://broomva.tech/guides/prune-rules")
        (d / "media" / "1.png").write_bytes(PNG)
        spec = {
            "value": "guide",
            "reader_gets": "A method to cut a rules file to what a check cannot enforce, with the script.",
            "post": "post.txt",
            "self_reply": "self-reply.txt",
            "media": [{"path": "media/1.png", "alt": "Before and after line counts of the rules file"}],
        }
        spec.update(over)
        (d / "piece.json").write_text(json.dumps(spec))
        return d

    def _set(self, d: pathlib.Path, **over) -> None:
        spec = json.loads((d / "piece.json").read_text())
        spec.update(over)
        (d / "piece.json").write_text(json.dumps(spec))

    def test_a_ready_piece_passes(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(xg.check_original(self._piece(pathlib.Path(t))), [])

    def test_shape_failures(self):
        cases = {
            "no media": {"media": []},
            "kind": {"value": "announcement"},
            "reader_gets short": {"reader_gets": "A PR."},
            "reader_gets not a string": {"reader_gets": {"text": "x" * 80}},
            "missing file": {"media": [{"path": "media/none.png", "alt": "x"}]},
            "no alt": {"media": [{"path": "media/1.png"}]},
            "null alt": {"media": [{"path": "media/1.png", "alt": None}]},
            "outside": {"media": [{"path": "../escape.png", "alt": "x"}]},
            "type": {"media": [{"path": "post.txt", "alt": "x"}]},
            "post outside": {"post": "../outside.txt"},
        }
        for name, over in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as t:
                (pathlib.Path(t) / "outside.txt").write_text("A whole guide, honestly.")
                self.assertTrue(xg.check_original(self._piece(pathlib.Path(t), **over)), name)

    def test_post_symlink_out_of_the_folder_fails(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            (pathlib.Path(t) / "outside.txt").write_text("A whole guide, honestly.")
            (d / "post.txt").unlink()
            (d / "post.txt").symlink_to(pathlib.Path(t) / "outside.txt")
            self.assertTrue(any(p.startswith("post:") for p in xg.check_original(d)))

    def test_files_that_are_not_their_extension_fail(self):
        for name, data in {"1.webp": WAV, "1.mp4": b"plain text, not a video", "1.png": b"not a png at all"}.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as t:
                d = self._piece(pathlib.Path(t))
                (d / "media" / name).write_bytes(data)
                self._set(d, media=[{"path": f"media/{name}", "alt": "x"}])
                self.assertTrue(any("signature" in p for p in xg.check_original(d)), name)

    def test_a_video_header_passes_alone(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            (d / "media" / "1.mp4").write_bytes(MP4)
            self._set(d, media=[{"path": "media/1.mp4"}])
            self.assertEqual(xg.check_original(d), [])

    def test_video_and_images_do_not_mix(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            (d / "media" / "2.mp4").write_bytes(MP4)
            self._set(d, media=[{"path": "media/1.png", "alt": "x"}, {"path": "media/2.mp4"}])
            self.assertTrue(any("one GIF or video" in p for p in xg.check_original(d)))

    def test_invalid_utf8_is_a_problem_not_a_crash(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            (d / "post.txt").write_bytes(b"\xff\xfe broken")
            self.assertTrue(any("UTF-8" in p for p in xg.check_original(d)))
            (d / "piece.json").write_bytes(b"\xff\xfe")
            self.assertTrue(xg.check_original(d))

    def test_the_declined_piece_fails(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            (d / "post.txt").write_text(Originals.DECLINED_EN)
            (d / "self-reply.txt").write_text(Originals.DECLINED_SELF_REPLY)
            problems = xg.check_original(d, own_projects=OWN)
            self.assertTrue(any(p.startswith("post:") for p in problems))
            self.assertTrue(any(p.startswith("self_reply:") for p in problems))

    def test_ready_binds_the_review_to_these_files(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            self.assertTrue(any(p.startswith("review:") for p in xg.check_original(d, ready=True)))
            spec = json.loads((d / "piece.json").read_text())
            digest = xg.piece_digest(d, spec)
            self._set(d, review={"by": "codex", "record": "https://example.org/r/1", "verdict": "REVISE", "digest": digest})
            self.assertTrue(any("has not passed" in p for p in xg.check_original(d, ready=True)))
            self._set(d, review={"by": "codex", "record": "https://example.org/r/1", "verdict": "PASS", "digest": digest})
            self.assertEqual(xg.check_original(d, ready=True), [])
            for change in ({"reader_gets": "A different promise to the reader, long enough to pass."},
                           {"value": "idea"},
                           {"media": [{"path": "media/1.png", "alt": "Other alt text"}]}):
                with self.subTest(change):
                    self._set(d, **{**spec, **change, "review": {"by": "codex", "record": "https://example.org/r/1", "verdict": "PASS", "digest": digest}})
                    self.assertTrue(any("changed after the review" in p for p in xg.check_original(d, ready=True)))
            self._set(d, **{**spec, "review": {"by": "codex", "record": "https://example.org/r/1", "verdict": "PASS", "digest": digest}})
            self.assertEqual(xg.check_original(d, ready=True), [])
            (d / "post.txt").write_text((d / "post.txt").read_text() + " Edited after review.")
            self.assertTrue(any("changed after the review" in p for p in xg.check_original(d, ready=True)))

    def test_malformed_and_unreadable_inputs_are_problems(self):
        for media in (True, 1, "media/1.png", [None]):
            with self.subTest(media=media), tempfile.TemporaryDirectory() as t:
                d = self._piece(pathlib.Path(t), media=media)
                self.assertTrue(xg.check_original(d))
                out = subprocess.run([sys.executable, "-I", str(SCRIPT), "check-original", str(d)], capture_output=True, text=True)
                self.assertEqual(out.returncode, 1, out.stderr)
                self.assertFalse(json.loads(out.stdout)["ok"])

    def test_text_named_mp4_with_a_free_box_fails(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            (d / "media" / "1.mp4").write_bytes(b"the free text in this file")
            self._set(d, media=[{"path": "media/1.mp4"}])
            self.assertTrue(any("signature" in p for p in xg.check_original(d)))

    def test_duplicate_attachment_and_two_links_fail(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t), media=[{"path": "media/1.png", "alt": "x"}, {"path": "media/1.png", "alt": "x"}])
            self.assertTrue(any("attached twice" in p for p in xg.check_original(d)))
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            (d / "self-reply.txt").write_text("Guide: https://broomva.tech/a and repo: https://github.com/broomva/b")
            self.assertTrue(any("exactly one link" in p for p in xg.check_original(d)))
            (d / "self-reply.txt").write_text("Guide: https://broomva.tech/a and the demo at example.com/demo")
            self.assertTrue(any("bare host" in p for p in xg.check_original(d)))
            (d / "self-reply.txt").write_text("The full guide is on the site.")
            self.assertTrue(any("exactly one link" in p for p in xg.check_original(d)))
            (d / "self-reply.txt").write_text("The full guide: https://.")
            self.assertTrue(any("not a full https:// link" in p for p in xg.check_original(d)))

    def test_verify_publish_gates_an_original_on_its_piece(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            spec = json.loads((d / "piece.json").read_text())
            self._set(d, review={"by": "codex", "record": "https://example.org/r/1", "verdict": "PASS", "digest": xg.piece_digest(d, spec)})
            post = (d / "post.txt").read_text()
            expected = pathlib.Path(t) / "expected.json"
            base = {"handle": "owner", "signed_in": "owner", "account_verified": True,
                    "owner_answer": "publish D1", "draft_id": "D1", "draft_ids": ["D1"], "text": post}

            def run(extra):
                expected.write_text(json.dumps({**base, **extra}))
                return subprocess.run([sys.executable, "-I", str(SCRIPT), "verify-publish", str(expected)],
                                      capture_output=True, text=True)

            self.assertEqual(run({}).returncode, 1)  # no piece: an original cannot be authorized
            ready = {"piece": str(d), "attachments": 1, "box_text": post}
            self.assertEqual(run(ready).returncode, 0)
            self.assertEqual(run({**ready, "attachments": 0}).returncode, 1)
            self.assertEqual(run({k: v for k, v in ready.items() if k != "box_text"}).returncode, 1)  # no readback
            self.assertEqual(run({**ready, "text": "PR#42 adds a check.", "box_text": "PR#42 adds a check."}).returncode, 1)
            self.assertEqual(run({**ready, "parent_id": " "}).returncode, 1)  # blank is not a parent
            self.assertEqual(run({"parent_id": " ", "text": "PR #814 lands."}).returncode, 1)
            self.assertEqual(run({**ready, "own_projects": "arcan"}).returncode, 1)  # not a list
            self.assertEqual(run({**ready, "own_projects": [True]}).returncode, 1)
            for bad in (True, -1, "1"):
                with self.subTest(attachments=bad):
                    self.assertEqual(run({**ready, "attachments": bad}).returncode, 1)

    def test_alt_text_follows_the_pr_rule(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t), media=[{"path": "media/1.png", "alt": "The chart shows the fix in pull request #1545"}])
            self.assertTrue(any("alt text:" in p for p in xg.check_original(d)))

    def test_bad_strings_are_problems(self):
        for media in ([{"path": "media/\x00.png", "alt": "x"}], [{"path": "media/1.png", "alt": "\ud800"}]):
            with self.subTest(media=media), tempfile.TemporaryDirectory() as t:
                d = self._piece(pathlib.Path(t), media=media)
                self.assertTrue(xg.check_original(d))
                for extra in ([], ["--ready"]):
                    out = subprocess.run([sys.executable, "-I", str(SCRIPT), "check-original", *extra, str(d)],
                                         capture_output=True, text=True)
                    self.assertEqual(out.returncode, 1, out.stderr)
                    self.assertEqual(out.stderr, "")
                    self.assertFalse(json.loads(out.stdout)["ok"])

    def test_self_reply_has_exactly_one_full_https_link(self):
        ok = ("The guide: https://broomva.tech/guides/prune-rules",
              'The guide: "https://broomva.tech/guides/prune-rules"',
              "The guide is here: https://broomva.tech/guides/prune-rules!",
              "Repo: https://github.com/broomva/skills (see the README).",
              'The guide: "https://broomva.tech"',
              "The guide: https://broomva.tech!",
              "Demo: https://www.youtube.com/watch?v=dQw4w9WgXcQ",
              "Guide: https://www.broomva.tech/guides/prune-rules",
              "Guide: HTTPS://WWW.broomva.tech/guide",
              "Repo: https://github.com/broomva/www.broomva.tech",
              "Guide: https://broomva.tech/docs/www.conf",
              "Guide: https://sub.www.broomva.tech/guide",
              "Guide (https://broomva.tech/guide).",
              "Guide: https://broomva.tech/#section")
        for text in ok:
            with self.subTest(text=text):
                self.assertEqual(xg.self_reply_link_problems(text), [])
        bad = ("The guide: https://.",
               "The guide: http://broomva.tech/guide",
               "The guide: a-.com/foo",
               "The guide: broomva.tech:8080/a and broomva.tech:8080/b",
               "Write to user@broomva.tech for the guide.",
               "Guide: https://broomva.tech/a and demo: https://broomva.tech/b",
               "Guide: https://broomva.tech/a and the demo at example.com/demo",
               "The full guide is on the site.",
               "Guide: https://broomva.tech/a,https://evil.com/b",
               "Guide: https://broomva.tech/ahttps://evil.com/b",
               "Guide: https://broomva.tech/a,www.evil.com",
               "Guide: https://www.broomva.tech/a,www.evil.com",
               "Guide: https://broomva.tech/a,://www.evil.com",
               "Guide: https://broomva.tech/1://www.evil.com",
               "Guide: (https://broomva.tech/a)://www.evil.com",
               "Guide: https://broomva.tech/a,://WWW.evil.com",
               "Guide: https://broomva.tech/a,//www.evil.com",
               "Guide: https://broomva.tech/a,example.com",
               'Guide: "https://broomva.tech/a",example.com',
               "Guide: (https://broomva.tech/a),example.com",
               "Guide: https://broomva.tech/a,mailto:a@evil.com",
               "Checkhttps://www.broomva.tech/a",
               "Guide: https://broomva.tech/a and WWW.evil.com",
               "Guide: https://broomva.tech/a and ://www.evil.com",
               "Guide: https://broomva.tech#/evil.com",
               "Guide: https://broomva.tech:\u0664\u0664\u0663/evil.com",
               "Guide: https://broomva.tech:443443/a")
        for text in bad:
            with self.subTest(text=text):
                self.assertTrue(xg.self_reply_link_problems(text))

    def test_unicode_digits_are_not_a_parent(self):
        with tempfile.TemporaryDirectory() as t:
            expected = pathlib.Path(t) / "expected.json"
            for parent in ("²", "٣", "①"):
                with self.subTest(parent=parent):
                    expected.write_text(json.dumps({"handle": "owner", "signed_in": "owner", "account_verified": True,
                                                    "owner_answer": "publish D1", "draft_id": "D1", "draft_ids": ["D1"],
                                                    "text": "PR #814 lands.", "parent_id": parent}))
                    out = subprocess.run([sys.executable, "-I", str(SCRIPT), "verify-publish", str(expected)],
                                         capture_output=True, text=True)
                    self.assertEqual(out.returncode, 1, out.stdout)

    def test_bad_config_exits_with_a_message(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            cfg = pathlib.Path(t) / "cfg.json"
            for content in (None, "[]", "{nope"):
                with self.subTest(content=content):
                    if content is None:
                        cfg.unlink(missing_ok=True)
                    else:
                        cfg.write_text(content)
                    out = subprocess.run([sys.executable, "-I", str(SCRIPT), "check-original", "--config", str(cfg), str(d)],
                                         capture_output=True, text=True)
                    self.assertNotEqual(out.returncode, 0)
                    self.assertNotIn("Traceback", out.stderr)

    def test_helper_refuses_a_bool_count(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            spec = json.loads((d / "piece.json").read_text())
            self._set(d, review={"by": "codex", "record": "https://example.org/r/1", "verdict": "PASS", "digest": xg.piece_digest(d, spec)})
            post = (d / "post.txt").read_text()
            self.assertEqual(xg.original_publish_problems(d, post, 1), [])
            self.assertTrue(xg.original_publish_problems(d, post, True))
            self.assertTrue(xg.original_publish_problems(d, post, -1))

    def test_own_projects_must_be_a_list_of_strings(self):
        self.assertEqual(xg.own_projects_value(["arcan"]), ("arcan",))
        for bad in ("arcan", True, [True], [""], ["  "], ["arc\x00an"], ["\ud800"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                xg.own_projects_value(bad)

    def test_receipt_forms(self):
        for good in ("https://github.com/broomva/skills/pull/361#issuecomment-1", "t3-thread://v2/abc/thread:x",
                     "HTTPS://example.org/r/1", "https://example.org?review=1"):
            self.assertTrue(xg._REVIEW_RECORD_RE.fullmatch(good), good)
        for bad in ("https://github.com", "https://example.org/", "https://---.com/r", "http://example.org/r/1",
                    "https://...", "https:///review", "link"):
            self.assertFalse(xg._REVIEW_RECORD_RE.fullmatch(bad), bad)

    def test_review_needs_a_receipt(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            spec = json.loads((d / "piece.json").read_text())
            self._set(d, review={"verdict": "PASS", "digest": xg.piece_digest(d, spec)})
            self.assertTrue(any("receipt" in p for p in xg.check_original(d, ready=True)))
            for by, record in (("  ", "https://example.org/r/1"), ("codex", "  "), ("codex", "link"),
                               ("codex", "https://..."), ("codex", "https:///review"), ("codex", "http://example.org/r/1")):
                with self.subTest(by=by, record=record):
                    self._set(d, review={"by": by, "record": record, "verdict": "PASS", "digest": xg.piece_digest(d, spec)})
                    self.assertTrue(any("receipt" in p for p in xg.check_original(d, ready=True)))

    def test_manifest_link_out_of_the_folder_fails(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            outside = pathlib.Path(t) / "outside.json"
            outside.write_text((d / "piece.json").read_text())
            (d / "piece.json").unlink()
            (d / "piece.json").symlink_to(outside)
            self.assertTrue(any("not a link" in p for p in xg.check_original(d)))

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            ok = subprocess.run([sys.executable, "-I", str(SCRIPT), "check-original", str(d)], capture_output=True)
            self.assertEqual(ok.returncode, 0, ok.stdout)
            self.assertEqual(len(json.loads(ok.stdout)["digest"]), 64)
            (d / "post.txt").write_bytes(b"\xff\xfe broken")
            bad = subprocess.run([sys.executable, "-I", str(SCRIPT), "check-original", str(d)], capture_output=True)
            self.assertEqual(bad.returncode, 1)
            self.assertFalse(json.loads(bad.stdout)["ok"])


class Boundary(unittest.TestCase):
    """P20 round 4 on skills#361 (STRUCTURAL): every CLI input passes one
    reader and one schema. A malformed input yields JSON problems (or a clean
    exit message), never a traceback, and never ok: true."""

    BAD = [None, True, 0, -1, [], [[]], {}, "", "  ", "\x00", "\ud800", "²", "x" * 5]

    def _piece(self, root: pathlib.Path) -> pathlib.Path:
        d = root / "piece"
        (d / "media").mkdir(parents=True)
        (d / "post.txt").write_text("A whole guide to pruning a rules file, with the script and the before and after.")
        (d / "self-reply.txt").write_text("The guide: https://broomva.tech/guides/prune-rules")
        (d / "media" / "1.png").write_bytes(PNG)
        spec = {"value": "guide", "reader_gets": "A method to cut a rules file to what a check cannot enforce.",
                "post": "post.txt", "self_reply": "self-reply.txt",
                "media": [{"path": "media/1.png", "alt": "Before and after line counts"}]}
        spec["review"] = {"by": "codex", "record": "https://example.org/r/1", "verdict": "PASS",
                          "digest": xg.piece_digest(d, spec)}
        (d / "piece.json").write_text(json.dumps(spec))
        return d

    def _run(self, *argv: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-I", str(SCRIPT), *argv], capture_output=True, text=True)

    def _no_crash(self, out: subprocess.CompletedProcess, label: str) -> None:
        """A refusal is exit 1, a JSON body with ok: false and named problems, and nothing on stderr."""
        self.assertEqual(out.returncode, 1, f"{label}: {out.stderr[-300:]}")
        self.assertEqual(out.stderr, "", label)
        body = json.loads(out.stdout)
        self.assertFalse(body["ok"], label)
        self.assertTrue(body["problems"], label)

    def test_every_piece_field_is_validated(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            good = json.loads((d / "piece.json").read_text())
            self.assertEqual(self._run("check-original", "--ready", str(d)).returncode, 0)
            for key in ("value", "reader_gets", "post", "self_reply", "media", "review"):
                for bad in self.BAD:
                    if key == "self_reply" and bad is None:
                        continue  # an absent self-reply is allowed
                    spec = {**good, key: bad}
                    (d / "piece.json").write_text(json.dumps(spec))
                    for extra in ([], ["--ready"]):
                        if key == "review" and not extra:
                            continue  # the review is read only by --ready
                        self._no_crash(self._run("check-original", *extra, str(d)), f"{key}={bad!r} {extra}")
            (d / "piece.json").write_text(json.dumps(good))
            (d / "post.txt").write_text("A whole guide\x00 with a NUL inside it, long enough to read.")
            self._no_crash(self._run("check-original", str(d)), "NUL in post")

    def test_every_expected_and_live_field_is_validated(self):
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t)
            expected, live = root / "expected.json", root / "live.json"
            base = {"handle": "owner", "signed_in": "owner", "account_verified": True, "owner_answer": "publish D1",
                    "draft_id": "D1", "draft_ids": ["D1"], "text": "Exact", "parent_id": "9", "prior_parent_ids": []}
            good_live = {"author": "owner", "text": "Exact", "parent_id": "9"}
            expected.write_text(json.dumps(base))
            live.write_text(json.dumps(good_live))
            self.assertEqual(self._run("verify-publish", str(expected), str(live)).returncode, 0)
            for key in ("handle", "text", "signed_in", "owner_answer", "draft_id", "draft_ids", "box_text",
                        "parent_id", "prior_parent_ids", "piece", "attachments", "own_projects"):
                for bad in self.BAD:
                    if bad is None and key not in ("handle", "text"):
                        continue  # optional fields may be absent
                    if key == "parent_id" and bad == "":
                        continue  # empty parent means an original, refused below without a piece
                    if key in ("prior_parent_ids", "draft_ids", "own_projects") and bad == []:
                        continue  # an empty list is valid
                    if key in ("piece", "attachments") and bad in ("x" * 5, 0):
                        continue  # only read for an original
                    if bad in ("", "x" * 5) and key in ("signed_in", "owner_answer", "draft_id", "box_text", "piece"):
                        continue  # a plain string is a valid value for these; the gate judges its content
                    expected.write_text(json.dumps({**base, key: bad}))
                    # a wrong type fails the schema; a wrong value fails the reply gate itself
                    self._no_crash(self._run("verify-publish", str(expected), str(live)), f"{key}={bad!r}")
            expected.write_text(json.dumps(base))
            for key in ("author", "text", "parent_id"):
                for bad in self.BAD:
                    live.write_text(json.dumps({**good_live, key: bad}))
                    self._no_crash(self._run("verify-publish", str(expected), str(live)), f"live {key}={bad!r}")

    def test_original_mode_refuses_every_bad_field(self):
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t)
            d = self._piece(root)
            expected = root / "expected.json"
            post = (d / "post.txt").read_text()
            base = {"handle": "owner", "signed_in": "owner", "account_verified": True, "owner_answer": "publish D1",
                    "draft_id": "D1", "draft_ids": ["D1"], "text": post, "box_text": post, "piece": str(d),
                    "attachments": 1}
            expected.write_text(json.dumps(base))
            self.assertEqual(self._run("verify-publish", str(expected)).returncode, 0)
            for key in ("box_text", "piece", "attachments", "own_projects", "text"):
                for bad in self.BAD:
                    if key == "own_projects" and bad in (None, []):
                        continue  # absent or empty: no own projects
                    expected.write_text(json.dumps({**base, key: bad}))
                    self._no_crash(self._run("verify-publish", str(expected)), f"original {key}={bad!r}")

    def test_duplicate_and_classification_share_one_id(self):
        with tempfile.TemporaryDirectory() as t:
            expected = pathlib.Path(t) / "expected.json"
            base = {"handle": "owner", "signed_in": "owner", "account_verified": True, "owner_answer": "publish D1",
                    "draft_id": "D1", "draft_ids": ["D1"], "text": "Exact"}
            for parent, prior in ((" 123 ", ["123"]), ("123", [" 123 "])):
                expected.write_text(json.dumps({**base, "parent_id": parent, "prior_parent_ids": prior}))
                out = self._run("verify-publish", str(expected))
                self.assertEqual(out.returncode, 1)
                self.assertTrue(any("duplicate" in p for p in json.loads(out.stdout)["problems"]))
            expected.write_text(json.dumps({**base, "parent_id": "123", "prior_parent_ids": "123"}))
            self._no_crash(self._run("verify-publish", str(expected)), "scalar prior")

    def test_blank_draft_id_alone_is_refused_by_the_schema(self):
        _, problems = xg.validate_expected({"handle": "owner", "text": "Exact", "parent_id": "9",
                                            "owner_answer": "all", "draft_id": "   ", "draft_ids": ["D1"]})
        self.assertTrue(any("draft_id: not blank" in p for p in problems))

    def test_empty_piece_path_is_refused(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            out = subprocess.run([sys.executable, "-I", str(SCRIPT), "check-original", ""], capture_output=True,
                                 text=True, cwd=d)
            self._no_crash(out, "empty piece path from inside a piece")

    def test_print_never_emits_invalid_utf8(self):
        script = ("import sys; sys.path.insert(0, sys.argv[1]); import x_growth as xg; "
                  "xg._print({'ok': False, 'problems': ['bad-\\udcff.png is not a png']})")
        out = subprocess.run([sys.executable, "-I", "-c", script, str(SCRIPT.parent)], capture_output=True,
                             env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertFalse(json.loads(out.stdout.decode("utf-8"))["ok"])

    def test_blank_draft_ids_and_empty_paths_are_refused(self):
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t)
            expected = root / "expected.json"
            base = {"handle": "owner", "signed_in": "owner", "account_verified": True, "text": "Exact",
                    "parent_id": "9", "prior_parent_ids": []}
            for extra in ({"owner_answer": "publish D1", "draft_id": "D1", "draft_ids": ["D1", "   "]},
                          {"owner_answer": "all", "draft_id": "   ", "draft_ids": ["   "]}):
                expected.write_text(json.dumps({**base, **extra}))
                self._no_crash(self._run("verify-publish", str(expected)), str(extra))
            expected.write_text(json.dumps({**base, "owner_answer": "publish D1", "draft_id": "D1", "draft_ids": ["D1"]}))
            self._no_crash(self._run("verify-publish", str(expected), ""), "empty live path")
            d = self._piece(root)
            out = self._run("check-original", "--config", "", str(d))
            self.assertNotEqual(out.returncode, 0)
            self.assertNotIn("Traceback", out.stderr)

    def test_undecodable_media_target_keeps_the_output_valid(self):
        with tempfile.TemporaryDirectory() as t:
            d = self._piece(pathlib.Path(t))
            target = os.fsdecode(bytes(d / "media") + b"/bad-\xff.png")
            try:
                pathlib.Path(target).write_bytes(b"not a png")
            except OSError:
                self.skipTest("this filesystem refuses non-UTF-8 file names (APFS); _print is covered directly")
            (d / "media" / "1.png").unlink()
            (d / "media" / "1.png").symlink_to(target)
            out = subprocess.run([sys.executable, "-I", str(SCRIPT), "check-original", str(d)], capture_output=True,
                                 env={**os.environ, "LC_ALL": "en_US.UTF-8", "LANG": "en_US.UTF-8", "PYTHONIOENCODING": "utf-8"})
            self.assertEqual(out.returncode, 1)
            self.assertEqual(out.stderr, b"")
            self.assertFalse(json.loads(out.stdout.decode("utf-8"))["ok"])

    def test_unreadable_and_hostile_files(self):
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t)
            bad_utf8 = root / "bad.json"
            bad_utf8.write_bytes(b"\xff\xfe{}")
            huge = root / "huge.json"
            huge.write_text('{"handle": ' + "9" * 4500 + "}")
            for f in (bad_utf8, huge, root / "missing.json"):
                self._no_crash(self._run("verify-publish", str(f)), f.name)
            for f in (bad_utf8, root / "missing.json"):  # huge.json is valid draft text
                self._no_crash(self._run("check-draft", "--kind", "original", str(f)), f.name)
            for raw in (b"\xff\xfe broken", b"", b"   \n", b"A draft with a \x00 inside"):
                out = subprocess.run([sys.executable, "-I", str(SCRIPT), "check-draft", "--kind", "original", "-"],
                                     input=raw, capture_output=True)
                self.assertEqual(out.returncode, 1, raw)
                self.assertEqual(out.stderr, b"", raw)
                body = json.loads(out.stdout.decode("utf-8"))
                self.assertFalse(body["ok"], raw)
                self.assertTrue(body["problems"], raw)
            weird = os.fsdecode(bytes(root) + b"/missing-\xff.txt")
            for argv in (["check-draft", "--kind", "original", weird], ["check-original", weird]):
                out = subprocess.run([sys.executable, "-I", str(SCRIPT), *argv], capture_output=True)
                self.assertEqual(out.returncode, 1, argv)
                self.assertEqual(out.stderr, b"", argv)
                self.assertFalse(json.loads(out.stdout.decode("utf-8"))["ok"], argv)
            d = self._piece(root)
            (d / "post.txt").unlink()
            (d / "post.txt").symlink_to(d / "post.txt")  # a loop
            self._no_crash(self._run("check-original", str(d)), "symlink loop")


if __name__ == "__main__":
    unittest.main()
