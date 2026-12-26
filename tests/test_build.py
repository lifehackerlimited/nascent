"""Tests for the follow form, signal pages, privacy text and sitemap produced by scripts/build.py.
Each test builds a throwaway copy of the site in a temporary folder, so the real site/ is never touched."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENDPOINT = "https://follow.example.com"

FEED = {
    "generated": "2027-01-08T09:00:00Z",
    "topics": {"ai": "AI & ML", "quantum": "Quantum"},
    "sources": [],
    "signals": [{"term": "world models", "slug": "world-models", "score": 74}],
    "items": [{"id": "1", "title": "A paper", "url": "https://example.org/p", "source": "arXiv", "sourceId": "arxiv-ai",
               "kind": "research", "published": "2027-01-07T09:00:00Z", "topics": ["ai"], "summary": "About things."}],
}
SIGNALS = [
    {"slug": "world-models", "term": "world models", "score": 74, "peak": 80, "first_flagged": "2027-01-02",
     "last_flagged": "2027-01-08", "first_seen": "2026-12-30T00:00:00Z", "sources": 6, "mentions": 9, "topics": ["ai"],
     "about": "World models let an AI system predict what happens next & plan ahead.",
     "stages": {"paper": 4, "code": 2, "talk": 3, "news": 0},
     "aliases": ["world-model"],
     "history": [["2027-01-02", 60], ["2027-01-05", 80], ["2027-01-08", 74]],
     "items": [{"id": "1", "t": "A paper on world models", "u": "https://example.org/p", "s": "arXiv", "k": "research", "p": "2027-01-07T09:00:00Z"}]},
    {"slug": "one-day-old", "term": "one day old", "score": 55, "peak": 55, "first_flagged": "2027-01-08",
     "last_flagged": "2027-01-08", "sources": 3, "mentions": 3, "stages": {"paper": 1, "code": 1, "talk": 1, "news": 0},
     "history": [["2027-01-08", 55]], "items": []},
]


RETIRED = {"christmas-tree": {"term": "christmas tree", "first_flagged": "2026-12-20", "last_flagged": "2026-12-25"},
           "world-models": {"term": "world models"}, "../oops": {"term": "x"}}


def build(follow_endpoint="", retired=None):
    """Build the site into a temp folder and return it (caller removes it)."""
    tmp = tempfile.mkdtemp(prefix="nascent-build-")
    shutil.copytree(os.path.join(ROOT, "scripts"), os.path.join(tmp, "scripts"), ignore=shutil.ignore_patterns("__pycache__"))
    with open(os.path.join(ROOT, "config.json")) as f:
        cfg = json.load(f)
    cfg["follow"] = {"endpoint": ""}  # tests switch the feature on through FOLLOW_ENDPOINT only
    with open(os.path.join(tmp, "config.json"), "w") as f:
        json.dump(cfg, f)
    os.makedirs(os.path.join(tmp, "site", "data"))
    os.makedirs(os.path.join(tmp, "site", "assets"))
    shutil.copy(os.path.join(ROOT, "site", "index.html"), os.path.join(tmp, "site", "index.html"))
    shutil.copy(os.path.join(ROOT, "site", "assets", "og.png"), os.path.join(tmp, "site", "assets", "og.png"))
    for name, data in (("feed.json", FEED), ("signals.json", SIGNALS)):
        with open(os.path.join(tmp, "site", "data", name), "w") as f:
            json.dump(data, f)
    if retired is not None:
        with open(os.path.join(tmp, "site", "data", "retired.json"), "w") as f:
            json.dump(retired, f)
    env = {**os.environ, "SITE_URL": "https://nascent.test", "FOLLOW_ENDPOINT": follow_endpoint}
    subprocess.run([sys.executable, os.path.join(tmp, "scripts", "build.py")], check=True, env=env, capture_output=True)
    return tmp


def read(tmp, path):
    with open(os.path.join(tmp, "site", path)) as f:
        return f.read()


class FollowSwitchedOff(unittest.TestCase):
    """The default: no endpoint configured, so nothing about the site's behaviour changes."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = build("")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_the_repository_endpoint_is_empty_or_https(self):
        with open(os.path.join(ROOT, "config.json")) as f:
            self.assertRegex(json.load(f)["follow"]["endpoint"], r"^(https://[a-z0-9.-]+)?$")

    def test_no_page_has_a_follow_form_or_loads_the_follow_script(self):
        for path in ("signals/world-models/index.html", "signals/index.html", "topics/ai/index.html", "index.html"):
            page = read(self.tmp, path)
            self.assertNotIn("data-follow", page, path)
            self.assertNotIn("follow.js", page, path)

    def test_the_browser_may_not_post_anywhere(self):
        page = read(self.tmp, "signals/world-models/index.html")
        self.assertIn("connect-src 'self' ", page)
        self.assertNotIn("follow.example.com", page)
        self.assertIn("form-action 'none'", page)
        self.assertNotIn('"follow"', read(self.tmp, "assets/config.js"))

    def test_signal_page_keeps_its_email_button(self):
        self.assertIn("Get new signals by email", read(self.tmp, "signals/world-models/index.html"))


class FollowSwitchedOn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = build(ENDPOINT)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def form(self, path):
        m = re.search(r"<form class=\"follow\".*?</form>", read(self.tmp, path), re.S)
        self.assertIsNotNone(m, f"no follow form on {path}")
        return m.group(0)

    def test_signal_page_form_follows_that_signal(self):
        f = self.form("signals/world-models/index.html")
        self.assertIn('data-topic="signal:world-models"', f)
        self.assertIn("Email me when <b>World Models</b> signals rise", f)

    def test_topic_page_form_follows_that_topic(self):
        f = self.form("topics/ai/index.html")
        self.assertIn('data-topic="topic:ai"', f)
        self.assertIn("Email me when <b>AI &amp; ML</b> signals rise", f)

    def test_signals_index_form_follows_everything(self):
        f = self.form("signals/index.html")
        self.assertIn('data-topic="all"', f)
        self.assertIn('id="follow"', f)

    def test_the_form_asks_for_one_thing_and_says_what_happens(self):
        f = self.form("signals/world-models/index.html")
        visible = [i for i in re.findall(r"<input[^>]*>", f) if 'name="website"' not in i]
        self.assertEqual(len(visible), 1)
        self.assertIn('type="email"', visible[0])
        self.assertIn("link to confirm", f)
        self.assertIn("one-click unsubscribe", f)
        self.assertIn("privacy/#follow", f)
        self.assertNotIn("action=", f)  # sent by follow.js only; a plain submit is blocked by form-action 'none'

    def test_only_the_follow_endpoint_is_added_to_what_the_browser_may_contact(self):
        page = read(self.tmp, "signals/world-models/index.html")
        self.assertIn(f"connect-src 'self' {ENDPOINT} ", page)
        self.assertIn("form-action 'none'", page)
        self.assertIn("assets/follow.js", page)
        self.assertIn(f'"follow":"{ENDPOINT}"', read(self.tmp, "assets/config.js"))

    def test_pages_without_a_form_do_not_load_the_script(self):
        for path in ("pricing/index.html", "privacy/index.html", "follow/confirmed/index.html"):
            self.assertNotIn("follow.js", read(self.tmp, path), path)

    def test_a_bad_endpoint_keeps_the_feature_off(self):
        for bad in ("http://insecure.example.com", "javascript:alert(1)", "https://x.example.com/'; img-src *", "not a url"):
            tmp = build(bad)
            try:
                page = read(tmp, "signals/world-models/index.html")
                self.assertNotIn("data-follow", page, bad)
                self.assertNotIn("img-src *", page, bad)
            finally:
                shutil.rmtree(tmp)


class TopicRules(unittest.TestCase):
    def test_a_server_health_check_is_not_a_health_story(self):
        import collect
        bio = re.compile(collect.TOPICS["bio"][1], re.I)
        for t in ("Give Cloud Run health probes a recovery policy", "A failing health check", "health-check endpoints"):
            self.assertIsNone(bio.search(t), t)
        for t in ("Public health in 2027", "AI in healthcare", "Mental health probing study"):
            self.assertIsNotNone(bio.search(t), t)


class AboutPage(unittest.TestCase):
    def test_it_names_the_builder_and_is_linked_from_every_footer(self):
        tmp = build(ENDPOINT)
        try:
            about = read(tmp, "about/index.html")
            self.assertIn("built by <b>Joseph Bett</b> and run by Betttech Global Ventures Ltd.", about)
            for path in ("index.html", "pricing/index.html", "signals/index.html"):
                self.assertIn('about/">About</a>', read(tmp, path), path)
            self.assertIn("/about/</loc>", read(tmp, "sitemap.xml"))
        finally:
            shutil.rmtree(tmp)


class SignalPages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = build(ENDPOINT)
        cls.page = read(cls.tmp, "signals/world-models/index.html")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def meta(self, key):
        m = re.search(rf'<meta (?:property|name)="{re.escape(key)}" content="([^"]*)"', self.page)
        self.assertIsNotNone(m, key)
        return m.group(1)

    def test_link_preview_tags(self):
        self.assertEqual(self.meta("og:title"), "World Models: rising signal, score 74/99 — Nascent")
        self.assertTrue(self.meta("og:description").startswith("World models let an AI system predict what happens next &amp; plan ahead."))
        self.assertIn("4 papers, 2 code, 3 talk", self.meta("og:description"))
        self.assertEqual(self.meta("og:type"), "article")
        self.assertEqual(self.meta("og:url"), "https://nascent.test/signals/world-models/")
        self.assertEqual(self.meta("og:image"), "https://nascent.test/assets/og.png")
        self.assertEqual(self.meta("twitter:card"), "summary_large_image")
        self.assertEqual(self.meta("twitter:title"), self.meta("og:title"))
        self.assertIn('<link rel="canonical" href="https://nascent.test/signals/world-models/">', self.page)
        self.assertIn("<title>World Models: early emerging-tech signal — Nascent</title>", self.page)

    def test_page_shows_score_history_sources_and_why_it_matters(self):
        self.assertIn("Score <b>74</b>/99", self.page)
        self.assertIn("<polyline", self.page)
        self.assertIn("low 60, high 80", self.page)
        self.assertIn("A paper on world models", self.page)
        self.assertIn("predict what happens next &amp; plan ahead", self.page)
        self.assertIn('href="/topics/ai/">AI &amp; ML</a>', self.page)

    def test_a_signal_with_one_day_of_history_still_gets_a_chart(self):
        page = read(self.tmp, "signals/one-day-old/index.html")
        self.assertIn("<circle", page)
        self.assertIn("first day as a signal", page)

    def test_share_links_point_at_the_signal_page(self):
        self.assertIn('data-copy="https://nascent.test/signals/world-models/"', self.page)
        self.assertIn("https%3A%2F%2Fnascent.test%2Fsignals%2Fworld-models%2F", self.page)

    def test_signal_pages_are_in_the_sitemap_and_follow_pages_are_not(self):
        sitemap = read(self.tmp, "sitemap.xml")
        self.assertIn("<loc>https://nascent.test/signals/world-models/</loc>", sitemap)
        self.assertIn("<loc>https://nascent.test/signals/one-day-old/</loc>", sitemap)
        self.assertNotIn("/follow/", sitemap)
        self.assertIn("Disallow: /follow/", read(self.tmp, "robots.txt"))


class OldSignalAddresses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = build(ENDPOINT, RETIRED)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_another_address_for_a_signal_redirects_to_its_page(self):
        page = read(self.tmp, "signals/world-model/index.html")
        self.assertIn('http-equiv="refresh" content="0; url=/signals/world-models/"', page)
        self.assertIn('<link rel="canonical" href="https://nascent.test/signals/world-models/">', page)

    def test_a_retired_signal_says_so_and_is_not_indexed(self):
        page = read(self.tmp, "signals/christmas-tree/index.html")
        self.assertIn("no longer a Nascent signal", page)
        self.assertIn("noindex", page)
        self.assertIn('href="/signals/"', page)

    def test_a_live_page_is_never_replaced(self):
        self.assertIn("<polyline", read(self.tmp, "signals/world-models/index.html"))

    def test_none_are_in_the_sitemap_and_odd_addresses_are_ignored(self):
        sitemap = read(self.tmp, "sitemap.xml")
        self.assertNotIn("/signals/world-model/", sitemap)
        self.assertNotIn("christmas-tree", sitemap)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "site", "oops")))


class FollowAndPrivacyPages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = build("")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_landing_pages_for_email_links_exist_and_are_not_indexed(self):
        for slug, words in (("confirmed", "confirmed"), ("unsubscribed", "deleted your email address"), ("invalid", "expired or was already used")):
            page = read(self.tmp, f"follow/{slug}/index.html")
            self.assertIn(words, page)
            self.assertIn('<meta name="robots" content="noindex">', page)

    def test_privacy_page_explains_following_in_plain_english(self):
        page = read(self.tmp, "privacy/index.html")
        self.assertIn('<h2 id="follow">Following a topic by email</h2>', page)
        for phrase in ("your email address", "the topics and signals you chose to follow", "two random codes",
                       "only added to the list when you click the link", "delete your address within 7 days",
                       "one email a week at most", "works in one click", "delete your address straight away",
                       "one email, not two", "Use both to stop it completely",
                       "Cloudflare", "Resend", "consent"):
            self.assertIn(phrase, page, phrase)



class HomepageSignUp(unittest.TestCase):
    """The email sign-up in the homepage hero."""

    def test_off_links_to_the_free_weekly_digest(self):
        tmp = build("")
        self.addCleanup(shutil.rmtree, tmp)
        home = read(tmp, "index.html")
        self.assertIn('<p class="hero-signup"><a class="btn" href="/pricing/">Get the free weekly email</a></p>', home)
        self.assertNotIn("data-follow", home)
        self.assertNotIn("follow.js", home)

    def test_on_shows_a_one_field_form_for_all_signals(self):
        tmp = build(ENDPOINT)
        self.addCleanup(shutil.rmtree, tmp)
        home = read(tmp, "index.html")
        self.assertIn('<form class="follow follow-home" id="signup" data-follow data-topic="all" method="post">', home)
        self.assertIn('<script src="/assets/follow.js" defer></script>', home)
        self.assertNotIn("hero-signup", home)
        # app.js owns id="follow" on the feed's "Follow topic" button; a second one would hide the form
        self.assertEqual(home.count('id="follow"'), 1)

    def test_building_twice_does_not_duplicate_it(self):
        tmp = build(ENDPOINT)
        self.addCleanup(shutil.rmtree, tmp)
        env = {**os.environ, "SITE_URL": "https://nascent.test", "FOLLOW_ENDPOINT": ENDPOINT}
        subprocess.run([sys.executable, os.path.join(tmp, "scripts", "build.py")], check=True, env=env, capture_output=True)
        self.assertEqual(read(tmp, "index.html").count("data-follow"), 1)


if __name__ == "__main__":
    unittest.main()
