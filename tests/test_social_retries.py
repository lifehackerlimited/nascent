"""What social.py does when a platform doesn't take the day's post: it tries again at later refreshes that day, never
posts twice, and leaves a note for scripts/social_report.py. The platforms are faked; nothing here uses the network."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import social  # noqa: E402

PICKED = {"key": "x", "headline": "Early signal: X", "body": "What X is.", "detail": "Spotted.", "term": "X",
          "url": "https://nascent.today/signals/x/", "card_title": "t", "card_desc": "d", "tags": ["AI", "X"],
          "signal": {"slug": "x", "items": ["a long list"] * 50}}
REFUSED = "failed (400: The post you're trying to publish has an invalid link attachment. [-1/4279047])"


class Retries(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state_file = os.path.join(tmp.name, "state.json")
        self.sent, self.answers = [], {}
        env = {"BLUESKY_HANDLE": "x", "MASTODON_TOKEN": "y", "THREADS_ACCESS_TOKEN": "z", "ANTHROPIC_API_KEY": "",
               "SOCIAL_ONLY": "", "SOCIAL_POST_HOUR": ""}
        for patcher in [mock.patch.object(social, "DATA", tmp.name), mock.patch.object(social, "DRY", False),
                        mock.patch.object(social, "FORCE", False), mock.patch.dict(os.environ, env),
                        mock.patch.object(social, "pick", lambda s: dict(PICKED))] + \
                       [mock.patch.object(social, f"post_{n.lower()}", self.platform(n)) for n in ("Bluesky", "Mastodon", "Threads")]:
            patcher.start()
            self.addCleanup(patcher.stop)

    def platform(self, name):
        def post(p):
            self.sent.append((name, p))
            answer = self.answers.get(name, "posted")
            if isinstance(answer, Exception):
                raise answer
            return answer
        return post

    def refresh(self, at="2026-12-28T12:40:00+00:00", **answers):
        """One run of the site's publish job. Returns the platforms that were tried."""
        self.sent.clear()
        self.answers = answers
        now = social.datetime.fromisoformat(at)
        self.log = io.StringIO()
        with mock.patch.object(social, "NOW", now), mock.patch.object(social, "TODAY", at[:10]), contextlib.redirect_stderr(self.log):
            social.main()
        return [name for name, _ in self.sent]

    @property
    def social(self):
        with open(self.state_file) as f:
            return json.load(f)["social"]

    def test_only_the_platform_that_refused_is_tried_again(self):
        self.assertEqual(self.refresh(Threads=REFUSED), ["Bluesky", "Mastodon", "Threads"])
        self.assertEqual(self.social["missed"], {"2026-12-28": {"Threads": "refused"}})
        self.assertEqual(self.refresh("2026-12-28T13:40:00+00:00"), ["Threads"])
        self.assertEqual(self.social.get("missed"), {})        # it went out after all
        self.assertNotIn("retry", self.social)
        self.assertEqual(self.refresh("2026-12-28T14:40:00+00:00"), [])

    def test_the_rest_of_the_state_file_is_left_alone(self):
        others = {"first_seen": {"x": "2026-12-01"}, "ai": {"i1": "Why."}}
        with open(self.state_file, "w") as f:
            json.dump(others, f)
        for at, answer in (("12", REFUSED), ("13", REFUSED), ("14", "posted")):
            self.assertIn("Threads", self.refresh(f"2026-12-28T{at}:40:00+00:00", Threads=answer))
            with open(self.state_file) as f:
                state = json.load(f)
            self.assertEqual({k: state[k] for k in others}, others)

    def test_the_same_post_is_sent_again(self):
        self.refresh(Threads=REFUSED)
        self.assertNotIn("signal", self.social["retry"]["post"])  # state.json is on the website: keep it small
        first = self.sent[-1][1]
        with mock.patch.object(social, "pick", side_effect=AssertionError("must not choose another post")):
            self.refresh("2026-12-28T13:40:00+00:00")
        again = self.sent[0][1]
        self.assertEqual({k: again[k] for k in ("headline", "body", "detail", "url", "tags")},
                         {k: first[k] for k in ("headline", "body", "detail", "url", "tags")})

    def test_gives_up_after_six_later_tries(self):
        self.refresh(Threads=REFUSED)
        tried = [self.refresh(f"2026-12-28T{h}:40:00+00:00", Threads=REFUSED) for h in range(13, 21)]
        self.assertEqual(tried, [["Threads"]] * 6 + [[]] * 2)
        self.assertEqual(self.social["missed"], {"2026-12-28": {"Threads": "refused"}})

    def test_yesterdays_post_is_not_sent_today(self):
        self.refresh(Threads=REFUSED)
        self.assertEqual(self.refresh("2026-12-29T00:40:00+00:00"), [])
        self.assertEqual(self.refresh("2026-12-29T12:40:00+00:00"), ["Bluesky", "Mastodon", "Threads"])
        self.assertNotIn("retry", self.social)
        self.assertEqual(self.refresh("2026-12-29T13:40:00+00:00"), [])
        self.assertEqual(self.social["missed"], {"2026-12-28": {"Threads": "refused"}})  # and it still counts as missed

    def test_reasons_kept_are_our_words_not_the_platforms(self):
        for answer, why in ((REFUSED, "refused"), ("login failed (400)", "sign-in failed"),
                            (RuntimeError("SECRET"), "no answer"), ("failed (503: down)", "no answer")):
            with self.subTest(answer=answer):
                if os.path.exists(self.state_file):
                    os.remove(self.state_file)
                self.refresh(Threads=answer)
                self.assertEqual(self.social["missed"], {"2026-12-28": {"Threads": why}})
                self.assertNotIn("SECRET", json.dumps(self.social))

    def test_nothing_went_out_anywhere(self):
        self.refresh(Bluesky="login failed (401)", Mastodon=REFUSED, Threads=REFUSED)
        self.assertEqual(sorted(self.social["missed"]["2026-12-28"]), ["Bluesky", "Mastodon", "Threads"])
        self.assertNotIn("last_date", self.social)
        self.assertEqual(self.refresh("2026-12-28T13:40:00+00:00"), ["Bluesky", "Mastodon", "Threads"])  # as before: start over
        self.assertEqual(self.social["missed"], {})

    def test_a_platform_that_is_not_set_up_is_not_missed(self):
        self.refresh(Threads="skipped (no THREADS_ACCESS_TOKEN)")
        self.assertNotIn("retry", self.social)
        self.assertFalse(self.social.get("missed"))

    def test_posting_by_hand_settles_the_pending_try(self):
        self.refresh(Threads=REFUSED)
        with mock.patch.object(social, "FORCE", True), mock.patch.dict(os.environ, {"SOCIAL_ONLY": "bluesky"}):
            self.assertEqual(self.refresh("2026-12-28T13:10:00+00:00"), ["Bluesky"])
        self.assertEqual(self.social["retry"]["to"], ["Threads"])   # another platform: Threads is still owed the post
        with mock.patch.object(social, "FORCE", True), mock.patch.dict(os.environ, {"SOCIAL_ONLY": "threads"}):
            self.assertEqual(self.refresh("2026-12-28T13:20:00+00:00"), ["Threads"])
        self.assertEqual(self.refresh("2026-12-28T13:40:00+00:00"), [])

    def test_a_refused_test_by_hand_leaves_the_day_as_it_was(self):
        by_hand = lambda: (mock.patch.object(social, "FORCE", True), mock.patch.dict(os.environ, {"SOCIAL_ONLY": "threads"}))
        for first in (REFUSED, "posted"):
            with self.subTest(first=first):
                if os.path.exists(self.state_file):
                    os.remove(self.state_file)
                self.refresh(Threads=first)
                before = self.social
                force, only = by_hand()
                with force, only:
                    self.assertEqual(self.refresh("2026-12-28T13:10:00+00:00", Threads=REFUSED), ["Threads"])
                self.assertEqual(self.social, before)

    def test_already_there_is_not_missed(self):
        self.refresh(Threads="already posted")
        self.assertEqual(self.social["missed"], {})
        self.assertNotIn("retry", self.social)

    def test_not_being_able_to_check_keeps_the_first_reason(self):
        self.refresh(Threads=REFUSED)
        self.refresh("2026-12-28T13:40:00+00:00", Threads=social.UNSURE)
        self.assertEqual(self.social["missed"], {"2026-12-28": {"Threads": "refused"}})
        self.assertEqual(self.social["retry"]["to"], ["Threads"])

    def test_a_signal_spotted_early_is_not_the_next_days_signal_too(self):
        with mock.patch.object(social, "pick", lambda s: dict(PICKED, key="early:x", early="x")):
            self.refresh()
        self.assertEqual(self.social["posted"], {"early:x": "2026-12-28", "x": "2026-12-28"})
        self.assertEqual(self.social["early"], ["x"])

    def test_a_dry_run_writes_nothing(self):
        with mock.patch.object(social, "DRY", True):
            self.refresh(Threads="dry run", Bluesky="dry run", Mastodon="dry run")
        self.assertFalse(os.path.exists(self.state_file))

    def test_a_refresh_kept_to_another_platform_leaves_the_pending_try(self):
        self.refresh(Threads=REFUSED)
        with mock.patch.dict(os.environ, {"SOCIAL_ONLY": "bluesky"}):
            self.assertEqual(self.refresh("2026-12-28T13:40:00+00:00"), [])
        self.assertEqual(self.refresh("2026-12-28T14:40:00+00:00"), ["Threads"])

    def test_a_dry_run_leaves_the_pending_try_alone(self):
        self.refresh(Threads=REFUSED)
        before = self.social
        with mock.patch.object(social, "DRY", True):
            self.refresh("2026-12-28T13:40:00+00:00", Threads="dry run")
        self.assertEqual(self.social, before)

    def test_old_misses_are_forgotten(self):
        self.refresh(Threads=REFUSED)
        self.refresh("2027-02-10T12:40:00+00:00")
        self.assertEqual(self.social["missed"], {})


class WhatIsThere(unittest.TestCase):
    """Bluesky and Mastodon look at the account first: nothing goes out twice, or while it can't be read."""
    BLUESKY = {"BLUESKY_HANDLE": "x", "BLUESKY_APP_PASSWORD": "y"}
    MASTODON = {"MASTODON_TOKEN": "y", "MASTODON_INSTANCE": ""}

    def run_with(self, post, env, answers, **changes):
        writes = []

        def http(method, url, headers=None, body=None, timeout=30):
            if url.endswith(("createRecord", "/statuses")):
                writes.append(url)
                return 200, {"url": "https://mastodon.social/@n/1"}
            return next(a for part, a in answers if part in url)

        with mock.patch.object(social, "http", http), mock.patch.object(social, "DRY", False), mock.patch.dict(os.environ, env), \
                contextlib.redirect_stderr(io.StringIO()):
            return post(dict(PICKED, **changes)), len(writes)

    def bluesky(self, feed, **changes):
        return self.run_with(social.post_bluesky, self.BLUESKY, [("createSession", (200, {"accessJwt": "j", "did": "d"})),
                             ("getAuthorFeed", feed), ("uploadBlob", (500, "no"))], **changes)

    def mastodon(self, statuses, **changes):
        return self.run_with(social.post_mastodon, self.MASTODON, [("verify_credentials", (200, {"id": "1"})), ("limit=10", statuses)], **changes)

    def test_nothing_goes_out_while_the_account_can_not_be_read(self):
        self.assertEqual(self.bluesky((502, "down")), (social.UNSURE, 0))
        self.assertEqual(self.mastodon((502, "down")), (social.UNSURE, 0))

    def test_nothing_goes_out_twice(self):
        link = PICKED["url"] + "?utm_source=bluesky"
        there = {"feed": [{"post": {"record": {"text": "Early signal: X", "embed": {"external": {"uri": link}}}}}]}
        self.assertEqual(self.bluesky((200, there)), ("already posted", 0))
        self.assertEqual(self.mastodon((200, [{"content": f'<p>Early signal: X</p><p><a href="{link}">x</a></p>'}])), ("already posted", 0))

    def test_an_empty_account_gets_the_post(self):
        self.assertEqual(self.bluesky((200, {"feed": []})), ("posted", 1))
        self.assertEqual(self.mastodon((200, [])), ("posted", 1))

    def test_a_story_is_not_mistaken_for_any_other_post_about_the_site(self):
        """A story links to the home page, and every post of ours has a link that starts with that address."""
        story = {"url": social.BASE + "/", "headline": "Node.js 30 is out", "match": "Node.js 30 is out"}
        other = [{"content": '<p>Early signal: X</p><p><a href="https://nascent.today/signals/x/">nascent.today/signals/x/</a></p>'}]
        self.assertEqual(self.mastodon((200, other), **story), ("posted", 1))
        itself = [{"content": '<p><a href="http://node.js/"><span class="invisible">http://</span></a>x</p><p><a href="http://node.js">Node.js</a> 30 is out</p>'}]
        self.assertEqual(self.mastodon((200, itself), **story), ("already posted", 0))  # Mastodon makes a link of "Node.js"

    def test_a_story_is_recognised_by_its_headline(self):
        now = social.NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
        feed = {"items": [{"id": "i1", "ai": "Why.", "title": "Node.js 30 is out", "source": "S", "published": now}]}
        with mock.patch.object(social, "load", lambda name, default: feed if name == "feed.json" else default), \
                mock.patch.object(social, "weekly_day", lambda: None):
            p = social.pick({})
        self.assertEqual(p["match"], p["headline"])
        feed["items"][0]["title"] = "word " * 40  # cut at 140 characters, this ends in a space, which no post keeps
        with mock.patch.object(social, "load", lambda name, default: feed if name == "feed.json" else default), \
                mock.patch.object(social, "weekly_day", lambda: None):
            p = social.pick({})
        self.assertIn(p["match"], social.threads_text(dict(p, link=p["url"])).split("\n"))


class SavedPost(unittest.TestCase):
    """The post kept in state.json for the later tries, sent by the real code for each platform."""

    def test_a_weekly_post_goes_out_whole_on_a_later_try(self):
        weekly = {"key": "week:2027-W01", "campaign": "weekly", "match": "Top 3 rising signals, week to 8 January", "body": "1. A\n2. B\n3. C",
                  "headline": "Top 3 rising signals, week to 8 January", "detail": "", "question": "Which of these?", "tags": ["AI"],
                  "url": "https://nascent.today/signals/", "card_title": "t", "card_desc": "d", "card": "signals/card.png"}
        yesterday = "Early signal: X\n\nhttps://nascent.today/signals/x/"
        toots, threads, waiting, refuse = [yesterday], [yesterday], [], True

        def http(method, url, headers=None, body=None, timeout=30):
            path = social.urllib.parse.urlparse(url).path
            if path.endswith("verify_credentials") or path.endswith("/me"):
                return 200, {"id": "1"}
            if path.endswith("/me/threads"):
                return 200, {"data": [{"text": t} for t in threads]}
            if path.endswith("/statuses") and method == "GET":
                return 200, [{"content": t} for t in toots]
            if refuse and path.endswith(("/statuses", "/threads_publish")):
                return (503, "down") if path.endswith("/statuses") else (400, "no")
            if path.endswith("/statuses"):
                toots.append(json.loads(body)["status"])
            elif path.endswith("/threads"):
                waiting.append(dict(social.urllib.parse.parse_qsl(body.decode()))["text"])
            elif path.endswith("/threads_publish"):
                threads.append(waiting[-1])
            return 200, {"id": "7", "status": "FINISHED"}

        env = {"BLUESKY_HANDLE": "x", "MASTODON_TOKEN": "y", "MASTODON_INSTANCE": "", "THREADS_ACCESS_TOKEN": "z", "SOCIAL_ONLY": "", "SOCIAL_POST_HOUR": ""}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, env), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.multiple(social, DATA=d, DRY=False, FORCE=False, http=http, TODAY="2027-01-08", post_bluesky=lambda p: "posted",
                                    pick=lambda s: dict(weekly)), mock.patch.object(social.time, "sleep", lambda s: None):
            for hour in (12, 13):
                with mock.patch.object(social, "NOW", social.datetime(2027, 1, 8, hour, 40, tzinfo=social.timezone.utc)):
                    social.main()
                    self.assertEqual((len(toots), len(threads)), (1, 1) if refuse else (2, 2))
                refuse = False
        for text, site in ((toots[1], "mastodon"), (threads[1], "threads")):
            for part in (weekly["headline"], weekly["body"], weekly["question"], f"utm_source={site}&utm_medium=social&utm_campaign=weekly"):
                self.assertIn(part, text)


if __name__ == "__main__":
    unittest.main()
