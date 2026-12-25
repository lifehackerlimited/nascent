"""What social.py chooses to post: the "spotted early" post, the Friday top-5 and how repeats are recognised.
Nothing here talks to the network."""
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
    def run_pick(self, history, weekday_date, social_state=None):
        now = social.datetime(weekday_date.year, weekday_date.month, weekday_date.day, 13, tzinfo=social.timezone.utc)
        feed = {"signals": [], "items": []}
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

    def test_spotted_early_comes_first(self):
        self.assertEqual(self.run_pick(self.rising() + [sig("c-d")], TODAY)["key"], "early:c-d")


if __name__ == "__main__":
    unittest.main()
