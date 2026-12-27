#!/usr/bin/env python3
"""Nascent site builder.

Turns config.json + site/data/feed.json into the static parts of the site:
pricing / account / legal pages, crawlable topic pages, Atom feeds, sitemap,
robots.txt, the PWA manifest and assets/config.js. Standard library only.

Run after collect.py (the GitHub workflow does this automatically).
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "site")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
CFG = json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))
FEED_PATH = os.path.join(SITE, "data", "feed.json")
FEED = json.load(open(FEED_PATH, encoding="utf-8")) if os.path.exists(FEED_PATH) else {"items": [], "topics": {}, "sources": []}

TITLES_PATH = os.path.join(ROOT, "seo-titles.json")
# Approved title/description fixes, {"/topics/ai/": {"title": "...", "description": "..."}}; applied by page().
def load_titles(path: str = TITLES_PATH) -> dict:
    """Read seo-titles.json, keys normalised as page() looks them up ("/topics/ai" -> "/topics/ai/"), so a key
    spelt as Search Console shows the path still matches. A missing, malformed or non-object file, or one that
    can't be read for any reason (bad UTF-8, nesting deep enough to hit the recursion limit), must never break
    the build: a warning and no overrides. Non-string keys are skipped."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except Exception as e:  # noqa: BLE001 - the hourly build must never die on this file
        print(f"warning: ignoring {os.path.basename(path)}: {type(e).__name__}: {e}"[:300], file=sys.stderr)
        return {}
    if not isinstance(data, dict):
        return {}
    return {_norm_key(k): v for k, v in data.items() if isinstance(k, str)}


def _override(value):
    """An override value page() can use: a non-empty string that encodes as UTF-8 (no lone surrogates)."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return value


def _norm_key(path: str) -> str:
    """Page path -> seo-titles.json key: leading slash, trailing slash unless it is a .html file."""
    p = path.strip("/")
    return "/" + p + ("" if path.endswith(".html") or not p else "/")


TITLES = load_titles()
THIN_MIN_ITEMS, THIN_WINDOW_DAYS = 5, 30  # a topic needs this many stories in this window to be indexed

E = html.escape
NAME = CFG["site_name"]
BASE = (os.environ.get("SITE_URL") or CFG["site_url"]).rstrip("/")  # SITE_URL overrides for local testing
ABS = (urllib.parse.urlparse(BASE).path.rstrip("/") or "") + "/"  # e.g. "/nascent/" or "/"
NOW = datetime.now(timezone.utc)
UPDATED = "23 November 2026"          # terms
PRIVACY_UPDATED = "25 December 2026"   # privacy policy
P = CFG["plans"]
CUR = P["currency"]
KIND_ONE = {"research": "Research", "news": "News", "insight": "Insight", "solution": "Solution",
            "launch": "Launch", "learn": "Learn", "discussion": "Discussion"}


# ------------------------------------------------------------------ shared bits
def gtm_id() -> str:
    g = (CFG.get("analytics") or {}).get("gtm", "").strip()
    return g if re.fullmatch(r"GTM-[A-Z0-9]+", g) else ""


def follow_endpoint() -> str:
    """Address of the follow-a-topic endpoint (worker/), or "" when the feature is off.
    Off by default: with no endpoint the follow forms aren't put on any page. FOLLOW_ENDPOINT overrides for local testing."""
    u = (os.environ.get("FOLLOW_ENDPOINT") or (CFG.get("follow") or {}).get("endpoint") or "").strip().rstrip("/")
    ok = re.fullmatch(r"https://[a-z0-9.-]+(:\d+)?(/[A-Za-z0-9/_-]*)?|http://(localhost|127\.0\.0\.1)(:\d+)?", u)
    return u if ok else ""


def csp() -> str:
    gc = (CFG.get("analytics") or {}).get("goatcounter", "").strip()
    script, img, connect = "'self'", "'self' data:", "'self'"
    if follow_endpoint():  # the follow form posts here, and nowhere else
        connect += " " + "{0.scheme}://{0.netloc}".format(urllib.parse.urlparse(follow_endpoint()))
    if gc:
        script += " https://gc.zgo.at"
        img += f" https://{gc}.goatcounter.com"
        connect += f" https://{gc}.goatcounter.com"
    if gtm_id():  # Google Tag Manager + GA4 (Google's documented CSP hosts)
        script += " https://*.googletagmanager.com"
        img += " https://*.google-analytics.com https://*.googletagmanager.com"
        connect += " https://*.google-analytics.com https://*.analytics.google.com https://*.googletagmanager.com"
    return (f"default-src 'none'; script-src {script}; style-src 'self'; img-src {img}; connect-src {connect}; "
            "manifest-src 'self'; worker-src 'self'; base-uri 'none'; form-action 'none'")


def analytics_tag() -> str:
    tags = []
    if gtm_id():  # loads GTM only after the visitor accepts cookies (see assets/consent.js)
        tags.append(f'<script src="{ABS}assets/consent.js" data-gtm="{E(gtm_id())}"></script>')
    gc = (CFG.get("analytics") or {}).get("goatcounter", "").strip()
    if gc:
        tags.append(f'<script data-goatcounter="https://{E(gc)}.goatcounter.com/count" async src="https://gc.zgo.at/count.js"></script>')
    return "\n  ".join(tags)


def meta(title: str, desc: str, path: str, noindex: bool = False, social: dict | None = None) -> str:
    """`social` overrides what link previews show: {"title", "desc", "type", "alt", "image"} (each optional). `image` is a
    picture under site/ (scripts/cards.py); if it hasn't been made, the page keeps the general one."""
    social = social or {}
    og_title, og_desc = social.get("title") or title, social.get("desc") or desc
    url = BASE + "/" + path.lstrip("/")
    og = f"{BASE}/assets/og.png"
    has_og = os.path.exists(os.path.join(SITE, "assets", "og.png"))
    alt = f"{NAME}: {CFG['tagline']}"
    card = os.path.join(SITE, social.get("image") or "")
    if os.path.isfile(card):
        with open(card, "rb") as f:  # the address changes with the picture, so apps that keep a copy fetch the new one
            og, has_og = f"{BASE}/{social['image']}?v={hashlib.sha256(f.read()).hexdigest()[:8]}", True
        alt = social.get("alt") or alt
    lines = [
        f'<meta http-equiv="Content-Security-Policy" content="{csp()}">',
        '<meta name="referrer" content="no-referrer">',
        '<meta name="color-scheme" content="dark light">',
        f"<title>{E(title)}</title>",
        f'<meta name="description" content="{E(desc)}">',
        f'<link rel="canonical" href="{E(url)}">',
        f'<meta property="og:site_name" content="{E(NAME)}">',
        f'<meta property="og:title" content="{E(og_title)}">',
        f'<meta property="og:description" content="{E(og_desc)}">',
        f'<meta property="og:url" content="{E(url)}">',
        f'<meta property="og:type" content="{E(social.get("type") or "website")}">',
        f'<meta name="twitter:card" content="{"summary_large_image" if has_og else "summary"}">',
        f'<meta name="twitter:title" content="{E(og_title)}">',
        f'<meta name="twitter:description" content="{E(og_desc)}">',
        f'<link rel="icon" href="{ABS}assets/icon.svg" type="image/svg+xml">',
        f'<link rel="manifest" href="{ABS}manifest.webmanifest">',
        '<meta name="theme-color" content="#0a0c11">',
        f'<link rel="alternate" type="application/atom+xml" title="{E(NAME)} — latest" href="{ABS}feed.xml">',
        *([f'<link rel="me" href="{E(CFG["mastodon"])}">'] if CFG.get("mastodon") else []),  # Mastodon verified link
        f'<link rel="stylesheet" href="{ABS}assets/styles.css">',
        f'<script src="{ABS}assets/theme.js"></script>',
        f'<script src="{ABS}assets/config.js"></script>',
    ]
    if has_og:
        lines.append(f'<meta property="og:image" content="{E(og)}">')
        lines.append('<meta property="og:image:width" content="1200">')
        lines.append('<meta property="og:image:height" content="630">')
        lines.append(f'<meta property="og:image:alt" content="{E(alt)}">')
    if noindex:
        lines.append('<meta name="robots" content="noindex">')
    tag = analytics_tag()
    if tag:
        lines.append(tag)
    return "\n  ".join(lines)


def cookie_link() -> str:
    return f'<a href="{ABS}privacy/#cookies" data-consent-open>Cookie settings</a>' if gtm_id() else ""


def footer() -> str:
    repo = CFG["github_repo"]
    c = CFG["company"]
    return f"""<footer class="footer">
    <nav class="footer-links" aria-label="Site">
      <a href="{ABS}signals/">Signals</a><a href="{ABS}topics/">Topics</a><a href="{ABS}pricing/">Pricing</a><a href="{ABS}account/">Account</a><a href="{ABS}about/">About</a>
      <a href="{ABS}feed.xml">RSS</a><a href="https://github.com/{E(repo)}/issues/new?template=suggest-source.yml" rel="noopener">Suggest a source</a>
      <a href="{ABS}privacy/">Privacy</a>{cookie_link()}<a href="{ABS}terms/">Terms</a><a href="{ABS}contact/">Contact</a>
      <a href="https://github.com/{E(repo)}" rel="noopener">Open source</a>
    </nav>
    <p>{E(NAME)} is open source and run by {E(c["name"].rstrip("."))}. Content belongs to the original publishers; every story links to its source.</p>
  </footer>"""


def redirect_page(path: str, to: str, title: str) -> None:
    """An old address that sends people (and search engines) on to the page that replaced it."""
    url = f"{BASE}/{to}"
    out = os.path.join(SITE, path.strip("/"), "index.html")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{E(title)}</title>
  <link rel="canonical" href="{E(url)}">
  <meta http-equiv="refresh" content="0; url={E(ABS + to)}">
</head>
<body><p>This page has moved to <a href="{E(ABS + to)}">{E(title)}</a>.</p></body>
</html>
""")


def page(path: str, title: str, desc: str, body: str, noindex: bool = False, scripts: tuple = (), social: dict | None = None) -> None:
    ov = TITLES.get(_norm_key(path))
    if isinstance(ov, dict):
        title = _override(ov.get("title")) or title
        desc = _override(ov.get("description")) or desc
    sc = "".join(f'\n  <script src="{ABS}assets/{s}" defer></script>' for s in ("pages.js",) + tuple(scripts))
    doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  {meta(title, desc, path, noindex, social)}{sc}
</head>
<body class="subpage">
  <a class="skip" href="#main">Skip to content</a>
  <header class="topbar">
    <div class="topbar-inner">
      <a class="brand" href="{ABS}" aria-label="{E(NAME)} home">
        <img src="{ABS}assets/icon.svg" alt="" width="28" height="28">
        <span class="brand-name">{E(NAME)}</span>
        <span class="brand-sub">Tech at the moment it's born</span>
      </a>
      <nav class="top-nav" aria-label="Main">
        <a href="{ABS}">Feed</a><a href="{ABS}signals/">Signals</a><a href="{ABS}topics/">Topics</a><a href="{ABS}pricing/">Pricing</a><a href="{ABS}account/">Account</a>
      </nav>
      <div class="top-actions">
        <button class="icon-btn" id="theme" type="button" aria-label="Toggle light and dark theme" title="Theme">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z"/></svg>
        </button>
      </div>
    </div>
  </header>
  <main id="main" class="page">
{body}
  </main>
  {footer()}
</body>
</html>
"""
    out = os.path.join(SITE, path.strip("/"), "index.html") if not path.endswith(".html") else os.path.join(SITE, path)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(doc)


def fmt_date(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).strftime("%-d %b %Y")
    except Exception:
        return iso[:10]


def safe(u: str | None) -> str | None:
    return u if isinstance(u, str) and re.match(r"^https?://", u) else None


def story(i: dict) -> str:
    badges = ""
    if i.get("paywall"):
        badges += f'<span class="badge badge-paywall" title="May need a subscription">{E(i["paywall"])}</span>'
    if i.get("coverage", 1) > 1:
        badges += f'<span class="badge">{i["coverage"]} sources</span>'
    summary = i.get("ai") or i.get("summary") or ""
    href = safe(i.get("url")) or "#"
    return f"""      <article class="card" data-kind="{E(i.get("kind", ""))}">
        <div class="card-meta"><span class="kind">{E(KIND_ONE.get(i.get("kind"), i.get("kind", "")))}</span><span class="source">{E(i.get("source", ""))}</span><span class="dot" aria-hidden="true">·</span><time datetime="{E(i.get("published", ""))}">{E(fmt_date(i.get("published", "")))}</time>{badges}</div>
        <h3 class="card-title"><a href="{E(href)}" target="_blank" rel="noopener noreferrer nofollow">{E(i.get("title", ""))}</a></h3>
        {f'<p class="card-summary">{E(summary)}</p>' if summary else ''}
      </article>"""


def company_line() -> str:
    c = CFG["company"]
    bits = [E(c["name"])]
    if c.get("number"):
        bits.append(f"Company number {E(c['number'])} (England &amp; Wales)")
    if c.get("registered_office"):
        bits.append(f"Registered office: {E(c['registered_office'])}")
    bits.append(f'<a href="mailto:{E(c["email"])}">{E(c["email"])}</a>')
    return " · ".join(bits)


# ------------------------------------------------------------------ follow a topic by email
FOLLOW_ID = re.compile(r"all|topic:[a-z0-9-]{1,40}|signal:[a-z0-9-]{1,60}")  # same shapes the endpoint accepts


def follow_form(topic_id: str, label: str, anchor: bool = False, home: bool = False) -> str:
    """One-field form: "Email me when <label> signals rise". Returns "" while the feature is switched off
    (no follow.endpoint in config.json), so pages are unchanged until then. Submitted by assets/follow.js."""
    if not follow_endpoint() or not FOLLOW_ID.fullmatch(topic_id):
        return ""
    fid = "follow-" + re.sub(r"[^a-z0-9]+", "-", topic_id)
    what = f"<b>{E(label)}</b> signals rise" if topic_id != "all" else "<b>new signals</b> rise"
    ask = "Get the week's <b>rising signals</b> by email. Free." if home else f"Email me when {what}"
    return f"""<form class="follow{' follow-home' if home else ''}"{' id="follow"' if anchor else ' id="signup"' if home else ''} data-follow data-topic="{E(topic_id)}" method="post">
        <label for="{fid}">{ask}</label>
        <div class="follow-row">
          <input id="{fid}" type="email" name="email" required maxlength="254" autocomplete="email" inputmode="email" placeholder="you@example.com">
          <button class="btn btn-primary" type="submit">{'Sign up' if home else 'Follow'}</button>
        </div>
        <div class="follow-hp" aria-hidden="true"><label>Leave this empty <input type="text" name="website" tabindex="-1" autocomplete="off"></label></div>
        <p class="follow-note">One email a week at most. We'll send a link to confirm first, and every email has a one-click unsubscribe. <a href="{ABS}privacy/#follow">What we store</a></p>
        <p class="follow-status" role="status" aria-live="polite" hidden></p>
      </form>"""


def follow_scripts() -> tuple:
    return ("follow.js",) if follow_endpoint() else ()


def build_follow_pages():
    """Where the links in follow emails land (the endpoint redirects here). Not indexed, not in the sitemap."""
    pages = {
        "confirmed": ("You're following", "That's confirmed.",
                      "You'll get one email a week at most, with what rose that week and the topics you follow first. Every email has a one-click unsubscribe link."),
        "unsubscribed": ("Unsubscribed", "You're unsubscribed.",
                         "We've deleted your email address. You won't hear from us again unless you follow a topic again."),
        "invalid": ("Link expired", "That link has expired or was already used.",
                    "If you already confirmed, you're all set. Otherwise, follow the topic again and we'll send a fresh link. Confirmation links work for 7 days."),
    }
    for slug, (eyebrow, h1, text) in pages.items():
        body = f"""    <section class="page-hero">
      <p class="eyebrow">{E(eyebrow)}</p>
      <h1>{E(h1)}</h1>
      <p class="lede">{E(text)}</p>
      <div class="btn-row"><a class="btn btn-primary" href="{ABS}signals/">See what's rising now</a><a class="btn" href="{ABS}">Open the live feed</a></div>
    </section>"""
        page(f"follow/{slug}/", f"{h1.rstrip('.')} — {NAME}", text, body, noindex=True)


# ------------------------------------------------------------------ pages
def institutions_block() -> str:
    ip = CFG.get("institution_pilot") or {}
    if not ip.get("code"):
        return ""
    em = CFG["company"]["email"]
    mail = f"mailto:{em}?subject=" + urllib.parse.quote(f"{NAME} founding institution pilot")
    team = safe(CFG["stripe"].get("team"))
    start = (f'<a class="btn btn-primary" href="{E(team)}" rel="noopener">Start the pilot</a>' if team else "")
    return f"""    <section class="institutions" id="institutions">
      <div>
        <p class="eyebrow">For institutions</p>
        <h2>Founding institution pilot: {ip.get("months", 3)} months of Team, free</h2>
        <p>For university research offices and centres, libraries, innovation teams and corporate R&amp;D. Your team gets daily digests filtered to the fields you track, the Nascent signals report, and a private JSON feed with an archive of up to the last 10 weeks you can plug into your own tools.</p>
        <p class="muted">Open to the first {ip.get("places", 25)} organisations. Use code <b class="code">{E(ip["code"])}</b> at checkout: the first {P["trial_days"]} days are a free trial and the code covers the next two months. Cancel any time before it ends and you pay nothing. All we ask is a 15-minute feedback call.</p>
        <div class="btn-row">{start}<a class="btn" href="{E(mail)}">Email us about a pilot</a></div>
      </div>
      <ul class="inst-list">
        <li><b>Horizon scanning</b> without the manual trawl through journals and newsrooms</li>
        <li><b>Early signals</b> on ideas moving from papers to code, before they're news</li>
        <li><b>Up to {P["team_seats"]} people</b> on one plan, sharing one set of keywords</li>
        <li><b>Your data, your tools</b> with a private feed for dashboards, Slack or an internal assistant</li>
      </ul>
    </section>"""


def build_pricing():
    s = CFG["stripe"]

    def btn(key, label, primary=False):
        url = safe(s.get(key))
        cls = "btn btn-primary" if primary else "btn"
        if url:
            return f'<a class="{cls}" href="{E(url)}" rel="noopener">{E(label)}</a>'
        return f'<span class="{cls} is-disabled" aria-disabled="true">Opening soon</span>'

    t = P["trial_days"]
    # The one-field form on the homepage is the quick way in; Stripe's checkout is the fallback while it is off.
    free = f'<a class="btn" href="{ABS}#signup">Get the weekly email</a>' if follow_endpoint() else btn("free", "Get the weekly digest")
    body = f"""    <section class="page-hero">
      <p class="eyebrow">Pricing</p>
      <h1>Free to read. <em>Pro</em> to stay ahead.</h1>
      <p class="lede">The whole live feed stays free for everyone, forever. Pro sends you a personal briefing so you never have to go looking. Every paid plan starts with a {t}-day free trial.</p>
      <div class="seg billing-toggle" role="group" aria-label="Billing period">
        <button type="button" data-period="monthly" aria-pressed="true">Monthly</button>
        <button type="button" data-period="yearly" aria-pressed="false">Yearly <span class="save">2 months free</span></button>
      </div>
    </section>
    <section class="plans" aria-label="Plans">
      <article class="plan">
        <h2>Free</h2>
        <p class="price"><span class="amt">{CUR}0</span></p>
        <p class="plan-for">For curious readers</p>
        <ul>
          <li>The full live feed from over 100 sources</li>
          <li>Search, topics, Nascent signals, merged stories</li>
          <li>Saved stories and a private <b>For you</b> view</li>
          <li>Weekly email digest</li>
          <li>RSS feeds for every topic</li>
        </ul>
        {free}
      </article>
      <article class="plan plan-featured">
        <p class="plan-tag">Most popular</p>
        <h2>Pro</h2>
        <p class="price" data-monthly="{CUR}{P["pro_monthly"]}<small>/month</small>" data-yearly="{CUR}{P["pro_yearly"]}<small>/year</small>"><span class="amt">{CUR}{P["pro_monthly"]}</span><small>/month</small></p>
        <p class="plan-for">For people who need to know first</p>
        <ul>
          <li>Everything in Free</li>
          <li><b>Daily</b> digest, filtered to your keywords</li>
          <li>AI "why it matters" morning brief</li>
          <li>Nascent signals report: ideas rising across papers, code and discussion before the news</li>
          <li>Cancel anytime in two clicks</li>
        </ul>
        {f'<p class="founder">Founding members: use code <b>{E(CFG["founder_code"])}</b> for {CUR}{P["pro_monthly"] - 2}/month for life (first 100 people, monthly plan).</p>' if CFG.get("founder_code") else ""}
        <span class="plan-btn" data-monthly-btn>{btn("pro_monthly", f"Start {t}-day free trial", True)}</span>
        <span class="plan-btn" data-yearly-btn hidden>{btn("pro_yearly", f"Start {t}-day free trial", True)}</span>
      </article>
      <article class="plan">
        <h2>Student</h2>
        <p class="price"><span class="amt">{CUR}{P["student_monthly"]}</span><small>/month</small></p>
        <p class="plan-for">Everything in Pro, half price</p>
        <ul>
          <li>All Pro features</li>
          <li>For students and university staff</li>
          <li>Sign up with your university email (.ac.uk, .edu and similar)</li>
        </ul>
        {btn("student", f"Start {t}-day free trial")}
      </article>
      <article class="plan">
        <h2>Team</h2>
        <p class="price"><span class="amt">{CUR}{P["team_monthly"]}</span><small>/month</small></p>
        <p class="plan-for">For startups, labs, funds and newsrooms</p>
        <ul>
          <li>Pro digests for up to {P["team_seats"]} people, on one shared set of keywords</li>
          <li>Private data feed for your own tools, with an archive of up to the last 10 weeks</li>
          <li>Priority requests for new sources</li>
          <li>Invoices for your finance team</li>
        </ul>
        {btn("team", f"Start {t}-day free trial")}
      </article>
    </section>
{institutions_block()}
    <section class="prose faq">
      <h2>Questions</h2>
      <h3>Will I be charged during the trial?</h3>
      <p>No. You're charged on day {t + 1} unless you cancel first. We'll email you before the trial ends, and you can cancel from your <a href="{ABS}account/">account page</a> in two clicks.</p>
      <h3>Is the website itself free?</h3>
      <p>Yes, always. Paid plans pay for the extras: personal email briefings, AI summaries and the team data feed. They also keep the site ad-free.</p>
      <h3>Who handles my payment?</h3>
      <p>Stripe. Your card details go straight to Stripe and never touch {E(NAME)}. For paid plans Stripe acts as the reseller (merchant of record), so your receipt comes from Stripe and VAT is handled correctly wherever you live. Prices include VAT where it applies.</p>
      <h3>Do you offer licences for a whole university or company?</h3>
      <p>Yes. Email <a href="mailto:{E(CFG["company"]["email"])}?subject={urllib.parse.quote(NAME + " institution licence")}">{E(CFG["company"]["email"])}</a> and we'll set up an annual licence with unlimited seats and invoice billing.</p>
      <h3>Can I get a refund?</h3>
      <p>Yes. If you're charged and change your mind within 14 days, email us for a full refund. See the <a href="{ABS}terms/">terms</a>.</p>
    </section>"""
    page("pricing/", f"Pricing — {NAME}", f"{NAME} is free to read. Pro ({CUR}{P['pro_monthly']}/month) adds a daily personal digest, AI briefings and early signals. {P['trial_days']}-day free trial.", body)


def build_account():
    portal = safe(CFG["stripe"].get("portal"))
    manage = (f'<a class="btn btn-primary" href="{E(portal)}" rel="noopener">Manage subscription</a>' if portal
              else '<span class="btn btn-primary is-disabled" aria-disabled="true">Opening soon</span>')
    body = f"""    <section class="page-hero">
      <p class="eyebrow">Account</p>
      <h1>Your account</h1>
      <p class="lede">{E(NAME)} has no passwords to remember or lose. Subscriptions are managed securely by Stripe: enter your email and Stripe sends you a one-time sign-in code.</p>
    </section>
    <section class="account-grid">
      <article class="panel">
        <h2>Subscription &amp; billing</h2>
        <p>Change plan, update your card, download invoices, change your digest email or cancel.</p>
        {manage}
        <p class="muted">Not subscribed yet? <a href="{ABS}pricing/">See plans</a>, every paid plan starts with a {P["trial_days"]}-day free trial.</p>
      </article>
      <article class="panel">
        <h2>Digest keywords</h2>
        <p>Pro digests are filtered to the keywords you chose at sign-up. To change them, email <a href="mailto:{E(CFG["company"]["email"])}?subject=Nascent%20digest%20keywords">{E(CFG["company"]["email"])}</a> from your subscription email.</p>
      </article>
      <article class="panel" id="device-data">
        <h2>On this device</h2>
        <p>Saved stories, followed topics, muted sources, your <b>For you</b> view and the time of your last visit live only in this browser. They're never sent to us.</p>
        <dl class="device-stats">
          <div><dt>Saved stories</dt><dd data-stat="saved">0</dd></div>
          <div><dt>Followed topics</dt><dd data-stat="follow">0</dd></div>
          <div><dt>Muted sources</dt><dd data-stat="mute">0</dd></div>
        </dl>
        <div class="btn-row">
          <button type="button" class="btn" data-action="export">Export my data</button>
          <button type="button" class="btn btn-danger" data-action="clear">Clear everything</button>
        </div>
      </article>
    </section>"""
    page("account/", f"Account — {NAME}", f"Manage your {NAME} subscription and the data stored on this device.", body, noindex=True)


def build_legal():
    c = CFG["company"]
    em = E(c["email"])
    t = P["trial_days"]
    if gtm_id():
        READ_COOKIES = "We use no advertising. Analytics cookies are only set if you accept them (see <a href=\"#cookies\">Cookies and analytics</a>)."
        COOKIES_SECTION = f"""</p>
      <h2 id="cookies">Cookies and analytics</h2>
      <p>If you click <b>Accept</b> on the cookie banner, we load Google Tag Manager and Google Analytics (Google Ireland Ltd / Google LLC) to count visits and see which pages and features are used. This sets first-party cookies named <code>_ga</code> and <code>_ga_*</code>, kept for up to 13 months, and sends Google your page views, an approximate location, your device and browser type, and a pseudonymous ID. Google Analytics doesn't store IP addresses. We don't use Google's advertising features or share this data for ads. The lawful basis is your <b>consent</b>.</p>
      <p>If you click <b>Reject</b> or ignore the banner, nothing is loaded from Google and no analytics cookies are set. Your choice is remembered in your browser's local storage. You can change it at any time with <a href=\"#cookies\" data-consent-open>Cookie settings</a> (also in the footer of every page); withdrawing deletes the analytics cookies."""
    else:
        READ_COOKIES = "The site sets <b>no cookies</b> and loads no advertising or tracking scripts."
        COOKIES_SECTION = ""
    privacy = f"""    <section class="prose">
      <p class="eyebrow">Legal</p>
      <h1>Privacy policy</h1>
      <p class="muted">Last updated {PRIVACY_UPDATED}</p>
      <p>{E(NAME)} is run by {company_line()}. We are the data controller for the personal data described here. We collect as little as possible.</p>
      <h2>Reading the site</h2>
      <p>You don't need an account to read {E(NAME)}. {READ_COOKIES} Saved stories, followed topics, muted sources, your theme, your <b>For you</b> preferences and the time of your last visit (used to mark stories as new) are stored in your browser's local storage on your device only. They're never sent to us, and you can clear them at any time from the <a href="{ABS}account/">account page</a>.</p>
      <p>The site is hosted on GitHub Pages. GitHub processes visitors' IP addresses to deliver the site and keep it secure (see GitHub's privacy statement).{COOKIES_SECTION}{" We count visits with GoatCounter, which uses no cookies and does not identify individual visitors." if (CFG.get("analytics") or {}).get("goatcounter") else ""}</p>
      <h2>Subscriptions and email digests</h2>
      <p>If you sign up for a plan (or joined the free weekly digest through Stripe checkout), we process your name, email address, plan, digest keywords and billing history to provide the service. The lawful basis is <b>performance of a contract</b>. For the free digest, the basis is your <b>consent</b>, which you can withdraw at any time by unsubscribing.</p>
      <ul>
        <li><b>Stripe</b> handles sign-up, payments, invoices, tax and the account portal, and is the reseller (merchant of record) for paid plans. Card details go directly to Stripe and are never seen or stored by us.</li>
        <li><b>Resend</b> delivers digest emails on our behalf.</li>
        <li><b>GitHub</b> runs the automated jobs that build the site and send digests.</li>
      </ul>
      <p>These providers may process data in the United States under the UK International Data Transfer Addendum, the UK–US Data Bridge or equivalent safeguards. We keep subscription and billing records for up to 6 years after your subscription ends to meet UK tax law, then delete them.</p>
      <h2 id="follow">Following a topic by email</h2>
      <p>On the homepage and on topic and signal pages you can ask us to email you when signals rise. This is also how you join the free weekly email. You give us your email address and nothing else. We then send you one email asking you to confirm. You're only added to the list when you click the link in it. If you don't, we delete your address within 7 days.</p>
      <p>This is all we store about you:</p>
      <ul>
        <li>your email address</li>
        <li>the topics and signals you chose to follow</li>
        <li>the dates you signed up and confirmed</li>
        <li>two random codes that make your confirm and unsubscribe links work</li>
      </ul>
      <p>We don't store your name, your IP address or anything about your device. (Cloudflare, like any web host, sees your IP address at the moment the form is sent, to deliver it and keep it secure.) This list is separate from paid subscriptions and is never sold, shared or used for anything else.</p>
      <p>You get one email a week at most, on Mondays: what rose that week, with the things you follow first, and the week's top stories. It ends with one line about our paid plans. We don't send separate marketing emails.</p>
      <p>It is the same email that free weekly digest subscribers get. If you are on both lists, we match them by email address so that you get one email, not two. That email carries both ways out: the one-click link stops the emails for the topics you follow, and the billing link cancels the free digest. Use both to stop it completely.</p>
      <p>Every email has an unsubscribe link that works in one click, with no login. When you unsubscribe, we delete your address straight away. We don't keep it on any list afterwards.</p>
      <p>The lawful basis is your <b>consent</b>. <b>Cloudflare</b> runs the sign-up form and stores the list, <b>Resend</b> delivers the emails, and <b>GitHub</b> runs the job that puts the weekly email together. The same safeguards for transfers outside the UK apply.</p>
      <h2>AI summaries</h2>
      <p>Some story summaries are written with an AI model (Anthropic's Claude). The same model helps decide which terms count as signals. Only public article titles and excerpts are sent. No personal data is sent.</p>
      <h2>Your rights</h2>
      <p>You can ask to access, correct, export or delete your personal data, or object to how we use it, by emailing <a href="mailto:{em}">{em}</a>. We reply within one month. If you're unhappy with how we handle your data, you can complain to the Information Commissioner's Office (ico.org.uk).</p>
    </section>"""
    page("privacy/", f"Privacy policy — {NAME}", f"How {NAME} handles personal data: no advertising, analytics only with consent, minimal data.", privacy)

    terms = f"""    <section class="prose">
      <p class="eyebrow">Legal</p>
      <h1>Terms of service</h1>
      <p class="muted">Last updated {UPDATED}</p>
      <p>These terms apply to {E(NAME)}, provided by {company_line()}. By using the site or subscribing, you agree to them.</p>
      <h2>The service</h2>
      <p>{E(NAME)} collects headlines, short excerpts and links from public sources and organises them. Articles, papers, videos and posts belong to their publishers and authors. Follow the link to read the original. We don't guarantee that third-party content is accurate, complete or available, and listing something isn't an endorsement. AI-written summaries can contain mistakes, so check the original before relying on it.</p>
      <h2>Plans, trials and billing</h2>
      <p>Paid plans are sold through Stripe, which acts as the reseller (merchant of record) and collects any VAT or sales tax due. Stripe's own terms also apply to the payment.</p>
      <ul>
        <li>Paid plans (Pro, Student, Team) start with a {t}-day free trial. Unless you cancel before it ends, your subscription starts automatically and you're charged the price shown at sign-up, then again each month or year until you cancel.</li>
        <li>You can cancel at any time in the account portal. Cancelling stops future payments, and you keep access until the end of the period you've paid for.</li>
        <li>Student plans are for current students and university staff. We may ask for proof, and may move a subscription that doesn't qualify to the Pro price after telling you.</li>
        <li>Team plans cover up to {P["team_seats"]} named people in one organisation. Private data-feed addresses are confidential to your team and must not be shared or republished.</li>
        <li>We may change prices with at least 30 days' notice by email. A change applies from your next renewal after the notice period.</li>
      </ul>
      <h2>Refunds and your right to cancel</h2>
      <p>If you're charged and change your mind, email us within 14 days of the payment for a full refund. This is in addition to your statutory rights as a UK consumer.</p>
      <h2>Acceptable use</h2>
      <p>Please don't overload the site or its data files, try to break its security, or resell access to paid features. Public data files may be used for personal and non-commercial projects. Third-party content in them stays subject to its owners' rights.</p>
      <h2>Liability</h2>
      <p>The free service is provided as is. For paid plans, our total liability to you is limited to the amount you paid in the 12 months before the claim. Nothing in these terms limits liability that can't legally be limited, such as for death or personal injury caused by negligence, or for fraud.</p>
      <h2>Changes and law</h2>
      <p>We may update these terms and will email subscribers about significant changes. These terms are governed by the laws of England and Wales.</p>
      <p>Questions: <a href="mailto:{em}">{em}</a></p>
    </section>"""
    page("terms/", f"Terms of service — {NAME}", f"Terms for using {NAME} and its Pro, Student and Team plans.", terms)

    repo = CFG["github_repo"]
    contact = f"""    <section class="prose">
      <p class="eyebrow">Contact</p>
      <h1>Get in touch</h1>
      <p>{company_line()}</p>
      <h2>Publishers and rights holders</h2>
      <p>{E(NAME)} shows only headlines, short excerpts and links that send readers to your site. If you'd like your content removed, or your feed listed differently, email <a href="mailto:{em}?subject=Content%20request">{em}</a> with the URL. We act on removal requests within 2 working days.</p>
      <h2>Suggest a source</h2>
      <p>Know a great feed, newsletter, lab blog or channel? <a href="https://github.com/{E(repo)}/issues/new?template=suggest-source.yml" rel="noopener">Suggest it on GitHub</a> or email us.</p>
      <h2>Security</h2>
      <p>Found a security issue? Please email us privately rather than opening a public issue.</p>
    </section>"""
    page("contact/", f"Contact — {NAME}", f"Contact {NAME}: support, content removal requests, source suggestions and security reports.", contact)


def build_about():
    repo = E(CFG["github_repo"])
    company = E(CFG["company"]["name"].rstrip("."))
    em = E(CFG["company"]["email"])
    founder = E(CFG["founder"])
    body = f"""    <section class="prose">
      <p class="eyebrow">About</p>
      <h1>About {E(NAME)}</h1>
      <p>{E(NAME)} is a free, open-source feed of emerging technology. It gathers research papers, code, launches, news, lessons and discussion from over 100 public sources, and refreshes every few hours.</p>
      <h2>Who builds it</h2>
      <p>{E(NAME)} is built by <b>{founder}</b> and run by {company}. It began with a simple frustration: hearing about new technology only once it was already everywhere. The aim is to show it earlier, while it's still in papers, code and developer conversations.</p>
      <h2>How signals are chosen</h2>
      <p>A <a href="{ABS}signals/">signal</a> is a term turning up in several independent groups of sources, in papers or code as well as discussion, before it's mostly a news story. Software counts the mentions and gives each term a score from 0 to 99. An AI check then turns down terms that aren't specific or new. It can get things wrong, so every signal page lists the stories behind it. The <a href="https://github.com/{repo}#signal-pages-and-social-posts" rel="noopener">scoring rules</a> are public.</p>
      <h2>How it's paid for</h2>
      <p>The site is free to read, with no ads. Optional <a href="{ABS}pricing/">paid email digests</a> help cover the cost.</p>
      <h2>Get in touch</h2>
      <p>If a signal looks wrong or obvious, or a source is missing, email <a href="mailto:{em}">{em}</a> or <a href="https://github.com/{repo}/issues/new?template=suggest-source.yml" rel="noopener">suggest a source on GitHub</a>.</p>
    </section>"""
    page("about/", f"About — {NAME}", f"Who builds {NAME}, how its signals are chosen and how it's paid for.", body)


def ranked(items):
    return sorted(items, key=lambda i: ((i.get("heat") or 0) + 25 * (i.get("coverage", 1) - 1), i.get("published", "")), reverse=True)


def topic_is_thin(its: list) -> bool:
    """Fewer than THIN_MIN_ITEMS stories published in the last THIN_WINDOW_DAYS days."""
    cutoff = (NOW - timedelta(days=THIN_WINDOW_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return sum(1 for i in its if i.get("published", "") >= cutoff) < THIN_MIN_ITEMS


def indexable_topics() -> list:
    items = FEED.get("items", [])
    return [k for k in FEED.get("topics", {})
            if (its := [i for i in items if k in (i.get("topics") or [])]) and not topic_is_thin(its)]


def build_topics():
    topics = FEED.get("topics", {})
    items = FEED.get("items", [])
    cards = []
    for k, label in topics.items():
        its = [i for i in items if k in (i.get("topics") or [])]
        if not its:
            continue
        cards.append(f'<a class="topic-card" href="{ABS}topics/{k}/"><span>{E(label)}</span><b>{len(its)}</b></a>')
        top = ranked(its)[:40]
        n_src = len({i["sourceId"] for i in its})
        body = f"""    <section class="page-hero">
      <p class="eyebrow"><a href="{ABS}topics/">Topics</a></p>
      <h1>{E(label)}</h1>
      <p class="lede">{E(label)} on {E(NAME)}: {len(its)} stories from {n_src} public sources, ranked by engagement and coverage and updated {E(fmt_date(FEED.get("generated", "")))}.</p>
      <div class="btn-row"><a class="btn btn-primary" href="{ABS}#topic={k}">Open the live {E(label)} feed</a><a class="btn" href="{ABS}topics/{k}/feed.xml">RSS feed</a></div>
      {follow_form(f"topic:{k}", label)}
    </section>
    <section class="list topic-list-static">
{chr(10).join(story(i) for i in top)}
    </section>"""
        page(f"topics/{k}/", f"{label} news and research, updated daily | {NAME}",
             f"Latest {label} research papers, news, open-source projects and launches, collected from {n_src} public sources.", body,
             noindex=topic_is_thin(its), scripts=follow_scripts())
        atom(f"topics/{k}/feed.xml", f"{NAME} — {label}", sorted(its, key=lambda i: i["published"], reverse=True)[:50])
    body = f"""    <section class="page-hero">
      <p class="eyebrow">Topics</p>
      <h1>Browse by topic</h1>
      <p class="lede">Every story is tagged automatically. Pick a topic for the most important recent stories, or follow it in the live feed.</p>
    </section>
    <section class="topic-grid">
      {"".join(cards)}
    </section>"""
    page("topics/", f"Topics — {NAME}", f"Emerging-tech topics on {NAME}: AI, quantum, space, biotech, energy, robotics, security, chips and more.", body)


# ------------------------------------------------------------------ signal pages (SEO)
def load_signal_history() -> list:
    try:
        return json.load(open(os.path.join(SITE, "data", "signals.json"), encoding="utf-8"))
    except Exception:
        return []


SIGNALS = load_signal_history()
STAGE_LABEL = (("paper", "Papers"), ("code", "Code"), ("talk", "Talk"), ("news", "News"))


SMALL = {"a", "an", "and", "as", "at", "for", "in", "of", "on", "or", "the", "to", "vs", "via", "with"}
ACRONYMS = {"ai", "llm", "llms", "gpu", "gpus", "cpu", "api", "rag", "nasa", "esa", "iss", "agi", "vr", "ar", "ml",
            "nlp", "crispr", "mrna", "dna", "rna", "ev", "evs", "iot", "5g", "6g", "uk", "us", "eu", "mcp", "tpu", "npu"}


BRANDS = {"github": "GitHub", "gitlab": "GitLab", "openai": "OpenAI", "opencode": "OpenCode", "deepmind": "DeepMind", "chatgpt": "ChatGPT", "youtube": "YouTube", "linkedin": "LinkedIn", "tiktok": "TikTok", "iphone": "iPhone", "ipad": "iPad", "macos": "macOS", "ios": "iOS", "spacex": "SpaceX", "huggingface": "Hugging Face", "xai": "xAI", "nvidia": "Nvidia", "pytorch": "PyTorch", "tensorflow": "TensorFlow", "javascript": "JavaScript", "typescript": "TypeScript", "webassembly": "WebAssembly", "bepicolombo": "BepiColombo", "deepseek": "DeepSeek", "postgresql": "PostgreSQL"}


def nice(term: str) -> str:
    out = []
    for n, w in enumerate(term.split()):
        if w in BRANDS:
            out.append(BRANDS[w])
        elif w in ACRONYMS:
            out.append(w.upper())
        elif n and w in SMALL:
            out.append(w)
        elif re.fullmatch(r"[a-z]{1,4}-?\d[\w.\-]*", w):
            out.append(w.upper())  # model and event codes: gpt-5, glm-5.4, cop31
        elif any(c.isupper() for c in w):
            out.append(w)  # already has its own capitals
        else:
            out.append(w[:1].upper() + w[1:])
    return " ".join(out)


def active_slugs() -> set:
    from enrich import slugify
    return {sg.get("slug") or slugify(sg["term"]) for sg in FEED.get("signals", [])}


def sparkline(history: list) -> str:
    pts = [(d, v) for d, v in history if isinstance(v, (int, float))]
    if not pts:
        return ""
    w, h, n = 240, 48, len(pts)
    y = lambda v: round(h - 4 - (max(0, min(v, 99)) / 99) * (h - 8), 1)
    if n == 1:  # first day as a signal: one dot, not an empty space
        return (f'<figure class="spark"><svg viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" '
                f'aria-label="Signal score {pts[0][1]} on {E(fmt_date(pts[0][0]))}">'
                f'<circle cx="4" cy="{y(pts[0][1])}" r="3.5" fill="currentColor"/></svg>'
                f'<figcaption>Score {pts[0][1]} on its first day as a signal, {E(fmt_date(pts[0][0]))}</figcaption></figure>')
    xs = [round(4 + i * (w - 8) / (n - 1), 1) for i in range(n)]
    xy = " ".join(f"{x},{y(v)}" for x, (_, v) in zip(xs, pts))
    lo, hi = min(v for _, v in pts), max(v for _, v in pts)
    return (f'<figure class="spark"><svg viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" '
            f'aria-label="Signal score from {E(fmt_date(pts[0][0]))} to {E(fmt_date(pts[-1][0]))}: now {pts[-1][1]}, low {lo}, high {hi}">'
            f'<polyline points="{xy}" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'
            f'<circle cx="{xs[-1]}" cy="{y(pts[-1][1])}" r="3.5" fill="currentColor"/></svg>'
            f'<figcaption>Daily signal score, {E(fmt_date(pts[0][0]))} – {E(fmt_date(pts[-1][0]))} · low {lo}, high {hi}</figcaption></figure>')


def load_retired() -> dict:
    try:
        return json.load(open(os.path.join(SITE, "data", "retired.json"), encoding="utf-8"))
    except Exception:
        return {}


def build_old_signal_addresses():
    """Every signal address ever published keeps answering: a redirect when the idea lives at another address, or a
    short note when it is no longer a signal. None of these are in the sitemap."""
    taken = {h["slug"] for h in SIGNALS}
    for h in SIGNALS:
        for slug in h.get("aliases", []):
            if slug not in taken:
                taken.add(slug)
                redirect_page(f"signals/{slug}/", f"signals/{h['slug']}/", f"{nice(h['term'])} — {NAME}")
    for slug, r in load_retired().items():
        if slug in taken or not re.fullmatch(r"[a-z0-9-]{1,60}", slug):
            continue
        term = nice(r.get("term") or slug.replace("-", " "))
        when = f" It was last flagged on {fmt_date(r['last_flagged'])}." if r.get("last_flagged") else ""
        text = f"“{term}” is no longer a Nascent signal.{when} Signals are ideas that are new and still spreading, so the list keeps changing."
        body = f"""    <section class="page-hero">
      <p class="eyebrow"><a href="{ABS}signals/">Nascent signals</a></p>
      <h1>{E(term)}</h1>
      <p class="lede">{E(text)}</p>
      <div class="btn-row"><a class="btn btn-primary" href="{ABS}signals/">See what's rising now</a><a class="btn" href="{ABS}#q={urllib.parse.quote(r.get("term") or "")}">Search the live feed</a></div>
    </section>"""
        page(f"signals/{slug}/", f"{term}: past signal — {NAME}", text, body, noindex=True)


def share_row(term: str, url: str) -> str:
    """Plain share links (no third-party scripts) plus a copy-link button handled by assets/pages.js."""
    text = f"“{term}” is a rising signal on {NAME}"
    q = urllib.parse.quote
    links = (("Bluesky", f"https://bsky.app/intent/compose?text={q(text + ' ' + url)}"),
             ("X", f"https://twitter.com/intent/tweet?text={q(text)}&url={q(url, safe='')}"),
             ("LinkedIn", f"https://www.linkedin.com/sharing/share-offsite/?url={q(url, safe='')}"))
    a = "".join(f'<a href="{E(h)}" target="_blank" rel="noopener noreferrer">{n}</a>' for n, h in links)
    return (f'<p class="share"><span>Share this signal</span>{a}'
            f'<button type="button" class="share-copy" data-copy="{E(url)}">Copy link</button></p>')


def signal_social(h: dict, term: str, is_live: bool) -> dict:
    """What a shared signal link shows in its preview card."""
    about = h.get("about") or f"Showing up across {h.get('sources', 0)} independent source groups before most mainstream coverage."
    if is_live:
        title = f"{term}: rising signal, score {h.get('score', 0)}/99"
    else:
        title = f"{term}: early signal, peaked at {h.get('peak', 0)}/99"
    counts = ", ".join(f"{h['stages'][k]} {lbl.lower()}" for k, lbl in STAGE_LABEL if (h.get("stages") or {}).get(k))
    desc = (about + (f" Seen in: {counts}." if counts else ""))[:300]
    score = f"score {h.get('score', 0)} out of 99" if is_live else f"peaked at {h.get('peak', 0)} out of 99"
    return {"title": f"{title} — {NAME}", "desc": desc, "type": "article", "image": f"signals/{h['slug']}/card.png",
            "alt": f"{NAME} signal: {term}, {score}." + (f" Seen in: {counts}." if counts else "")}


def stage_pills(stages: dict) -> str:
    return "".join(f'<span class="stage{" on" if stages.get(k) else ""}">{lbl} {stages.get(k, 0)}</span>' for k, lbl in STAGE_LABEL)


def signal_card(h: dict, live: bool) -> str:
    about = f'<p class="card-summary">{E(h["about"])}</p>' if h.get("about") else ""
    when = f"Score {h.get('score', 0)}" if live else f"Last flagged {E(fmt_date(h.get('last_flagged', '')))} · peak {h.get('peak', 0)}"
    return f"""      <a class="signal-card" href="{ABS}signals/{E(h["slug"])}/">
        <span class="signal-top"><span class="signal-term">{E(nice(h["term"]))}</span><span class="signal-score">{when}</span></span>
        {about}
        <span class="stages">{stage_pills(h.get("stages", {}))}</span>
      </a>"""


def build_signals():
    live = active_slugs()
    for h in SIGNALS:
        is_live = h["slug"] in live
        term = nice(h["term"])
        stories = [{"title": x.get("t", ""), "url": x.get("u"), "source": x.get("s", ""), "kind": x.get("k", ""),
                    "published": x.get("p", "")} for x in h.get("items", [])]
        status = (f'<span class="badge badge-live">Active signal</span> Score <b>{h.get("score", 0)}</b>/99'
                  if is_live else f'<span class="badge">Earlier signal</span> Last flagged {E(fmt_date(h.get("last_flagged", "")))}, peak score <b>{h.get("peak", 0)}</b>/99')
        about = h.get("about") or (f"“{term}” is showing up across {h.get('sources', 0)} independent source groups, "
                                   f"in research or code as well as discussion, before most mainstream news coverage.")
        q = urllib.parse.quote(h["term"])
        form = follow_form(f"signal:{h['slug']}", term)
        plans = (f'<a class="btn" href="{ABS}pricing/">Daily digests and Team plans</a>' if form
                 else f'<a class="btn btn-primary" href="{ABS}pricing/">Get new signals by email</a>')
        topic_links = "".join(f'<a href="{ABS}topics/{E(t)}/">{E(FEED["topics"][t])}</a>' for t in h.get("topics", [])
                              if t in FEED.get("topics", {}))
        topics_line = f'<p class="signal-topics">Part of {topic_links}</p>' if topic_links else ""
        body = f"""    <section class="page-hero">
      <p class="eyebrow"><a href="{ABS}signals/">Nascent signals</a></p>
      <h1>{E(term)}</h1>
      <p class="signal-status">{status}</p>
      <p class="lede">{E(about)}</p>
      <dl class="stats">
        <div><dt>First spotted</dt><dd>{E(fmt_date(h.get("first_seen") or h.get("first_flagged", "")))}</dd></div>
        <div><dt>Flagged since</dt><dd>{E(fmt_date(h.get("first_flagged", "")))}</dd></div>
        <div><dt>Source groups</dt><dd>{h.get("sources", 0)}</dd></div>
        <div><dt>Mentions (21 days)</dt><dd>{h.get("mentions", 0)}</dd></div>
      </dl>
      <p class="stages stages-lg">{stage_pills(h.get("stages", {}))}</p>
      {topics_line}
      {sparkline(h.get("history", []))}
      {form}
      <div class="btn-row">{plans}<a class="btn" href="{ABS}#q={q}">Search the live feed</a></div>
      {share_row(term, f"{BASE}/signals/{h['slug']}/")}
    </section>
    <section class="list topic-list-static">
      <h2 class="section-title">Where it's showing up</h2>
{chr(10).join(story(i) for i in stories)}
    </section>
    <section class="prose signal-explainer">
      <h2>What is a Nascent signal?</h2>
      <p>A signal is a term that starts appearing across several independent kinds of source (research papers, open-source code, developer discussion) before it is mostly a news story. The score (0–99) rises with how many source groups and stages mention it and how recent and new it is, and falls as mainstream outlets pick it up. <a href="{ABS}signals/">See all signals</a>.</p>
    </section>"""
        desc = (h.get("about") or f"{term}: an early emerging-tech signal spotted by {NAME} across {h.get('sources', 0)} source groups.")[:300]
        page(f"signals/{h['slug']}/", f"{term}: early emerging-tech signal — {NAME}", desc, body,
             scripts=follow_scripts(), social=signal_social(h, term, is_live))

    act = [h for h in SIGNALS if h["slug"] in live]
    act.sort(key=lambda h: -h.get("score", 0))
    old = [h for h in SIGNALS if h["slug"] not in live]
    old_html = ('<section class="signal-grid">\n      <h2 class="section-title">Earlier signals</h2>\n'
                + "\n".join(signal_card(h, False) for h in old[:120]) + "\n    </section>") if old else ""
    act_html = "\n".join(signal_card(h, True) for h in act) or '      <p class="muted">No active signals right now. Check back after the next refresh.</p>'
    body = f"""    <section class="page-hero">
      <p class="eyebrow">Nascent signals</p>
      <h1>Ideas before they hit the mainstream</h1>
      <p class="lede">Terms spreading across research papers, open-source code and developer discussion before most news outlets cover them. Refreshed every few hours, and links to a signal keep working after it drops off the list.</p>
      {follow_form("all", "new", anchor=True)}
      <div class="btn-row">{'<a class="btn" href="' + ABS + 'pricing/">Daily digests and Team plans</a>' if follow_endpoint() else '<a class="btn btn-primary" href="' + ABS + 'pricing/">Get signals by email</a>'}<a class="btn" href="{ABS}">Open the live feed</a></div>
    </section>
    <section class="signal-grid">
      <h2 class="section-title">Active now</h2>
{act_html}
    </section>
    {old_html}
    <section class="prose signal-explainer" id="how-scoring-works">
      <h2>How the score works</h2>
      <p>Every story from the last three weeks is broken into two-word phrases and distinctive names (like model codes). A phrase becomes a signal only if all of these hold:</p>
      <ul>
        <li>it reads as the name of one thing: not a verb and its object ("look like"), a headline format ("deep dive"), a person, organisation or place, a household name or a long-standing field;</li>
        <li>it appears in at least 3 different stories, from at least 3 independent source groups, in at least 2 of the three kinds of source: research papers, code and discussion. News coverage doesn't count towards that, and the same headline from several feeds counts once;</li>
        <li>it is in under 3% of all stories, and under half of its stories are news;</li>
        <li>it is rising: once there are two weeks of history, its share of mentions from the last 7 days must be at least 1.3 times the share for all stories;</li>
        <li>an AI model, shown only the public headlines, agrees that it names something specific and new. That check can be wrong, and we correct it by hand when we spot a mistake.</li>
      </ul>
      <p>The score (0–99) is 35% source-group spread, 25% stage spread, 20% how many mentions are from the last 3 days and 20% how new the term is. It is cut by up to 75% as mainstream outlets pick the term up, and boosted 10% when papers mention it but news doesn't yet. The one-line descriptions are written by an AI model and can be wrong. The code is open source: <a href="https://github.com/lifehackerlimited/nascent/blob/main/scripts/enrich.py">enrich.py</a>.</p>
    </section>"""
    page("signals/", f"Nascent signals: emerging tech before the mainstream — {NAME}",
         "Early signals in emerging technology: ideas spreading across research papers, open-source code and discussion before mainstream news.", body,
         scripts=follow_scripts(), social={"image": "signals/card.png", "alt": "This week's fastest-rising ideas on Nascent"})


def atom(path: str, title: str, items: list) -> None:
    def x(s):
        return E(s or "", quote=True)
    entries = []
    for i in items:
        url = safe(i.get("url"))
        if not url:
            continue
        summary = i.get("ai") or i.get("summary") or ""
        entries.append(f"""  <entry>
    <title>{x(i["title"])}</title>
    <link href="{x(url)}"/>
    <id>{x(url)}</id>
    <updated>{x(i["published"])}</updated>
    <author><name>{x(i["source"])}</name></author>
    <category term="{x(i.get("kind"))}"/>
    <summary>{x(summary)}</summary>
  </entry>""")
    doc = f"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>{x(title)}</title>
  <subtitle>{x(CFG["tagline"])}</subtitle>
  <link href="{x(BASE)}/"/>
  <link rel="self" href="{x(BASE + "/" + path)}"/>
  <id>{x(BASE + "/" + path)}</id>
  <updated>{x(FEED.get("generated", NOW.strftime("%Y-%m-%dT%H:%M:%SZ")))}</updated>
{chr(10).join(entries)}
</feed>
"""
    out = os.path.join(SITE, path)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(doc)


def build_404():
    body = f"""    <section class="page-hero">
      <p class="eyebrow">404</p>
      <h1>This page hasn't been born yet.</h1>
      <p class="lede">The link may be old, or the page may have moved.</p>
      <div class="btn-row"><a class="btn btn-primary" href="{ABS}">Back to the feed</a><a class="btn" href="{ABS}topics/">Browse topics</a></div>
    </section>"""
    page("404.html", f"Not found — {NAME}", "Page not found.", body, noindex=True)


def build_meta_files():
    paths = ["", "topics/", "pricing/", "about/", "privacy/", "terms/", "contact/"]
    paths += ["signals/"] + [f"signals/{h['slug']}/" for h in SIGNALS]
    paths += [f"topics/{k}/" for k in indexable_topics()]  # thin topics are noindex, so keep them out of the sitemap
    day = NOW.strftime("%Y-%m-%d")
    urls = "\n".join(f"  <url><loc>{E(BASE)}/{p}</loc><lastmod>{day}</lastmod></url>" for p in paths)
    with open(os.path.join(SITE, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write(f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}\n</urlset>\n')
    with open(os.path.join(SITE, "robots.txt"), "w", encoding="utf-8") as f:
        f.write(f"User-agent: *\nAllow: /\nDisallow: {ABS}account/\nDisallow: {ABS}api/\nDisallow: {ABS}follow/\n\nSitemap: {BASE}/sitemap.xml\n")
    manifest = {
        "name": f"{NAME} — {CFG['tagline']}",
        "short_name": NAME,
        "description": CFG["description"],
        "start_url": ABS,
        "scope": ABS,
        "display": "standalone",
        "background_color": "#0a0c11",
        "theme_color": "#0a0c11",
        "icons": [{"src": f"{ABS}assets/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"}]
        + ([{"src": f"{ABS}assets/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]
           if os.path.exists(os.path.join(SITE, "assets", "icon-512.png")) else []),
    }
    with open(os.path.join(SITE, "manifest.webmanifest"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    public = {
        "name": NAME, "tagline": CFG["tagline"], "base": ABS, "repo": CFG["github_repo"],
        "plans": P, "stripe": {k: v for k, v in CFG["stripe"].items() if safe(v)},
    }
    if follow_endpoint():
        public["follow"] = follow_endpoint()
    with open(os.path.join(SITE, "assets", "config.js"), "w", encoding="utf-8") as f:
        f.write("// Generated by scripts/build.py from config.json. Public values only.\n")
        f.write(f"window.NASCENT_CONFIG = {json.dumps(public, separators=(',', ':'))};\n")


def home_signup() -> str:
    """Email sign-up in the homepage hero. A plain one-field form when follow-a-topic is on; until then, a link to the
    free weekly digest on the pricing page."""
    if follow_endpoint():
        return follow_form("all", "new", home=True) + f'\n      <script src="{ABS}assets/follow.js" defer></script>'
    return f'<p class="hero-signup"><a class="btn" href="{ABS}pricing/">Get the free weekly email</a></p>'


def build_index():
    """Refresh the generated <head> block in the hand-written index.html."""
    p = os.path.join(SITE, "index.html")
    s = open(p, encoding="utf-8").read()
    block = meta(f"{NAME} — {CFG['tagline'].rstrip('.')}", CFG["description"], "")
    s = re.sub(r"<!-- meta:start -->.*?<!-- meta:end -->", f"<!-- meta:start -->\n  {block}\n  <!-- meta:end -->", s, flags=re.S)
    s = re.sub(r"<!-- footer:start -->.*?<!-- footer:end -->", f"<!-- footer:start -->\n  {footer()}\n  <!-- footer:end -->", s, flags=re.S)
    s = re.sub(r"<!-- signup:start -->.*?<!-- signup:end -->", lambda m: f"<!-- signup:start -->\n      {home_signup()}\n      <!-- signup:end -->", s, flags=re.S)
    with open(p, "w", encoding="utf-8") as f:
        f.write(s)


def main():
    build_meta_files()
    build_index()
    build_pricing()
    build_account()
    build_legal()
    build_about()
    build_topics()
    build_signals()
    build_old_signal_addresses()
    build_follow_pages()
    build_404()
    atom("feed.xml", f"{NAME} — latest", sorted(FEED.get("items", []), key=lambda i: i["published"], reverse=True)[:60])
    print(f"Built pages for {len(FEED.get('items', []))} items at {BASE}")


if __name__ == "__main__":
    main()
