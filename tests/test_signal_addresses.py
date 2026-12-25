"""Signal addresses, the AI check's verdicts, and reading back the published site. Nothing here uses the network.
Run: python3 -m unittest discover -s tests"""
import copy
import io
import os
import sys
import unittest
import urllib.error
from datetime import timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import enrich  # noqa: E402
import summarize  # noqa: E402

TODAY = enrich.NOW.strftime("%Y-%m-%d")


def day(ago):
    return (enrich.NOW - timedelta(days=ago)).strftime("%Y-%m-%d")


def entry(term, first=10, last=0, **kw):
    return {"slug": enrich.slugify(term), "term": term, "score": 60, "peak": 60, "first_flagged": day(first),
            "last_flagged": day(last), "first_news": 0, "history": [[day(last), 60]], "items": [], **kw}


def live(term, score=70):
    return {"term": term, "score": score, "stages": {"paper": 2, "code": 1, "talk": 1, "news": 1}, "sources": 4,
            "mentions": 5, "topics": ["ai"], "items": [{"id": enrich.slugify(term), "t": f"About {term}", "p": f"{TODAY}T00:00:00Z"}]}


def yes(*terms):
    return {enrich.signal_key(t): {"keep": True, "same_as": None, "on": TODAY} for t in terms}


def no(*terms):
    return {enrich.signal_key(t): {"keep": False, "same_as": None, "on": TODAY} for t in terms}


class Addresses(unittest.TestCase):
    def test_a_plural_keeps_the_first_address_and_date(self):
        prev = [entry("lattice codes", first=3), entry("lattice code", first=20, last=5)]
        out = enrich.update_signal_history(prev, [])
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["slug"], out[0]["first_flagged"]), ("lattice-code", day(20)))
        self.assertEqual(out[0]["aliases"], ["lattice-codes"])
        self.assertEqual(len(out[0]["history"]), 2)

    def test_a_live_signal_uses_the_address_it_was_first_published_at(self):
        shown, _ = enrich.publish_signals([live("lattice codes")], [entry("lattice code")], {}, {})
        self.assertEqual(shown[0]["slug"], "lattice-code")

    def test_name_and_first_date_do_not_flip_between_singular_and_plural(self):
        hist = [entry("lattice codes", first_seen=day(40))]
        shown, out = enrich.publish_signals([{**live("lattice code"), "first_seen": day(5)}], hist, {}, {})
        self.assertEqual((out[0]["term"], out[0]["first_seen"], shown[0]["term"]), ("lattice codes", day(40), "lattice codes"))

    def test_a_page_that_goes_leaves_its_addresses_behind(self):
        retired = {}
        prev = [entry("lattice code", aliases=["lattice-codes"]), entry("ion trap", first=300, last=200)]
        out = enrich.update_signal_history(prev, [], retired=retired, verdicts=no("lattice code"))
        self.assertEqual(out, [])
        self.assertEqual(set(retired), {"lattice-code", "lattice-codes", "ion-trap"})

    def test_a_retired_idea_that_returns_keeps_its_old_date_but_claims_nothing(self):
        retired = {"lattice-codes": {"term": "lattice codes", "first_flagged": day(30), "last_flagged": day(25)}}
        _, out = enrich.publish_signals([live("lattice code")], [], retired, {})
        self.assertEqual((out[0]["first_flagged"], out[0]["first_news"]), (day(30), None))
        self.assertEqual(out[0]["aliases"], ["lattice-codes"])
        self.assertEqual(retired, {})

    def test_a_duplicate_redirects_to_the_one_that_stays(self):
        verdicts = {**yes("lattice code"), **no("grid code")}
        verdicts["grid code"]["same_as"] = "lattice code"
        out = enrich.update_signal_history([entry("lattice code"), entry("grid code")], [], retired={}, verdicts=verdicts)
        self.assertEqual([(h["slug"], h.get("aliases")) for h in out], [("lattice-code", ["grid-code"])])

    def test_a_duplicate_hands_over_its_history(self):
        verdicts = {**yes("lattice code"), **no("grid code")}
        verdicts["grid code"]["same_as"] = "lattice code"
        prev = [entry("lattice code", first=2), entry("grid code", first=30, last=4, peak=90)]
        out = enrich.update_signal_history(prev, [], retired={}, verdicts=verdicts)
        self.assertEqual(len(out), 1)
        h = out[0]
        self.assertEqual((h["slug"], h["term"], h["first_flagged"], h["peak"], h["first_news"], len(h["history"])),
                         ("lattice-code", "lattice code", day(30), 90, None, 2))
        self.assertEqual(enrich.update_signal_history(out, [], retired={}, verdicts=verdicts), out)

    def test_a_page_the_check_got_wrong_comes_back_whole(self):
        page = entry("lattice code", first=20, about="What it is.", aliases=["lattice-codes"], history=[[day(9), 50], [day(3), 60]])
        retired = {}
        self.assertEqual(enrich.update_signal_history([copy.deepcopy(page)], [], retired=retired, verdicts=no("lattice code")), [])
        self.assertEqual(enrich.update_signal_history([], [], retired=retired, verdicts=no("lattice code")), [])  # a later run
        with mock.patch.object(enrich, "ALLOWED_KEYS", {"lattice code"}):
            out = enrich.update_signal_history([], [], retired=retired, verdicts=no("lattice code"))
        self.assertEqual((out, retired), ([page], {}))

    def test_a_turned_down_page_is_not_kept_for_ever(self):
        retired = {"grid-code": {"term": "grid code", "last_flagged": day(200), "entry": entry("grid code", first=300, last=200)}}
        enrich.update_signal_history([], [], retired=retired, verdicts=yes("grid code"))
        self.assertEqual(retired, {"grid-code": {"term": "grid code", "last_flagged": day(200)}})

    def test_duplicates_that_point_at_each_other_do_not_loop(self):
        verdicts = no("grid code", "mesh code")
        verdicts["grid code"]["same_as"], verdicts["mesh code"]["same_as"] = "mesh code", "grid code"
        retired = {}
        self.assertEqual(enrich.update_signal_history([entry("grid code")], [], retired=retired, verdicts=verdicts), [])
        self.assertIn("grid-code", retired)

    def test_publishing_twice_changes_nothing(self):
        retired = {"old-idea": {"term": "old idea", "first_flagged": day(40), "last_flagged": day(30)}}
        cands = [live("lattice codes"), live("ion trap")]
        verdicts = yes("lattice code", "ion trap")
        a, h1 = enrich.publish_signals(cands, [entry("lattice code")], retired, verdicts)
        before = copy.deepcopy((a, h1, retired))
        b, h2 = enrich.publish_signals(cands, h1, retired, verdicts)
        norm = lambda h: [{**x, "history": [list(d) for d in x["history"]]} for x in h]
        self.assertEqual((b, norm(h2), retired), (before[0], norm(before[1]), before[2]))

    def test_two_spellings_with_one_address_are_listed_once(self):
        shown, hist = enrich.publish_signals([live("lattice-code"), live("lattice code")], [], {}, {})
        self.assertEqual((len(shown), len(hist)), (1, 1))

    def test_the_seed_file_is_well_formed(self):
        seeded = enrich.seed_retired({})
        self.assertGreater(len(seeded), 10)
        for slug, r in seeded.items():
            self.assertRegex(slug, r"^[a-z0-9-]{1,60}$")
            self.assertTrue(r["term"])


class FirstSeen(unittest.TestCase):
    def test_an_idea_still_being_mentioned_never_looks_new_again(self):
        old = enrich.iso_ago(days=300)
        archive = [{"t": "Lattice code tricks", "p": enrich.iso_ago(days=1)}]
        fs = enrich.update_first_seen({"lattice code": old, "gone idea": old, "quiet idea": enrich.iso_ago(days=61)}, archive)
        self.assertEqual(fs["lattice code"], old)
        self.assertNotIn("gone idea", fs)
        self.assertIn("quiet idea", fs)


class Verdicts(unittest.TestCase):
    def test_who_may_be_shown(self):
        self.assertTrue(enrich.approved("ion trap", {}))                             # no AI check: the rules decide
        self.assertFalse(enrich.approved("ion trap", yes("other")))                  # waits to be checked
        self.assertTrue(enrich.approved("ion trap", yes("other"), published=True))   # already has a page
        self.assertTrue(enrich.approved("ion traps", yes("ion trap")))
        self.assertFalse(enrich.approved("ion trap", no("ion trap"), published=True))
        with mock.patch.object(enrich, "ALLOWED_KEYS", {"ion trap"}):
            self.assertTrue(enrich.approved("ion trap", no("ion trap")))

    def test_old_answers_are_forgotten_unless_the_term_has_a_page(self):
        v = {**yes("lattice code"), **no("ion trap", "grid code")}
        v["lattice code"]["on"] = v["ion trap"]["on"] = day(120)
        self.assertEqual(set(enrich.prune_verdicts(v, [entry("lattice code")])), {"lattice code", "grid code"})

    def test_only_unchecked_terms_are_asked_about_once(self):
        asked = summarize.to_check([live("lattice codes"), live("ion trap")], [entry("lattice code"), entry("grid code")],
                                   no("ion trap"))
        self.assertEqual([a["term"] for a in asked], ["lattice codes", "grid code"])
        self.assertEqual(asked[0]["headlines"], ["About lattice codes"])

    def test_answers_about_terms_nobody_asked_about_are_ignored(self):
        answer = {"terms": [{"term": "ion trap", "keep": True, "same_as": ""}, {"term": "surprise", "keep": True, "same_as": ""}]}
        self.assertEqual(set(summarize.read_verdicts(answer, [{"term": "ion trap"}], {})), {"ion trap"})

    def test_two_copies_of_each_other_do_not_both_go(self):
        answer = {"terms": [{"term": "grid code", "keep": True, "same_as": "mesh code"},
                            {"term": "mesh code", "keep": True, "same_as": "grid code"}]}
        got = summarize.read_verdicts(answer, [{"term": "grid code"}, {"term": "mesh code"}], {})
        self.assertEqual(sorted(v["keep"] for v in got.values()), [False, True])

    def test_a_copy_of_an_allowlisted_term_is_merged_into_it(self):
        answer = {"terms": [{"term": "grid code", "keep": True, "same_as": "mesh code"}]}
        with mock.patch.object(enrich, "ALLOWED_KEYS", {"mesh code"}):
            got = summarize.read_verdicts(answer, [{"term": "grid code"}], no("mesh code"))
        self.assertEqual((got["grid code"]["keep"], got["grid code"]["same_as"]), (False, "mesh code"))

    def test_a_failed_check_changes_nothing(self):
        hist = [entry("lattice code")]
        with mock.patch.object(summarize, "ask", return_value=None), \
                mock.patch.object(summarize, "save", side_effect=AssertionError("must not write")):
            self.assertIs(summarize.check_signals(None, {"items": []}, {}, hist, {}), hist)

    def test_a_check_republishes_without_the_rejected_terms(self):
        saved, feed = {}, {"items": [{"id": "ion-trap"}], "signals": []}
        answer = {"terms": [{"term": "lattice code", "keep": False, "same_as": ""}, {"term": "ion trap", "keep": True, "same_as": ""}]}
        with mock.patch.object(summarize, "ask", return_value=(answer, None)), \
                mock.patch.object(summarize, "save", side_effect=saved.__setitem__), \
                mock.patch("builtins.open", return_value=io.StringIO(summarize.json.dumps([live("lattice code"), live("ion trap")]))), \
                mock.patch.object(summarize, "save_digest") as md, mock.patch.object(sys, "stderr"):
            hist = summarize.check_signals(None, feed, {}, [entry("lattice code")], {})
        self.assertEqual([h["slug"] for h in hist], ["ion-trap"])
        md.assert_called_once_with(feed)
        self.assertEqual([s["slug"] for s in saved["feed.json"]["signals"]], ["ion-trap"])
        self.assertEqual(feed["items"][0]["signal"], "ion trap")
        self.assertIn("lattice-code", saved["retired.json"])
        self.assertIn("ion trap", saved["state.json"]["verdicts"])


class PublishedSite(unittest.TestCase):
    def fetch(self, effect, **kw):
        with mock.patch.object(enrich.urllib.request, "urlopen", side_effect=effect) as o:
            try:
                return enrich.fetch_previous("https://nascent.test", "data/x.json", {"d": 1}, wait=0, **kw), o.call_count
            except RuntimeError as e:
                return e, o.call_count

    def test_a_missing_file_is_a_fresh_start(self):
        gone = urllib.error.HTTPError("u", 404, "no", {}, None)
        self.assertEqual(self.fetch(gone), ({"d": 1}, 1))

    def test_any_other_failure_stops_the_run_instead_of_wiping_history(self):
        for err in (urllib.error.HTTPError("u", 503, "no", {}, None), TimeoutError(), urllib.error.URLError("dns")):
            got, calls = self.fetch(err)
            self.assertIsInstance(got, RuntimeError)
            self.assertEqual(calls, 3)

    def test_a_history_file_can_only_be_missing_on_a_first_run(self):
        gone = urllib.error.HTTPError("u", 404, "no", {}, None)
        with mock.patch.dict(os.environ, {"NASCENT_FIRST_RUN": ""}):
            self.assertIsInstance(self.fetch(gone, required=True)[0], RuntimeError)
        with mock.patch.dict(os.environ, {"NASCENT_FIRST_RUN": "1"}):
            self.assertEqual(self.fetch(gone, required=True), ({"d": 1}, 1))

    def test_a_blip_is_retried(self):
        got, calls = self.fetch([TimeoutError(), io.BytesIO(b"[1]")])
        self.assertEqual((got, calls), ([1], 2))


if __name__ == "__main__":
    unittest.main()
