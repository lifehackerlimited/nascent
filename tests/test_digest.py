"""Tests for how the daily digest job (scripts/digest.py) hands the free weekly email to scripts/rising.py.
Run: python3 -m unittest discover -s tests -v      (standard library only; Stripe, Resend and the site are all faked)"""
import os
import sys
import unittest
from datetime import datetime, timezone
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import digest  # noqa: E402

MONDAY = datetime(2027, 1, 4, 7, 7, tzinfo=timezone.utc)
TUESDAY = datetime(2027, 1, 5, 7, 7, tzinfo=timezone.utc)
FEED = {"items": [{"id": "1", "title": "A story", "url": "https://example.org/1", "source": "arXiv", "kind": "research",
                   "published": "2027-01-04T01:00:00Z", "summary": "Why."}], "signals": []}


def sub(plan, email, frequency=None, extra=()):
    return {"id": f"sub_{email}", "plan": plan, "status": "active", "name": "", "emails": [email, *extra], "keywords": [],
            "frequency": frequency or ("weekly" if plan == "free" else "daily")}


SUBS = [sub("free", "free1@example.com"), sub("free", "free2@example.com"), sub("pro", "pro-daily@example.com"),
        sub("pro", "pro-weekly@example.com", "weekly"), sub("team", "team@example.com", extra=["mate@example.com"])]


def run_daily(now, subs=SUBS, env=None):
    paid, weekly = [], []
    with mock.patch.dict(os.environ, {"STRIPE_KEY": "rk_test", "ARCHIVE_KEY": "", **(env or {})}), \
            mock.patch.object(digest, "NOW", now), \
            mock.patch.object(digest, "load_site", return_value=(FEED, [])), \
            mock.patch.object(digest, "subscribers", return_value=subs) as stripe_list, \
            mock.patch.object(digest, "send", side_effect=lambda msgs: paid.extend(m["to"][0] for m in msgs)), \
            mock.patch.object(digest.rising, "mode_weekly", side_effect=lambda *a, **k: weekly.append((a, k)) or {"followers": "send"}):
        digest.mode_daily()
    return paid, weekly, stripe_list


class MondayAndTheRestOfTheWeek(unittest.TestCase):
    def test_on_monday_free_subscribers_go_to_the_one_weekly_email_and_nowhere_else(self):
        paid, weekly, _ = run_daily(MONDAY)
        self.assertEqual(len(weekly), 1)
        (today, emails, feed, archive), kwargs = weekly[0]
        self.assertEqual(str(today), "2027-01-04")
        self.assertEqual(emails, ["free1@example.com", "free2@example.com"])  # nobody already subscribed is dropped
        self.assertIs(feed, FEED)
        self.assertFalse(kwargs.get("check"))
        self.assertFalse({"free1@example.com", "free2@example.com"} & set(paid))  # so they can't get two

    def test_paid_digests_are_unchanged(self):
        paid, _, _ = run_daily(MONDAY)
        self.assertEqual(paid, ["pro-daily@example.com", "pro-weekly@example.com", "team@example.com", "mate@example.com"])
        paid, _, _ = run_daily(TUESDAY)
        self.assertEqual(paid, ["pro-daily@example.com", "team@example.com", "mate@example.com"])

    def test_no_free_weekly_email_on_other_days(self):
        _, weekly, _ = run_daily(TUESDAY)
        self.assertEqual(weekly, [])

    def test_without_stripe_followers_can_still_get_the_weekly_email(self):
        paid, weekly, stripe_list = run_daily(MONDAY, env={"STRIPE_KEY": ""})
        stripe_list.assert_not_called()
        self.assertEqual(paid, [])
        self.assertEqual(weekly[0][0][1], [])

    def test_weekly_check_sends_nothing_itself(self):
        calls = []
        with mock.patch.dict(os.environ, {"STRIPE_KEY": "rk_test"}), \
                mock.patch.object(digest, "load_site", return_value=(FEED, [])), \
                mock.patch.object(digest, "subscribers", return_value=SUBS), \
                mock.patch.object(digest, "send", side_effect=AssertionError("weekly-check must not send paid digests")), \
                mock.patch.object(digest.rising, "mode_weekly", side_effect=lambda *a, **k: calls.append((a, k))):
            digest.mode_weekly_check()
        self.assertEqual(calls[0][0][1], ["free1@example.com", "free2@example.com"])
        self.assertTrue(calls[0][1]["check"])


class Failures(unittest.TestCase):
    """A failed job is what makes heartbeat.yml try again, so a missed email must never look like success."""

    def run_with(self, weekly=None, send=None):
        with mock.patch.dict(os.environ, {"STRIPE_KEY": "rk_test", "ARCHIVE_KEY": ""}), mock.patch.object(digest, "NOW", MONDAY), \
                mock.patch.object(digest, "load_site", return_value=(FEED, [])), \
                mock.patch.object(digest, "subscribers", return_value=SUBS), \
                mock.patch.object(digest, "send", side_effect=send), \
                mock.patch.object(digest.rising, "mode_weekly", return_value={"followers": weekly or "send"}) as w:
            try:
                digest.mode_daily()
                return None, w.call_count
            except SystemExit as e:
                return e.code, w.call_count

    def test_an_unreadable_follower_list_fails_the_job(self):
        self.assertIn("followers", self.run_with(weekly="failed")[0])
        self.assertEqual(self.run_with(), (None, 1))

    def test_a_failed_paid_digest_still_lets_the_weekly_email_go(self):
        code, calls = self.run_with(send=RuntimeError("1 of 3 emails could not be sent"))
        self.assertIn("1 of 3", code)
        self.assertEqual(calls, 1)


class Choices(unittest.TestCase):
    def test_metadata_on_the_subscription_beats_the_checkout_answers(self):
        price = {"metadata": {"nascent_plan": "pro"}}
        subscription = {"id": "s1", "status": "active", "customer": {"email": "a@example.com"}, "items": {"data": [{"price": price}]},
                        "metadata": {"keywords": "Robotics, lidar"}}
        fields = [{"key": "keywords", "text": {"value": "quantum"}}, {"key": "frequency", "dropdown": {"value": "weekly"}}]
        with mock.patch.object(digest, "stripe_list", side_effect=[[subscription], []]), \
                mock.patch.object(digest, "stripe", return_value={"data": [{"custom_fields": fields}]}):
            got = digest.subscribers()[0]
        self.assertEqual((got["keywords"], got["frequency"]), (["robotics", "lidar"], "weekly"))


class SenderDomain(unittest.TestCase):
    def test_no_example_or_doc_uses_the_old_domain(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        paths = ["README.md", "config.json", "worker/wrangler.toml", "worker/src/index.js"]
        paths += [os.path.join("scripts", f) for f in os.listdir(os.path.join(root, "scripts")) if f.endswith(".py")]
        paths += [os.path.join(".github", "workflows", f) for f in os.listdir(os.path.join(root, ".github", "workflows"))]
        for p in paths:
            with open(os.path.join(root, p), encoding="utf-8") as f:
                self.assertNotIn("nascent.news", f.read(), p)


if __name__ == "__main__":
    unittest.main()
