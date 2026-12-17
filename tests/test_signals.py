"""Tests for which headline terms can become Nascent signals (scripts/enrich.py).
Run: python3 -m unittest discover -s tests -v      (standard library only; nothing is fetched)

The junk terms here are real: "look like", "model built", "deep dive", "air force" and "doordash" were all live
signals with their own public pages in December 2026. The headlines are made up to have the same shape."""
import os
import sys
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import enrich  # noqa: E402

REAL_JUNK = ["look like", "model built", "deep dive", "air force", "doordash"]
MORE_REAL_JUNK = ["look back", "take some", "preliminary study", "ceo jensen", "san francisco", "bug reports",
                  "health records", "alice huang", "cop31", "wordpress", "genai", "training data", "too many",
                  "shuts down", "big tech", "next generation", "getting started", "surprisingly simple"]
# Live on the signals page on 17 December 2026: a conference, long-established companies and software, decades-old
# fields, everyday topics, a famous object and fragments of one telescope's name.
DECEMBER_JUNK = ["neurips", "deepseek", "hashicorp", "postgresql", "python library", "operating system",
                 "space telescope", "roman space", "human spaceflight", "cyber attacks", "social engineering",
                 "elliptic curve", "curve cryptography", "orion nebula", "milky way",
                 "random number", "key recovery", "webrtc"]
REAL_GOOD = ["post-quantum cryptography", "speculative decoding", "prompt injection", "coding agent", "mcp servers",
             "formal verification", "humanoid robot", "quantum sensors", "riemann hypothesis", "flow matching",
             "weight-space programming", "on-policy distillation", "agent harnesses", "bitter lesson", "digital twins",
             "glm-5.4", "esp32", "usb2shell", "lora", "webassembly"]

_n = 0


def doc(title, sid, kind, days_ago=1.0, topics=("ai",)):
    global _n
    _n += 1
    when = (enrich.NOW - timedelta(days=days_ago, minutes=_n)).strftime(enrich.ISO)
    return {"id": f"d{_n}", "t": title, "u": f"https://example.org/{_n}", "s": sid, "sid": sid, "k": kind, "p": when,
            "tp": list(topics)}


def padding(n=200):
    """Unrelated stories, so one term isn't a suspiciously large share of a tiny archive."""
    return [doc(f"Qzx{i}aa notes on wvk{i}bb", "plos-one", "research", days_ago=2) for i in range(n)]


def signals(docs):
    return [s["term"] for s in enrich.nascent_signals(docs + padding(), {}, limit=50)]


class TermShape(unittest.TestCase):
    def test_the_real_junk_signals_are_not_terms(self):
        for t in REAL_JUNK + MORE_REAL_JUNK:
            self.assertFalse(enrich.is_term(t), t)

    def test_established_names_and_old_fields_from_december_are_rejected(self):
        for t in DECEMBER_JUNK:
            self.assertTrue(not enrich.is_term(t) or enrich.is_generic(t), t)

    def test_real_good_signals_are_still_terms(self):
        for t in REAL_GOOD:
            self.assertTrue(enrich.is_term(t), t)

    def test_junk_is_never_pulled_out_of_a_headline(self):
        heads = {
            "look like": "What will quantum networks look like in 2030?",
            "model built": "Tessera: an open model built for edge devices",
            "deep dive": "A deep dive into sparse attention",
            "air force": "Air Force awards contract for cloud migration",
            "doordash": "DoorDash confirms breach of customer email addresses",
            "take some": "New chips will take some time to arrive",
            "ceo jensen": "Nvidia CEO Jensen Huang speaks at summit",
            "san francisco": "Robotaxis stall in San Francisco floods",
            "preliminary study": "A preliminary study of agent benchmarks",
        }
        for junk, head in heads.items():
            self.assertNotIn(junk, enrich.terms_of(head), head)

    def test_a_good_term_is_still_pulled_out(self):
        self.assertIn("speculative decoding", enrich.terms_of("Faster inference with speculative decoding on CPUs"))
        self.assertIn("post-quantum cryptography", enrich.terms_of("How to migrate to post-quantum cryptography"))
        self.assertIn("deepseek-v4", enrich.terms_of("DeepSeek-V4 is out"))
        self.assertIn("usb2shell", enrich.terms_of("usb2shell: root from a USB plug-in"))

    def test_verbs_filler_and_adverbs_cannot_be_part_of_a_name(self):
        for w in ("look", "looks", "built", "take", "some", "like", "back", "many", "reportedly", "surprisingly"):
            self.assertFalse(enrich.name_word(w), w)
        for w in ("assembly", "supply", "anomaly", "seed", "working", "decoding", "cryptography"):
            self.assertTrue(enrich.name_word(w), w)

    def test_a_pair_of_words_does_not_reach_across_punctuation(self):
        self.assertNotIn("curation coding", enrich.terms_of("Agentic Curation: Coding Robots Train Policies"))
        self.assertNotIn("solar wind", enrich.terms_of("A mix of Solar & Wind with storage"))
        self.assertIn("solar wind", enrich.terms_of("Turbulence in the solar wind upstream of Mars"))

    def test_accents_possessives_and_contractions(self):
        self.assertFalse(any("pok" in t.split() or "mon" in t.split() for t in enrich.terms_of("Pokémon cards graded by robots")))
        self.assertIn("pokémon cards", enrich.terms_of("Pokémon cards graded by robots"))
        self.assertNotIn("don", " ".join(enrich.terms_of("Robots don't dream")).split())
        self.assertIn("openrouter", enrich.terms_of("OpenRouter's weights leak"))

    def test_version_numbers_and_household_names_are_not_signals(self):
        for t in ("v1.0", "v2", "openai", "iphone", "jensen huang", "spacex starship", "machine learning", "real world"):
            self.assertFalse(enrich.is_term(t), t)

    def test_generic_phrases_are_whole_phrases(self):
        # GENERIC was once built by splitting on newlines, which left three long strings that matched nothing.
        self.assertIn("machine learning", enrich.GENERIC)
        self.assertTrue(all(len(g.split()) == 2 for g in enrich.GENERIC))


class Stoplist(unittest.TestCase):
    def test_the_file_is_read_and_its_terms_are_rejected(self):
        self.assertIn("health records", enrich.STOPLIST)
        self.assertFalse(any(t.startswith("#") or not t.strip() for t in enrich.STOPLIST))
        for t in enrich.STOPLIST:
            self.assertFalse(enrich.is_term(t), t)

    def test_it_is_small(self):
        # The rules do the work. If this list grows long, a rule is missing.
        self.assertLess(len(enrich.STOPLIST), 60)


class Evidence(unittest.TestCase):
    def test_techcrunch_is_a_newsroom_even_on_the_launches_tab(self):
        self.assertEqual(enrich.stage_of(doc("x", "techcrunch", "launch")), "news")
        self.assertEqual(enrich.stage_of(doc("x", "product-hunt", "launch")), "code")
        self.assertEqual(enrich.stage_of(doc("x", "arxiv-ai", "research")), "paper")
        self.assertEqual(enrich.stage_of(doc("x", "hn-front", "discussion")), "talk")

    def test_research_plus_code_plus_discussion_is_a_signal(self):
        docs = [doc("Lattice folding for faster proofs", "arxiv-ai", "research"),
                doc("lattice folding library in Rust", "github-rising", "solution"),
                doc("Is lattice folding the next step for provers?", "hn-front", "discussion")]
        self.assertIn("lattice folding", signals(docs))

    def test_a_company_in_the_news_is_not_a_signal(self):
        # The DoorDash breach: press and forum threads, plus TechCrunch pieces that used to count as "code".
        docs = [doc("QuickCart confirms breach of customer email addresses", "techcrunch", "launch"),
                doc("QuickCart and drone firm expand deliveries", "techcrunch", "launch"),
                doc("QuickCart data haul tops 200M addresses", "the-register", "news"),
                doc("QuickCart hack exposed millions of accounts", "bleepingcomputer", "news"),
                doc("Ask: were you notified by QuickCart?", "hn-front", "discussion"),
                doc("From QuickCart to ministries, hacked groups blame bots", "bsky-tech", "discussion"),
                doc("QuickCart breach thread", "lobsters", "discussion")]
        self.assertEqual(signals(docs), [])
        self.assertIsNone(enrich.evidence(docs))

    def test_news_and_discussion_alone_are_not_enough(self):
        docs = [doc("Plasma looms weave fabric", "the-verge", "news"),
                doc("Plasma looms explained by a weaver", "hn-front", "discussion"),
                doc("Plasma looms are overhyped", "lobsters", "discussion"),
                doc("Plasma looms in the wild", "bsky-tech", "discussion")]
        self.assertEqual(signals(docs), [])

    def test_one_kind_of_source_is_not_enough(self):
        docs = [doc("Plasma looms: a theory", "arxiv-ai", "research"),
                doc("Plasma looms at scale", "nature", "research"),
                doc("Benchmarking plasma looms", "hf-papers", "research")]
        self.assertEqual(signals(docs), [])

    def test_mostly_news_is_not_early(self):
        docs = [doc("Plasma looms: a theory", "arxiv-ai", "research"),
                doc("Plasma looms explained by a weaver", "hn-front", "discussion"),
                doc("Plasma looms weave fabric", "the-verge", "news"),
                doc("Plasma looms reach factories", "the-register", "news")]
        self.assertEqual(signals(docs), [])

    def test_the_same_headline_from_several_feeds_counts_once(self):
        # One paper, listed by arXiv and Hugging Face Papers and then posted to a forum, is one story.
        title = "Verifiable Rewards Replay: Train The Sampler Not The Trainer"
        docs = [doc(title, "arxiv-ai", "research"), doc(title, "hf-papers", "research"), doc(title, "hn-front", "discussion")]
        self.assertEqual(len(enrich.distinct_stories(docs)), 1)
        self.assertEqual(enrich.distinct_stories(docs)[0]["k"], "research")  # the paper stands for the group
        self.assertEqual(signals(docs), [])

    def test_it_needs_three_source_families(self):
        docs = [doc("Lattice folding for faster proofs", "arxiv-ai", "research"),
                doc("Lattice folding on trapped ions", "arxiv-quantum", "research"),
                doc("Lattice folding discussion", "hn-front", "discussion")]
        self.assertEqual(signals(docs), [])

    def test_counts_shown_on_the_signal_page_use_the_same_rules(self):
        docs = [doc("Lattice folding for faster proofs", "arxiv-ai", "research"),
                doc("Lattice folding for faster proofs", "hf-papers", "research"),
                doc("lattice folding library in Rust", "github-rising", "solution"),
                doc("Is lattice folding the next step for provers?", "hn-front", "discussion"),
                doc("Startup bets on lattice folding", "techcrunch", "launch")]
        sig = next(s for s in enrich.nascent_signals(docs + padding(), {}, limit=50) if s["term"] == "lattice folding")
        self.assertEqual(sig["stages"], {"paper": 1, "code": 1, "talk": 1, "news": 1})
        self.assertEqual(sig["mentions"], 4)


class LivePanel(unittest.TestCase):
    def test_junk_repeated_across_unrelated_stories_never_reaches_the_panel(self):
        docs = [
            doc("Two ice giants look like twins", "sd-tech", "news"),
            doc("Does this galaxy look like a cat?", "bsky-science", "discussion"),
            doc("What could Pascal look like in 2030?", "lobsters", "discussion"),
            doc("What does a good eval look like", "arxiv-ai", "research"),
            doc("Model built on lab tests predicts part failure", "techxplore", "news"),
            doc("Tessera: an open model built for local setups", "product-hunt", "launch"),
            doc("A physical model built for the edge", "hf-blog", "insight"),
            doc("A model built to speed up drug discovery", "hn-front", "discussion"),
            doc("A deep dive into sparse attention", "arxiv-ai", "research"),
            doc("Deep dive: how the scheduler works", "hn-front", "discussion"),
            doc("Deep dive on battery chemistry", "lobsters", "discussion"),
            doc("Air Force cloud breach, and more", "hackaday", "solution"),
            doc("Air Force awards contract for cloud migration", "bsky-tech", "discussion"),
            doc("Air Force tests a new drone", "slashdot", "discussion"),
            doc("Air Force grounded by a software bug", "hn-front", "discussion"),
            doc("Faster inference with speculative decoding", "arxiv-ai", "research"),
            doc("speculative decoding for llama.cpp", "github-ai", "solution"),
            doc("Speculative decoding is underrated", "hn-front", "discussion"),
        ]
        got = signals(docs)
        self.assertEqual(got, ["speculative decoding"])

    def test_singular_and_plural_are_one_signal(self):
        docs = []
        for form in ("lattice prover", "lattice provers"):
            docs += [doc(f"A {form} paper {form}", "arxiv-ai", "research"), doc(f"{form} in Rust", "github-rising", "solution"),
                     doc(f"Why {form} matter", "hn-front", "discussion")]
        got = signals(docs)
        self.assertEqual(len([t for t in got if t.startswith("lattice prover")]), 1)


class PluralStem(unittest.TestCase):
    def test_singular_and_plural_share_a_stem(self):
        for one, many in (("coding agent", "coding agents"), ("agent harness", "agent harnesses"),
                          ("vector database", "vector databases"), ("agent sandbox", "agent sandboxes"),
                          ("model patch", "model patches"), ("neural mesh", "neural meshes")):
            self.assertEqual(enrich.plural_stem(one), enrich.plural_stem(many), one)

    def test_words_that_only_look_plural_are_left_whole(self):
        for t in ("agent harness", "noisy gas", "city bus", "wireless", "kubernetes cluster"):
            self.assertEqual(enrich.plural_stem(t), t)

    def test_different_ideas_do_not_merge(self):
        self.assertNotEqual(enrich.plural_stem("agent harness"), enrich.plural_stem("agent memory"))

    def test_history_keeps_one_page_for_agent_harness(self):
        today = enrich.NOW.strftime("%Y-%m-%d")
        prev = [{"slug": enrich.slugify(t), "term": t, "score": 60, "peak": 60, "first_flagged": today,
                 "last_flagged": today, "history": [[today, 60]], "items": []} for t in ("agent harnesses", "agent harness")]
        self.assertEqual(len(enrich.update_signal_history(prev, [])), 1)


class History(unittest.TestCase):
    def entry(self, term):
        today = enrich.NOW.strftime("%Y-%m-%d")
        return {"slug": enrich.slugify(term), "term": term, "score": 60, "peak": 60, "first_flagged": today,
                "last_flagged": today, "history": [[today, 60]], "items": []}

    def test_old_junk_pages_are_dropped_and_good_ones_kept(self):
        prev = [self.entry(t) for t in REAL_JUNK + ["speculative decoding", "post-quantum cryptography"]]
        kept = [h["term"] for h in enrich.update_signal_history(prev, [])]
        self.assertEqual(sorted(kept), ["post-quantum cryptography", "speculative decoding"])

    def test_a_kept_page_keeps_its_history(self):
        prev = [self.entry("speculative decoding")]
        prev[0]["history"] = [["2026-12-01", 40], ["2026-12-05", 58]]
        prev[0]["about"] = "A way to speed up text generation."
        out = enrich.update_signal_history(prev, [])
        self.assertEqual(out[0]["history"], [["2026-12-01", 40], ["2026-12-05", 58]])
        self.assertEqual(out[0]["about"], "A way to speed up text generation.")


if __name__ == "__main__":
    unittest.main()
