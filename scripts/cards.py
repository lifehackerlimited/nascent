#!/usr/bin/env python3
"""A picture for each current signal: its name, score and where it was spotted. Standard library only.

Writes site/signals/<slug>/card.png for every signal flagged in the last two days, and site/signals/card.png with the
week's top risers. Run before build.py, which makes each one the link-preview picture of its page; that is what
Mastodon, Threads and anyone sharing the link shows, and social.py attaches the same file on Bluesky.

The pictures are small HTML pages photographed by the Chrome that GitHub's runners come with (set CHROME_BIN to use
another). Without Chrome, or if a picture fails, that page keeps the general one, site/assets/og.png.

  python scripts/cards.py --html DIR   write the HTML pages only, to look at the design
"""
from __future__ import annotations

import html
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build import SIGNALS, SITE, fmt_date, nice  # noqa: E402
from rising import risers, week_signals  # noqa: E402

E = html.escape
W, H = 1200, 630
MOST = 30  # signals pictured per run
STAGES = (("paper", "research", "paper", "papers"), ("code", "code", "project", "projects"),
          ("talk", "discussion", "thread", "threads"), ("news", "news", "story", "stories"))

STYLE = """
html, body { margin: 0; }
body { position: relative; width: 1200px; height: 630px; overflow: hidden; color: #e9ebf1;
  background: radial-gradient(720px 420px at 12% 0%, #38407d 0%, transparent 100%), radial-gradient(620px 440px at 100% 8%, #1c5a4b 0%, transparent 100%), #0a0c11;
  font-family: "Helvetica Neue", Helvetica, Arial, "Liberation Sans", sans-serif; -webkit-font-smoothing: antialiased; }
.brand { position: absolute; left: 72px; top: 60px; display: flex; align-items: center; gap: 18px; font-size: 34px; font-weight: 700; }
.brand svg { width: 58px; height: 58px; display: block; }
.brand small { margin-left: 8px; font-size: 26px; font-weight: 400; color: #a0a7b5; }
h1 { position: absolute; left: 72px; top: 158px; width: 710px; height: 270px; margin: 0; display: flex; align-items: center; overflow: hidden;
  font-family: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, "Liberation Serif", serif; font-weight: 400; letter-spacing: -.01em; }
h1 span { overflow-wrap: anywhere; }
.ring { position: absolute; right: 72px; top: 150px; width: 280px; height: 280px; }
.ring text { font-family: "Helvetica Neue", Helvetica, Arial, "Liberation Sans", sans-serif; text-anchor: middle; }
.seen { position: absolute; left: 72px; right: 72px; bottom: 58px; display: flex; gap: 18px; }
.seen div { flex: 1; border-radius: 18px; padding: 18px 24px 20px; border: 2px solid #2b3140; color: #6d7485; }
.seen div.on { border-color: #4fe3c1; background: rgba(79, 227, 193, .10); color: #e9ebf1; }
.seen b { display: block; font-size: 30px; line-height: 38px; font-weight: 700; text-transform: capitalize; }
.seen span { font-size: 25px; line-height: 30px; color: #a0a7b5; } .seen div:not(.on) span { color: #6d7485; }
.top { position: absolute; left: 72px; right: 72px; top: 152px; margin: 0; padding: 0; list-style: none; }
.top li { display: flex; align-items: center; height: 82px; border-bottom: 1px solid #2b3140; font-size: 43px; }
.top li:last-child { border: 0; }
.top i { width: 64px; font-style: normal; font-size: 32px; color: #8b9dff; }
.top span { flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; padding-right: 30px;
  font-family: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, "Liberation Serif", serif; }
.top b { font-size: 36px; color: #4fe3c1; }
"""


def brand(note: str) -> str:
    with open(os.path.join(SITE, "assets", "icon.svg"), encoding="utf-8") as f:
        return f'<div class="brand">{f.read()}<span>Nascent</span><small>{E(note)}</small></div>'


def document(body: str) -> str:
    return f'<!doctype html><html lang="en"><meta charset="utf-8"><style>{STYLE}</style><body>{body}</body></html>'


def size_for(term: str) -> int:
    """The largest letter size at which the name fits the 710 x 270 box, wrapping at spaces and after hyphens."""
    parts = re.findall(r"[^\s-]+-?|-", term)
    for px in (124, 108, 94, 80, 68, 56):
        room, lines, used = 710 / (px * .55), 1, 0  # letters per line, at a generous average width
        for n, part in enumerate(parts):
            gap = 1 if used and not parts[n - 1].endswith("-") else 0
            if used and used + gap + len(part) > room:
                lines, used, gap = lines + 1, 0, 0
            used += gap + len(part)
            lines += int((len(part) - 1) // room)  # a word longer than a line is broken
        if lines * px * 1.06 <= 270 and max(map(len, parts), default=0) <= room:
            return px
    return 44


def signal_html(h: dict) -> str:
    term, score = nice(h["term"]), max(0, min(99, int(h.get("score") or 0)))
    around = 2 * 3.14159 * 118
    boxes = []
    for key, label, one, many in STAGES:
        n = (h.get("stages") or {}).get(key, 0)
        boxes.append(f'<div class="on"><b>{label}</b><span>{n} {one if n == 1 else many}</span></div>' if n
                     else f"<div><b>{label}</b><span>not yet</span></div>")
    since = h.get("first_seen") or h.get("first_flagged") or ""
    px = size_for(term)
    return document(brand("Emerging-tech signal" + (f", first spotted {fmt_date(since)}" if since else "")) +
                    f'<h1 style="font-size:{px}px;line-height:{round(px * 1.06)}px"><span>{E(term)}</span></h1>'
                    f'<svg class="ring" viewBox="0 0 280 280"><circle cx="140" cy="140" r="118" fill="none" stroke="#2b3140" stroke-width="20"/>'
                    f'<circle cx="140" cy="140" r="118" fill="none" stroke="#4fe3c1" stroke-width="20" stroke-linecap="round" '
                    f'stroke-dasharray="{around * score / 99:.1f} {around:.1f}" transform="rotate(-90 140 140)"/>'
                    f'<text x="140" y="160" font-size="104" font-weight="700" fill="#e9ebf1">{score}</text>'
                    f'<text x="140" y="200" font-size="27" fill="#a0a7b5">out of 99</text></svg>'
                    f'<div class="seen">{"".join(boxes)}</div>')


def week_html(top: list) -> str:
    rows = "".join(f"<li><i>{n}</i><span>{E(nice(s['term']))}</span><b>{'New' if s['new'] else 'Up ' + str(s['lift'])}</b></li>"
                   for n, s in enumerate(top, 1))
    return document(brand("This week's fastest-rising ideas") + f'<ol class="top">{rows}</ol>')


def pages(history: list, today) -> dict:
    """{path under site/: html} for every picture to make."""
    recent = (today - timedelta(days=2)).isoformat()
    current = sorted((h for h in history if (h.get("last_flagged") or "") >= recent), key=lambda h: -(h.get("score") or 0))
    out = {f"signals/{h['slug']}/card.png": signal_html(h) for h in current[:MOST]}
    top = risers(week_signals(history, today))[:5]
    if len(top) >= 3:
        out["signals/card.png"] = week_html(top)
    return out


# ------------------------------------------------------------------ taking the picture
def chrome() -> str | None:
    names = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
    return os.environ.get("CHROME_BIN") or next((p for p in map(shutil.which, names) if p), None)


def crop(png: bytes, width: int, height: int) -> bytes:
    """Keep the top `height` rows of a PNG. Each row only refers to rows above it, so the rest can simply be cut off.
    (Headless Chrome's page area is shorter than the window asked for, so the photo is taken taller than needed.)"""
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    at, chunks, data = 8, [], b""
    while at < len(png):
        n = struct.unpack(">I", png[at:at + 4])[0]
        kind, body = png[at + 4:at + 8], png[at + 8:at + 8 + n]
        at += 12 + n
        if kind == b"IDAT":
            data += body
        else:
            chunks.append((kind, body))
    w, h, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", chunks[0][1])
    if w != width or h < height or depth != 8 or colour not in (2, 6) or interlace:
        raise ValueError(f"unexpected picture: {w}x{h}, depth {depth}, colour type {colour}")
    rows = zlib.decompress(data)[:height * (1 + width * (3 if colour == 2 else 4))]
    chunks[0] = (b"IHDR", struct.pack(">II", width, height) + chunks[0][1][8:])
    chunks.insert(-1, (b"IDAT", zlib.compress(rows, 9)))
    pack = lambda kind, body: struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    return png[:8] + b"".join(pack(k, b) for k, b in chunks)


def shoot(binary: str, page: str, out: str) -> None:
    with tempfile.TemporaryDirectory(prefix="nascent-card-", ignore_cleanup_errors=True) as tmp:
        src, shot = os.path.join(tmp, "card.html"), os.path.join(tmp, "card.png")
        with open(src, "w", encoding="utf-8") as f:
            f.write(page)
        subprocess.run([binary, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                        "--no-first-run", f"--user-data-dir={tmp}/profile", f"--window-size={W},{H + 200}",
                        f"--screenshot={shot}", "file://" + src],
                       check=True, timeout=45, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with open(shot, "rb") as f:
            picture = crop(f.read(), W, H)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "wb") as f:
        f.write(picture)


def main() -> int:
    todo = pages(SIGNALS, datetime.now(timezone.utc).date())
    if len(sys.argv) == 3 and sys.argv[1] == "--html":
        os.makedirs(sys.argv[2], exist_ok=True)
        for path, page in todo.items():
            with open(os.path.join(sys.argv[2], path.replace("/", "-").replace(".png", ".html")), "w", encoding="utf-8") as f:
                f.write(page)
        return len(todo)
    binary = chrome()
    if not binary:
        print("Cards: no Chrome here, so pages keep the general picture.", file=sys.stderr)
        return 0

    def one(item):
        path, page = item
        try:
            shoot(binary, page, os.path.join(SITE, path))
            return 1
        except Exception as e:  # a missing picture never holds up the site
            print(f"Cards: {path} failed: {type(e).__name__}: {e}"[:300], file=sys.stderr)
            return 0
    with ThreadPoolExecutor(3) as pool:
        made = sum(pool.map(one, todo.items()))
    print(f"Cards: made {made} of {len(todo)} pictures.", file=sys.stderr)
    return made


if __name__ == "__main__":
    main()
