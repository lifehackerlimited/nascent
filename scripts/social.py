#!/usr/bin/env python3
"""Nascent social auto-poster (optional). Standard library only.

Once a day (on the first refresh after SOCIAL_POST_HOUR UTC) it posts one thing to Bluesky, Mastodon and/or Threads.
In order of preference:
  1. "Spotted early": a signal Nascent flagged while none of the news outlets it tracks had covered it, and which
     several news stories mention now. Once per signal, ever.
  2. On Fridays, the week's top rising signals (the same ranking as the Monday email, scripts/rising.py).
  3. The strongest Nascent signal that hasn't been posted in the last 14 days, linking to its signal page.
  4. The day's top story that has an AI summary. Runs after build.py; remembers what it posted in
data/state.json. Each platform is skipped unless its secrets are set, and a failure never fails the site build.
A platform that didn't take the post is sent the same one again at later refreshes that day; what never went out is
kept in data/state.json for the results note (scripts/social_report.py).

Hashtags, the Threads topic and the opening lines come from scripts/social_text.py, the pictures from scripts/cards.py.

Secrets (GitHub Actions):
  BLUESKY_HANDLE, BLUESKY_APP_PASSWORD                 Bluesky (use an app password, not the account password)
  MASTODON_TOKEN                                       Mastodon access token (Preferences > Development > New
                                                       application, scopes read:accounts, read:statuses, write:statuses)
  THREADS_ACCESS_TOKEN                                 Threads long-lived user access token (threads_basic +
                                                       threads_content_publish); lasts 60 days, refreshed by
                                                       .github/workflows/threads-token.yml (see README)
Optional env:
  ANTHROPIC_API_KEY  Claude writes the opening of a signal post; without it the standard wording is used
  MASTODON_INSTANCE  the account's server, default https://mastodon.social
  SOCIAL_POST_HOUR   hour (UTC) after which the daily post goes out, default 12
  SOCIAL_WEEKLY_DAY  day the weekly top-5 goes out, 0 = Monday ... 6 = Sunday, default 4 (Friday); "off" for never
  SOCIAL_DRY_RUN     "1" prints the posts instead of sending them
  SOCIAL_FORCE       "1" ignores the once-a-day and hour checks (for a manual test run)
  SOCIAL_ONLY        "bluesky", "mastodon" or "threads" posts to that platform only (e.g. testing a new account)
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import social_text  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "site", "data")
CFG = json.load(open(os.path.join(ROOT, "config.json")))
BASE = (os.environ.get("SITE_URL") or CFG["site_url"]).rstrip("/")
NOW = datetime.now(timezone.utc)
TODAY = NOW.strftime("%Y-%m-%d")
REPEAT_AFTER = (NOW - timedelta(days=14)).strftime("%Y-%m-%d")  # pick() may choose a signal again after 14 days
ENV = lambda k: (os.environ.get(k) or "").strip()
DRY = ENV("SOCIAL_DRY_RUN") == "1"
FORCE = ENV("SOCIAL_FORCE") == "1"
UA = "Nascent-Social/1.0 (+" + BASE + ")"
STAGE_WORDS = (("paper", "paper", "papers"), ("code", "code project", "code projects"),
               ("talk", "discussion", "discussions"), ("news", "news story", "news stories"))


def load(name, default):
    try:
        return json.load(open(os.path.join(DATA, name)))
    except Exception:
        return default


def http(method, url, headers=None, body=None, timeout=30):
    h = {"User-Agent": UA}
    h.update(headers or {})
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(5_000_000)
            return r.status, (json.loads(raw) if raw and "json" in (r.headers.get("Content-Type") or "") else raw)
    except urllib.error.HTTPError as e:
        return e.code, e.read(2000).decode("utf-8", "replace")


def utm(url, source, campaign="daily"):
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}utm_source={source}&utm_medium=social&utm_campaign={campaign}"


def already(p, text, link=""):
    """Is this post already on the account? `text` is a recent post's text, `link` the page it links to.
    Posts that link to a signal's own page are recognised by that link. The weekly, "spotted early" and story posts link
    to pages other posts link to as well, so they are recognised by their headline."""
    if p.get("match"):
        return p["match"] in (text or "")
    return p["url"] in (text or "") or (link or "").split("?")[0] == p["url"]


# Nothing is posted unless the account's recent posts could be read: an earlier try may have gone out unnoticed.
UNSURE = "failed (couldn't check whether an earlier try went out)"


def nice(term):
    from build import nice as _nice  # same capitalisation as the site
    return _nice(term)


def stage_line(stages):
    bits = []
    for k, one, many in STAGE_WORDS:
        n = (stages or {}).get(k, 0)
        if n:
            bits.append(f"{n} {one if n == 1 else many}")
    return ", ".join(bits)


def page_is_live(url):
    """Is this page on the site yet? A signal found in this very run is published a few minutes after the post would go
    out, and until then its link is dead and Mastodon and Threads find no picture. Network trouble counts as yes."""
    try:
        return http("GET", url, timeout=15)[0] != 404
    except Exception:
        return True


# ------------------------------------------------------------------ what to post
EARLY_DAYS = 5   # "spotted early" needs at least this many days between our first flag and today
EARLY_NEWS = 3   # ... and at least this many news stories mentioning the term now


def day_month(d):
    return f"{d.day} {d.strftime('%b')}"


def pick_early(social, history, today=None):
    """A signal we flagged when no news outlet we track had mentioned it, that the news has picked up since.

    Only signals whose history records `first_news` (the number of news stories on the day we first flagged them,
    written by enrich.py) can qualify, and only when that number is 0, so the claim in the post is checkable.
    Signals flagged before that field existed never qualify."""
    today = today or NOW.date()
    done = set(social.get("early", []))
    best = None
    for h in history:
        if not isinstance(h, dict) or h.get("slug") in done or h.get("first_news") != 0:
            continue
        try:
            first = date.fromisoformat(h["first_flagged"])
            last = date.fromisoformat(h["last_flagged"])
        except (KeyError, TypeError, ValueError):
            continue
        news = (h.get("stages") or {}).get("news", 0)
        days = (today - first).days
        if days < EARLY_DAYS or news < EARLY_NEWS or (today - last).days > 1:  # counts must be current
            continue
        if best is None or (news, days) > (best[0], best[1]):
            best = (news, days, h, first)
    if not best:
        return None
    news, days, h, first = best
    term = nice(h["term"])
    headline = f"Spotted early: {term}"
    return {
        "key": f"early:{h['slug']}", "early": h["slug"], "campaign": "early", "match": headline,
        "headline": headline,
        "body": (f"Nascent flagged this on {day_month(first)}, {days} days ago, when none of the news outlets we track "
                 f"had covered it. {news} news stories mention it now."),
        "detail": h.get("about") or "",
        "url": f"{BASE}/signals/{h['slug']}/",
        "card_title": f"{term}: spotted early by {CFG['site_name']}",
        "card_desc": h.get("about") or f"Flagged by Nascent on {day_month(first)}, before the news picked it up.",
        "tags": social_text.tag_list(social_text.topic_tags(h.get("topics")), term),
        "card": f"signals/{h['slug']}/card.png",
    }


def pick_weekly(history, today=None, room=180):
    """The week's top rising signals as one short post. `room` keeps the list inside Bluesky's 300 characters."""
    from rising import risers, week_signals  # the same ranking as the Monday email
    today = today or NOW.date()
    top = risers(week_signals(history, today))[:5]
    lines = []
    for n, s in enumerate(top, 1):
        line = f"{n}. {nice(s['term'])}" + (" (new)" if s["new"] else "")
        if len("\n".join(lines + [line])) > room:
            break
        lines.append(line)
    if len(lines) < 3:
        return None
    week = today.isocalendar()
    subjects = [t for s in top for t in s["topics"][:1]]
    headline = f"Top {len(lines)} rising signals, week to {day_month(today)}"
    return {
        "key": f"week:{week[0]}-W{week[1]:02d}", "campaign": "weekly", "match": headline,
        "headline": headline,
        "body": "\n".join(lines),
        "detail": "",
        "question": "Which of these were you already following?",
        "url": f"{BASE}/signals/",
        "card_title": f"This week's rising signals: {CFG['site_name']}",
        "card_desc": "Ideas spreading across research papers, open-source code and discussion before mainstream news.",
        "tags": social_text.tag_list(social_text.topic_tags(sorted(subjects, key=subjects.count, reverse=True))[:1] + ["TechNews"]),
        "card": "signals/card.png",
    }


# Fridays without the weekly list, so the day's one post can be something else. 15 Jan 2027: Product Hunt launch day.
NO_WEEKLY_ON = {"2027-01-15"}
WAIT_UNTIL = 20  # hour (UTC) up to which the daily signal waits for its own page to go live


def weekly_day():
    v = ENV("SOCIAL_WEEKLY_DAY").lower()
    if v == "off":
        return None
    return int(v) if v.isdigit() and int(v) < 7 else 4


def pick(social):
    posted = social.get("posted", {})
    recent = {k for k, d in posted.items() if d >= REPEAT_AFTER}
    history = load("signals.json", [])
    early = pick_early(social, history)
    if early:
        return early
    if NOW.weekday() == weekly_day() and NOW.strftime("%Y-%m-%d") not in NO_WEEKLY_ON:
        weekly = pick_weekly(history)
        if weekly and weekly["key"] not in posted:
            return weekly
    hist = {h["slug"]: h for h in history}
    feed = load("feed.json", {})
    sigs = [s for s in feed.get("signals", []) if s.get("slug") in hist and s["slug"] not in recent]
    # Prefer ideas the mainstream hasn't picked up yet; that's the whole point of a signal.
    sigs.sort(key=lambda s: (not s.get("mainstream"), s.get("score", 0)), reverse=True)
    sigs = [s for s in sigs if s.get("score", 0) >= 40][:5]
    if sigs:
        ready = sigs[0] if DRY else next((s for s in sigs if page_is_live(f"{BASE}/signals/{s['slug']}/")), None)
        if not ready and NOW.hour < WAIT_UNTIL and not FORCE:
            print("Social: waiting for the signal's page to go live.", file=sys.stderr)
            return None
        s = ready or sigs[0]
        h = hist[s["slug"]]
        term = nice(h["term"])
        return {
            "key": s["slug"], "signal": h, "term": term,
            "headline": f"Early signal: {term}",
            "body": h.get("about") or "",
            "detail": f"Spotted across {h.get('sources', 0)} independent source groups: {stage_line(h.get('stages'))}.",
            "url": f"{BASE}/signals/{s['slug']}/",
            "card_title": f"{term}: early emerging-tech signal",
            "card_desc": h.get("about") or f"Spotted by Nascent across {h.get('sources', 0)} source groups.",
            "tags": social_text.tag_list(social_text.topic_tags(h.get("topics")), term),
            "card": f"signals/{s['slug']}/card.png",
        }
    items = [i for i in feed.get("items", []) if i.get("ai") and i["id"] not in recent
             and i.get("published", "") >= (NOW - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")]
    items.sort(key=lambda i: ((i.get("heat") or 0) + 25 * (i.get("coverage", 1) - 1)), reverse=True)
    if items:
        i = items[0]
        return {
            "key": i["id"], "match": i["title"][:140].strip(),
            "headline": i["title"][:140].strip(),
            "body": i["ai"],
            "detail": f"via {i['source']}",
            "url": f"{BASE}/",
            "card_title": f"{CFG['site_name']}: {CFG['tagline']}",
            "card_desc": CFG["description"],
            "tags": social_text.tag_list(social_text.topic_tags(i.get("topics"))[:1] + ["TechNews"]),
        }
    return None


def with_opening(p, ask=None):
    """A signal post with Claude's opening, or unchanged. Every other day it also ends with a question."""
    if not p.get("signal"):
        return p
    text = social_text.write(p["term"], p["signal"], ask_question=NOW.toordinal() % 2 == 0, ask=ask)
    if not text:
        return p
    h = p["signal"]
    return dict(p, headline=text["hook"], body=text["why"], question=text["question"],
                detail=f"Nascent signal score {h.get('score', 0)}/99: {stage_line(h.get('stages'))}.",
                tags=social_text.tag_list(text["tags"], p["term"]) if text["tags"] else p["tags"])


def hashtags(p):
    return " ".join("#" + t for t in p.get("tags") or [])


def compose(p, limit, url_len=None):
    """Fit headline / body / detail / question / link / hashtags into the platform limit (Mastodon counts every link as
    23 characters). When space is short the detail goes first, then the third hashtag (the signal's own name, which nobody
    follows yet), then the question, then the body is cut."""
    link = p.get("link") or ""
    end_with = lambda tags: "".join("\n\n" + x for x in (link, hashtags({"tags": tags})) if x)
    room_with = lambda end: limit - len(end) + (len(link) - url_len if link and url_len is not None else 0)
    end = end_with(p.get("tags"))
    room = room_with(end)
    parts = [p["headline"], p["body"], p.get("detail") or "", p.get("question") or ""]
    join = lambda: "\n\n".join(x for x in parts if x)
    if len(join()) > room:
        parts[2] = ""
    if len(join()) > room and len(p.get("tags") or []) > 2:
        end = end_with(p["tags"][:2])
        room = room_with(end)
    if len(join()) > room:
        parts[3] = ""
    if len(join()) > room:
        parts[1] = shorten(parts[1], room - len(parts[0]) - 2)
    return shorten(join(), room) + end


def shorten(text, n):
    """Cut at a word, with an ellipsis; "" when there isn't room for anything worth reading."""
    if len(text) <= n:
        return text
    cut = text[:max(0, n - 1)].rsplit(None, 1)[0] if n >= 40 else ""
    return cut.rstrip(" ,;:.") + "…" if cut else ""


# ------------------------------------------------------------------ Bluesky
def tag_facets(text, tags):
    """Bluesky only links a hashtag when the post marks where it is, counted in UTF-8 bytes."""
    out, line = [], text.rfind("\n\n#")
    for t in tags:
        at = text.find("#" + t, line) if line >= 0 else -1
        if at >= 0:
            start = len(text[:at].encode("utf-8"))
            out.append({"index": {"byteStart": start, "byteEnd": start + len(("#" + t).encode("utf-8"))},
                        "features": [{"$type": "app.bsky.richtext.facet#tag", "tag": t}]})
    return out


def post_bluesky(p):
    handle, pw = ENV("BLUESKY_HANDLE"), ENV("BLUESKY_APP_PASSWORD")
    if not (handle and pw):
        return "skipped (no BLUESKY_HANDLE / BLUESKY_APP_PASSWORD)"
    pds = "https://bsky.social/xrpc"
    target = utm(p["url"], "bluesky", p.get("campaign", "daily"))
    text = compose(dict(p, link=""), 300)  # the preview card below carries the link, so the words get the room
    if DRY:
        return "dry run:\n" + text
    st, sess = http("POST", f"{pds}/com.atproto.server.createSession", {"Content-Type": "application/json"},
                    json.dumps({"identifier": handle, "password": pw}).encode())
    if st != 200:
        return f"login failed ({st})"
    auth = {"Authorization": f"Bearer {sess['accessJwt']}"}
    did = sess["did"]
    # Don't double-post if the last run posted but its state didn't get published.
    st, af = http("GET", f"{pds}/app.bsky.feed.getAuthorFeed?actor={urllib.parse.quote(did)}&limit=10", auth)
    if st != 200:
        return UNSURE
    for f in af.get("feed", []):
        rec = f.get("post", {}).get("record", {})
        if already(p, rec.get("text", ""), ((rec.get("embed") or {}).get("external") or {}).get("uri", "")):
            return "already posted"
    record = {"$type": "app.bsky.feed.post", "text": text, "langs": ["en"],
              "createdAt": NOW.strftime("%Y-%m-%dT%H:%M:%S.000Z")}
    facets = tag_facets(text, p.get("tags") or [])
    if facets:
        record["facets"] = facets
    external = {"uri": target, "title": p["card_title"][:300], "description": p["card_desc"][:1000]}
    pictures = [os.path.join(ROOT, "site", x) for x in (p.get("card"), "assets/og.png") if x]
    og = next((x for x in pictures if os.path.exists(x) and os.path.getsize(x) < 950_000), None)  # Bluesky takes 1 MB
    if og:
        with open(og, "rb") as f:
            picture = f.read()
        st, blob = http("POST", f"{pds}/com.atproto.repo.uploadBlob", dict(auth, **{"Content-Type": "image/png"}), picture)
        if st == 200:
            external["thumb"] = blob["blob"]
    record["embed"] = {"$type": "app.bsky.embed.external", "external": external}
    st, res = http("POST", f"{pds}/com.atproto.repo.createRecord", dict(auth, **{"Content-Type": "application/json"}),
                   json.dumps({"repo": did, "collection": "app.bsky.feed.post", "record": record}).encode())
    return "posted" if st == 200 else f"failed ({st}: {str(res)[:200]})"


# ------------------------------------------------------------------ Mastodon
def post_mastodon(p):
    token = ENV("MASTODON_TOKEN")
    if not token:
        return "skipped (no MASTODON_TOKEN)"
    inst = (ENV("MASTODON_INSTANCE") or "https://mastodon.social").rstrip("/")
    if not inst.startswith("http"):
        inst = "https://" + inst
    p = dict(p, link=utm(p["url"], "mastodon", p.get("campaign", "daily")))
    text = compose(p, 500, url_len=23)  # Mastodon shows a link preview card (with picture) from the page's og: tags
    if DRY:
        return "dry run:\n" + text
    auth = {"Authorization": f"Bearer {token}"}
    # Don't double-post if the last run posted but its state didn't get published.
    st, me = http("GET", f"{inst}/api/v1/accounts/verify_credentials", auth)
    if st != 200:
        return f"login failed ({st})"
    st, recent = http("GET", f"{inst}/api/v1/accounts/{me['id']}/statuses?limit=10&exclude_replies=true", auth)
    if st != 200:
        return UNSURE
    # With and without its HTML: Mastodon puts tags inside a headline when a word such as "Node.js" looks like a link.
    texts = [html.unescape(c + "\n" + re.sub(r"<[^>]+>", "", c)) for c in (x.get("content") or "" for x in recent)]
    if any(already(p, t) for t in texts):
        return "already posted"
    key = hashlib.sha256(f"{p['key']}|{TODAY}".encode()).hexdigest()
    st, res = http("POST", f"{inst}/api/v1/statuses",
                   dict(auth, **{"Content-Type": "application/json", "Idempotency-Key": key}),
                   json.dumps({"status": text, "visibility": "public", "language": "en"}).encode())
    if st == 200:
        print(f"Social Mastodon: {res.get('url')} (account {me.get('url')})", file=sys.stderr)
        return "posted"
    return f"failed ({st}: {str(res)[:200]})"


# ------------------------------------------------------------------ Threads
THREADS_API = "https://graph.threads.com/v1.0"
THREADS_WAIT = 30  # seconds between making a post and publishing it, as Meta's guide asks; sooner, many were refused
THREADS_LIMIT = 500  # characters; Threads counts emoji as their UTF-8 bytes, so we count every character that way


def threads_text(p):
    """Headline, description, source line and question, then the link, fitted into 500 (counted as UTF-8 bytes).

    There are no hashtags in the text: Threads allows one topic per post, sent separately. When space runs out the
    source line goes first, then the question, then the description is cut with an ellipsis, then the headline.
    """
    link = p["link"]
    room = THREADS_LIMIT - 2 - len(link.encode("utf-8"))
    size = lambda t: len(t.encode("utf-8"))
    cut = lambda t, n: (lambda x: x.rstrip() + "…" if x else "")(_trim_bytes(t, n - size("…"))) if size(t) > n else t
    parts = [(p.get(k) or "").strip() for k in ("headline", "body", "detail", "question")]
    join = lambda xs: "\n\n".join(x for x in xs if x)
    for drop in (2, 3):
        if size(join(parts)) <= room:
            break
        parts[drop] = ""
    if size(join(parts)) > room and parts[1]:
        parts[1] = cut(parts[1], room - size(join([parts[0], "x"])) + 1)
    if size(join(parts)) > room:
        parts = [cut(parts[0], room)]
    text = join(parts)
    return (text + "\n\n" + link) if text else link


def _trim_bytes(t, n):
    while t and len(t.encode("utf-8")) > n:
        t = t[:-1]
    return t


def post_threads(p):
    token = ENV("THREADS_ACCESS_TOKEN")
    if not token:
        return "skipped (no THREADS_ACCESS_TOKEN)"
    p = dict(p, link=utm(p["url"], "threads", p.get("campaign", "daily")))
    text, topic = threads_text(p), social_text.threads_topic(p.get("tags") or [])
    if DRY:
        return f"dry run (topic: {topic}):\n" + text
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    enc = lambda d: urllib.parse.urlencode(dict(d, access_token=token)).encode()
    qs = lambda d: urllib.parse.urlencode(dict(d, access_token=token))
    st, me = http("GET", f"{THREADS_API}/me?{qs({'fields': 'id,username'})}")
    if st != 200 or not isinstance(me, dict) or not me.get("id"):
        return f"login failed ({st})"
    def there():
        """Is the post on the account already? None if the account couldn't be read."""
        st, recent = http("GET", f"{THREADS_API}/me/threads?{qs({'fields': 'id,text,timestamp,link_attachment_url', 'limit': 10})}")
        if st != 200 or not isinstance(recent, dict):
            return None
        return any(already(p, t.get("text") or "", t.get("link_attachment_url") or "") for t in recent.get("data", [])
                   if (t.get("timestamp") or TODAY)[:10] >= REPEAT_AFTER)  # an older one is the signal's last time round

    def state(box):
        st, s = http("GET", f"{THREADS_API}/{box['id']}?{qs({'fields': 'status,error_message'})}")
        return s if st == 200 and isinstance(s, dict) else {}

    # Don't double-post if the last run posted but its state didn't get published.
    found = there()
    if found:
        return "already posted"
    if found is None:
        return UNSURE
    post = {"media_type": "TEXT", "text": text, "link_attachment": p["link"], "topic_tag": topic}
    for attempt in (1, 2):
        st, box = http("POST", f"{THREADS_API}/{me['id']}/threads", form, enc(post))
        if st == 400 and "topic" in str(box).lower() and post.pop("topic_tag", None):  # never lose the post over its topic
            print(f"Social Threads: topic {topic!r} refused, posting without it", file=sys.stderr)
            st, box = http("POST", f"{THREADS_API}/{me['id']}/threads", form, enc(post))
        if st != 200 or not isinstance(box, dict) or not box.get("id"):
            return f"failed ({st}: {threads_error(box)})"
        time.sleep(THREADS_WAIT)
        for _ in range(6):
            s = state(box)
            if s.get("status") in ("FINISHED", "ERROR", "EXPIRED"):
                break
            time.sleep(5)
        if s.get("status") in ("ERROR", "EXPIRED"):
            st, why = 400, f"failed (container {s['status']}: {s.get('error_message', '')})"
        else:
            st, res = http("POST", f"{THREADS_API}/{me['id']}/threads_publish", form, enc({"creation_id": box["id"]}))
            if st == 200 and isinstance(res, dict) and res.get("id"):
                print(f"Social Threads: post {res['id']} (account @{me.get('username', '?')}), try {attempt}", file=sys.stderr)
                return "posted"
            why = f"failed ({st}: {threads_error(res)})"
        if st != 400 or attempt == 2:  # after any other answer it may still have gone out: leave it to the next refresh
            return why
        print(f"Social Threads: try 1 {why}, status was {s.get('status')}", file=sys.stderr)
        found = state(box).get("status") == "PUBLISHED" or there()
        if found is not False:
            return "posted" if found else why
        # The link is also the end of the text, and Threads makes its preview from that when it isn't sent separately.
        post.pop("link_attachment")


def threads_error(body):
    """Threads' reason for refusing something, in full, with its two codes."""
    try:
        e = json.loads(body)["error"]
        return f"{e.get('error_user_msg') or e['message']} [{e.get('code')}/{e.get('error_subcode')}]"[:300]
    except (KeyError, TypeError, ValueError, AttributeError):
        return str(body)[:200]


# ------------------------------------------------------------------ the day's post
LATER_TRIES = 6  # refreshes, about an hour apart, that try again after a platform didn't take the post


def send(p):
    """Post to each platform on its own. {platform: what happened}"""
    only, out = ENV("SOCIAL_ONLY").lower(), {}
    for name, fn in (("Bluesky", post_bluesky), ("Mastodon", post_mastodon), ("Threads", post_threads)):
        if (only and only != name.lower()) or name not in p.get("to", (name,)):
            continue
        try:
            out[name] = fn(p)
        except Exception as e:  # never fail the site build over a social post
            out[name] = f"error: {type(e).__name__}: {e}"
        print(f"Social {name}: {out[name]}", file=sys.stderr)
    return out


def why_missed(result):
    """Our own few words for the public state file; the platform's go in the build log only. None if nothing is missing."""
    if result in ("posted", "already posted") or result.startswith("skipped"):
        return None
    if result.startswith("login failed"):
        return "sign-in failed"
    return "refused" if result.startswith(("failed (4", "failed (container")) else "no answer"


def note_misses(social, results):
    """Keep the platforms that didn't take today's post, for a month, and strike off one that has taken it since."""
    cutoff = (NOW - timedelta(days=30)).strftime("%Y-%m-%d")
    missed = {d: dict(m) for d, m in social.get("missed", {}).items() if d >= cutoff}
    today = missed.pop(TODAY, {})
    for name, r in results.items():
        why = why_missed(r)
        if not why:
            today.pop(name, None)
        elif r != UNSURE or name not in today:  # not being able to look says nothing new about an earlier refusal
            today[name] = why
    if today:
        missed[TODAY] = today
    social["missed"] = missed
    return [name for name, r in results.items() if why_missed(r)]


def save(state):
    json.dump(state, open(os.path.join(DATA, "state.json"), "w"), ensure_ascii=False, separators=(",", ":"))


def try_again(state):
    """Send today's post to the platforms that didn't take it earlier. False when there is nothing to send."""
    retry = state["social"].get("retry") or {}
    if retry.get("date") != TODAY or retry.get("tries", 0) >= LATER_TRIES:
        return False
    results = send(dict(retry["post"], to=retry["to"]))
    if not DRY:
        retry["to"] = [n for n in retry["to"] if n not in results] + note_misses(state["social"], results)
        retry["tries"] = retry.get("tries", 0) + 1
        if not retry["to"]:
            del state["social"]["retry"]
        save(state)
    return True


def main():
    state = load("state.json", {})
    social = state.setdefault("social", {})
    if not FORCE:
        if social.get("last_date") == TODAY:
            if not try_again(state):
                print("Social: already posted today.", file=sys.stderr)
            return
        if NOW.hour < int(ENV("SOCIAL_POST_HOUR") or 12):
            print("Social: not posting time yet.", file=sys.stderr)
            return
    if not (ENV("BLUESKY_HANDLE") or ENV("MASTODON_TOKEN") or ENV("THREADS_ACCESS_TOKEN")) and not DRY:
        print("Social: no accounts configured, skipping.", file=sys.stderr)
        return
    p = pick(social)
    if not p:
        print("Social: nothing fresh to post.", file=sys.stderr)
        return
    p = with_opening(p)
    results = send(p)
    went_out = any(r in ("posted", "already posted") for r in results.values())
    if DRY or not results or (not went_out and social.get("last_date") == TODAY):  # a refused test by hand changes nothing
        return
    failed = note_misses(social, results)
    retry = social.pop("retry", None) or {}
    owed = [n for n in retry.get("to", []) if n not in results] if retry.get("date") == TODAY else []
    if owed:  # a post by hand to one platform leaves what another is still owed
        social["retry"] = dict(retry, to=owed)
    if went_out:
        if failed:
            social["retry"] = {"date": TODAY, "to": failed, "tries": 0, "post": {k: v for k, v in p.items() if k != "signal"}}
        social["last_date"] = TODAY
        posted = social.setdefault("posted", {})
        posted[p["key"]] = TODAY
        if p.get("early"):  # kept for good, so a signal is only ever "spotted early" once
            social["early"] = (social.get("early", []) + [p["early"]])[-500:]
            posted[p["early"]] = TODAY  # it links to the same page, so it isn't the next fortnight's daily signal either
        cutoff = (NOW - timedelta(days=60)).strftime("%Y-%m-%d")
        social["posted"] = {k: d for k, d in posted.items() if d >= cutoff}
    save(state)


if __name__ == "__main__":
    main()
