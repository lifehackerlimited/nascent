#!/usr/bin/env python3
"""How Nascent's social posts did this week. Reads only; it never posts, likes, follows or replies. Standard library only.

Counts the last 7 days against the 7 before on Bluesky, Mastodon and Threads, then which hashtags and which kind of
post (with or without a question) got a response over the last 28 days, which replies nobody has answered, and which
posts a platform didn't take (scripts/social.py keeps those in data/state.json).

It runs on every publish because scheduled jobs on this repository are unreliable, so the note is always current:
  - the "Summary" of the latest "Collect & publish" run on GitHub shows it in full;
  - site/data/social.json has the same counts for other tools to read. It is public, so for replies it links to
    our own post and never names or quotes the people who replied.

Bluesky and Mastodon are read through their public APIs, with no key. Threads needs THREADS_ACCESS_TOKEN; its likes and
views also need the token to have the threads_manage_insights permission, and are shown as "not available" without it.

Run by hand: python scripts/social_report.py   prints the note and writes nothing else.
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from social import BASE, CFG, DATA, ENV, LATER_TRIES, THREADS_API, http, load  # noqa: E402
from social_text import TAGS  # noqa: E402

NOW = datetime.now(timezone.utc)
BSKY = "https://public.api.bsky.app/xrpc"
WEEK, MONTH, REPLY_DAYS = timedelta(days=7), timedelta(days=28), 14
COUNTS = ("likes", "reposts", "replies")


def when(iso: str) -> datetime:
    return datetime.fromisoformat(re.sub(r"\.\d+", "", iso).replace("Z", "+00:00").replace("+0000", "+00:00"))


def get(url: str, headers=None):
    status, body = http("GET", url, headers)
    if status != 200 or not isinstance(body, (dict, list)):
        raise RuntimeError(f"answered {status}")
    return body


def asks(text: str) -> bool:
    """Does the post put a question to readers? (A "?" ending a line, so one inside a link doesn't count.)"""
    return any(line.rstrip().endswith("?") for line in text.split("\n"))


# ------------------------------------------------------------------ reading each platform
# Each returns {"followers", "posts": [{"at", "url", "first", "tags", "question", likes, reposts, replies}],
#  "waiting": [{"url", "first", "replies"}]}, the posts of ours with replies we haven't answered.
def bluesky(handle: str) -> dict:
    who = urllib.parse.quote(handle)
    me = get(f"{BSKY}/app.bsky.actor.getProfile?actor={who}")
    posts, waiting = [], []
    for row in get(f"{BSKY}/app.bsky.feed.getAuthorFeed?actor={who}&limit=60&filter=posts_no_replies").get("feed", []):
        p = row["post"]
        if row.get("reason") or p["author"]["did"] != me["did"]:  # something we reposted
            continue
        rec = p["record"]
        tags = [f["tag"] for x in rec.get("facets") or [] for f in x.get("features", []) if f.get("tag")]
        post = {"at": when(rec["createdAt"]), "url": f"https://bsky.app/profile/{handle}/post/{p['uri'].rsplit('/', 1)[-1]}",
                "first": rec["text"].split("\n")[0], "tags": tags,
                "question": asks(rec["text"]), "likes": p.get("likeCount", 0),
                "reposts": p.get("repostCount", 0) + p.get("quoteCount", 0), "replies": p.get("replyCount", 0)}
        posts.append(post)
        if post["replies"] and NOW - post["at"] < timedelta(days=REPLY_DAYS):
            thread = get(f"{BSKY}/app.bsky.feed.getPostThread?depth=2&uri={urllib.parse.quote(p['uri'])}").get("thread") or {}
            who_wrote = lambda r: ((r.get("post") or {}).get("author") or {}).get("did")
            open_ = [r for r in thread.get("replies") or [] if who_wrote(r) not in (None, me["did"])
                     and not any(who_wrote(a) == me["did"] for a in r.get("replies") or [])]
            if open_:
                waiting.append({"url": post["url"], "first": post["first"], "replies": len(open_)})
    return {"followers": me.get("followersCount", 0), "posts": posts, "waiting": waiting}


def mastodon(profile: str) -> dict:
    m = re.fullmatch(r"(https://[^/]+)/@([^/@]+)/?", profile)
    if not m:
        raise RuntimeError("config.json has no usable Mastodon address")
    api = m[1] + "/api/v1"
    me = get(f"{api}/accounts/lookup?acct={urllib.parse.quote(m[2])}")
    posts, waiting = [], []
    for s in get(f"{api}/accounts/{me['id']}/statuses?limit=40&exclude_replies=true&exclude_reblogs=true"):
        text = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"</p>|<br\s*/?>", "\n", s.get("content") or "")))
        post = {"at": when(s["created_at"]), "url": s.get("url") or "", "first": text.strip().split("\n")[0],
                "tags": [t["name"] for t in s.get("tags") or []], "question": asks(text), "likes": s.get("favourites_count", 0),
                "reposts": s.get("reblogs_count", 0) + s.get("quotes_count", 0), "replies": s.get("replies_count", 0)}
        posts.append(post)
        if post["replies"] and NOW - post["at"] < timedelta(days=REPLY_DAYS):
            below = get(f"{api}/statuses/{s['id']}/context").get("descendants") or []
            ours = {d.get("in_reply_to_id") for d in below if d["account"]["id"] == me["id"]}
            open_ = [d for d in below if d.get("in_reply_to_id") == s["id"] and d["account"]["id"] != me["id"] and d["id"] not in ours]
            if open_:
                waiting.append({"url": post["url"], "first": post["first"], "replies": len(open_)})
    return {"followers": me.get("followers_count", 0), "posts": posts, "waiting": waiting}


def threads(token: str) -> dict:
    ask = lambda path, **q: get(f"{THREADS_API}/{path}?" + urllib.parse.urlencode(dict(q, access_token=token)))
    posts, counted = [], True
    for t in ask("me/threads", fields="id,text,timestamp,permalink,topic_tag", limit=40).get("data", []):
        text = t.get("text") or ""
        post = {"at": when(t["timestamp"]), "url": t.get("permalink") or "", "first": text.split("\n")[0],
                "tags": [t["topic_tag"]] if t.get("topic_tag") else [], "question": asks(text)}
        if counted and NOW - post["at"] < MONTH:
            try:
                rows = ask(f"{t['id']}/insights", metric="views,likes,replies,reposts,quotes").get("data", [])
                n = {r["name"]: (r.get("values") or [{}])[0].get("value", 0) for r in rows}
                post.update(views=n.get("views", 0), likes=n.get("likes", 0), replies=n.get("replies", 0),
                            reposts=n.get("reposts", 0) + n.get("quotes", 0))
            except Exception:  # the token can't read insights: say so once instead of asking for every post
                counted = False
        posts.append(post)
    return {"followers": None, "posts": posts, "waiting": [], "counted": counted}


# ------------------------------------------------------------------ adding it up
def responses(p: dict) -> int:
    return sum(p.get(k) or 0 for k in COUNTS)


def total(posts: list) -> dict:
    counted = [p for p in posts if "likes" in p]
    out = {"posts": len(posts)}
    for k in COUNTS:
        out[k] = sum(p[k] for p in counted) if counted or not posts else None
    return out


def average(posts: list) -> float | None:
    counted = [p for p in posts if "likes" in p]
    return round(sum(map(responses, counted)) / len(counted), 1) if counted else None


def trying(state: dict) -> list:
    """The platforms that haven't taken today's post yet and will be sent it again at a later refresh."""
    social, today = state.get("social") or {}, NOW.strftime("%Y-%m-%d")
    if social.get("last_date") != today:  # nobody took it, so the next refresh starts over
        return sorted((social.get("missed") or {}).get(today) or {})
    retry = social.get("retry") or {}
    return sorted(retry["to"]) if retry.get("date") == today and retry["tries"] < LATER_TRIES else []


def missed(state: dict) -> list:
    """This week's posts that a platform never took. They go out from midday, so that is when a missed one counts from."""
    days, still = (state.get("social") or {}).get("missed") or {}, trying(state)
    return [{"platform": name, "date": day, "why": why} for day in sorted(days) if NOW - when(f"{day}T12:00:00Z") < WEEK
            for name, why in sorted(days[day].items()) if not (day == NOW.strftime("%Y-%m-%d") and name in still)]


def summarise(platforms: dict, state=None) -> dict:
    """{"Bluesky": bluesky(...), ...} -> the numbers in the note. A platform that couldn't be read is a string."""
    out = {"generated": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "week_to": NOW.strftime("%Y-%m-%d"), "platforms": {}, "waiting": [],
           "missed": missed(state or {}), "trying": trying(state or {})}
    month, tags = [], {}
    spelling = {t.lower(): t for t in TAGS}  # Mastodon hands tags back in lower case
    for name, d in platforms.items():
        if isinstance(d, str):
            out["platforms"][name] = {"error": d}
            continue
        week = [p for p in d["posts"] if NOW - p["at"] < WEEK]
        before = [p for p in d["posts"] if WEEK <= NOW - p["at"] < 2 * WEEK]
        out["platforms"][name] = {"followers": d["followers"], "week": total(week), "week_before": total(before)}
        out["waiting"] += d["waiting"]
        recent = [dict(p, platform=name) for p in d["posts"] if NOW - p["at"] < MONTH and "likes" in p]
        month += recent
        for p in recent:
            for t in {t.lower(): t for t in p["tags"]}.values():
                tags.setdefault(t.lower(), (spelling.get(t.lower(), t), []))[1].append(p)
    best = max((p for p in month if NOW - p["at"] < WEEK), key=responses, default=None)
    if best and responses(best):
        out["best"] = {"platform": best["platform"], "post": best["first"][:140], "url": best["url"], "responses": responses(best)}
    out["tags"] = sorted(({"tag": t, "posts": len(ps), "average": average(ps)} for t, ps in tags.values()),
                         key=lambda r: (-r["average"], -r["posts"], r["tag"].lower()))
    out["questions"] = {"with": average([p for p in month if p["question"]]), "without": average([p for p in month if not p["question"]])}
    return out


def note(r: dict) -> str:
    """The results as Markdown."""
    show = lambda v: "not available" if v is None else str(v)
    safe = lambda t: re.sub(r"[\[\]<>|`]", " ", t)
    lines = [f"## Nascent social posts, week to {datetime.fromisoformat(r['week_to']).strftime('%-d %b %Y')}", "",
             "| | Followers | Posts | Likes | Reposts | Replies | Likes, reposts and replies the week before |", "|---|---|---|---|---|---|---|"]
    for name, p in r["platforms"].items():
        if "error" in p:
            lines.append(f"| {name} | could not be read: {p['error']} | | | | | |")
            continue
        w, b = p["week"], p["week_before"]
        prev = None if b["likes"] is None else sum(b[k] for k in COUNTS)
        lines.append(f"| {name} | {show(p['followers'])} | {w['posts']} | " + " | ".join(show(w[k]) for k in COUNTS) + f" | {show(prev)} |")
    if r["trying"]:
        lines += ["", f"**Still trying today:** {', '.join(r['trying'])}"]
    if r["missed"]:
        lines += ["", f"**Didn't go out this week ({len(r['missed'])}):**", ""]
        lines += [f"- {m['platform']}, {m['date']}: {m['why']}" for m in r["missed"]]
    if r.get("best"):
        b = r["best"]
        lines += ["", f"**Best post:** [{safe(b['post'])}]({b['url']}) on {b['platform']}, {b['responses']} responses."]
    if r["waiting"]:
        lines += ["", f"**Replies waiting for an answer ({sum(w['replies'] for w in r['waiting'])}):**", ""]
        lines += [f"- {w['replies']} on [{safe(w['first'][:100])}]({w['url']})" for w in r["waiting"]]
    if r["tags"]:
        lines += ["", "**Hashtags, last 28 days** (one or two posts prove nothing; look at tags with five or more)", "",
                  "| Hashtag | Posts | Responses per post |", "|---|---|---|"]
        lines += [f"| {t['tag']} | {t['posts']} | {t['average']} |" for t in r["tags"][:15]]
    q = r["questions"]
    if q["with"] is not None and q["without"] is not None:
        lines += ["", f"**Posts that ask a question:** {q['with']} responses each, against {q['without']} for the rest."]
    return "\n".join(lines) + "\n"


def read_all() -> dict:
    jobs = {"Bluesky": lambda: bluesky(CFG.get("bluesky") or urllib.parse.urlparse(BASE).hostname),
            "Mastodon": lambda: mastodon(CFG.get("mastodon") or "")}
    if ENV("THREADS_ACCESS_TOKEN"):
        jobs["Threads"] = lambda: threads(ENV("THREADS_ACCESS_TOKEN"))
    out = {}
    for name, job in jobs.items():
        try:
            out[name] = job()
        except Exception as e:  # one platform being down leaves the others in the note
            out[name] = str(e)[:80] if type(e) is RuntimeError else type(e).__name__
    return out


def main():
    r = summarise(read_all(), load("state.json", {}))
    text = note(r)
    print(text)
    if ENV("GITHUB_STEP_SUMMARY"):  # on GitHub
        with open(ENV("GITHUB_STEP_SUMMARY"), "a", encoding="utf-8") as f:
            f.write(text)
        with open(os.path.join(DATA, "social.json"), "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main()
