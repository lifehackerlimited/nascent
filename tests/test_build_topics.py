"""Topic-page SEO tuning: thin topics noindex, title format, seo-titles.json overrides.

build.py reads the real feed at import time; each test patches the module's
FEED / SITE / TITLES globals so nothing touches the real site/ folder.
"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import build  # noqa: E402


def item(n, topic, days_ago, now):
    when = (now - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"id": f"{topic}{n}", "title": f"{topic} story {n}", "url": f"https://example.com/{topic}/{n}",
            "source": "Src", "sourceId": f"s{n % 3}", "kind": "news", "summary": "x",
            "published": when, "heat": 1, "coverage": 1, "topics": [topic]}


class TopicBuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.makedirs(os.path.join(self.tmp.name, "assets"))
        now = datetime.now(timezone.utc)
        items = [item(n, "ai", 1, now) for n in range(6)]          # busy: 6 in the last 30 days
        items += [item(n, "space", 1, now) for n in range(2)]      # thin: only 2 recent
        items += [item(n + 10, "space", 90, now) for n in range(8)]  # plenty, but old
        self.feed = {"generated": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "topics": {"ai": "AI & ML", "space": "Space"}, "items": items, "sources": []}
        self.saved = {k: getattr(build, k) for k in ("SITE", "FEED", "TITLES", "SIGNALS", "NOW")}
        build.SITE, build.FEED, build.TITLES, build.SIGNALS, build.NOW = self.tmp.name, self.feed, {}, [], now
        self.addCleanup(lambda: [setattr(build, k, v) for k, v in self.saved.items()])

    def read(self, rel):
        with open(os.path.join(self.tmp.name, rel)) as f:
            return f.read()

    def test_thin_topic_noindex_and_not_in_sitemap(self):
        build.build_meta_files()
        build.build_topics()
        self.assertIn('<meta name="robots" content="noindex">', self.read("topics/space/index.html"))
        self.assertNotIn('content="noindex"', self.read("topics/ai/index.html"))
        sitemap = self.read("sitemap.xml")
        self.assertIn("/topics/ai/", sitemap)
        self.assertNotIn("/topics/space/", sitemap)

    def test_topic_title_format(self):
        build.build_topics()
        self.assertIn("<title>AI &amp; ML news and research, updated daily | Nascent</title>", self.read("topics/ai/index.html"))

    def test_topic_intro_sentence(self):
        build.build_topics()
        self.assertIn("AI &amp; ML", self.read("topics/ai/index.html").split("<h1>")[1].split("</p>")[0])
        self.assertIn("6 stories", self.read("topics/ai/index.html"))

    def test_override_title_applied(self):
        build.TITLES = {"/topics/ai/": {"title": "Custom AI title", "description": "Custom AI description"}}
        build.build_topics()
        ai = self.read("topics/ai/index.html")
        self.assertIn("<title>Custom AI title</title>", ai)
        self.assertIn('<meta name="description" content="Custom AI description">', ai)
        self.assertIn('<meta property="og:title" content="Custom AI title">', ai)
        self.assertIn("news and research, updated daily", self.read("topics/space/index.html"))  # others untouched

    def test_bad_override_entries_ignored(self):
        build.TITLES = {"/topics/ai/": "Foo", "/topics/space/": {"title": 5, "description": ["x"]}}
        build.build_topics()
        self.assertIn("AI &amp; ML news and research", self.read("topics/ai/index.html"))
        self.assertIn("Space news and research", self.read("topics/space/index.html"))

    def test_malformed_or_non_object_titles_file_gives_defaults(self):
        for body in ("{not json", "[1, 2]"):
            path = os.path.join(self.tmp.name, "seo-titles.json")
            with open(path, "w") as f:
                f.write(body)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(build.load_titles(path), {})
        self.assertEqual(build.load_titles(os.path.join(self.tmp.name, "missing.json")), {})

    def test_titles_keys_normalised_like_page_paths(self):
        path = os.path.join(self.tmp.name, "seo-titles.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write('{"/topics/ai": {"title": "Search Console spelling", "description": "D"}, "topics/space/": {"title": "S", "description": "D"}}')
        build.TITLES = build.load_titles(path)
        self.assertEqual(set(build.TITLES), {"/topics/ai/", "/topics/space/"})
        build.build_topics()
        self.assertIn("<title>Search Console spelling</title>", self.read("topics/ai/index.html"))

    def test_unreadable_titles_file_gives_defaults(self):
        path = os.path.join(self.tmp.name, "seo-titles.json")
        for body in (b"\xff\xfe not utf-8", b"[" * 100000 + b"]" * 100000):
            with open(path, "wb") as f:
                f.write(body)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(build.load_titles(path), {})
            self.assertIn("warning: ignoring seo-titles.json", err.getvalue())

    def test_lone_surrogate_override_ignored(self):
        build.TITLES = {"/topics/ai/": {"title": "Bad \ud800 title", "description": "Fine description"}}
        build.build_topics()
        ai = self.read("topics/ai/index.html")
        self.assertIn("AI &amp; ML news and research", ai)
        self.assertIn('content="Fine description"', ai)

    def test_thin_boundary(self):
        now = build.NOW
        self.assertFalse(build.topic_is_thin([item(n, "x", 1, now) for n in range(5)]))
        self.assertTrue(build.topic_is_thin([item(n, "x", 1, now) for n in range(4)]))


if __name__ == "__main__":
    unittest.main()
