"""Nascent enrichment: quality filters, story merging, archive and the Nascent score.

Called by collect.py after fetching. Standard library only.

State between runs (archive, first-seen dates, AI-summary cache) is read back from the
previously *published* site, so the GitHub workflow never needs write access to the repo.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

NOW = datetime.now(timezone.utc)
ISO = "%Y-%m-%dT%H:%M:%SZ"


def iso_ago(**kw) -> str:
    return (NOW - timedelta(**kw)).strftime(ISO)


# ------------------------------------------------------------------ language
EN = set("the and of to in is for on with that this how why what new are from by as it at be an your you we our "
         "can will has have its into about after over more not but or was were their they".split())
OTHER = set("der die das und ist mit für nicht auf ein eine den dem zu von wie sich auch "
            "le la les des et est pour une dans du au sur pas qui que "
            "el los las y para con una del por se como más "
            "em não uma os com para mais "
            "het een van voor niet met zijn "
            "il di che per non con della sono "
            "och att det som för inte med".split())


def is_english(text: str) -> bool:
    if not text:
        return True
    letters = [c for c in text if c.isalpha()]
    if letters and sum(1 for c in letters if ord(c) > 0x24F) / len(letters) > 0.3:
        return False  # mostly non-Latin script
    words = re.findall(r"[a-zà-ÿ]+", text.lower())
    en = sum(w in EN for w in words)
    other = sum(w in OTHER for w in words)
    return not (other >= 2 and other > en)


# ------------------------------------------------------------------ paywalls
PAYWALL = {
    "Paywall": ["wsj.com", "ft.com", "bloomberg.com", "economist.com", "theinformation.com", "barrons.com",
                "thetimes.co.uk", "telegraph.co.uk", "newscientist.com", "businessinsider.com", "hbr.org",
                "statnews.com/pharmalot", "statnews.com/2", "stratechery.com"],
    "Metered": ["nytimes.com", "washingtonpost.com", "wired.com", "technologyreview.com", "theatlantic.com",
                "newyorker.com", "fortune.com", "spectrum.ieee.org/premium", "science.org/doi"],
}


def paywall(url: str) -> str | None:
    u = re.sub(r"^https?://(www\.)?", "", url.lower())
    for label, hosts in PAYWALL.items():
        if any(u.startswith(h) or ("." + h) in u.split("/", 1)[0] for h in hosts):
            return label
    return None


# ------------------------------------------------------------------ merging duplicate stories
KIND_RANK = {"research": 0, "news": 1, "insight": 2, "solution": 3, "launch": 4, "learn": 5, "discussion": 6}
TSTOP = set("""a an the and or of to in on for with from by at as is are was were be been this that these those it its into over
under via how why what when who new your you we our can will not no than more most about after before up out show hn ask
using use based just now one two make made says said here there all has have had his her their they them get
need needs needed first last next its it's getting gets""".split())


TRACKING = re.compile(r"^(utm_|ref$|ref_|source$|fbclid$|gclid$|mc_cid$|mc_eid$|cmpid$|via$|s$|si$)")


def norm_url(u: str) -> str:
    u = re.sub(r"^https?://(www\.|m\.)?", "", u.strip())
    u = u.split("#", 1)[0]
    if "?" in u:  # keep meaningful query parameters (e.g. YouTube's ?v=), drop tracking ones
        base, q = u.split("?", 1)
        keep = sorted(p for p in q.split("&") if p and not TRACKING.match(p.split("=", 1)[0].lower()))
        u = base + ("?" + "&".join(keep) if keep else "")
    u = u.lower() if "youtube.com" not in u.lower() else u
    u = re.sub(r"(arxiv\.org/(abs|pdf)/[\d.]+)v\d+", r"\1", u)
    return u.replace("arxiv.org/pdf/", "arxiv.org/abs/").rstrip("/")


def title_tokens(t: str) -> frozenset:
    return frozenset(w for w in re.findall(r"[a-z0-9][a-z0-9+\-.]*", t.lower()) if w not in TSTOP and len(w) > 2)


def merge_stories(items: list) -> list:
    """Group the same story across sources (same link, or near-identical headline within 4 days).
    The best original source leads; the rest become `also` with their discussion links."""
    parent = list(range(len(items)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    by_url = {}
    for n, i in enumerate(items):
        for u in filter(None, [i["url"], i.get("alt")]):
            k = norm_url(u)
            if k in by_url:
                union(by_url[k], n)
            else:
                by_url[k] = n
    toks = [title_tokens(i["title"]) for i in items]
    index = defaultdict(list)
    df = Counter(t for ts in toks for t in ts)
    for n, ts in enumerate(toks):
        for t in ts:
            if df[t] <= 40:  # only index reasonably distinctive words
                index[t].append(n)
    for n, ts in enumerate(toks):
        if len(ts) < 4:
            continue
        cands = Counter(m for t in ts if df[t] <= 40 for m in index[t] if m > n)
        for m, shared in cands.items():
            if shared < 4:
                continue
            jac = shared / len(ts | toks[m])
            if jac >= 0.6 and abs(_ts(items[n]) - _ts(items[m])) < 4 * 86400:
                union(n, m)

    groups = defaultdict(list)
    for n in range(len(items)):
        groups[find(n)].append(items[n])
    out = []
    for g in groups.values():
        if len(g) == 1:
            g[0]["coverage"] = 1
            out.append(g[0])
            continue
        g.sort(key=lambda i: (KIND_RANK.get(i["kind"], 9), i["published"]))
        lead = dict(g[0])
        rest = [i for i in g[1:] if i["sourceId"] != lead["sourceId"] or i["url"] != lead["url"]]
        lead["also"] = [{"source": i["source"], "sourceId": i["sourceId"], "kind": i["kind"],
                         "url": i["url"], "comments": i.get("comments")} for i in rest][:8]
        lead["coverage"] = len({i["sourceId"].split("-")[0] for i in g})
        if not lead.get("comments"):
            lead["comments"] = next((i["comments"] for i in rest if i.get("comments")), None)
        lead["topics"] = list(dict.fromkeys(t for i in g for t in i.get("topics", [])))[:4]
        heats = [i.get("heat") for i in g if isinstance(i.get("heat"), (int, float))]
        if heats:
            lead["heat"] = max(heats)
        lead["published"] = min(i["published"] for i in g)
        out.append(lead)
    return out


def _ts(i) -> float:
    try:
        return datetime.strptime(i["published"], ISO).replace(tzinfo=timezone.utc).timestamp()
    except Exception:
        return NOW.timestamp()


# ------------------------------------------------------------------ state from the live site
def fetch_previous(site_url: str, path: str, default):
    if not site_url:
        return default
    try:
        req = urllib.request.Request(f"{site_url.rstrip('/')}/{path}", headers={"User-Agent": "Nascent-Collector/2.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read(60_000_000))
    except Exception:
        return default


def private_archive_path(key: str) -> str:
    return "api/" + hashlib.sha256(("nascent-archive:" + key).encode()).hexdigest()[:32] + "/archive.json"


def compact(i: dict, summary_len: int = 160) -> dict:
    c = {"id": i["id"], "t": i["title"], "u": i["url"], "s": i["source"], "sid": i["sourceId"], "k": i["kind"],
         "p": i["published"], "tp": i.get("topics", []), "sm": (i.get("summary") or "")[:summary_len]}
    if i.get("ai"):
        c["ai"] = i["ai"]
    if i.get("coverage", 1) > 1:
        c["cv"] = i["coverage"]
    if i.get("comments"):
        c["c"] = i["comments"]
    return c


def update_archive(prev: list, items: list, days: int, cap: int, summary_len: int = 160) -> list:
    keep = {a["id"]: a for a in prev if a.get("p", "") >= iso_ago(days=days)}
    for i in items:
        keep[i["id"]] = compact(i, summary_len)
    out = sorted(keep.values(), key=lambda a: a["p"], reverse=True)
    return out[:cap]


# ------------------------------------------------------------------ Nascent score
MAINSTREAM = {"the-verge", "wired-science", "wired-ai", "techcrunch", "ars", "ars-science", "mit-tech-review",
              "new-scientist", "the-register", "the-conversation", "stat-news", "venturebeat-ai"}
STAGE = {"research": "paper", "solution": "code", "launch": "code", "discussion": "talk", "insight": "talk",
         "learn": "talk", "news": "news"}
# Sources whose kind is "launch" (they sit on the Launches tab) but which are newsrooms: a TechCrunch story about a
# company is press coverage, not something a builder shipped. Counting it as "code" let news stories pass as signals.
NEWSROOMS = {"techcrunch"}
EVIDENCE = ("paper", "code", "talk")  # the three independent kinds of source the product promises: research, code, discussion


def stage_of(a: dict) -> str:
    """Which kind of evidence an archived story is: paper, code, talk or news."""
    return "news" if a.get("sid") in NEWSROOMS else STAGE.get(a.get("k"), "news")


# Phrases that are always around, so never a signal.
GENERIC = {
    "language models", "language model", "large language", "machine learning", "deep learning", "open source",
    "artificial intelligence", "neural networks", "neural network", "reinforcement learning", "computer vision",
    "data science", "new study", "study finds", "paper code", "model release", "state art", "real world",
    "case study", "programming language", "programming languages", "foundation model", "foundation models",
    "training data", "quantum computing", "quantum computer", "quantum computers", "health care", "supply chain",
    "solar system", "solar power", "video games", "web browser", "web search", "smart home", "human brain",
    "brain cells", "cancer cells", "stem cells", "breast cancer", "prostate cancer", "pancreatic cancer",
    "monte carlo", "error correction", "dark matter", "fossil fuels", "linux kernel",
    # from main: more phrases that are always around ("researchers" alone is covered by NOT_A_NAME below)
    "code release", "generative ai", "large models", "ai models", "ai model", "ai agents", "ai agent",
}
GENERIC_WORDS = set("""model models data system systems learning paper study research approach method methods results
analysis framework based using toward towards network networks via benchmark dataset agent agents tool tools language
large small new first open source code app apps time world people year years technology tech science scientists
llm llms gpt api apis design ceo cto cfo chief founder boss chair chairman president executive need needs
employees staff workers ship ships shipped shipping launch launches launched
historical history mystery mysteries secret secrets""".split())

# Household names and permanent topics: always in the news, so never an "early" signal on their own.
ESTABLISHED = set("""github gitlab openai anthropic deepmind google alphabet microsoft apple meta facebook amazon aws nvidia
intel amd tesla spacex nasa esa jaxa isro starship starlink chatgpt claude gemini copilot grok xai youtube tiktok
linkedin reddit wikipedia huggingface hugging face samsung huawei tsmc arm qualcomm ibm oracle netflix uber
openai's stackoverflow iphone iphones ipad android windows linux macos ios freebsd wordpress whatsapp instagram
doordash paypal airbnb spotify shopify salesforce crowdstrike cloudflare techcrunch covid covid-19 coronavirus pandemic
genai
neurips icml iclr cvpr siggraph defcon
deepseek mistral perplexity hashicorp mongodb redis nintendo sony boeing stripe figma slack discord
postgresql postgres mysql sqlite kubernetes docker python javascript typescript java golang""".split()) | {
    "elon musk", "sam altman", "jensen huang", "sundar pichai", "satya nadella", "mark zuckerberg", "tim cook",
    "dario amodei", "demis hassabis", "climate change", "global warming", "artificial intelligence", "hugging face",
    "united states", "white house", "silicon valley", "supreme court", "european union", "data centers",
    "data center", "data centres", "data centre", "stock market", "wall street", "social media",
    "electric vehicles", "renewable energy", "nuclear power", "space station", "mars rover", "james webb",
    "webb telescope", "black holes", "black hole", "black friday", "big tech",
    # long-standing fields and everyday topics: real, but never "emerging"
    "linux kernel", "machine learning", "deep learning", "solar system", "national security", "data protection",
    "code review", "github actions", "math problems", "brain cells", "prostate cancer", "breast cancer", "lung cancer",
    "heart disease", "climate crisis", "privacy policy", "open source", "open-source software", "cyber security",
    "cybersecurity", "supply chain", "supply chains", "public health", "mental health", "human rights",
    "solar cells", "solar panels", "wind turbines", "programming language", "programming languages",
    "software engineering", "software development", "computer science", "data science", "web development",
    # live as signals in December 2026: decades-old fields, everyday topics and famous objects, not new ideas
    "operating system", "operating systems", "space telescope", "space telescopes", "human spaceflight",
    "cyber attack", "cyber attacks", "cyberattack", "cyberattacks", "social engineering",
    "elliptic curve", "elliptic curves", "curve cryptography", "orion nebula", "milky way",
}

# ---- words that are never part of the *name* of a technology -------------------------------------------------
# A signal is a noun phrase that names one thing ("speculative decoding", "post-quantum cryptography"). Headlines
# are full of two-word runs that are not names at all: a verb and its object ("look like", "model built", "take
# some"), a headline format ("deep dive", "look back", "preliminary study"), an organisation or a job title
# ("air force", "ceo jensen") or a place ("san francisco"). They repeat across unrelated stories, so they used to
# score like signals. A pair containing any word below is not a candidate. Keep these lists to words that would
# be wrong in *any* technology name; one-off phrases go in scripts/signal_stoplist.txt instead.
_VERBS = """look take make get give go come keep let put say see seem tell think try turn want need help know become
bring find shut raise launch announce release unveil reveal win lose hit cut push pull move buy sell pay plan warn
send boost ship start stop end begin ask feel leave meet happen hold write watch wait spend grow offer
expect claim fail fix break kill hate love add drop join beat miss pick challenge explain introduce discover create
work show like"""
_VERB_FORMS = """took taken made got gotten gave given went gone came kept said saw seen told thought knew known
became brought found won lost built sent began begun left meant met led held wrote written grew grown broke broken
paid sold bought felt goes does did done doing being been am could would should may might must shall means meant leads leading
getting putting letting cutting hitting shutting winning planning stopping dropping shipping"""
_FILLER = """like where which whose whom i me my he she him us if then so because while during between against
without within through across around among per every each other another such own same too very also still even
only ever never always often already yet again away back down off some any many much few several both either
neither less least enough rather quite almost maybe perhaps first
three four five six seven eight nine ten hundred thousand million billion trillion second third next last latest
past today tomorrow yesterday tonight week weeks weekly month months monthly yearly annual day days daily hour hours
minute minutes decade decades century monday tuesday wednesday thursday friday saturday sunday january february
april june july august september october november december
big little huge major minor good better best bad worse worst great easy easier simple simpler true false right
wrong entire main top cheap expensive nice popular famous important possible impossible different similar
various certain recent former ordinary historical surprising amazing incredible serious real old older young"""
# How a headline is framed, not what it is about.
_EDITORIAL = """dive recap roundup review reviews study studies report reports tutorial explained explainer
introduction intro overview update updates interview podcast episode part edition thoughts notes tips tricks ways
reasons thing things questions answers story stories news announcement preview faq ama opinion editorial essay
lessons retrospective postmortem breakthrough preliminary exclusive breaking deals sale started mystery researchers
scientists experts"""
# People, organisations, money and politics: real, often in the news, and not a technology.
_PEOPLE_ORGS = """ceo cto cfo coo founder cofounder chief president senator governor minister mayor professor
force army navy military police pentagon ministry congress senate parliament court government federal national
university college institute inc corp ltd llc company companies startup startups employees
scandal lawsuit sues sued ipo acquisition acquires investors valuation funding stock stocks shares layoffs filing
billionaire sources"""
_PLACES = """san francisco los angeles york london paris berlin tokyo beijing shanghai seoul delhi mumbai bangalore
lagos nairobi dubai singapore sydney toronto boston seattle austin chicago texas california florida washington
america american americans europe european africa african asia asian china chinese india indian russia russian
ukraine ukrainian japan japanese korea korean germany german france french britain british israel israeli iran
iranian taiwan taiwanese canada canadian australia australian brazil brazilian mexico mexican usa"""


def _with_endings(verbs: str) -> set:
    """look -> look, looks, looked, looking. Over-generating a non-word ("goed") is harmless; the two real nouns it
    would catch by accident are taken back out."""
    out = set()
    for v in verbs.split():
        stem = v[:-1] if v.endswith("e") else v
        out |= {v, v + "s", stem + "ed", stem + "ing"}
    return out - {"seed", "working"}


NOT_A_NAME = (_with_endings(_VERBS) | set(_VERB_FORMS.split()) | set(_FILLER.split()) | set(_EDITORIAL.split())
              | set(_PEOPLE_ORGS.split()) | set(_PLACES.split()))
# Words ending in -ly are adverbs ("surprisingly simple", "huang reportedly") apart from these few nouns.
LY_NOUNS = {"assembly", "webassembly", "anomaly", "supply", "family", "monopoly", "poly", "butterfly", "firefly"}
VERSION = re.compile(r"v?\d+(\.\d+)*[a-z]?")  # "v1.0", "2.5", "v2": a version number, not a name


def _stoplist() -> set:
    """scripts/signal_stoplist.txt: exact terms the rules above let through. One per line, # for comments."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "signal_stoplist.txt")
    try:
        with open(path, encoding="utf-8") as f:
            return {" ".join(l.split("#", 1)[0].lower().split()) for l in f} - {""}
    except OSError:
        return set()


STOPLIST = _stoplist()


def name_word(w: str) -> bool:
    """Could this word be part of the name of a technology?"""
    if len(w) <= 2 or w in TSTOP or w in NOT_A_NAME or "'" in w or "’" in w:
        return False
    return not (w.endswith("ly") and len(w) > 4 and w not in LY_NOUNS)


def is_term(term: str) -> bool:
    """True when `term` (one word or two, lower case) could be a signal: the name of one specific, not-yet-household
    thing. Used when terms are pulled out of headlines and again to clear old junk out of the signal history."""
    words = term.split()
    if not words or len(words) > 2 or term in STOPLIST or term in GENERIC or term in ESTABLISHED:
        return False
    if all(w in ESTABLISHED or w in GENERIC_WORDS for w in words):
        return False  # a household name (or two of them, e.g. "spacex starship") isn't an early signal
    if len(words) == 1:
        return len(term) >= 3 and term not in TSTOP and term not in NOT_A_NAME and not VERSION.fullmatch(term)
    return all(name_word(w) for w in words)


BRANDS = {w for w in ESTABLISHED if " " not in w}


def plural_stem(t: str) -> str:
    """"coding agents" -> "coding agent", "agent harnesses" -> "agent harness". Words that end in s, x, z, ch or sh
    take -es; otherwise one trailing s goes, after at least three letters, so "gas" and "bus" stay whole. A final
    double s is not a plural ("harness", "wireless")."""
    if re.search(r"(?:ss|x|z|ch|sh)es$", t):
        return t[:-2]
    return re.sub(r"(?<=[a-z]{2}[a-rt-z])s$", "", t)


def is_generic(t: str) -> bool:
    """Not an early signal: a household name, a product of one ("apple music"), all filler words, or a fragment."""
    words = t.split()
    return (t in ESTABLISHED or any(w in BRANDS for w in words)
            or all(w in GENERIC_WORDS for w in words) or any(w in TSTOP for w in words))


def family(sid: str) -> str:
    return sid.split("-")[0]


# Letters in any alphabet, so "Pokémon" isn't cut into "pok mon"; apostrophes stay inside, so "don't" isn't "don".
WORD = re.compile(r"[^\W\d_](?:[\w+\-.'’]*[^\W_]|\+*)?")
POSSESSIVE = re.compile(r"['’]s$", re.I)
BREAK = re.compile(r"[:;,!?|()\[\]{}\"“”«»…&/]|\s[-–—]+\s|\.\s")  # a pair of words doesn't reach across punctuation


def terms_of(title: str) -> set:
    out = set()
    for part in BREAK.split(title):
        raw = [POSSESSIVE.sub("", w) for w in WORD.findall(part)]
        low = [w.lower() for w in raw]
        for a, b in zip(low, low[1:]):
            if is_term(f"{a} {b}"):
                out.add(f"{a} {b}")
        for w, lw in zip(raw, low):
            # model/product-like names: digits mixed with letters (gpt-5, v4) or CamelCase (DeepSeek); not bare acronyms
            distinctive = (re.search(r"\d", w) and re.search(r"[a-z]", lw) and len(lw) >= 4) or re.search(r"[a-z][A-Z]", w)
            if distinctive and lw not in GENERIC_WORDS and is_term(lw):
                out.add(lw)
    return out


def distinct_stories(docs: list) -> list:
    """One entry per story. The archive is built up over many runs, so the same paper can be in it from arXiv and
    from Hugging Face Papers, and a paper and the forum thread about it share a headline. Those are one piece of
    evidence, not two. Near-identical headlines are grouped; the most original source (research first) stands for
    the group."""
    groups = []
    for a in sorted(docs, key=lambda a: (KIND_RANK.get(a.get("k"), 9), a.get("p", ""), a.get("id", ""))):
        toks = title_tokens(a["t"])
        for g in groups:
            if toks and len(toks & g[0]) / len(toks | g[0]) >= 0.6:
                break
        else:
            groups.append((toks, a))
    return [a for _, a in groups]


def evidence(docs: list) -> dict | None:
    """Does a term have the evidence the product promises: seen in more than one independent kind of source
    (research, code, discussion), not just repeated by one feed or carried by the press?

    Returns the facts the score needs, or None when the term doesn't qualify:
      - at least 3 different stories, from at least 3 different source families
      - in at least 2 of the 3 kinds: paper, code, talk. News coverage doesn't count towards this, and a headline
        repeated across feeds counts once. So one press story plus the threads about it never qualifies.
      - not mostly a news story already (under half of its stories are from newsrooms)"""
    stories = distinct_stories(docs)
    fams = {family(a["sid"]) for a in stories}
    counts = Counter(stage_of(a) for a in stories)
    kinds = {k for k in EVIDENCE if counts[k]}
    if len(stories) < 3 or len(fams) < 3 or len(kinds) < 2:
        return None
    if counts["news"] / len(stories) >= 0.5:
        return None
    return {"stories": stories, "families": fams, "stages": {k for k in (*EVIDENCE, "news") if counts[k]}, "counts": counts}


def nascent_signals(archive: list, first_seen: dict, limit: int = 12):
    """Ideas showing up across papers, code and discussion before mainstream outlets cover them."""
    recent = [a for a in archive if a["p"] >= iso_ago(days=21)]
    n_docs = max(len(recent), 1)
    by_term = defaultdict(list)
    for a in recent:
        for t in terms_of(a["t"]):
            by_term[t].append(a)
    # Rising, not steady: once the archive holds 2+ weeks, a term must have at least 35% of its 30-day mentions in
    # the last 7 days (an even spread would be ~23%). Terms that are always around never qualify.
    span = 0
    if archive:
        oldest = min(a["p"] for a in archive)
        span = (NOW - datetime.strptime(oldest, ISO).replace(tzinfo=timezone.utc)).days
    total30, last7 = Counter(), Counter()
    if span >= 14:
        week = iso_ago(days=7)
        for a in archive:
            for t in terms_of(a["t"]):
                total30[t] += 1
                if a["p"] >= week:
                    last7[t] += 1
    scored = []
    for t, docs in by_term.items():
        if not is_term(t) or is_generic(t):
            continue  # not the name of one thing, or a household name / a product of one ("apple music")
        if span >= 14 and total30[t] and last7[t] / total30[t] < 0.35:
            continue
        if len(docs) / n_docs > 0.03:
            continue
        ev = evidence(docs)
        if not ev:
            continue
        docs, fams, stages = ev["stories"], ev["families"], ev["stages"]
        main = [a for a in docs if a["sid"] in MAINSTREAM]
        main_share = len(main) / len(docs)
        recent3 = sum(a["p"] >= iso_ago(days=3) for a in docs) / len(docs)
        seen = first_seen.get(t) or min(a["p"] for a in docs)
        age_days = (NOW - datetime.strptime(seen, ISO).replace(tzinfo=timezone.utc)).days
        fresh = max(0.0, 1 - age_days / 30)
        score = 100 * (0.35 * min(len(fams), 6) / 6 + 0.25 * len(stages) / 4 + 0.2 * recent3 + 0.2 * fresh)
        score *= 1 - 0.75 * main_share
        if "paper" in stages and "news" not in stages:
            score *= 1.1  # the sweet spot: research and builders are on it, newsrooms aren't yet
        scored.append((min(round(score), 99), t, docs, ev["counts"], fams, main, seen))
    scored.sort(key=lambda x: (-x[0], x[1]))
    picked, used = [], set()
    for sc, t, docs, counts, fams, main, seen in scored:
        ids = frozenset(a["id"] for a in docs)
        words = set(t.split())
        if any(len(ids & u) / len(ids) > 0.6 for u in used) or any(words & set(p["term"].split()) and p["term"] in t for p in picked):
            continue  # same story under a different phrase
        if any(plural_stem(p["term"]) == plural_stem(t) for p in picked):
            continue  # singular and plural of a term already picked ("coding agent", "coding agents")
        used.add(ids)
        docs_sorted = sorted(docs, key=lambda a: a["p"])
        picked.append({
            "term": t, "score": sc, "first_seen": seen,
            "stages": {s: counts[s] for s in ("paper", "code", "talk", "news")},
            "sources": len(fams), "mentions": len(docs), "mainstream": len(main) > 0,
            "topics": signal_topics(docs),
            "items": [{"id": a["id"], "t": a["t"], "u": a["u"], "s": a["s"], "k": a["k"], "p": a["p"]} for a in docs_sorted[-6:]][::-1],
        })
        if len(picked) >= limit:
            break
    return picked


def signal_topics(docs: list) -> list:
    """Up to two site topics (ai, quantum, ...) that at least a third of a signal's stories are tagged with.
    Lets people who follow a topic by email hear about its signals (scripts/rising.py)."""
    counts = Counter(t for a in docs for t in a.get("tp", []))
    return [t for t, c in counts.most_common(2) if c * 3 >= len(docs)]


def update_first_seen(first_seen: dict, archive: list) -> dict:
    """Remember when each recurring term first appeared, so 'new' ideas can be told from old ones."""
    counts, earliest = Counter(), {}
    for a in archive:
        for t in terms_of(a["t"]):
            counts[t] += 1
            if t not in earliest or a["p"] < earliest[t]:
                earliest[t] = a["p"]
    fs = {t: d for t, d in first_seen.items() if d >= iso_ago(days=60)}
    for t, c in counts.items():
        if c >= 2 and (t not in fs or earliest[t] < fs[t]):
            fs[t] = earliest[t]
    return fs


def slugify(term: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", term.lower()).strip("-")
    return s[:60] or "signal"


def update_signal_history(prev: list, signals: list, keep_days: int = 180) -> list:
    """Every term that has ever been a Nascent signal, so each one keeps a permanent page (signals/<slug>/)
    after it drops off the live panel. Stored publicly at data/signals.json."""
    today = NOW.strftime("%Y-%m-%d")
    hist = {h["slug"]: h for h in prev if isinstance(h, dict) and h.get("slug")}
    for s in signals:
        slug = slugify(s["term"])
        # first_news: how many news stories mentioned the term on the day we first flagged it. social.py uses it to
        # say "spotted early" only when that was none.
        h = hist.get(slug) or {"slug": slug, "term": s["term"], "first_flagged": today, "peak": 0, "history": [], "items": [],
                               "first_news": (s.get("stages") or {}).get("news", 0)}
        h.update({
            "term": s["term"], "last_flagged": today, "score": s["score"], "first_seen": s.get("first_seen"),
            "stages": s.get("stages", {}), "sources": s.get("sources", 0), "mentions": s.get("mentions", 0),
            "mainstream": s.get("mainstream", False), "topics": s.get("topics", h.get("topics", [])),
        })
        h["peak"] = max(h.get("peak", 0), s["score"])
        days = dict(h.get("history", []))
        days[today] = max(days.get(today, 0), s["score"])
        h["history"] = sorted(days.items())[-90:]
        seen, merged = set(), []
        for it in list(s.get("items", [])) + h.get("items", []):
            if it.get("id") and it["id"] not in seen:
                seen.add(it["id"])
                merged.append(it)
        h["items"] = sorted(merged, key=lambda x: x.get("p", ""), reverse=True)[:12]
        hist[slug] = h
    cutoff = (NOW - timedelta(days=keep_days)).strftime("%Y-%m-%d")
    # Terms flagged under older, looser rules ("look like", "air force", "apple music") lose their page on the next publish.
    out = [h for h in hist.values()
           if h.get("last_flagged", "") >= cutoff and is_term(h.get("term", "")) and not is_generic(h.get("term", ""))]
    out.sort(key=lambda h: (h.get("last_flagged", ""), h.get("score", 0)), reverse=True)
    # one page per idea: "coding agent" and "coding agents" are the same signal; keep the most recent
    kept, stems = [], set()
    for h in out:
        stem = plural_stem(h.get("term", "").lower())
        if stem in stems:
            continue
        stems.add(stem)
        kept.append(h)
    return kept
