"""The results note (scripts/social_report.py), with the platforms faked. Nothing here talks to the network."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import social  # noqa: E402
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

    def test_posts_that_never_went_out(self):
        day = lambda n: (sr.NOW - timedelta(days=n)).strftime("%Y-%m-%d")
        now = sr.NOW.replace(hour=15, minute=0)
        state = {"social": {"missed": {day(9): {"Threads": "refused"}, day(2): {"Threads": "refused", "Bluesky": "sign-in failed"},
                                       day(1): {"Threads": "refused"}}}}
        with mock.patch.object(sr, "NOW", now):
            r = sr.summarise({"Bluesky": {"followers": 0, "posts": [], "waiting": []}}, state)
        self.assertEqual(r["missed"], [{"platform": "Bluesky", "date": day(2), "why": "sign-in failed"},
                                       {"platform": "Threads", "date": day(2), "why": "refused"},
                                       {"platform": "Threads", "date": day(1), "why": "refused"}])
        text = sr.note(r)
        self.assertIn("**Didn't go out this week (3):**", text)
        self.assertIn(f"- Threads, {day(1)}: refused", text)

    def test_week_of_missed_posts_matches_the_week_of_posts(self):
        """The Sunday 09:00 note covers from last Sunday 09:00, so last Sunday's midday post counts, gone out or not."""
        state = {"social": {"missed": {d: {"Threads": "refused"} for d in ("2026-12-26", "2026-12-27", "2027-01-02")}}}
        with mock.patch.object(sr, "NOW", sr.when("2027-01-03T09:00:00Z")):
            self.assertEqual([m["date"] for m in sr.missed(state)], ["2026-12-27", "2027-01-02"])

    def test_a_post_still_being_tried_is_not_missed_yet(self):
        with mock.patch.object(sr, "NOW", sr.when("2027-01-03T13:45:00Z")):
            social = {"last_date": "2027-01-03", "missed": {"2027-01-02": {"Threads": "refused"}, "2027-01-03": {"Threads": "refused"}},
                      "retry": {"date": "2027-01-03", "to": ["Threads"], "tries": 5}}
            dates = lambda **k: [m["date"] for m in sr.missed({"social": dict(social, **k)})]
            self.assertEqual(dates(), ["2027-01-02"])
            self.assertEqual(sr.trying({"social": social}), ["Threads"])
            self.assertIn("**Still trying today:** Threads", sr.note(sr.summarise({}, state={"social": social})))
            given_up = dict(social["retry"], tries=6)
            self.assertEqual(dates(retry=given_up), ["2027-01-02", "2027-01-03"])
            self.assertEqual(sr.trying({"social": dict(social, retry=given_up)}), [])
            self.assertEqual(sr.trying({"social": dict(social, last_date="2027-01-02", retry=None)}), ["Threads"])  # none took it: it starts over

    def test_the_note_reads_the_state_file(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "state.json"), "w") as f:
                json.dump({"social": {"missed": {(sr.NOW - timedelta(days=2)).strftime("%Y-%m-%d"): {"Threads": "refused"}}}}, f)
            summary = os.path.join(d, "summary.md")
            with mock.patch.object(social, "DATA", d), mock.patch.object(sr, "DATA", d), mock.patch.object(sr, "read_all", dict), \
                    mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": summary}), contextlib.redirect_stdout(io.StringIO()):
                sr.main()
            with open(summary) as f, open(os.path.join(d, "social.json")) as g:
                self.assertIn("Didn't go out this week (1)", f.read())
                self.assertEqual(json.load(g)["missed"][0]["platform"], "Threads")

    def test_nothing_missed_says_nothing(self):
        for state in ({}, {"social": {}}, {"social": {"missed": {}}}):
            self.assertEqual(sr.missed(state), [])
        self.assertNotIn("Didn't go out", sr.note(self.result()))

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
