"""Tests for the one free weekly email (scripts/rising.py): what rose this week plus the week's top stories, sent once
to free digest subscribers and followers alike.
Run: python3 -m unittest discover -s tests -v      (standard library only; nothing is fetched or sent)"""
import json
import os
import sys
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import rising  # noqa: E402

rising.PACE = 0  # no waiting between fake emails

TODAY = date(2027, 1, 8)  # the week is 2-8 January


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


PORTAL = rising.portal_url()
FEED = {"items": [
    {"id": "s1", "title": "Big story", "url": "https://example.org/big", "source": "arXiv", "kind": "research",
     "published": "2027-01-06T09:00:00Z", "summary": "Why it matters.", "coverage": 4, "heat": 90},
    {"id": "s2", "title": "Small story", "url": "https://example.org/small", "source": "Lobsters", "kind": "discussion",
     "published": "2027-01-07T09:00:00Z", "summary": "Also this.", "coverage": 1, "heat": 10},
    {"id": "s3", "title": "Old story", "url": "https://example.org/old", "source": "Lobsters", "kind": "discussion",
     "published": "2026-12-20T09:00:00Z", "summary": "Too old.", "coverage": 9, "heat": 99},
]}
ARCHIVE = [{"id": "a1", "t": "Archived story", "u": "https://example.org/arch", "s": "HN", "k": "discussion",
            "p": "2027-01-03T09:00:00Z", "sm": "From the archive.", "cv": 2},
           {"id": "s2", "t": "Small story (archive copy)", "u": "https://example.org/small", "s": "Lobsters", "k": "discussion",
            "p": "2027-01-07T09:00:00Z"}]
STORIES = rising.top_stories(FEED, ARCHIVE, TODAY)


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

    def test_a_quiet_week_for_signals_still_carries_the_top_stories(self):
        msgs = rising.build_messages([follower("a@example.com", "all")], [], TODAY, STORIES)
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["subject"], "Nascent weekly: Big story")
        self.assertIn("Top stories", msgs[0]["html"])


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
        self.assertIn("What rose this week", self.zed["html"])

    def test_one_line_about_the_paid_plans(self):
        for m in self.msgs:
            self.assertIn("Team plan", m["html"])
            self.assertIn(f"{rising.SITE}/pricing/", m["html"])
            self.assertIn("£29/month", m["text"])

    def test_subject_leads_with_what_the_follower_follows(self):
        self.assertTrue(self.ada["subject"].startswith("Nascent weekly: Climber, Faller"))
        self.assertEqual(self.zed["subject"], "Nascent weekly: Brand New, Returning and 2 more")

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


class TopStories(unittest.TestCase):
    def test_the_weeks_stories_ranked_as_the_weekly_digest_always_ranked_them(self):
        self.assertEqual([i["title"] for i in STORIES], ["Big story", "Archived story", "Small story"])

    def test_stories_are_capped_and_bad_data_is_ignored(self):
        many = {"items": [{"id": str(n), "title": f"t{n}", "url": "https://example.org", "published": "2027-01-07T00:00:00Z"} for n in range(40)]}
        self.assertEqual(len(rising.top_stories(many, [], TODAY)), rising.STORIES_N)
        self.assertEqual(rising.top_stories(None, None, TODAY), [])
        self.assertEqual(rising.top_stories({"items": [None, {}, {"id": "x"}]}, ["junk", {}], TODAY), [])

    def test_a_story_link_that_is_not_http_falls_back_to_the_site(self):
        bad = dict(FEED["items"][0], url="javascript:alert(1)", title="<script>x</script>")
        html = rising.story_html(bad)
        self.assertNotIn("javascript:", html)
        self.assertNotIn("<script>", html)


class OneEmailForBothLists(unittest.TestCase):
    """Free digest subscribers (Stripe) and followers (the follow endpoint) get the same single email."""

    def setUp(self):
        self.people = rising.recipients(
            ["Digest@example.com", "both@example.com", "digest@example.com", "not an email", None],
            [follower("follow@example.com", "signal:climber"), follower("Both@Example.com", "topic:security")])
        self.msgs = rising.build_messages(self.people, HISTORY, TODAY, STORIES)
        self.by = {m["to"][0].lower(): m for m in self.msgs}

    def test_everyone_is_listed_once_whatever_the_capitalisation(self):
        self.assertEqual([r["email"] for r in self.people], ["both@example.com", "Digest@example.com", "follow@example.com"])
        self.assertEqual(len(self.msgs), 3)
        self.assertEqual(len({m["to"][0].lower() for m in self.msgs}), 3)

    def test_everyone_gets_the_risers_and_the_top_stories(self):
        for m in self.msgs:
            self.assertIn("/signals/brand-new/", m["html"])
            self.assertIn("Top stories", m["html"])
            self.assertIn("https://example.org/big", m["html"])
            self.assertIn("https://example.org/big", m["text"])
            self.assertNotIn("Old story", m["html"])

    def test_a_followers_own_signals_come_first(self):
        m = self.by["follow@example.com"]["html"]
        self.assertLess(m.index("Because you follow them"), m.index("Also rising"))
        self.assertLess(m.index("Also rising"), m.index("Top stories"))
        self.assertNotIn("Because you follow them", self.by["digest@example.com"]["html"])
        self.assertIn("Because you follow them", self.by["both@example.com"]["html"])  # followed topics apply on both lists

    def test_a_digest_subscriber_leaves_through_the_billing_portal(self):
        m = self.by["digest@example.com"]
        self.assertEqual(m["headers"], {"List-Unsubscribe": f"<{PORTAL}>"})
        self.assertIn(PORTAL, m["html"])
        self.assertIn(PORTAL, m["text"])
        self.assertNotIn("/unsubscribe?t=", m["html"])

    def test_a_follower_leaves_in_one_click(self):
        m = self.by["follow@example.com"]
        url = f"{ENDPOINT}/unsubscribe?t=tok-follow"
        self.assertEqual(m["headers"], {"List-Unsubscribe": f"<{url}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"})
        self.assertIn(url, m["html"])
        self.assertNotIn(PORTAL, m["html"])

    def test_someone_on_both_lists_gets_both_ways_out_and_is_told_to_use_both(self):
        m = self.by["both@example.com"]
        url = f"{ENDPOINT}/unsubscribe?t=tok-Both"
        for body in (m["html"], m["text"]):
            self.assertIn(url, body)
            self.assertIn(PORTAL, body)
            self.assertIn("do both", body)
        self.assertEqual(m["headers"]["List-Unsubscribe"], f"<{url}>")

    def test_no_email_carries_another_persons_unsubscribe_link(self):
        self.assertNotIn("tok-follow", self.by["both@example.com"]["html"])
        self.assertNotIn("tok-Both", self.by["follow@example.com"]["html"])
        self.assertNotIn("tok-", self.by["digest@example.com"]["html"])


class WeeklyJob(unittest.TestCase):
    """Digest subscribers always get their Monday email. Followers are added only when the switch says "send"."""

    DIGEST = ["sub1@example.com", "sub2@example.com", "ada@example.com"]
    ON = {"FOLLOW_ENDPOINT": ENDPOINT, "FOLLOW_EXPORT_KEY": "k", "RESEND_API_KEY": "re_test", "DIGEST_FROM": "Nascent <s@example.com>"}

    def run_job(self, env, followers=None, digest=None, check=False, fetch_error=None):
        followers = [follower("ada@example.com", "signal:climber"), follower("zed@example.com", "all")] if followers is None else followers
        digest = self.DIGEST if digest is None else digest
        sent = []
        base = {k: "" for k in ("WEEKLY_FOLLOWERS", "RISING_DIGEST", "FOLLOW_EXPORT_KEY", "FOLLOW_ENDPOINT", "RESEND_API_KEY", "DIGEST_FROM")}
        with mock.patch.dict(os.environ, {**base, **env}), \
                mock.patch.object(rising, "fetch_followers", return_value=followers, side_effect=fetch_error) as fetch, \
                mock.patch.object(rising, "load_history", return_value=HISTORY), \
                mock.patch.object(rising, "get_json", side_effect=lambda *a, **k: sent.append(a)) as post:
            # send() takes its poster as a default argument, so patch that too
            with mock.patch.object(rising.send, "__defaults__", (post,)):
                result = rising.mode_weekly(TODAY, digest, FEED, ARCHIVE, check=check)
        to = [m["to"][0] for call in sent for m in json.loads(call[2])]
        return result, fetch, sent, to

    def test_off_by_default_digest_subscribers_still_get_their_email(self):
        result, fetch, sent, to = self.run_job(self.ON)
        self.assertEqual(result["followers"], "off")
        fetch.assert_not_called()
        self.assertEqual(to, ["ada@example.com", "sub1@example.com", "sub2@example.com"])
        self.assertEqual(result["sent"], 3)

    def test_unknown_switch_values_are_treated_as_off(self):
        for value in ("on", "true", "1", "yes", "SEND NOW"):
            result, fetch, _, to = self.run_job({**self.ON, "WEEKLY_FOLLOWERS": value})
            self.assertEqual(result["followers"], "off", value)
            fetch.assert_not_called()
            self.assertNotIn("zed@example.com", to)

    def test_dry_run_counts_followers_but_emails_only_digest_subscribers(self):
        result, fetch, _, to = self.run_job({**self.ON, "WEEKLY_FOLLOWERS": "dry-run"})
        fetch.assert_called_once()
        self.assertEqual((result["followers"], result["follow"], result["both"], result["built"], result["sent"]), ("dry-run", 2, 1, 4, 3))
        self.assertEqual(to, ["ada@example.com", "sub1@example.com", "sub2@example.com"])

    def test_dry_run_emails_do_not_use_follower_data(self):
        _, _, sent, _ = self.run_job({**self.ON, "WEEKLY_FOLLOWERS": "dry-run"})
        self.assertNotIn("/unsubscribe?t=", sent[0][2].decode())

    def test_send_emails_both_lists_once_each(self):
        result, _, sent, to = self.run_job({**self.ON, "WEEKLY_FOLLOWERS": "send"})
        self.assertEqual(to, ["ada@example.com", "sub1@example.com", "sub2@example.com", "zed@example.com"])
        self.assertEqual((result["followers"], result["both"], result["sent"]), ("send", 1, 4))
        ada = json.loads(sent[0][2])[0]
        self.assertIn("tok-ada", ada["html"])
        self.assertIn(PORTAL, ada["html"])

    def test_followers_only_no_stripe_list(self):
        result, _, _, to = self.run_job({**self.ON, "WEEKLY_FOLLOWERS": "send"}, digest=[])
        self.assertEqual(to, ["ada@example.com", "zed@example.com"])

    def test_check_builds_everything_and_sends_nothing(self):
        for value in ("", "dry-run", "send"):
            result, _, sent, _ = self.run_job({**self.ON, "WEEKLY_FOLLOWERS": value}, check=True)
            self.assertEqual((sent, result["sent"]), ([], 0), value)
            self.assertGreaterEqual(result["built"], 3)

    def test_followers_are_left_out_without_an_endpoint_or_export_key(self):
        for missing in ("FOLLOW_ENDPOINT", "FOLLOW_EXPORT_KEY"):
            # config.json has the real endpoint now, so "no endpoint" means none there either
            with mock.patch.dict(rising.CFG, {"follow": {"endpoint": ""}}):
                result, fetch, _, to = self.run_job({**self.ON, "WEEKLY_FOLLOWERS": "send", missing: ""})
            self.assertEqual(result["followers"], "skipped", missing)
            fetch.assert_not_called()
            self.assertEqual(len(to), 3)

    def test_if_the_follow_endpoint_is_down_digest_subscribers_still_get_their_email(self):
        result, _, _, to = self.run_job({**self.ON, "WEEKLY_FOLLOWERS": "send"}, fetch_error=OSError("down"))
        self.assertEqual(result["followers"], "failed")
        self.assertEqual(to, ["ada@example.com", "sub1@example.com", "sub2@example.com"])

    def test_nothing_is_sent_without_a_key_or_sender(self):
        for missing in ("RESEND_API_KEY", "DIGEST_FROM"):
            result, _, sent, _ = self.run_job({**self.ON, "WEEKLY_FOLLOWERS": "send", missing: ""})
            self.assertEqual((sent, result["sent"]), ([], 0), missing)

    def test_one_request_per_person_with_a_weekly_key_that_follows_the_address(self):
        people = [follower(f"p{n:03d}@example.com", "all") for n in range(5)]
        env = {**self.ON, "WEEKLY_FOLLOWERS": "send"}
        result, _, sent, _ = self.run_job(env, people, digest=[])
        self.assertEqual(result["sent"], 5)
        keys = {json.loads(call[2])[0]["to"][0]: call[1]["Idempotency-Key"] for call in sent}
        self.assertEqual(len(set(keys.values())), 5)
        self.assertTrue(all(k.startswith("nascent-weekly/2027-W01/") and "@" not in k and len(k) <= 256 for k in keys.values()))
        self.assertEqual(json.loads(sent[0][2])[0]["from"], "Nascent <s@example.com>")
        # Someone who sorts first joins between two runs: nobody else's key changes.
        _, _, sent, _ = self.run_job(env, [follower("a@example.com", "all"), *people], digest=[])
        again = {json.loads(call[2])[0]["to"][0]: call[1]["Idempotency-Key"] for call in sent}
        self.assertEqual({k: v for k, v in again.items() if k in keys}, keys)

    def test_nobody_on_either_list_sends_nothing(self):
        result, _, sent, _ = self.run_job({**self.ON, "WEEKLY_FOLLOWERS": "send"}, [], digest=[])
        self.assertEqual((sent, result["sent"]), ([], 0))

    def test_the_job_log_never_contains_an_address(self):
        import io
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            self.run_job({**self.ON, "WEEKLY_FOLLOWERS": "dry-run"})
        self.assertNotIn("@", err.getvalue())
        self.assertIn("3 free digest subscriber(s), 2 confirmed follower(s), 1 on both lists: 4 people, 4 email(s) built", err.getvalue())

    def deliver(self, codes, people=("a@example.com", "b@example.com"), body=b""):
        """Send to `people`, Resend answering each request with the next of `codes` (200 = accepted)."""
        import io
        import urllib.error
        codes, tried = iter(codes), []

        def post(url, headers, data):
            tried.append(json.loads(data)[0]["to"][0])
            code = next(codes)
            if code != 200:
                raise urllib.error.HTTPError(url, code, "no", {}, io.BytesIO(body))
        msgs = [{"to": [p], "subject": "s", "html": "h"} for p in people]
        with mock.patch.object(sys, "stderr", io.StringIO()) as err:
            try:
                return rising.deliver(msgs, "k", "f", "t", post), tried, err.getvalue()
            except RuntimeError as e:
                return e, tried, err.getvalue() + str(e)

    def test_someone_already_emailed_today_is_skipped_not_an_error(self):
        self.assertEqual(self.deliver([409, 200])[0], 1)
        self.assertEqual(self.deliver([409, 409])[0], 0)
        self.assertIsInstance(self.deliver([409, 200], body=b'{"name":"concurrent_idempotent_requests"}')[0], RuntimeError)

    def test_one_failure_does_not_stop_the_others_but_fails_the_job(self):
        got, tried, log = self.deliver([500, 200])
        self.assertIsInstance(got, RuntimeError)
        self.assertEqual(len(tried), 2)
        self.assertNotIn("@", log)

    def test_an_address_resend_refuses_does_not_fail_the_job(self):
        self.assertEqual(self.deliver([422, 200])[0], 1)
        self.assertEqual(self.deliver([400, 200])[0], 1)
        self.assertIsInstance(self.deliver([422, 422])[0], RuntimeError)

    def test_a_rate_limit_is_waited_out_and_a_bad_key_stops_at_once(self):
        self.assertEqual(self.deliver([429, 200, 200])[0], 2)
        self.assertEqual(len(self.deliver([401, 200])[1]), 1)

    def test_two_subscriptions_at_one_address_both_arrive(self):
        keys = []
        rising.deliver([{"to": ["a@example.com"], "ref": "s1"}, {"to": ["A@example.com"], "ref": "s2"}], "k", "f", "t",
                       lambda u, h, d: keys.append(h["Idempotency-Key"]) or self.assertNotIn(b"ref", d))
        self.assertEqual(len(set(keys)), 2)
        first = list(keys)
        rising.deliver([{"to": ["a@example.com"], "ref": "s2"}], "k", "f", "t", lambda u, h, d: keys.append(h["Idempotency-Key"]))
        self.assertEqual(keys[-1], first[1])  # the key follows the subscription, not its place in the list

    def test_an_old_address_still_matches_what_someone_followed(self):
        sig = {"slug": "agent-harness", "aliases": ["agent-harnesses"], "topics": []}
        self.assertTrue(rising.follows(sig, ["signal:agent-harnesses"]))
        self.assertTrue(rising.follows(sig, ["signal:agent-harness"]))
        self.assertFalse(rising.follows(sig, ["signal:other"]))

    def test_only_the_heartbeat_starts_the_email_job(self):
        flows = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".github", "workflows")
        self.assertFalse(os.path.exists(os.path.join(flows, "rising.yml")))
        crons = []
        for name in os.listdir(flows):
            with open(os.path.join(flows, name)) as f:
                text = f.read()
            if "rising.py" in text or "digest.py daily" in text or 'digest.py "$JOB"' in text:
                crons += [line.split("cron:")[1].split("#")[0].strip() for line in text.splitlines() if "cron:" in line]
        self.assertEqual(crons, [])
        with open(os.path.join(flows, "heartbeat.yml")) as f:
            beat = f.read()
        with open(os.path.join(flows, "digest.yml")) as f:
            job = f.read()
        self.assertEqual(beat.count("gh workflow run digest.yml"), 1)
        self.assertIn("job=daily", beat)
        self.assertIn('run-name: "Email digests: ${{ inputs.job }}"', job)  # what the heartbeat looks for
        self.assertIn('"Email digests: daily"', beat)


class Preview(unittest.TestCase):
    def test_preview_writes_one_file_per_kind_of_reader_and_touches_no_network(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(rising, "PREVIEW_DIR", tmp), \
                mock.patch.object(rising, "load_history", return_value=HISTORY), \
                mock.patch.object(rising, "get_json", side_effect=AssertionError("preview must not use the network")):
            paths = rising.mode_preview(TODAY, FEED, ARCHIVE)
            self.assertEqual([os.path.basename(p) for p in paths],
                             ["weekly-000-digest-subscriber.html", "weekly-001-follower.html", "weekly-002-on-both-lists.html"])
            for p in paths:
                with open(p) as fh:
                    body = fh.read()
                self.assertIn("/signals/", body)
                self.assertIn("Top stories", body)
                self.assertIn("nsubscribe", body)


if __name__ == "__main__":
    unittest.main()
