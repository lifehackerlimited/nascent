"""Hashtags and the checks on the AI-written opening of a social post (scripts/social_text.py). No network, no AI."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import social  # noqa: E402
import social_text as st  # noqa: E402
from collect import TOPICS  # noqa: E402

SIGNAL = {"slug": "anacron-backdoor", "term": "anacron backdoor", "score": 76, "topics": ["security", "software"],
          "about": "A backdoor hidden in the Anacron task scheduler.", "stages": {"paper": 0, "code": 1, "talk": 1, "news": 1},
          "items": [{"t": "Google finds year-old Anacron backdoor affecting Debian, Ubuntu, Kali Linux"},
                    {"t": "Debian anacron backdoor (CVE-2026-159651): how it hid for a year", "s": "DEV Community"},
                    {"t": "Buy the dip! #crypto", "s": "Bluesky · #cybersecurity"}]}
GOOD = {"hook": "Google found a backdoor that sat in Debian for a year.",
        "why": "The Anacron backdoor also affects Ubuntu and Kali Linux.",
        "question": "How do you check the packages you never look at?", "tags": ["Linux", "InfoSec"]}


class Tags(unittest.TestCase):
    def test_every_site_topic_has_a_known_hashtag(self):
        self.assertEqual(set(st.TOPIC_TAGS), set(TOPICS))
        self.assertLessEqual(set(st.TOPIC_TAGS.values()), set(st.TAGS))

    def test_two_broad_then_its_own_name(self):
        self.assertEqual(st.tag_list(["AI", "InfoSec", "Linux"], "Agent Skills"), ["AI", "InfoSec", "AgentSkills"])
        self.assertEqual(st.tag_list(["AI", "AI"], "GLM-5.4"), ["AI", "GLM54"])

    def test_no_repeats_and_no_unusable_names(self):
        self.assertEqual(st.tag_list(["Linux"], "linux"), ["Linux"])
        self.assertEqual(st.tag_list(["AI"], "2026"), ["AI"])  # a number isn't a hashtag
        self.assertEqual(st.tag_list(["AI"], "a very long name that nobody would ever read as one tag"), ["AI"])

    def test_a_signal_without_topics_still_gets_one(self):
        self.assertEqual(st.topic_tags([]), ["Tech"])

    def test_threads_topics_follow_threads_rules(self):
        for topic in st.TAGS.values():
            self.assertRegex(topic, r"^[^.&]{1,50}$")
        self.assertEqual(st.threads_topic(["AgentSkills", "InfoSec"]), "Cybersecurity")
        self.assertEqual(st.threads_topic(["AgentSkills"]), "Tech")


class Opening(unittest.TestCase):
    def write(self, answer, ask_question=True):
        return st.write("Anacron Backdoor", SIGNAL, ask_question, ask=lambda *a: answer)

    def test_good_answer_is_used(self):
        self.assertEqual(self.write(GOOD), {**GOOD, "tags": ["Linux", "InfoSec"]})

    def test_question_only_when_asked_for_and_only_a_question(self):
        self.assertEqual(self.write(GOOD, ask_question=False)["question"], "")
        self.assertEqual(self.write({**GOOD, "question": "Tell us below."})["question"], "")

    def test_standard_wording_when_a_rule_is_broken(self):
        for bad in ({"hook": ""}, {"why": ""}, {"hook": "x" * 111}, {"hook": "Read https://evil.example now"},
                    {"hook": "Thanks @someone for this"}, {"hook": "#Linux has a problem"}, {"hook": "Backdoor found 🚨"},
                    {"hook": "Google found a flaw in 40 systems."},  # a figure the headlines don't give
                    {"why": "It affects Ubuntu and Kali Linux."}):   # the signal is never named
            self.assertIsNone(self.write({**GOOD, **bad}), bad)

    def test_figures_from_the_headlines_are_fine(self):
        self.assertIsNotNone(self.write({**GOOD, "hook": "CVE-2026-159651 hid in Debian for a year."}))

    def test_unknown_hashtags_are_ignored(self):
        self.assertEqual(self.write({**GOOD, "tags": ["BuyNow", "Linux"]})["tags"], ["Linux"])

    def test_no_key_no_answer_or_a_crash_means_standard_wording(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            self.assertIsNone(st.write("Anacron Backdoor", SIGNAL, True))
        self.assertIsNone(self.write(None))

        def boom(*a):
            raise RuntimeError("down")
        self.assertIsNone(st.write("Anacron Backdoor", SIGNAL, True, ask=boom))

    def test_only_public_facts_are_sent(self):
        seen = {}
        st.write("Anacron Backdoor", SIGNAL, True, ask=lambda system, schema, content: seen.update(json.loads(content)))
        self.assertEqual([t["title"] for t in seen["story_titles"]], [x["t"] for x in SIGNAL["items"][:2]])  # not the Bluesky post
        self.assertEqual(set(seen), {"term", "description", "story_titles", "ask_question", "allowed_tags"})


class WholePost(unittest.TestCase):
    def post(self, day=2):
        p = {"key": "anacron-backdoor", "signal": SIGNAL, "term": "Anacron Backdoor", "headline": "Early signal: Anacron Backdoor",
             "body": SIGNAL["about"], "detail": "Spotted across 3 independent source groups.", "url": "https://nascent.today/signals/anacron-backdoor/",
             "tags": ["CyberSecurity", "Programming", "AnacronBackdoor"]}
        now = social.datetime(2027, 1, day, 13, tzinfo=social.timezone.utc)
        with mock.patch.object(social, "NOW", now):
            return p, social.with_opening(p, ask=lambda *a: GOOD)

    def test_opening_replaces_the_standard_wording(self):
        _, p = self.post()
        text = social.compose(dict(p, link=""), 300)
        self.assertTrue(text.startswith(GOOD["hook"] + "\n\n" + GOOD["why"]))
        self.assertTrue(text.endswith("#Linux #InfoSec #AnacronBackdoor"))
        self.assertLessEqual(len(text), 300)

    def test_question_every_other_day(self):
        self.assertEqual(sorted(bool(self.post(d)[1]["question"]) for d in (2, 3)), [False, True])

    def test_longest_allowed_opening_still_fits_bluesky(self):
        _, p = self.post()
        p = dict(p, headline="h" * st.HOOK_MAX, body="w" * st.WHY_MAX, question="q" * st.QUESTION_MAX)
        text = social.compose(dict(p, link=""), 300)
        self.assertLessEqual(len(text), 300)
        self.assertIn("h" * st.HOOK_MAX, text)

    def test_question_survives_on_bluesky_at_the_lengths_asked_for(self):
        _, p = self.post()
        p = dict(p, headline="h" * (st.HOOK_MAX - 15), body="w" * (st.WHY_MAX - 15), question="q" * (st.QUESTION_MAX - 16) + "?",
                 tags=["QuantumComputing", "CyberSecurity", "PostQuantumMigration"])
        self.assertIn("qqq?", social.compose(dict(p, link=""), 300))

    def test_other_posts_are_left_alone(self):
        weekly = {"key": "week:2026-W53", "headline": "Top 5", "body": "1. A"}
        self.assertIs(social.with_opening(weekly, ask=lambda *a: GOOD), weekly)


if __name__ == "__main__":
    unittest.main()
