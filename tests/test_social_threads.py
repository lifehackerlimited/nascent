"""Threads poster in social.py, with the Threads API faked (nothing here talks to the network).

social.http is swapped for a fake that answers like graph.threads.com and records every call, so the tests can
check what would have been sent and that a failure stops before publishing.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.parse
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import social  # noqa: E402

TOKEN = "TEST-THREADS-TOKEN"
POST = {
    "key": "solid-state-batteries",
    "headline": "Early signal: Solid-state batteries",
    "body": "A short description.",
    "detail": "Spotted across 4 independent source groups.",
    "url": "https://nascent.today/signals/solid-state-batteries/",
    "card_title": "t", "card_desc": "d", "tags": ["Energy", "SolidStateBatteries"],
}

REFUSED = json.dumps({"error": {"message": "Fatal", "code": -1, "type": "OAuthException", "error_subcode": 4279047,
                                "is_transient": False, "error_user_title": "Invalid link",
                                "error_user_msg": "The post you're trying to publish has an invalid link attachment."}})


class FakeThreads:
    """Answers the handful of Threads endpoints social.py uses. Override any answer per test."""

    def __init__(self, recent=None, me=(200, {"id": "1789", "username": "nascent.today"}),
                 create=(200, {"id": "C1"}), status=(200, {"status": "FINISHED", "id": "C1"}),
                 publish=(200, {"id": "P1"})):
        self.calls, self.made = [], 0
        self.answers = {"me": me, "recent": (200, {"data": recent or []}), "create": create,
                        "status": status, "publish": publish}

    def __call__(self, method, url, headers=None, body=None, timeout=30):
        parsed = urllib.parse.urlparse(url)
        query = dict(urllib.parse.parse_qsl(parsed.query))
        form = dict(urllib.parse.parse_qsl(body.decode())) if body else {}
        self.calls.append({"method": method, "path": parsed.path, "query": query, "form": form})
        assert parsed.netloc == "graph.threads.com", url
        path = parsed.path.replace("/v1.0", "")
        if method == "GET" and path == "/me":
            return self.answers["me"]
        if method == "GET" and path == "/me/threads":
            status, body = self.answers["recent"]
            if status != 200:
                return status, body
            asked = query["fields"].split(",")  # like the real one, it gives only the fields asked for
            return status, {"data": [{k: v for k, v in t.items() if k in asked} for t in body["data"]]}
        if method == "POST" and path.endswith("/threads"):
            status, body = self.answers["create"]
            self.made += 1
            return status, dict(body, id=f"C{self.made}") if status == 200 else body
        if method == "POST" and path.endswith("/threads_publish"):
            return self.answers["publish"]
        if method == "GET":
            return self.answers["status"]
        raise AssertionError(f"unexpected call {method} {url}")

    def posts(self):
        return [c for c in self.calls if c["method"] == "POST"]


class ThreadsTests(unittest.TestCase):
    def setUp(self):
        for patcher in (mock.patch.object(social, "DRY", False), mock.patch.object(social.time, "sleep", lambda s: None),
                        mock.patch.dict(os.environ, {"THREADS_ACCESS_TOKEN": TOKEN})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_with(self, fake):
        err = io.StringIO()
        with mock.patch.object(social, "http", fake), contextlib.redirect_stderr(err):
            result = social.post_threads(dict(POST))
        return result, err.getvalue()

    def test_skipped_without_token(self):
        fake = FakeThreads()
        with mock.patch.dict(os.environ, {"THREADS_ACCESS_TOKEN": ""}):
            result, _ = self.run_with(fake)
        self.assertTrue(result.startswith("skipped"))
        self.assertEqual(fake.calls, [])

    def test_posts_context_and_link(self):
        fake = FakeThreads()
        result, log = self.run_with(fake)
        self.assertEqual(result, "posted")
        create, publish = fake.posts()
        self.assertTrue(create["path"].endswith("/1789/threads"))
        self.assertEqual(create["form"]["media_type"], "TEXT")
        text = create["form"]["text"]
        link = "https://nascent.today/signals/solid-state-batteries/?utm_source=threads&utm_medium=social&utm_campaign=daily"
        self.assertEqual(text, "Early signal: Solid-state batteries\n\nA short description.\n\n"
                         "Spotted across 4 independent source groups.\n\n" + link)
        self.assertEqual(create["form"]["topic_tag"], "Energy")
        self.assertEqual(create["form"]["link_attachment"], link)
        self.assertNotIn("body that Threads leaves out", text)
        self.assertTrue(publish["path"].endswith("/1789/threads_publish"))
        self.assertEqual(publish["form"]["creation_id"], "C1")
        self.assertEqual(create["form"]["access_token"], TOKEN)
        self.assertNotIn(TOKEN, log)  # the token never reaches the build log

    def test_no_duplicate_when_already_on_threads(self):
        fake = FakeThreads(recent=[{"id": "9", "text": "Earlier\n\n" + POST["url"] + "?utm_source=threads"}])
        result, _ = self.run_with(fake)
        self.assertEqual(result, "already posted")
        self.assertEqual(fake.posts(), [])

    def test_no_duplicate_when_link_attachment_matches(self):
        fake = FakeThreads(recent=[{"id": "9", "text": "x", "link_attachment_url": POST["url"] + "?utm_source=threads"}])
        result, _ = self.run_with(fake)
        self.assertEqual(result, "already posted")
        self.assertEqual(fake.posts(), [])

    def test_bad_token_reports_login_failed(self):
        fake = FakeThreads(me=(400, '{"error":{"message":"Error validating access token","code":190}}'))
        result, _ = self.run_with(fake)
        self.assertEqual(result, "login failed (400)")
        self.assertEqual(fake.posts(), [])

    def test_create_failure_does_not_publish(self):
        fake = FakeThreads(create=(400, '{"error":{"message":"THREADS_API__LINK_LIMIT_EXCEEDED"}}'))
        result, _ = self.run_with(fake)
        self.assertTrue(result.startswith("failed (400"))
        self.assertEqual(len(fake.posts()), 1)

    def test_refused_topic_is_dropped_not_the_post(self):
        fake = FakeThreads()
        answers = iter([(400, '{"error":{"message":"Invalid parameter: topic_tag"}}'), (200, {"id": "C1"})])
        original = fake.__call__

        def call(method, url, headers=None, body=None, timeout=30):
            result = original(method, url, headers, body, timeout)
            return next(answers) if method == "POST" and url.endswith("/threads") else result

        result, log = self.run_with(call)
        self.assertEqual(result, "posted")
        self.assertIn("topic 'Energy' refused", log)
        self.assertNotIn("topic_tag", fake.posts()[1]["form"])

    def test_container_error_does_not_publish(self):
        fake = FakeThreads(status=(200, {"status": "ERROR", "error_message": "FAILED_PROCESSING"}))
        result, _ = self.run_with(fake)
        self.assertIn("container ERROR", result)
        self.assertEqual([c["path"].rsplit("/", 1)[-1] for c in fake.posts()], ["threads", "threads"])  # made twice, published never
        self.assertNotIn("link_attachment", fake.posts()[1]["form"])  # the fresh try goes without it here too

    def test_waits_for_container_then_publishes(self):
        fake = FakeThreads()
        answers = iter([(200, {"status": "IN_PROGRESS"}), (200, {"status": "FINISHED"})])
        original = fake.__call__

        def call(method, url, headers=None, body=None, timeout=30):
            if method == "GET" and "/C1" in url:
                fake.calls.append({"method": method, "path": url, "query": {}, "form": {}})
                return next(answers)
            return original(method, url, headers, body, timeout)

        result, _ = self.run_with(call)
        self.assertEqual(result, "posted")
        self.assertEqual(len(fake.posts()), 2)
        self.assertIsNone(next(answers, None))  # it asked again after "in progress"

    def test_publish_failure_reported(self):
        fake = FakeThreads(publish=(500, "oops"))
        result, _ = self.run_with(fake)
        self.assertTrue(result.startswith("failed (500"))
        self.assertEqual(len(fake.posts()), 2)  # it may have gone out all the same, so no second try straight away

    def test_waits_thirty_seconds_before_publishing(self):
        fake, waited = FakeThreads(), []
        with mock.patch.object(social.time, "sleep", lambda s: waited.append((s, len(fake.posts())))):
            result, _ = self.run_with(fake)
        self.assertEqual(result, "posted")
        self.assertEqual(waited, [(30, 1)])  # after the post is made (call 1), before it is published (call 2)

    def refusing(self, *publish, recent=()):
        """Threads that answers each publish in turn, and each read of the account's posts from the second one on."""
        fake, publish, recent = FakeThreads(), iter(publish), iter(recent)
        original, reads = fake.__call__, []

        def call(method, url, headers=None, body=None, timeout=30):
            result = original(method, url, headers, body, timeout)
            if url.endswith("/threads_publish"):
                return next(publish)
            if "/me/threads" in url:
                reads.append(url)
                return next(recent, result) if len(reads) > 1 else result
            return result

        return fake, call

    def test_refused_link_gets_a_fresh_try_without_the_attachment(self):
        fake, call = self.refusing((400, REFUSED), (200, {"id": "P2"}))
        result, log = self.run_with(call)
        self.assertEqual(result, "posted")
        first, _, second, publish = fake.posts()
        self.assertIn("link_attachment", first["form"])
        self.assertNotIn("link_attachment", second["form"])
        self.assertEqual(second["form"]["text"], first["form"]["text"])  # which still ends with the link
        self.assertEqual(second["form"]["topic_tag"], "Energy")
        self.assertTrue(publish["path"].endswith("/threads_publish"))
        self.assertEqual(publish["form"]["creation_id"], "C2")  # the fresh post, not the refused one
        self.assertIn("invalid link attachment. [-1/4279047]", log)  # Threads' own reason, in full
        self.assertNotIn(TOKEN, log)

    def test_refused_twice_is_a_failure(self):
        fake, call = self.refusing((400, REFUSED), (400, REFUSED))
        result, _ = self.run_with(call)
        self.assertTrue(result.startswith("failed (400: The post you're trying to publish has an invalid link"), result)
        self.assertEqual(len(fake.posts()), 4)

    def test_no_second_try_when_the_first_went_out_after_all(self):
        there = (200, {"data": [{"id": "P1", "text": POST["url"]}]})
        fake, call = self.refusing((400, REFUSED), recent=[there])
        self.assertEqual(self.run_with(call)[0], "posted")
        self.assertEqual(len(fake.posts()), 2)

    def test_no_second_try_when_the_account_can_not_be_read(self):
        fake, call = self.refusing((400, REFUSED), recent=[(500, "oops")])
        self.assertTrue(self.run_with(call)[0].startswith("failed (400"))
        self.assertEqual(len(fake.posts()), 2)

    def test_posts_nothing_unless_the_account_can_be_read(self):
        fake = FakeThreads()
        fake.answers["recent"] = (500, "oops")
        self.assertEqual(self.run_with(fake)[0], social.UNSURE)
        self.assertEqual(fake.posts(), [])

    def test_the_fresh_try_waits_too(self):
        fake, call = self.refusing((400, REFUSED), (200, {"id": "P2"}))
        waited = []
        with mock.patch.object(social.time, "sleep", waited.append):
            self.run_with(call)
        self.assertEqual(waited, [30, 30])

    def test_no_second_try_when_threads_says_it_was_published(self):
        """A refusal, but the post shows as published before it shows on the account."""
        fake, call = self.refusing((400, REFUSED))
        states = iter(["FINISHED", "PUBLISHED"])

        def published(method, url, headers=None, body=None, timeout=30):
            result = call(method, url, headers, body, timeout)
            return (200, {"status": next(states)}) if "/C1?" in url else result

        self.assertEqual(self.run_with(published)[0], "posted")
        self.assertEqual(len(fake.posts()), 2)

    def test_an_old_post_about_the_same_signal_does_not_count(self):
        """A signal can come round again after 14 days, and ten Threads posts can reach back further than that."""
        day = lambda n: (social.NOW - social.timedelta(days=n)).strftime("%Y-%m-%dT12:00:00+0000")
        old, new = ({"id": "9", "text": POST["url"], "timestamp": day(n)} for n in (15, 14))
        self.assertEqual(self.run_with(FakeThreads(recent=[old]))[0], "posted")
        self.assertEqual(self.run_with(FakeThreads(recent=[old, new]))[0], "already posted")

    def test_dry_run_sends_nothing(self):
        fake = FakeThreads()
        with mock.patch.object(social, "DRY", True):
            result, _ = self.run_with(fake)
        self.assertTrue(result.startswith("dry run (topic: Energy):\nEarly signal"))
        self.assertEqual(fake.calls, [])


class ThreadsTextTests(unittest.TestCase):
    def test_long_headline_fits_500(self):
        p = {"headline": "Quantum " * 200, "link": "https://nascent.today/?utm_source=threads"}
        text = social.threads_text(p)
        self.assertLessEqual(len(text.encode("utf-8")), 500)
        self.assertTrue(text.endswith("\n\n" + p["link"]))
        self.assertIn("…", text)

    def test_emoji_counted_as_bytes(self):
        p = {"headline": "🚀" * 200, "link": "https://nascent.today/x"}
        text = social.threads_text(p)
        self.assertLessEqual(len(text.encode("utf-8")), 500)
        self.assertTrue(text.endswith(p["link"]))

    def test_short_headline_untouched(self):
        p = {"headline": "Hello", "link": "https://nascent.today/"}
        self.assertEqual(social.threads_text(p), "Hello\n\nhttps://nascent.today/")


    def test_includes_context_and_question_but_no_hashtags(self):
        p = {"headline": "Early signal: X", "body": "What X is.", "detail": "Spotted across 4 source groups.",
             "question": "Have you tried it?", "tags": ["AI", "X"], "link": "https://nascent.today/signals/x/"}
        self.assertEqual(social.threads_text(p), "Early signal: X\n\nWhat X is.\n\nSpotted across 4 source groups."
                         "\n\nHave you tried it?\n\nhttps://nascent.today/signals/x/")

    def test_long_body_trimmed_headline_kept(self):
        p = {"headline": "Early signal: X", "body": "word " * 200, "detail": "Spotted.", "question": "Why?",
             "link": "https://nascent.today/signals/x/"}
        text = social.threads_text(p)
        self.assertLessEqual(len(text.encode("utf-8")), 500)
        self.assertTrue(text.startswith("Early signal: X\n\nword"))
        self.assertIn("…", text)
        self.assertNotIn("Why?", text)
        self.assertTrue(text.endswith(p["link"]))


class MainTests(unittest.TestCase):
    """A Threads failure is logged and never stops the other platforms or the state update."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for patcher in (mock.patch.object(social, "DATA", self.tmp.name), mock.patch.object(social, "DRY", False),
                        mock.patch.object(social, "FORCE", True), mock.patch.object(social, "pick", lambda s: dict(POST)),
                        mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_main(self, env, bluesky, mastodon, threads):
        err = io.StringIO()
        clean = {k: "" for k in ("BLUESKY_HANDLE", "MASTODON_TOKEN", "THREADS_ACCESS_TOKEN", "SOCIAL_ONLY")}
        with mock.patch.dict(os.environ, dict(clean, **env)), mock.patch.object(social, "post_bluesky", bluesky), \
                mock.patch.object(social, "post_mastodon", mastodon), mock.patch.object(social, "post_threads", threads), \
                contextlib.redirect_stderr(err):
            social.main()
        state_file = os.path.join(self.tmp.name, "state.json")
        state = {}
        if os.path.exists(state_file):
            with open(state_file) as f:
                state = json.load(f)
        return err.getvalue(), state

    def test_threads_crash_does_not_block_others(self):
        seen = []

        def boom(p):
            raise RuntimeError("Threads is down")

        log, state = self.run_main({"BLUESKY_HANDLE": "x", "MASTODON_TOKEN": "y", "THREADS_ACCESS_TOKEN": "z"},
                                   lambda p: seen.append("bsky") or "posted",
                                   lambda p: seen.append("masto") or "posted", boom)
        self.assertEqual(seen, ["bsky", "masto"])
        self.assertIn("Social Threads: error: RuntimeError: Threads is down", log)
        self.assertIn(POST["key"], state["social"]["posted"])

    def test_threads_alone_is_enough_to_run(self):
        calls = []
        log, state = self.run_main({"THREADS_ACCESS_TOKEN": "z"}, lambda p: "skipped (no BLUESKY_HANDLE)",
                                   lambda p: "skipped (no MASTODON_TOKEN)", lambda p: calls.append(p) or "posted")
        self.assertEqual(len(calls), 1)
        self.assertIn("Social Threads: posted", log)
        self.assertIn(POST["key"], state["social"]["posted"])

    def test_social_only_threads(self):
        seen = []
        self.run_main({"BLUESKY_HANDLE": "x", "THREADS_ACCESS_TOKEN": "z", "SOCIAL_ONLY": "threads"},
                      lambda p: seen.append("bsky") or "posted", lambda p: seen.append("masto") or "posted",
                      lambda p: seen.append("threads") or "posted")
        self.assertEqual(seen, ["threads"])


if __name__ == "__main__":
    unittest.main()
