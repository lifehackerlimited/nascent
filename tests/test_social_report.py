"""The results note (scripts/social_report.py), with the platforms faked. Nothing here talks to the network."""
import json
import os
import sys
import unittest
from datetime import timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import social_report as sr  # noqa: E402


def ago(days):
    return (sr.NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def answers(table):
    """A stand-in for social.http: the first key found in the address decides the answer."""
    def fake(method, url, headers=None, body=None, timeout=30):
        assert method == "GET", "the note only ever reads"
        return next(((200, v) if not isinstance(v, int) else (v, "no")) for k, v in table.items() if k in url)
    return fake


def bsky_post(rkey, days, text="Hook.\n\nWhy.", replies=0, likes=0, tags=(), did="us"):
    return {"post": {"uri": f"at://us/app.bsky.feed.post/{rkey}", "author": {"did": did}, "replyCount": replies, "likeCount": likes,
                     "record": {"text": text, "createdAt": ago(days),
                                "facets": [{"features": [{"$type": "app.bsky.richtext.facet#tag", "tag": t}]} for t in tags]}}}


def reply(did, answered_by=()):
    return {"post": {"author": {"did": did, "handle": "secret-name"}}, "replies": [{"post": {"author": {"did": d}}} for d in answered_by]}


class Reading(unittest.TestCase):
    def test_bluesky_counts_and_open_replies(self):
        feed = [bsky_post("a", 1, replies=3, likes=2, tags=["AI"], text="Hook.\n\nTried it?\n\n#AI"), bsky_post("b", 2),
                bsky_post("c", 1, did="someone else")]
        table = {"getProfile": {"did": "us", "followersCount": 50}, "getAuthorFeed": {"feed": feed},
                 "getPostThread": {"thread": {"replies": [reply("x"), reply("y", ["us"]), reply("us")]}}}
        with mock.patch.object(sr, "http", answers(table)):
            d = sr.bluesky("nascent.today")
        self.assertEqual([p["url"][-1] for p in d["posts"]], ["a", "b"])
        self.assertEqual((d["posts"][0]["tags"], d["posts"][0]["question"], d["posts"][1]["question"]), (["AI"], True, False))
        self.assertEqual(d["waiting"], [{"url": "https://bsky.app/profile/nascent.today/post/a", "first": "Hook.", "replies": 1}])

    def test_mastodon(self):
        status = {"id": "9", "created_at": ago(1), "url": "https://m.example/@n/9", "content": "<p>Hook.</p><p>See https://x.example/?a=1</p>",
                  "tags": [{"name": "infosec"}], "favourites_count": 1, "reblogs_count": 2, "replies_count": 2}
        below = [{"id": "10", "in_reply_to_id": "9", "account": {"id": "5"}}, {"id": "11", "in_reply_to_id": "9", "account": {"id": "6"}},
                 {"id": "12", "in_reply_to_id": "10", "account": {"id": "1"}}]
        table = {"lookup": {"id": "1", "followers_count": 3}, "/context": {"descendants": below}, "/statuses": [status]}
        with mock.patch.object(sr, "http", answers(table)):
            d = sr.mastodon("https://m.example/@n")
        self.assertEqual((d["followers"], d["posts"][0]["first"], d["posts"][0]["question"]), (3, "Hook.", False))
        self.assertEqual(d["waiting"][0]["replies"], 1)  # one of the two has our answer

    def test_mastodon_text_is_plain_text(self):
        status = {"id": "9", "created_at": ago(1), "url": "https://m.example/@n/9", "replies_count": 0,
                  "content": "<p>Google&#39;s &quot;Agent Skills&quot; &amp; MCP: is it &lt;b&gt;?</p><p>Why.</p>"}
        with mock.patch.object(sr, "http", answers({"lookup": {"id": "1"}, "/statuses": [status]})):
            post = sr.mastodon("https://m.example/@n")["posts"][0]
        self.assertEqual((post["first"], post["question"]), ("Google's \"Agent Skills\" & MCP: is it <b>?", True))

    def test_threads_without_permission_for_likes(self):
        post = {"id": "7", "text": "Hook.", "timestamp": "2026-12-27T12:00:00+0000", "permalink": "https://t.example/7", "topic_tag": "AI"}
        with mock.patch.object(sr, "http", answers({"/insights": 403, "me/threads": {"data": [post, dict(post, id="8")]}})), \
                mock.patch.object(sr, "NOW", sr.when("2026-12-27T15:00:00Z")):
            d = sr.threads("TOKEN")
            r = sr.summarise({"Threads": d})
        self.assertNotIn("likes", d["posts"][0])
        self.assertEqual(r["platforms"]["Threads"]["week"], {"posts": 2, "likes": None, "reposts": None, "replies": None})
        self.assertIn("| Threads | not available | 2 | not available", sr.note(r))


class Adding(unittest.TestCase):
    def post(self, days, likes=0, tags=(), question=False, first="Hook."):
        return {"at": sr.NOW - timedelta(days=days), "url": "https://e.example/1", "first": first, "tags": list(tags),
                "question": question, "likes": likes, "reposts": 0, "replies": 0}

    def result(self):
        posts = [self.post(1, 4, ["infosec", "infosec"], True, first="A [bold] | claim"), self.post(2, 0, ["InfoSec"]), self.post(9, 1), self.post(40, 99)]
        return sr.summarise({"Bluesky": {"followers": 50, "posts": posts, "waiting": [{"url": "https://e.example/1", "first": "Hook.", "replies": 2}]},
                             "Mastodon": "answered 503"})

    def test_weeks_tags_and_questions(self):
        r = self.result()
        b = r["platforms"]["Bluesky"]
        self.assertEqual((b["week"]["posts"], b["week"]["likes"], b["week_before"]["likes"]), (2, 4, 1))
        self.assertEqual(r["tags"], [{"tag": "InfoSec", "posts": 2, "average": 2.0}])
        self.assertEqual(r["questions"], {"with": 4.0, "without": 0.5})
        self.assertEqual(r["best"]["responses"], 4)

    def test_note_reads_well_when_one_platform_is_down(self):
        text = sr.note(self.result())
        self.assertIn("| Bluesky | 50 | 2 | 4 | 0 | 0 | 1 |", text)
        self.assertIn("| Mastodon | could not be read: answered 503", text)
        self.assertIn("Replies waiting for an answer (2):", text)
        self.assertIn("[A  bold    claim](https://e.example/1)", text)

    def test_public_file_names_nobody_who_replied(self):
        with mock.patch.object(sr, "http", answers({"getProfile": {"did": "us"}, "getAuthorFeed": {"feed": [bsky_post("a", 1, replies=1)]},
                                                    "getPostThread": {"thread": {"replies": [reply("x")]}}})):
            r = sr.summarise({"Bluesky": sr.bluesky("nascent.today")})
        self.assertNotIn("secret-name", json.dumps(r) + sr.note(r))

    def test_nothing_posted_yet(self):
        r = sr.summarise({"Bluesky": {"followers": 0, "posts": [], "waiting": []}})
        self.assertIn("| Bluesky | 0 | 0 | 0 | 0 | 0 | 0 |", sr.note(r))

    def test_a_failure_never_shows_the_token(self):
        def down(method, url, *a, **k):
            raise OSError("cannot open " + url)
        with mock.patch.object(sr, "http", down), mock.patch.dict(os.environ, {"THREADS_ACCESS_TOKEN": "SECRET-TOKEN"}):
            self.assertNotIn("SECRET-TOKEN", json.dumps(sr.summarise(sr.read_all())))


if __name__ == "__main__":
    unittest.main()
