#!/usr/bin/env python3
"""The free Nascent weekly email: one email a week, for everyone who gets a free email from Nascent.
Standard library only.

There are two free lists, and this builds ONE email for both so nobody gets two:

  - free weekly digest subscribers. Stripe is that list (scripts/digest.py reads it). They leave through the
    Stripe billing portal.
  - people who follow a topic or signal. The follow endpoint (worker/) is that list; it only ever hands over
    addresses that clicked the link in their confirmation email. They leave with a one-click unsubscribe link.

The lists are merged by email address. Someone on both gets one email, with both ways out in the footer.

What is in it: the signals the reader follows (if any), then what rose this week (from the public signal history,
data/signals.json), then the week's top stories, one line about the paid plans, and the way to unsubscribe.

When it goes: Mondays, from the daily digest job (.github/workflows/digest.yml -> scripts/digest.py daily), which
calls mode_weekly() here. There is no other schedule and no other send path. Paid digests are built in digest.py
and are not touched by this file.

The switch (repository variable WEEKLY_FOLLOWERS) decides whether followers are included:
  unset / "off"   followers are not read and not emailed. Free digest subscribers get their Monday email as always.
  "dry-run"       followers are read and their emails are built and counted, but only free digest subscribers are
                  emailed, exactly as with "off". Read the job log to see what "send" would add.
  "send"          followers get the email too.

Run by hand:
  python scripts/rising.py preview   Write sample emails to ./digest-preview/weekly-*.html: a digest subscriber, a
                                     follower, and someone on both lists. Made-up example.com addresses; contacts
                                     neither Stripe, the follow endpoint nor Resend, and cannot send anything.
  python scripts/digest.py weekly-check
                                     Build the real email for the real lists and print the counts. Sends nothing.

Settings (GitHub Actions secrets and variables):
  WEEKLY_FOLLOWERS    variable: off | dry-run | send (see above)
  FOLLOW_EXPORT_KEY   secret: the same value as the worker's EXPORT_KEY, to read the confirmed followers
  RESEND_API_KEY      secret: sends the email
  DIGEST_FROM         variable: the sender, e.g. "Nascent <signals@nascent.today>"
Optional env:
  FOLLOW_ENDPOINT     overrides follow.endpoint from config.json
  RISING_SIGNALS      path to a local signals.json (preview and tests; default: the copy in site/data, else the live site)
  SITE_URL            overrides site_url from config.json
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = json.load(open(os.path.join(ROOT, "config.json")))
SITE = (os.environ.get("SITE_URL") or CFG["site_url"]).rstrip("/")
NAME = CFG["site_name"]
E = html.escape
ENV = lambda k: (os.environ.get(k) or "").strip()
PACE = 0.6  # seconds between emails: Resend allows two requests a second
PREVIEW_DIR = os.path.join(ROOT, "digest-preview")
EMAIL_RE = re.compile(r"[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[^@\s<>\"',;]+")
SLUG_RE = re.compile(r"[a-z0-9-]{1,60}")
STAGES = (("paper", "papers"), ("code", "code"), ("talk", "talk"), ("news", "news"))
SMALL = {"a", "an", "and", "as", "at", "for", "in", "of", "on", "or", "the", "to", "vs", "via", "with"}
ACRONYMS = {"ai", "llm", "llms", "gpu", "gpus", "cpu", "api", "rag", "nasa", "esa", "iss", "agi", "vr", "ar", "ml",
            "nlp", "crispr", "mrna", "dna", "rna", "ev", "evs", "iot", "5g", "6g", "uk", "us", "eu", "mcp", "tpu", "npu"}

TOP_N = 8       # week's top risers in each email
MATCHED_N = 5   # "because you follow" entries in each email
STORIES_N = 10  # week's top stories in each email (what the free weekly digest has always carried)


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
            "slug": slug, "aliases": h.get("aliases") or [], "term": h["term"], "score": latest, "peak": max(week),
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
    slugs = [sig["slug"], *sig.get("aliases", [])]  # people may have followed it at an older address
    return any(f"signal:{s}" in topics for s in slugs) or any(f"topic:{t}" in topics for t in sig["topics"])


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


def top_stories(feed, archive, today: date, n: int = STORIES_N) -> list[dict]:
    """The week's top stories, ranked the way the free weekly digest always ranked them (scripts/digest.py pick):
    stories behind a signal first, then by how many sources covered them, then by heat."""
    since = (today - timedelta(days=7)).isoformat()
    pool = {}
    for a in archive if isinstance(archive, list) else []:
        if isinstance(a, dict) and a.get("id") and a.get("t") and str(a.get("p", "")) >= since:
            pool[a["id"]] = {"id": a["id"], "title": a["t"], "url": a.get("u"), "source": a.get("s", ""), "kind": a.get("k", ""),
                             "summary": a.get("sm", ""), "ai": a.get("ai"), "coverage": a.get("cv", 1)}
    for i in (feed.get("items") or []) if isinstance(feed, dict) else []:
        if isinstance(i, dict) and i.get("id") and i.get("title") and str(i.get("published", "")) >= since:
            pool[i["id"]] = i
    rank = lambda i: (bool(i.get("signal")), i.get("coverage") or 1, i.get("heat") or 0, bool(i.get("ai")))
    return sorted(pool.values(), key=rank, reverse=True)[:n]


def safe(u) -> str:
    return u if isinstance(u, str) and re.match(r"^https?://", u) else SITE


def story_html(i: dict) -> str:
    why = str(i.get("ai") or i.get("summary") or "")
    return (f'<tr><td style="padding:14px 0;border-bottom:1px solid #e6e6e1">'
            f'<div style="font:600 11px Menlo,monospace;color:#6b7280;text-transform:uppercase;letter-spacing:.06em">{E(str(i.get("kind", "")))} · {E(str(i.get("source", "")))}</div>'
            f'<a href="{E(safe(i.get("url")))}" style="display:block;margin:4px 0;font:500 19px Georgia,serif;color:#14161b;text-decoration:none">{E(str(i["title"]))}</a>'
            f'<div style="font:14px/1.5 -apple-system,Segoe UI,sans-serif;color:#4b5260">{E(why[:300])}</div></td></tr>')


def plans_line() -> tuple[str, str]:
    """The one line about the paid plans."""
    p = CFG["plans"]
    url = f"{SITE}/pricing/?utm_source=rising&utm_medium=email&utm_campaign=weekly"
    text = (f"Want this every morning, filtered to your keywords? Pro is free for {p['trial_days']} days. Tracking this for "
            f"work? The Team plan covers up to {p['team_seats']} people, with a private feed for your tools, at "
            f"{p['currency']}{p['team_monthly']}/month.")
    return text, url


def portal_url() -> str:
    return (CFG.get("stripe") or {}).get("portal") or f"{SITE}/account/"


def recipients(digest_emails, followers: list[dict]) -> list[dict]:
    """Everyone who gets the free weekly email, once each. `digest_emails`: free weekly digest subscribers (from
    Stripe). `followers`: confirmed followers (from the follow endpoint). Matched by address, ignoring case.
    Each recipient: {email, topics, unsubscribe_url, portal}. `unsubscribe_url` is set for followers and `portal`
    for digest subscribers, so someone on both lists has both and can leave both."""
    by = {}
    for e in digest_emails or []:
        if isinstance(e, str) and EMAIL_RE.fullmatch(e.strip()) and e.strip().lower() not in by:
            by[e.strip().lower()] = {"email": e.strip(), "topics": [], "unsubscribe_url": "", "portal": portal_url()}
    for f in followers or []:
        r = by.get(f["email"].lower())
        if r is None:
            by[f["email"].lower()] = {"email": f["email"], "topics": list(f.get("topics") or []),
                                      "unsubscribe_url": f["unsubscribe_url"], "portal": ""}
        elif not r["unsubscribe_url"]:
            r.update(topics=list(f.get("topics") or []), unsubscribe_url=f["unsubscribe_url"])
    return sorted(by.values(), key=lambda r: r["email"].lower())


def way_out(r: dict) -> tuple[str, str, dict]:
    """(footer html, footer text, headers) for one recipient: the right way to unsubscribe for the list(s) they are on."""
    unsub, portal = r.get("unsubscribe_url") or "", r.get("portal") or ""
    one_click = {"List-Unsubscribe": f"<{unsub}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
    if unsub and portal:
        return (f'You get this once a week for two reasons: you follow topics on {E(NAME)}, and you subscribed to the free weekly digest. '
                f'It is one email, not two. To stop it completely, do both: '
                f'<a href="{E(unsub)}">stop following (one click)</a> and <a href="{E(portal)}">cancel the free digest</a>.',
                f"You get this once a week for two reasons: you follow topics on {NAME}, and you subscribed to the free weekly digest. "
                f"It is one email, not two. To stop it completely, do both.\nStop following (one click): {unsub}\nCancel the free digest: {portal}",
                one_click)
    if unsub:
        return (f'You get this once a week because you asked {E(NAME)} to email you when signals rise. '
                f'<a href="{E(unsub)}">Unsubscribe in one click</a>',
                f"You get this once a week because you asked {NAME} to email you when signals rise.\nUnsubscribe in one click: {unsub}",
                one_click)
    return (f'You get this once a week because you subscribed to the free {E(NAME)} weekly digest. '
            f'<a href="{E(portal)}">Change plan or unsubscribe</a>',
            f"You get this once a week because you subscribed to the free {NAME} weekly digest.\nChange plan or unsubscribe: {portal}",
            {"List-Unsubscribe": f"<{portal}>"})


def render(r: dict, matched: list[dict], top: list[dict], today: date, stories: list[dict] = ()) -> dict:
    """One recipient's email as a message dict: {to, subject, html, text, headers}."""
    stories = list(stories)
    lead = [nice(s["term"]) for s in (matched + top)[:2]]
    more = len(matched) + len(top) - len(lead)
    if lead:
        subject = f"{NAME} weekly: " + ", ".join(lead) + (f" and {more} more" if more > 0 else "")
    else:
        subject = f"{NAME} weekly: {str(stories[0]['title'])[:70]}" if stories else f"{NAME} weekly"
    start = today - timedelta(days=6)
    rising_title = "Also rising" if matched else "What rose this week"
    parts = [f'<p style="font:15px -apple-system,Segoe UI,sans-serif;color:#4b5260;margin:0">What rose across research, code and discussion, '
             f'and the week\'s top stories, {start.day} {start:%B} to {today.day} {today:%B}.</p>']
    if matched:
        parts.append('<h2 style="font:500 20px Georgia,serif;margin:24px 0 0">Because you follow them</h2>'
                     f'<table width="100%" cellpadding="0" cellspacing="0">{"".join(map(signal_html, matched))}</table>')
    if top:
        parts.append(f'<h2 style="font:500 20px Georgia,serif;margin:24px 0 0">{rising_title}</h2>'
                     f'<table width="100%" cellpadding="0" cellspacing="0">{"".join(map(signal_html, top))}</table>')
    if matched or top:
        parts.append(f'<p style="font:14px -apple-system,sans-serif;margin-top:16px"><a href="{SITE}/signals/?utm_source=rising&amp;utm_medium=email&amp;utm_campaign=weekly">See every signal</a></p>')
    if stories:
        parts.append('<h2 style="font:500 20px Georgia,serif;margin:24px 0 0">Top stories</h2>'
                     f'<table width="100%" cellpadding="0" cellspacing="0">{"".join(map(story_html, stories))}</table>')
    plans_text, plans_url = plans_line()
    parts.append(f'<p style="font:14px/1.5 -apple-system,sans-serif;color:#4b5260;margin-top:24px;padding:12px 14px;background:#f6f6f3;border-radius:10px">'
                 f'{E(plans_text)} <a href="{E(plans_url)}">See the plans</a></p>')
    out_html, out_text, headers = way_out(r)
    c = CFG["company"]
    footer = (f'<p style="font:12px/1.5 -apple-system,sans-serif;color:#9097a3;margin-top:32px;border-top:1px solid #e6e6e1;padding-top:14px">'
              f'{out_html} · <a href="{SITE}">Open {E(NAME)}</a><br>'
              f'{E(c["name"])} · {E(c.get("registered_office", ""))} · {E(c["email"])}</p>')
    body = (f'<!doctype html><html><head><meta charset="utf-8"><title>{E(subject)}</title></head><body style="margin:0;background:#f6f6f3">'
            f'<div style="max-width:640px;margin:0 auto;padding:28px 22px;background:#ffffff">'
            f'<div style="font:700 15px -apple-system,sans-serif;letter-spacing:.04em">{E(NAME)}</div>'
            f'<h1 style="font:500 26px Georgia,serif;color:#14161b;margin:20px 0 6px">This week in emerging tech</h1>'
            f'{"".join(parts)}{footer}</div></body></html>')
    lines = []
    for title, group in (("Because you follow them", matched), (rising_title, top)):
        if group:
            lines.append(title.upper())
            lines += [f"{nice(s['term'])} (score {s['score']}/99, {movement(s).lower()})\n{signal_url(s['slug'])}" for s in group]
    if stories:
        lines.append("TOP STORIES")
        lines += [f"{i['title']}\n{safe(i.get('url'))}" for i in stories]
    lines += [f"{plans_text}\n{plans_url}", out_text, f"{c['name']} · {c.get('registered_office', '')} · {c['email']}"]
    return {"to": [r["email"]], "subject": subject, "html": body, "text": "\n\n".join(lines), "headers": headers}


def build_messages(people: list[dict], history: list, today: date, stories: list[dict] = ()) -> list[dict]:
    """One message per recipient who has something to read this week. Deterministic order (by address)."""
    signals = week_signals(history, today)
    msgs = []
    for r in sorted(people, key=lambda r: r["email"].lower()):
        matched, top = select(signals, r.get("topics") or [])
        if matched or top or stories:
            msgs.append(render(r, matched, top, today, stories))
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


def send_one(message: dict, key: str, sender: str, idempotency_key: str, post=get_json) -> bool:
    """Send one email through Resend. False when this key's email has already gone.
    Resend remembers the key for 24 hours: it replays an identical email and answers 409 to a changed one. The feed
    changes between runs, so 409 is what a second run on the same day normally gets."""
    data = json.dumps([{"from": sender, **message}]).encode()
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Idempotency-Key": idempotency_key}
    for attempt in (1, 2):
        try:
            post("https://api.resend.com/emails/batch", headers, data)
            return True
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt == 1:
                time.sleep(4 * PACE)
                continue
            if e.code == 409 and b"concurrent" not in (e.read() or b""):
                return False
            raise
    return False


def deliver(messages: list[dict], key: str, sender: str, prefix: str, post=get_json) -> int:
    """Send each email under its own key (`prefix` + a hash of the address), so a second run on the same day reaches
    only the people the first one missed, whoever has joined or left in between. Returns how many this call sent.
    A message's "ref" (the subscription it belongs to) tells apart two emails to one address; it isn't sent.

    One bad address doesn't stop the rest. Raises at the end if any could still go through on another try, so the job
    fails and heartbeat.yml runs it again. Addresses never go into the log or an error."""
    sent = already = refused = failed = 0
    for n, m in enumerate(messages):
        if n:
            time.sleep(PACE)
        ident = hashlib.sha256(f"{m['to'][0].lower()}#{m.get('ref', '')}".encode()).hexdigest()[:32]
        m = {k: v for k, v in m.items() if k != "ref"}
        try:
            if send_one(m, key, sender, f"{prefix}/{ident}", post):
                sent += 1
            else:
                already += 1
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise RuntimeError(f"Resend refused the key or sender ({e.code}); {sent} sent") from None
            if e.code in (400, 422):
                refused += 1
            else:
                failed += 1
        except (OSError, ValueError):
            failed += 1
    if already or refused or failed:
        print(f"{prefix}: {sent} sent, {already} already sent, {refused} refused as invalid, {failed} failed.", file=sys.stderr)
    if failed or (refused and refused == len(messages)):
        raise RuntimeError(f"{failed + refused} of {len(messages)} emails could not be sent")
    return sent


def send(messages: list[dict], today: date, post=get_json) -> int:
    """Send the weekly email. Returns how many were sent (0 when the key or sender is missing)."""
    key, sender = ENV("RESEND_API_KEY"), ENV("DIGEST_FROM")
    if not (key and sender):
        print("weekly: RESEND_API_KEY or DIGEST_FROM is missing. Nothing sent.", file=sys.stderr)
        return 0
    year, week, _ = today.isocalendar()
    return deliver(messages, key, sender, f"nascent-weekly/{year}-W{week:02d}", post)


# ------------------------------------------------------------------ modes
def follower_mode() -> str:
    mode = ENV("WEEKLY_FOLLOWERS").lower()
    return mode if mode in ("dry-run", "send") else "off"


def mode_weekly(today: date | None = None, digest_emails=(), feed=None, archive=None, check: bool = False) -> dict:
    """Build the week's email for both lists and send it. Called on Mondays by scripts/digest.py.

    `digest_emails`: the free weekly digest subscribers. They are always emailed (unless `check`), whatever the
    switch says, so nobody who already gets the Monday email loses it.
    `check`: build everything for everyone and print the counts, but send nothing at all.

    Returns {"followers": off|skipped|failed|dry-run|send, "digest": n, "follow": n, "both": n, "built": n, "sent": n}."""
    today = today or datetime.now(timezone.utc).date()
    mode, followers = follower_mode(), []
    if mode != "off":
        endpoint, key = follow_endpoint(), ENV("FOLLOW_EXPORT_KEY")
        if not (endpoint and key):
            print("weekly: follow.endpoint (config.json) or FOLLOW_EXPORT_KEY not set, so followers are left out.", file=sys.stderr)
            mode = "skipped"
        else:
            try:
                followers = fetch_followers(endpoint, key)
            except Exception as e:  # the follow endpoint being down must not cost digest subscribers their email
                print(f"weekly: could not read the follower list ({type(e).__name__}), so followers are left out this run.", file=sys.stderr)
                mode = "failed"
    try:
        history = load_history()
    except Exception as e:
        print(f"weekly: could not read the signal history ({type(e).__name__}); sending the top stories only.", file=sys.stderr)
        history = []
    stories = top_stories(feed, archive, today)
    digest_only = recipients(digest_emails, [])
    everyone = recipients(digest_emails, followers)
    both = sum(1 for r in everyone if r["unsubscribe_url"] and r["portal"])
    to_send = everyone if mode == "send" else digest_only
    built = build_messages(everyone, history, today, stories)
    msgs = build_messages(to_send, history, today, stories)
    # Counts only: addresses never go into the job log.
    print(f"weekly: week ending {today}. {len(digest_only)} free digest subscriber(s), {len(followers)} confirmed follower(s), "
          f"{both} on both lists: {len(everyone)} people, {len(built)} email(s) built, one each.", file=sys.stderr)
    result = {"followers": mode, "digest": len(digest_only), "follow": len(followers), "both": both, "built": len(built), "sent": 0}
    if check:
        print("weekly: check only, nothing sent.", file=sys.stderr)
        return result
    if mode == "dry-run":
        print(f"weekly: followers are a dry run. {len(built) - len(msgs)} email(s) to people who only follow were built and not sent.", file=sys.stderr)
    elif mode == "off":
        print("weekly: WEEKLY_FOLLOWERS is not 'dry-run' or 'send', so followers were not read.", file=sys.stderr)
    if msgs:
        result["sent"] = send(msgs, today)
    print(f"weekly: sent {result['sent']} email(s).", file=sys.stderr)
    return result


def _local(name: str):
    path = os.path.join(ROOT, "site", "data", name)
    return json.load(open(path)) if os.path.exists(path) else None


def mode_preview(today: date | None = None, feed=None, archive=None) -> list[str]:
    history = load_history()
    feed = feed if feed is not None else (_local("feed.json") or {})
    archive = archive if archive is not None else (_local("archive.json") or [])
    if today is None:  # preview the latest week the data covers, so an old local copy still gives a full email
        days = [d for h in history for d, _ in h.get("history", [])]
        today = date.fromisoformat(max(days)) if days else datetime.now(timezone.utc).date()
    stories = top_stories(feed, archive, today)
    if not stories:  # the local copy of the feed is older than the signal history: show its own latest week
        latest = max((str(i.get("published", ""))[:10] for i in feed.get("items", [])), default="")
        if latest:
            stories = top_stories(feed, archive, date.fromisoformat(latest))
    signals = week_signals(history, today)
    first = signals[0] if signals else {"slug": "example", "topics": []}
    unsub = "https://follow.example.com/unsubscribe?t=PREVIEW-ONLY"
    follows = [f"signal:{first['slug']}", "topic:security", "topic:ai"]
    people = recipients(["digest-subscriber@example.com", "on-both-lists@example.com"], [
        {"email": "follower@example.com", "topics": follows, "unsubscribe_url": unsub},
        {"email": "on-both-lists@example.com", "topics": ["all"], "unsubscribe_url": unsub},
    ])
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    written = []
    for n, m in enumerate(build_messages(people, history, today, stories)):
        path = os.path.join(PREVIEW_DIR, f"weekly-{n:03d}-{re.sub(r'[^a-z0-9]+', '-', m['to'][0].split('@')[0])}.html")
        with open(path, "w") as fh:
            fh.write(m["html"])
        written.append(path)
        print(f"{m['subject']}\n  -> {path}", file=sys.stderr)
    if not written:
        print("weekly: no signals rose and there are no stories in the week the data covers, so there is nothing to preview.", file=sys.stderr)
    return written


if __name__ == "__main__":
    which = (sys.argv[1:] or ["preview"])[0]
    if which != "preview":
        raise SystemExit("usage: rising.py preview    (the weekly email is sent by: digest.py daily, on Mondays)")
    mode_preview()
