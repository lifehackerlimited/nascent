"""Tests for the weekly "what rose this week" email (scripts/rising.py).
Run: python3 -m unittest discover -s tests -v      (standard library only; nothing is fetched or sent)"""
import json
import os
import sys
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import rising  # noqa: E402

TODAY = date(2027, 1, 8)  # a Friday; the week is 2-8 January


def sig(slug, points, **extra):
    return {"slug": slug, "term": slug.replace("-", " "), "history": [[d, v] for d, v in points], **extra}


HISTORY = [
    sig("brand-new", [("2027-01-06", 61), ("2027-01-08", 70)], about="A new idea.", topics=["ai"],
        stages={"paper": 3, "code": 2, "talk": 4, "news": 0}),
    sig("climber", [("2026-12-30", 50), ("2027-01-01", 55), ("2027-01-07", 72)], topics=["quantum"]),
    sig("faller", [("2027-01-01", 80), ("2027-01-08", 64)], topics=["security"]),
    sig("steady", [("2027-01-01", 60), ("2027-01-05", 60)], topics=["security"]),
    sig("returning", [("2026-11-20", 66), ("2027-01-04", 58)]),
    sig("last-week-only", [("2026-12-28", 90), ("2027-01-01", 95)], topics=["ai"]),
    sig("small-rise", [("2027-01-01", 40), ("2027-01-08", 43)]),
]
ENDPOINT = "https://follow.example.com"


def follower(email, *topics):
    return {"email": email, "topics": list(topics), "unsubscribe_url": f"{ENDPOINT}/unsubscribe?t=tok-{email.split('@')[0]}"}


class WeekSignals(unittest.TestCase):
    def setUp(self):
        self.signals = rising.week_signals(HISTORY, TODAY)
        self.by = {s["slug"]: s for s in self.signals}

    def test_only_signals_scored_this_week_are_considered(self):
        self.assertNotIn("last-week-only", self.by)
        self.assertEqual(len(self.signals), 6)

    def test_change_is_measured_against_the_week_before(self):
        self.assertEqual(self.by["climber"]["change"], 17)   # 72 now, 55 at the end of last week
        self.assertEqual(self.by["faller"]["change"], -16)
        self.assertEqual(self.by["steady"]["change"], 0)

    def test_new_and_returning_signals_count_as_rising_from_zero(self):
        self.assertTrue(self.by["brand-new"]["new"])
        self.assertEqual(self.by["brand-new"]["lift"], 70)
        self.assertTrue(self.by["returning"]["back"])
        self.assertFalse(self.by["returning"]["new"])
        self.assertIsNone(self.by["returning"]["change"])

    def test_risers_are_ordered_by_how_far_they_rose_and_exclude_fallers(self):
        self.assertEqual([s["slug"] for s in rising.risers(self.signals)], ["brand-new", "returning", "climber", "small-rise"])

    def test_the_week_is_exactly_seven_days(self):
        on_edge = [sig("edge-in", [("2027-01-02", 50)]), sig("edge-out", [("2027-01-01", 50)]), sig("future", [("2027-01-09", 50)])]
        self.assertEqual([s["slug"] for s in rising.week_signals(on_edge, TODAY)], ["edge-in"])

    def test_malformed_history_is_ignored_not_fatal(self):
        junk = [None, "x", {}, {"slug": "../../etc", "term": "bad", "history": [["2027-01-08", 50]]},
                {"slug": "no-term", "history": [["2027-01-08", 50]]},
                {"slug": "odd-points", "term": "odd points", "history": [["2027-01-08", "high"], [None, 3], ["2027-01-07", 44]]}]
        got = rising.week_signals(junk, TODAY)
        self.assertEqual([(s["slug"], s["score"]) for s in got], [("odd-points", 44)])


class Selection(unittest.TestCase):
    def setUp(self):
        self.signals = rising.week_signals(HISTORY, TODAY)

    def slugs(self, topics):
        matched, top = rising.select(self.signals, topics)
        return [s["slug"] for s in matched], [s["slug"] for s in top]

    def test_following_everything_gets_the_top_risers(self):
        matched, top = self.slugs(["all"])
        self.assertEqual(matched, [])
        self.assertEqual(top, ["brand-new", "returning", "climber", "small-rise"])

    def test_a_followed_signal_comes_first_and_is_not_repeated(self):
        matched, top = self.slugs(["signal:climber"])
        self.assertEqual(matched, ["climber"])
        self.assertNotIn("climber", top)
        self.assertEqual(top, ["brand-new", "returning", "small-rise"])

    def test_a_followed_topic_matches_signals_tagged_with_it(self):
        matched, _ = self.slugs(["topic:quantum"])
        self.assertEqual(matched, ["climber"])

    def test_followed_signals_are_reported_even_when_they_fell(self):
        matched, top = self.slugs(["topic:security"])
        self.assertEqual(matched, ["faller", "steady"])  # highest score first
        self.assertNotIn("faller", top)

    def test_a_follow_with_no_activity_this_week_still_gets_the_top_risers(self):
        matched, top = self.slugs(["signal:last-week-only", "topic:space"])
        self.assertEqual(matched, [])
        self.assertEqual(len(top), 4)

    def test_lists_are_capped(self):
        many = [sig(f"s{n:02d}", [("2027-01-08", 40 + n)], topics=["ai"]) for n in range(30)]
        matched, top = rising.select(rising.week_signals(many, TODAY), ["topic:ai"])
        self.assertEqual(len(matched), rising.MATCHED_N)
        self.assertEqual(len(top), rising.TOP_N)
        self.assertFalse({s["slug"] for s in matched} & {s["slug"] for s in top})

    def test_nothing_rose_and_nothing_followed_means_no_email(self):
        quiet = [sig("faller", [("2027-01-01", 80), ("2027-01-08", 64)])]
        self.assertEqual(rising.build_messages([follower("a@example.com", "all")], quiet, TODAY), [])
        self.assertEqual(rising.build_messages([follower("a@example.com", "all")], [], TODAY), [])


class Email(unittest.TestCase):
    def setUp(self):
        self.msgs = rising.build_messages(
            [follower("zed@example.com", "all"), follower("ada@example.com", "signal:climber", "topic:security")], HISTORY, TODAY)
        self.ada, self.zed = self.msgs

    def test_one_email_per_follower_in_a_stable_order(self):
        self.assertEqual([m["to"] for m in self.msgs], [["ada@example.com"], ["zed@example.com"]])

    def test_every_email_has_that_followers_own_one_click_unsubscribe(self):
        for m, who in ((self.ada, "ada"), (self.zed, "zed")):
            url = f"{ENDPOINT}/unsubscribe?t=tok-{who}"
            self.assertEqual(m["headers"]["List-Unsubscribe"], f"<{url}>")
            self.assertEqual(m["headers"]["List-Unsubscribe-Post"], "List-Unsubscribe=One-Click")
            self.assertIn(url, m["html"])
            self.assertIn(url, m["text"])
        self.assertNotIn("tok-ada", self.zed["html"])

    def test_signals_link_to_their_signal_pages(self):
        self.assertIn(f"{rising.SITE}/signals/climber/?utm_source=rising", self.ada["html"])
        self.assertIn(f"{rising.SITE}/signals/brand-new/?utm_source=rising", self.zed["text"])

    def test_followed_signals_get_their_own_section(self):
        self.assertIn("Because you follow them", self.ada["html"])
        self.assertLess(self.ada["html"].index("Because you follow them"), self.ada["html"].index("Also rising"))
        self.assertNotIn("Because you follow them", self.zed["html"])
        self.assertIn("Rising this week", self.zed["html"])

    def test_the_footer_points_to_the_team_plan(self):
        for m in self.msgs:
            self.assertIn("Team plan", m["html"])
            self.assertIn(f"{rising.SITE}/pricing/", m["html"])
            self.assertIn("£29/month", m["text"])

    def test_subject_leads_with_what_the_follower_follows(self):
        self.assertTrue(self.ada["subject"].startswith("What rose this week: Climber, Faller"))
        self.assertTrue(self.zed["subject"].startswith("What rose this week: Brand New, Returning and 2 more"))

    def test_movement_wording(self):
        by = {s["slug"]: rising.movement(s) for s in rising.week_signals(HISTORY, TODAY)}
        self.assertEqual(by, {"brand-new": "New this week", "returning": "Back this week", "climber": "Up 17 this week",
                              "faller": "Down 16 this week", "steady": "Steady this week", "small-rise": "Up 3 this week"})

    def test_text_from_the_data_is_escaped(self):
        nasty = [sig("x-y", [("2027-01-08", 50)], about='<img src=x onerror=alert(1)> & "more"')]
        nasty[0]["term"] = "<b>x</b> y"
        m = rising.build_messages([follower("a@example.com", "all")], nasty, TODAY)[0]
        self.assertNotIn("<img", m["html"])
        self.assertNotIn("<b>x</b>", m["html"])
        self.assertIn("&lt;img src=x", m["html"])

    def test_the_same_inputs_always_build_the_same_emails(self):
        again = rising.build_messages(
            [follower("ada@example.com", "signal:climber", "topic:security"), follower("zed@example.com", "all")], HISTORY, TODAY)
        self.assertEqual(json.dumps(again), json.dumps(self.msgs))  # needed for the idempotency key to work


class Followers(unittest.TestCase):
    def test_only_confirmed_well_formed_followers_with_our_own_unsubscribe_link_are_kept(self):
        good = {"email": "ada@example.com", "topics": ["all"], "confirmed_at": "2027-01-01T00:00:00Z",
                "unsubscribe_url": f"{ENDPOINT}/unsubscribe?t=abc"}
        raw = {"followers": [
            good,
            dict(good, email="ADA@example.com"),                                   # duplicate
            dict(good, email="unconfirmed@example.com", confirmed_at=None),
            dict(good, email="not an email"),
            dict(good, email="two@example.com, three@example.com"),
            dict(good, email="evil@example.com", unsubscribe_url="https://evil.example/unsubscribe?t=abc"),
            dict(good, email="nolink@example.com", unsubscribe_url=None),
            "junk", None,
        ]}
        self.assertEqual([f["email"] for f in rising.clean_followers(raw, ENDPOINT)], ["ada@example.com"])
        for bad in (None, [], "x", {"followers": None}):
            self.assertEqual(rising.clean_followers(bad, ENDPOINT), [])


class WeeklyJob(unittest.TestCase):
    """The scheduled job must stay off unless it is switched on, and a dry run must never send."""

    def run_job(self, env, followers=None):
        followers = [follower("ada@example.com", "all")] if followers is None else followers
        sent = []
        base = {k: "" for k in ("RISING_DIGEST", "FOLLOW_EXPORT_KEY", "FOLLOW_ENDPOINT", "RESEND_API_KEY", "RISING_FROM", "DIGEST_FROM")}
        with mock.patch.dict(os.environ, {**base, **env}), \
                mock.patch.object(rising, "fetch_followers", return_value=followers) as fetch, \
                mock.patch.object(rising, "load_history", return_value=HISTORY), \
                mock.patch.object(rising, "get_json", side_effect=lambda *a, **k: sent.append(a)) as post:
            # send() takes its poster as a default argument, so patch that too
            with mock.patch.object(rising.send, "__defaults__", (post,)):
                result = rising.mode_weekly(TODAY)
        return result, fetch, sent

    ON = {"FOLLOW_ENDPOINT": ENDPOINT, "FOLLOW_EXPORT_KEY": "k", "RESEND_API_KEY": "re_test", "RISING_FROM": "Nascent <s@example.com>"}

    def test_off_by_default_even_with_every_secret_present(self):
        result, fetch, sent = self.run_job(self.ON)
        self.assertEqual(result, "off")
        fetch.assert_not_called()
        self.assertEqual(sent, [])

    def test_unknown_mode_values_are_treated_as_off(self):
        for value in ("on", "true", "1", "yes", "SEND NOW"):
            result, fetch, sent = self.run_job({**self.ON, "RISING_DIGEST": value})
            self.assertEqual((result, sent), ("off", []), value)

    def test_dry_run_builds_but_never_sends(self):
        result, fetch, sent = self.run_job({**self.ON, "RISING_DIGEST": "dry-run"})
        self.assertEqual(result, "dry-run")
        fetch.assert_called_once()
        self.assertEqual(sent, [])

    def test_skips_without_an_endpoint_or_export_key(self):
        for missing in ("FOLLOW_ENDPOINT", "FOLLOW_EXPORT_KEY"):
            result, fetch, sent = self.run_job({**self.ON, "RISING_DIGEST": "send", missing: ""})
            self.assertEqual((result, sent), ("skipped", []), missing)
            fetch.assert_not_called()

    def test_send_mode_refuses_to_run_without_a_sender(self):
        for missing in ("RESEND_API_KEY", "RISING_FROM"):
            with self.assertRaises(SystemExit):
                self.run_job({**self.ON, "RISING_DIGEST": "send", missing: ""})

    def test_send_mode_posts_batches_of_100_with_a_weekly_idempotency_key(self):
        people = [follower(f"p{n:03d}@example.com", "all") for n in range(230)]
        result, _, sent = self.run_job({**self.ON, "RISING_DIGEST": "send"}, people)
        self.assertEqual(result, "sent")
        self.assertEqual([len(json.loads(call[2])) for call in sent], [100, 100, 30])
        self.assertEqual([call[1]["Idempotency-Key"] for call in sent],
                         ["nascent-rising/2027-W01/0", "nascent-rising/2027-W01/1", "nascent-rising/2027-W01/2"])
        first = json.loads(sent[0][2])[0]
        self.assertEqual(first["from"], "Nascent <s@example.com>")
        self.assertEqual(first["to"], ["p000@example.com"])
        self.assertTrue(all(call[0] == "https://api.resend.com/emails/batch" for call in sent))

    def test_send_mode_with_no_followers_sends_nothing(self):
        result, _, sent = self.run_job({**self.ON, "RISING_DIGEST": "send"}, [])
        self.assertEqual((result, sent), ("skipped", []))

    def test_the_job_log_never_contains_an_address(self):
        import io
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            self.run_job({**self.ON, "RISING_DIGEST": "dry-run"})
        self.assertNotIn("@", err.getvalue())
        self.assertIn("1 confirmed follower(s), 1 email(s) built", err.getvalue())


class Preview(unittest.TestCase):
    def test_preview_writes_html_files_and_touches_no_network(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(rising, "PREVIEW_DIR", tmp), \
                mock.patch.object(rising, "load_history", return_value=HISTORY), \
                mock.patch.object(rising, "get_json", side_effect=AssertionError("preview must not use the network")):
            paths = rising.mode_preview()
            self.assertEqual(len(paths), 2)
            for p in paths:
                with open(p) as fh:
                    body = fh.read()
                self.assertIn("Unsubscribe in one click", body)
                self.assertIn("/signals/", body)


if __name__ == "__main__":
    unittest.main()
