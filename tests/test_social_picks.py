"""What social.py chooses to post: the "spotted early" post, the Friday top-5 and how repeats are recognised.
Nothing here talks to the network."""
import contextlib
import io
import json
import os
import sys
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import social  # noqa: E402

TODAY = date(2026, 12, 18)  # a Friday


def sig(slug, first="2026-12-08", last="2026-12-18", news=4, first_news=0, history=None, **kw):
    h = {"slug": slug, "term": slug.replace("-", " "), "first_flagged": first, "last_flagged": last,
         "stages": {"paper": 2, "code": 1, "talk": 5, "news": news}, "sources": 4, "about": "What it is.",
         "history": history or [[last, 60]]}
    if first_news is not None:
        h["first_news"] = first_news
    h.update(kw)
    return h


class EarlyTests(unittest.TestCase):
    def pick(self, history, social_state=None):
        return social.pick_early(social_state or {}, history, TODAY)

    def test_picks_signal_the_news_caught_up_with(self):
        p = self.pick([sig("solid-state-batteries")])
        self.assertEqual(p["key"], "early:solid-state-batteries")
        self.assertEqual(p["headline"], "Spotted early: Solid State Batteries")
        self.assertIn("flagged this on 8 Dec, 10 days ago", p["body"])
        self.assertIn("4 news stories mention it now", p["body"])
        self.assertEqual(p["url"], "https://nascent.today/signals/solid-state-batteries/")

    def test_needs_a_recorded_zero_at_first_flag(self):
        self.assertIsNone(self.pick([sig("a-b", first_news=None)]))  # flagged before we recorded it: can't claim it
        self.assertIsNone(self.pick([sig("a-b", first_news=2)]))     # the news already had it

    def test_needs_time_news_and_current_numbers(self):
        self.assertIsNone(self.pick([sig("a-b", first="2026-12-15")]))  # 3 days: too soon
        self.assertIsNone(self.pick([sig("a-b", news=2)]))              # not picked up enough
        self.assertIsNone(self.pick([sig("a-b", last="2026-12-14")]))   # stale counts

    def test_once_per_signal(self):
        self.assertIsNone(self.pick([sig("a-b")], {"early": ["a-b"]}))

    def test_most_news_wins(self):
        p = self.pick([sig("a-b", news=3), sig("c-d", news=9)])
        self.assertEqual(p["early"], "c-d")


class WeeklyTests(unittest.TestCase):
    def history(self, n):
        return [sig(f"term-{i}", history=[["2026-12-10", 30], ["2026-12-17", 40 + i]]) for i in range(n)]

    def test_top_five_strongest_rise_first(self):
        p = social.pick_weekly(self.history(7), TODAY)
        self.assertEqual(p["key"], "week:2026-W51")
        self.assertEqual(p["headline"], "Top 5 rising signals, week to 18 Dec")
        self.assertEqual(p["body"].split("\n")[0], "1. Term 6")
        self.assertEqual(len(p["body"].split("\n")), 5)
        self.assertEqual(p["url"], "https://nascent.today/signals/")

    def test_marks_new_signals(self):
        hist = self.history(3) + [sig("brand-new", history=[["2026-12-17", 70]])]
        self.assertIn("1. Brand New (new)", social.pick_weekly(hist, TODAY)["body"])

    def test_hashtag_is_the_weeks_most_common_subject(self):
        hist = [dict(h, topics=t) for h, t in zip(self.history(4), (["ai"], ["ai"], ["space"], ["security", "ai"]))]
        self.assertEqual(social.pick_weekly(hist, TODAY)["tags"], ["AI", "TechNews"])

    def test_skipped_when_fewer_than_three_rose(self):
        self.assertIsNone(social.pick_weekly(self.history(2), TODAY))

    def test_fits_bluesky_with_long_names(self):
        hist = [sig("a-very-long-signal-name-that-goes-on-and-on-" + str(i), history=[["2026-12-10", 30], ["2026-12-17", 50 + i]])
                for i in range(6)]
        p = social.pick_weekly(hist, TODAY)
        self.assertIsNotNone(p)
        text = social.compose(dict(p, link="nascent.today/signals"), 300)
        self.assertLessEqual(len(text), 300)
        self.assertIn(p["body"], text)  # the list is never the part that gets dropped


class LaunchDay(unittest.TestCase):
    def test_launch_day_is_a_friday_with_no_weekly_list(self):
        self.assertEqual(date(2027, 1, 15).weekday(), 4)
        self.assertIn("2027-01-15", social.NO_WEEKLY_ON)


class AlreadyTests(unittest.TestCase):
    def test_signal_posts_match_on_their_link(self):
        p = {"url": "https://nascent.today/signals/x/"}
        self.assertTrue(social.already(p, "", "https://nascent.today/signals/x/?utm_source=threads"))
        self.assertTrue(social.already(p, "see https://nascent.today/signals/x/?utm_source=mastodon"))
        self.assertFalse(social.already(p, "", "https://nascent.today/signals/y/"))

    def test_weekly_post_is_not_mistaken_for_a_signal_post(self):
        p = {"url": "https://nascent.today/signals/", "match": "Top 5 rising signals, week to 18 Dec"}
        self.assertFalse(social.already(p, "Early signal: X https://nascent.today/signals/x/", "https://nascent.today/signals/x/"))
        self.assertFalse(social.already(p, "Top 5 rising signals, week to 11 Dec"))
        self.assertTrue(social.already(p, "Top 5 rising signals, week to 18 Dec\n\n1. A"))


class PickOrderTests(unittest.TestCase):
    def run_pick(self, history, weekday_date, social_state=None, feed=None, hour=13):
        now = social.datetime(weekday_date.year, weekday_date.month, weekday_date.day, hour, tzinfo=social.timezone.utc)
        feed = feed or {"signals": [], "items": []}
        with mock.patch.object(social, "NOW", now), mock.patch.dict(os.environ, {"SOCIAL_WEEKLY_DAY": ""}), \
                mock.patch.object(social, "load", lambda name, default: history if name == "signals.json" else feed):
            return social.pick(social_state or {})

    def rising(self):
        return [sig(f"term-{i}", first_news=None, history=[["2026-12-10", 30], ["2026-12-17", 40 + i]]) for i in range(4)]

    def test_friday_posts_the_weekly_list(self):
        self.assertEqual(self.run_pick(self.rising(), TODAY)["key"], "week:2026-W51")

    def test_not_on_other_days_and_not_twice(self):
        self.assertIsNone(self.run_pick(self.rising(), date(2026, 12, 17)))
        self.assertIsNone(self.run_pick(self.rising(), TODAY, {"posted": {"week:2026-W51": "2026-12-18"}}))

    def daily(self, live, hour=13):
        """Thursday, two signals to choose from; `live` holds the ones whose page is already on the site."""
        history = [sig("new-thing", first_news=None, topics=["ai"]), sig("older-thing", first_news=None, topics=["space"])]
        feed = {"signals": [{"slug": "new-thing", "score": 80}, {"slug": "older-thing", "score": 60},
                            {"slug": "weak-thing", "score": 30}], "items": []}
        fake = lambda method, url, *a, **k: (200 if url.rstrip("/").split("/")[-1] in live else 404, b"")
        with mock.patch.object(social, "http", fake), mock.patch.object(social, "FORCE", False), \
                mock.patch.object(social, "DRY", False), contextlib.redirect_stderr(io.StringIO()):
            return self.run_pick(history, date(2026, 12, 17), feed=feed, hour=hour)

    def test_strongest_signal_with_a_live_page(self):
        p = self.daily({"new-thing", "older-thing"})
        self.assertEqual(p["key"], "new-thing")
        self.assertEqual(p["tags"], ["AI", "NewThing"])
        self.assertEqual(p["card"], "signals/new-thing/card.png")
        self.assertEqual(self.daily({"older-thing"})["key"], "older-thing")

    def test_waits_for_the_page_but_not_for_ever(self):
        self.assertIsNone(self.daily(set()))
        self.assertEqual(self.daily(set(), hour=21)["key"], "new-thing")

    def test_network_trouble_does_not_hold_the_post(self):
        def down(*a, **k):
            raise OSError("no network")
        with mock.patch.object(social, "http", down):
            self.assertTrue(social.page_is_live("https://nascent.today/signals/x/"))

    def test_spotted_early_comes_first(self):
        self.assertEqual(self.run_pick(self.rising() + [sig("c-d")], TODAY)["key"], "early:c-d")


class ComposeTests(unittest.TestCase):
    P = {"headline": "Head line.", "body": "Body words here. " * 6, "detail": "Detail.", "question": "Tried it?",
         "tags": ["AI", "InfoSec", "AgentSkills"], "link": "https://nascent.today/signals/x/?utm_source=mastodon"}

    def test_order_with_hashtags_last(self):
        text = social.compose(dict(self.P, body="Body."), 500, url_len=23)
        self.assertEqual(text, "Head line.\n\nBody.\n\nDetail.\n\nTried it?\n\n" + self.P["link"] + "\n\n#AI #InfoSec #AgentSkills")

    def test_what_goes_first_when_space_is_short(self):
        full = len(social.compose(dict(self.P, link=""), 900))
        a, b, c, d = (social.compose(dict(self.P, link=""), n) for n in (full - 1, full - 12, full - 25, 100))
        self.assertNotIn("Detail.", a)
        self.assertIn("Tried it?\n\n#AI #InfoSec #AgentSkills", a)
        self.assertTrue(b.endswith("Tried it?\n\n#AI #InfoSec"), b)
        self.assertNotIn("Tried it?", c)
        self.assertIn("…\n\n#AI #InfoSec", d)
        c = d
        self.assertLessEqual(len(c), 100)

    def test_links_count_as_23_characters_on_mastodon(self):
        long = dict(self.P, body="word " * 200)
        text = social.compose(long, 500, url_len=23)
        self.assertLessEqual(len(text) - len(long["link"]) + 23, 500)
        self.assertIn(long["link"], text)


class BlueskyTests(unittest.TestCase):
    def test_hashtags_are_marked_in_bytes(self):
        text = "Naïve #AI café “x”…\n\n#AI #AIAgents #InfoSec"
        facets = social.tag_facets(text, ["AI", "AIAgents", "InfoSec"])
        raw = text.encode()
        got = [raw[f["index"]["byteStart"]:f["index"]["byteEnd"]].decode() for f in facets]
        self.assertEqual(got, ["#AI", "#AIAgents", "#InfoSec"])
        self.assertGreater(facets[0]["index"]["byteStart"], raw.index("…".encode()))  # the ones at the end, not in a sentence
        self.assertEqual(facets[1]["features"][0], {"$type": "app.bsky.richtext.facet#tag", "tag": "AIAgents"})

    def test_what_is_sent(self):
        sent = {}

        def fake(method, url, headers=None, body=None, timeout=30):
            if url.endswith("createSession"):
                return 200, {"accessJwt": "J", "did": "did:plc:us"}
            if "getAuthorFeed" in url:
                return 200, {"feed": []}
            if url.endswith("uploadBlob"):
                sent["picture"] = body
                return 200, {"blob": {"ref": "B"}}
            sent["record"] = json.loads(body)["record"]
            return 200, {}

        p = {"key": "x", "headline": "A hook.", "body": "Why.", "detail": "", "tags": ["AI"], "card": "signals/none/card.png",
             "url": "https://nascent.today/signals/x/", "card_title": "t", "card_desc": "d"}
        env = {"BLUESKY_HANDLE": "h", "BLUESKY_APP_PASSWORD": "p"}
        with mock.patch.object(social, "http", fake), mock.patch.object(social, "DRY", False), mock.patch.dict(os.environ, env):
            self.assertEqual(social.post_bluesky(p), "posted")
        self.assertEqual(sent["record"]["text"], "A hook.\n\nWhy.\n\n#AI")
        self.assertEqual(sent["record"]["embed"]["external"]["uri"],
                         "https://nascent.today/signals/x/?utm_source=bluesky&utm_medium=social&utm_campaign=daily")
        self.assertEqual(sent["record"]["embed"]["external"]["thumb"], {"ref": "B"})
        with open(os.path.join(social.ROOT, "site", "assets", "og.png"), "rb") as f:
            self.assertEqual(sent["picture"], f.read())  # no picture of its own: the general one


if __name__ == "__main__":
    unittest.main()
