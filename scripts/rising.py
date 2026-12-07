#!/usr/bin/env python3
"""Nascent "what rose this week": the free weekly email for people who follow a topic or signal.
Standard library only.

It reads the public signal history (data/signals.json), picks the signals that rose over the last 7 days, and builds
one email per confirmed follower: the things they follow first, then the week's top risers, each linking to its signal
page, with one line about the Team plan at the bottom and a one-click unsubscribe link.

Followers come from the follow endpoint (worker/), which only ever hands over addresses that clicked the link in their
confirmation email.

Modes:
  python scripts/rising.py preview   Write sample emails to ./digest-preview/rising-*.html. Uses made-up followers
                                     (example.com addresses), contacts neither the follow endpoint nor Resend, and
                                     cannot send anything.
  python scripts/rising.py weekly    The scheduled job (.github/workflows/rising.yml). Does nothing unless
                                     RISING_DIGEST says so:
                                       unset / "off"   do nothing (the default)
                                       "dry-run"       fetch followers, build every email, print the counts, send nothing
                                       "send"          send for real

Settings (GitHub Actions secrets and variables):
  RISING_DIGEST       variable: off | dry-run | send (see above)
  FOLLOW_EXPORT_KEY   secret: the same value as the worker's EXPORT_KEY, to read the confirmed followers
  RESEND_API_KEY      secret: only used in "send" mode
  RISING_FROM         variable, optional: sender, e.g. "Nascent <signals@nascent.today>" (falls back to DIGEST_FROM)
Optional env:
  FOLLOW_ENDPOINT     overrides follow.endpoint from config.json
  RISING_SIGNALS      path to a local signals.json (preview and tests; default: the copy in site/data, else the live site)
  SITE_URL            overrides site_url from config.json
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = json.load(open(os.path.join(ROOT, "config.json")))
SITE = (os.environ.get("SITE_URL") or CFG["site_url"]).rstrip("/")
NAME = CFG["site_name"]
E = html.escape
ENV = lambda k: (os.environ.get(k) or "").strip()
PREVIEW_DIR = os.path.join(ROOT, "digest-preview")
EMAIL_RE = re.compile(r"[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[^@\s<>\"',;]+")
SLUG_RE = re.compile(r"[a-z0-9-]{1,60}")
STAGES = (("paper", "papers"), ("code", "code"), ("talk", "talk"), ("news", "news"))
SMALL = {"a", "an", "and", "as", "at", "for", "in", "of", "on", "or", "the", "to", "vs", "via", "with"}
ACRONYMS = {"ai", "llm", "llms", "gpu", "gpus", "cpu", "api", "rag", "nasa", "esa", "iss", "agi", "vr", "ar", "ml",
            "nlp", "crispr", "mrna", "dna", "rna", "ev", "evs", "iot", "5g", "6g", "uk", "us", "eu", "mcp", "tpu", "npu"}

TOP_N = 8       # week's top risers in each email
MATCHED_N = 5   # "because you follow" entries in each email


def nice(term: str) -> str:
    """Same capitalisation as the signal pages (scripts/build.py nice())."""
    out = []
    for n, w in enumerate(term.split()):
        if w in ACRONYMS:
            out.append(w.upper())
        elif n and w in SMALL:
            out.append(w)
        elif any(c.isdigit() or c.isupper() for c in w):
            out.append(w)
        else:
            out.append(w[:1].upper() + w[1:])
    return " ".join(out)


def follow_endpoint() -> str:
    u = (ENV("FOLLOW_ENDPOINT") or (CFG.get("follow") or {}).get("endpoint") or "").strip().rstrip("/")
    return u if re.fullmatch(r"https://[a-z0-9.-]+(:\d+)?(/[A-Za-z0-9/_-]*)?", u) else ""


# ------------------------------------------------------------------ selection
def week_signals(history: list, today: date) -> list[dict]:
    """Every signal with a score in the 7 days ending `today`, with how far it moved.

    `change` compares this week's latest score with the last score from the week before. A signal with no score in
    the week before is `new` (first flagged this week) or `back` (flagged before, quiet last week), and counts as
    having risen from zero. Strongest rise first."""
    start = (today - timedelta(days=6)).isoformat()
    prev_start = (today - timedelta(days=13)).isoformat()
    end = today.isoformat()
    out = []
    for h in history:
        slug = h.get("slug") if isinstance(h, dict) else None
        if not (isinstance(slug, str) and SLUG_RE.fullmatch(slug) and h.get("term")):
            continue
        pts = sorted((d, v) for d, v in (h.get("history") or []) if isinstance(d, str) and isinstance(v, (int, float)))
        week = [v for d, v in pts if start <= d <= end]
        if not week:
            continue
        before = [v for d, v in pts if prev_start <= d < start]
        latest = week[-1]
        baseline = before[-1] if before else None
        ever_before = any(d < start for d, _ in pts)
        out.append({
            "slug": slug, "term": h["term"], "score": latest, "peak": max(week),
            "change": None if baseline is None else latest - baseline,
            "lift": latest - (baseline or 0),
            "new": baseline is None and not ever_before, "back": baseline is None and ever_before,
            "about": h.get("about") or "", "stages": h.get("stages") or {}, "sources": h.get("sources", 0),
            "topics": [t for t in (h.get("topics") or []) if isinstance(t, str)],
        })
    out.sort(key=lambda s: (-s["lift"], -s["score"], s["slug"]))
    return out


def risers(signals: list[dict]) -> list[dict]:
    """The ones that actually went up this week."""
    return [s for s in signals if s["lift"] > 0]


def follows(sig: dict, topics: list) -> bool:
    return f"signal:{sig['slug']}" in topics or any(f"topic:{t}" in topics for t in sig["topics"])


def select(signals: list[dict], topics: list) -> tuple[list[dict], list[dict]]:
    """(matched, top) for one follower. `matched`: this week's signals they follow, by name or through a topic,
    whether or not they rose (they asked about these). `top`: the week's biggest risers, without repeats.
    Following "all" has no matches of its own; those readers just get the top risers."""
    matched = sorted((s for s in signals if follows(s, topics)), key=lambda s: (-s["score"], s["slug"]))[:MATCHED_N]
    seen = {s["slug"] for s in matched}
    top = [s for s in risers(signals) if s["slug"] not in seen][:TOP_N]
    return matched, top


# ------------------------------------------------------------------ email
def movement(s: dict) -> str:
    if s["new"]:
        return "New this week"
    if s["back"]:
        return "Back this week"
    if s["change"] > 0:
        return f"Up {s['change']} this week"
    if s["change"] < 0:
        return f"Down {-s['change']} this week"
    return "Steady this week"


def signal_url(slug: str) -> str:
    return f"{SITE}/signals/{slug}/?utm_source=rising&utm_medium=email&utm_campaign=weekly"


def seen_in(s: dict) -> str:
    bits = [f"{s['stages'][k]} {label}" for k, label in STAGES if s["stages"].get(k)]
    return " · ".join(bits)


def signal_html(s: dict) -> str:
    about = f'<div style="font:14px/1.5 -apple-system,Segoe UI,sans-serif;color:#4b5260">{E(s["about"][:300])}</div>' if s["about"] else ""
    seen = f' · {E(seen_in(s))}' if seen_in(s) else ""
    return (f'<tr><td style="padding:14px 0;border-bottom:1px solid #e6e6e1">'
            f'<div style="font:600 11px Menlo,monospace;color:#6b7280;text-transform:uppercase;letter-spacing:.06em">'
            f'Score {s["score"]}/99 · <span style="color:#138a63">{E(movement(s))}</span>{seen}</div>'
            f'<a href="{E(signal_url(s["slug"]))}" style="display:block;margin:4px 0;font:500 19px Georgia,serif;color:#14161b;text-decoration:none">{E(nice(s["term"]))}</a>'
            f'{about}</td></tr>')


def team_line() -> tuple[str, str]:
    p = CFG["plans"]
    url = f"{SITE}/pricing/?utm_source=rising&utm_medium=email&utm_campaign=weekly"
    text = (f"Tracking this for work? The Team plan sends up to {p['team_seats']} people a daily digest filtered to their own "
            f"keywords, with a private feed for your tools: {p['currency']}{p['team_monthly']}/month, free for {p['trial_days']} days.")
    return text, url


def render(follower: dict, matched: list[dict], top: list[dict], today: date) -> dict:
    """One follower's email as a message dict: {to, subject, html, text, headers}."""
    lead = [nice(s["term"]) for s in (matched + top)[:2]]
    more = len(matched) + len(top) - len(lead)
    subject = "What rose this week: " + ", ".join(lead) + (f" and {more} more" if more > 0 else "")
    unsub = follower["unsubscribe_url"]
    start = today - timedelta(days=6)
    parts = [f'<p style="font:15px -apple-system,Segoe UI,sans-serif;color:#4b5260;margin:0">Signals that rose across research, code and discussion, '
             f'{start.day} {start:%B} to {today.day} {today:%B}.</p>']
    if matched:
        parts.append('<h2 style="font:500 20px Georgia,serif;margin:24px 0 0">Because you follow them</h2>'
                     f'<table width="100%" cellpadding="0" cellspacing="0">{"".join(map(signal_html, matched))}</table>')
    if top:
        parts.append(f'<h2 style="font:500 20px Georgia,serif;margin:24px 0 0">{"Also rising" if matched else "Rising this week"}</h2>'
                     f'<table width="100%" cellpadding="0" cellspacing="0">{"".join(map(signal_html, top))}</table>')
    parts.append(f'<p style="font:14px -apple-system,sans-serif;margin-top:24px"><a href="{SITE}/signals/?utm_source=rising&amp;utm_medium=email&amp;utm_campaign=weekly">See every signal</a></p>')
    team_text, team_url = team_line()
    parts.append(f'<p style="font:14px/1.5 -apple-system,sans-serif;color:#4b5260;margin-top:24px;padding:12px 14px;background:#f6f6f3;border-radius:10px">'
                 f'{E(team_text)} <a href="{E(team_url)}">See the Team plan</a></p>')
    c = CFG["company"]
    footer = (f'<p style="font:12px/1.5 -apple-system,sans-serif;color:#9097a3;margin-top:32px;border-top:1px solid #e6e6e1;padding-top:14px">'
              f'You get this once a week because you asked {E(NAME)} to email you when signals rise. '
              f'<a href="{E(unsub)}">Unsubscribe in one click</a> · <a href="{SITE}">Open {E(NAME)}</a><br>'
              f'{E(c["name"])} · {E(c.get("registered_office", ""))} · {E(c["email"])}</p>')
    body = (f'<!doctype html><html><head><meta charset="utf-8"><title>{E(subject)}</title></head><body style="margin:0;background:#f6f6f3">'
            f'<div style="max-width:640px;margin:0 auto;padding:28px 22px;background:#ffffff">'
            f'<div style="font:700 15px -apple-system,sans-serif;letter-spacing:.04em">{E(NAME)}</div>'
            f'<h1 style="font:500 26px Georgia,serif;color:#14161b;margin:20px 0 6px">What rose this week</h1>'
            f'{"".join(parts)}{footer}</div></body></html>')
    lines = []
    for title, group in (("Because you follow them", matched), ("Also rising" if matched else "Rising this week", top)):
        if group:
            lines.append(title.upper())
            lines += [f"{nice(s['term'])} (score {s['score']}/99, {movement(s).lower()})\n{signal_url(s['slug'])}" for s in group]
    lines += [f"{team_text}\n{team_url}", f"Unsubscribe in one click: {unsub}",
              f"{c['name']} · {c.get('registered_office', '')} · {c['email']}"]
    return {"to": [follower["email"]], "subject": subject, "html": body, "text": "\n\n".join(lines),
            "headers": {"List-Unsubscribe": f"<{unsub}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}}


def build_messages(followers: list[dict], history: list, today: date) -> list[dict]:
    """One message per follower who has something to read this week. Deterministic order (by address)."""
    signals = week_signals(history, today)
    msgs = []
    for f in sorted(followers, key=lambda f: f["email"]):
        matched, top = select(signals, f.get("topics") or [])
        if matched or top:
            msgs.append(render(f, matched, top, today))
    return msgs


# ------------------------------------------------------------------ followers and sending
def get_json(url: str, headers: dict | None = None, data: bytes | None = None):
    req = urllib.request.Request(url, headers={"User-Agent": "Nascent-Rising/1.0", **(headers or {})}, data=data)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read(60_000_000))


def clean_followers(raw, endpoint: str) -> list[dict]:
    """Keep only well-formed, confirmed followers whose unsubscribe link points back at our own endpoint."""
    out, seen = [], set()
    for f in (raw.get("followers") or []) if isinstance(raw, dict) else []:
        email = f.get("email") if isinstance(f, dict) else None
        unsub = f.get("unsubscribe_url") if isinstance(f, dict) else None
        if not (isinstance(email, str) and EMAIL_RE.fullmatch(email) and f.get("confirmed_at")):
            continue
        if not (isinstance(unsub, str) and unsub.startswith(endpoint + "/unsubscribe?t=")):
            continue
        if email.lower() in seen:
            continue
        seen.add(email.lower())
        out.append({"email": email, "topics": [t for t in (f.get("topics") or []) if isinstance(t, str)], "unsubscribe_url": unsub})
    return out


def fetch_followers(endpoint: str, key: str) -> list[dict]:
    return clean_followers(get_json(f"{endpoint}/export", {"Authorization": f"Bearer {key}"}), endpoint)


def load_history() -> list:
    path = ENV("RISING_SIGNALS") or os.path.join(ROOT, "site", "data", "signals.json")
    if os.path.exists(path):
        return json.load(open(path))
    return get_json(f"{SITE}/data/signals.json")


def send(messages: list[dict], today: date, post=get_json) -> int:
    """Send through Resend in batches of 100. The idempotency key (year, week, batch) means running the job twice in
    a day can't deliver the same batch twice: Resend replays an identical batch and refuses a changed one."""
    key, sender = ENV("RESEND_API_KEY"), ENV("RISING_FROM") or ENV("DIGEST_FROM")
    if not (key and sender):
        raise SystemExit("rising: RISING_DIGEST is 'send' but RESEND_API_KEY or RISING_FROM/DIGEST_FROM is missing. Nothing sent.")
    year, week, _ = today.isocalendar()
    for n in range(0, len(messages), 100):
        batch = [{"from": sender, **m} for m in messages[n:n + 100]]
        post("https://api.resend.com/emails/batch",
             {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
              "Idempotency-Key": f"nascent-rising/{year}-W{week:02d}/{n // 100}"}, json.dumps(batch).encode())
    return len(messages)


# ------------------------------------------------------------------ modes
def mode_weekly(today: date | None = None) -> str:
    """Returns what happened: "off", "skipped", "dry-run" or "sent" (tests check this)."""
    today = today or datetime.now(timezone.utc).date()
    mode = ENV("RISING_DIGEST").lower()
    if mode not in ("dry-run", "send"):
        print("rising: RISING_DIGEST is not 'dry-run' or 'send'. Nothing to do.", file=sys.stderr)
        return "off"
    endpoint, key = follow_endpoint(), ENV("FOLLOW_EXPORT_KEY")
    if not (endpoint and key):
        print("rising: follow.endpoint (config.json) or FOLLOW_EXPORT_KEY not set, skipping.", file=sys.stderr)
        return "skipped"
    followers = fetch_followers(endpoint, key)
    msgs = build_messages(followers, load_history(), today)
    # Counts only: addresses never go into the job log.
    print(f"rising: {len(followers)} confirmed follower(s), {len(msgs)} email(s) built for the week ending {today}.", file=sys.stderr)
    if mode == "dry-run":
        print("rising: dry run, nothing sent.", file=sys.stderr)
        return "dry-run"
    if not msgs:
        return "skipped"
    print(f"rising: sent {send(msgs, today)} email(s).", file=sys.stderr)
    return "sent"


def mode_preview(today: date | None = None) -> list[str]:
    history = load_history()
    if today is None:  # preview the latest week the data covers, so an old local copy still gives a full email
        days = [d for h in history for d, _ in h.get("history", [])]
        today = date.fromisoformat(max(days)) if days else datetime.now(timezone.utc).date()
    signals = week_signals(history, today)
    first = signals[0] if signals else {"slug": "example", "topics": []}
    samples = [
        {"email": "all-signals@example.com", "topics": ["all"]},
        {"email": "follows-a-signal-and-a-topic@example.com", "topics": [f"signal:{first['slug']}", "topic:security", "topic:ai"]},
    ]
    for f in samples:
        f["unsubscribe_url"] = "https://follow.example.com/unsubscribe?t=PREVIEW-ONLY"
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    written = []
    for n, m in enumerate(build_messages(samples, history, today)):
        path = os.path.join(PREVIEW_DIR, f"rising-{n:03d}-{re.sub(r'[^a-z0-9]+', '-', m['to'][0].split('@')[0])}.html")
        with open(path, "w") as fh:
            fh.write(m["html"])
        written.append(path)
        print(f"{m['subject']}\n  -> {path}", file=sys.stderr)
    if not written:
        print("rising: no signals rose in the week the data covers, so there is nothing to preview.", file=sys.stderr)
    return written


if __name__ == "__main__":
    which = (sys.argv[1:] or ["preview"])[0]
    if which not in ("preview", "weekly"):
        raise SystemExit("usage: rising.py [preview|weekly]")
    {"preview": mode_preview, "weekly": mode_weekly}[which]()
