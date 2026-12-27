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


class FakeThreads:
    """Answers the handful of Threads endpoints social.py uses. Override any answer per test."""

    def __init__(self, recent=None, me=(200, {"id": "1789", "username": "nascent.today"}),
                 create=(200, {"id": "C1"}), status=(200, {"status": "FINISHED", "id": "C1"}),
                 publish=(200, {"id": "P1"})):
        self.calls = []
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
            return self.answers["recent"]
        if method == "POST" and path.endswith("/threads"):
            return self.answers["create"]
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
        self.assertEqual(len(fake.posts()), 1)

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

    def test_publish_failure_reported(self):
        fake = FakeThreads(publish=(500, "oops"))
        result, _ = self.run_with(fake)
        self.assertTrue(result.startswith("failed (500"))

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
