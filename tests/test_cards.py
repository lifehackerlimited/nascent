"""The pictures of signals (scripts/cards.py) and how pages point at them. The one test that takes a real picture runs
where Chrome is installed, which includes GitHub's runners."""
import os
import struct
import sys
import tempfile
import unittest
import zlib
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import build  # noqa: E402
import cards  # noqa: E402

TODAY = date(2027, 1, 8)


def sig(slug, last="2027-01-08", **kw):
    return {"slug": slug, "term": slug.replace("-", " "), "score": 60, "last_flagged": last, "first_seen": "2027-01-02T00:00:00Z",
            "stages": {"paper": 2, "code": 1, "talk": 0, "news": 0}, "history": [[last, 60]], **kw}


def png(width, height, colour=2):
    """A picture whose every row uses the "up" filter, so cutting rows wrongly would show."""
    row = width * (3 if colour == 2 else 4)
    rows = b"".join(b"\x02" + bytes([y % 7]) * row for y in range(height))
    pack = lambda k, b: struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b))
    data = zlib.compress(rows)
    return (b"\x89PNG\r\n\x1a\n" + pack(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, colour, 0, 0, 0)) +
            pack(b"IDAT", data[:20]) + pack(b"IDAT", data[20:]) + pack(b"IEND", b"")), rows


class Pages(unittest.TestCase):
    def test_current_signals_and_the_week(self):
        out = cards.pages([sig("a-b"), sig("c-d"), sig("e-f"), sig("old-one", last="2026-12-01")], TODAY)
        self.assertEqual(set(out), {"signals/a-b/card.png", "signals/c-d/card.png", "signals/e-f/card.png", "signals/card.png"})

    def test_no_weekly_picture_for_a_quiet_week(self):
        self.assertNotIn("signals/card.png", cards.pages([sig("a-b")], TODAY))

    def test_what_is_on_it(self):
        page = cards.signal_html(sig("x", term="<b>bold</b> idea", score=250))
        self.assertIn("&lt;b&gt;bold", page.replace("&lt;b&gt;Bold", "&lt;b&gt;bold"))
        self.assertNotIn("<b>bold", page.lower().replace("<b>research", ""))
        self.assertIn(">99</text>", page)  # a score never runs past the ring
        self.assertIn("2 papers", page)
        self.assertIn("1 project<", page)
        self.assertEqual(page.count("not yet"), 2)
        self.assertIn("first spotted 2 Jan 2027", page)

    def test_long_names_get_smaller_letters(self):
        sizes = [cards.size_for(t) for t in ("GLM-5.4", "Post-quantum Migration", "Electroencephalography",
                                             "Speculative Decoding for Reasoning Models")]
        self.assertEqual(sizes[0], 124)
        self.assertTrue(all(44 <= s < 124 for s in sizes[1:]))


class Crop(unittest.TestCase):
    def test_keeps_the_top_rows_exactly(self):
        for colour in (2, 6):
            picture, rows = png(40, 30, colour)
            out = cards.crop(picture, 40, 20)
            self.assertEqual(struct.unpack(">II", out[16:24]), (40, 20))
            at = out.index(b"IDAT")
            size = struct.unpack(">I", out[at - 4:at])[0]
            self.assertEqual(zlib.decompress(out[at + 4:at + 4 + size]), rows[:20 * len(rows) // 30])

    def test_refuses_anything_unexpected(self):
        for bad in (b"<html>", png(40, 10)[0], png(39, 30)[0]):
            with self.assertRaises(ValueError):
                cards.crop(bad, 40, 20)


class PreviewPicture(unittest.TestCase):
    def test_page_uses_its_picture_only_once_made(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "assets"))
            os.makedirs(os.path.join(tmp, "signals", "x"))
            open(os.path.join(tmp, "assets", "og.png"), "wb").close()
            old, build.SITE = build.SITE, tmp
            self.addCleanup(setattr, build, "SITE", old)
            social = {"image": "signals/x/card.png", "alt": "Nascent signal: X, score 60 out of 99."}
            self.assertIn('og:image" content="' + build.BASE + '/assets/og.png"', build.meta("t", "d", "signals/x/", social=social))
            with open(os.path.join(tmp, "signals", "x", "card.png"), "wb") as f:
                f.write(b"picture")
            page = build.meta("t", "d", "signals/x/", social=social)
            self.assertRegex(page, r'og:image" content="https://[^"]+/signals/x/card\.png\?v=[0-9a-f]{8}"')
            self.assertIn("score 60 out of 99.", page)


@unittest.skipUnless(cards.chrome(), "Chrome isn't installed here")
class RealPicture(unittest.TestCase):
    def test_takes_a_picture_of_the_right_size(self):
        keep = os.environ.get("CARD_SAMPLES")  # the test workflow keeps these to look at
        with tempfile.TemporaryDirectory() as tmp:
            pages = cards.pages([sig("anacron-backdoor"), sig("post-quantum-migration"), sig("agent-skills")], TODAY)
            for path, page in pages.items():
                out = os.path.join(keep or tmp, path.replace("/", "-"))
                cards.shoot(cards.chrome(), page, out)
                with open(out, "rb") as f:
                    data = f.read()
                self.assertEqual(struct.unpack(">II", data[16:24]), (cards.W, cards.H))
                self.assertGreater(len(data), 20_000)  # not a blank page
                self.assertLess(len(data), 950_000)    # Bluesky's limit


if __name__ == "__main__":
    unittest.main()
