# Nascent

**Technology, at the moment it's born.** Catch it before it hits the mainstream at [nascent.today](https://nascent.today). A free, open-source media outlet for the frontier: the latest **research, news, analysis, open-source solutions, launches, learning material and community discussion** on emerging technology, collected from over 100 public sources every few hours and presented in one calm, fast feed.

Built on **MCT (Media Collection Tool)**. No server, no database and no ads. Google Analytics (via Tag Manager) loads only after a visitor accepts the cookie banner. It runs entirely on **GitHub Actions + GitHub Pages**, for free.

```
 ┌──────────────── GitHub (free) ────────────────┐
 │  Actions (cron, hourly)                       │
 │   └─ scripts/collect.py ──► site/data/*.json  │
 │  Pages (static CDN)  index.html + feed.json ──┼──► readers' browsers
 └─────────────────────────────────────┼─────────┘
                                       └────────────► Freya (pulls, read-only)
```

## Sources

All defined in [`scripts/sources.json`](scripts/sources.json), grouped by content type. Add one line to add a source.

| Tab | What | Sources |
|---|---|---|
| **Research** | Papers & preprints | arXiv (AI/ML, vision, quantum, robotics, security, emerging tech & hardware, materials, space, quant-bio, computers & society), Hugging Face Daily Papers, OpenAlex scholarly search (AI, quantum, energy, biotech, robotics, semiconductors), bioRxiv, medRxiv, Nature, Nature Machine Intelligence / Electronics / Energy, PLOS ONE |
| **News** | Outlets, universities, agencies | MIT Technology Review, IEEE Spectrum, Ars Technica, WIRED, New Scientist, Quanta, Science News, Singularity Hub, TechXplore, ScienceDaily, The Conversation, The Register, The Verge · Rest of World, TechCabal (Africa), Sifted (Europe) · MIT, Harvard, Berkeley, Caltech, NIST, NASA, ESA · SpaceNews, The Quantum Insider, The Robot Report, Semiconductor Engineering, Canary Media, CleanTechnica, STAT, GEN, BleepingComputer, The Hacker News, Krebs |
| **Insights** | Newsletters & lab blogs | Substack: Import AI, Interconnects, One Useful Thing, Latent Space, Ahead of AI, AI as Normal Technology, Marcus on AI, Exponential View, Pragmatic Engineer, SemiAnalysis, Construction Physics, Not Boring · Chips and Cheese, Stratechery, Simon Willison · OpenAI, Google DeepMind, Google Research, Microsoft Research, Hugging Face, NVIDIA, BAIR, AWS ML |
| **Solutions** | Things you can use | GitHub rising repos (all + AI), Hugging Face trending models, DEV Community, Hackaday, r/selfhosted, r/opensource |
| **Launches** | New products | Product Hunt, Show HN, TechCrunch |
| **Learn** | Explainers & courses | YouTube: Two Minute Papers, 3Blue1Brown, Computerphile, Fireship, Veritasium, Scott Manley, Real Engineering, MIT OpenCourseWare, Stanford Online, freeCodeCamp · freeCodeCamp News, Class Central, EdSurge, Hechinger Report, Lil'Log, fast.ai, Towards Data Science, Patterns by Anriku (Google Cloud engineering, 3 at most) |
| **Discussions** | Communities | Hacker News, Lobsters, Slashdot, Tildes (~tech, ~science, ~comp), Mastodon trending links (mastodon.social, Fosstodon, Hachyderm, Infosec.Exchange, mstdn.science), Bluesky feeds (Science, Tech, Machine Learning, Quantum, SciGuy Space, #cybersecurity), Reddit (r/MachineLearning, LocalLLaMA, singularity, Futurology, QuantumComputing, space, robotics, biotech, energy, netsec, hardware, programming, EverythingScience, edtech) |

Source types: `rss` (any RSS/Atom feed, including any Substack's `/feed`), `arxiv`, `openalex`, `biorxiv`, `youtube`, `reddit`, `hn`, `lobsters`, `hf_papers`, `hf_models`, `github`, `devto`, `producthunt`, `mastodon`, `bluesky`. General-interest sources use `require_topic` so only emerging-tech items get through. Every item is auto-tagged into topics (AI, Quantum, Space, Bio & Health, Energy & Climate, Robotics, Security, Chips & Hardware, Software, Materials & Physics, Education).

**Why not Google Scholar?** It has no API and its terms forbid automated scraping (it also blocks it). Nascent uses **OpenAlex** instead: an open index of 250M+ scholarly works covering the same journals, conferences and repositories, plus arXiv, bioRxiv and medRxiv for preprints.

### Keys and settings

Secrets go in **Settings → Secrets and variables → Actions → Secrets**. They're only used by the GitHub jobs and never reach the website. Everything works without them; each one switches a feature on.

| Secret | Switches on |
|---|---|
| `ANTHROPIC_API_KEY` | AI "why it matters" lines and the daily brief (`scripts/summarize.py`, Claude Opus 5.5 by default; set the variable `NASCENT_AI_MODEL` to change model) |
| `STRIPE_KEY` | Email digests and Team API feeds. Use a Stripe **restricted key** with *read* access to Customers, Subscriptions, Checkout Sessions and Prices only |
| `RESEND_API_KEY` + variable `DIGEST_FROM` | Sending digests (e.g. `Nascent <signals@nascent.today>`; the domain `nascent.today` must be verified in Resend) |
| `ARCHIVE_KEY` | The private archive (about 10 weeks) for Team plans. Any long random string: `openssl rand -hex 32 \| gh secret set ARCHIVE_KEY` |
| `OPENALEX_API_KEY` | Reliable scholarly search (anonymous OpenAlex search is often throttled) |
| `PRODUCTHUNT_TOKEN` | Product Hunt votes and topics (otherwise the public RSS feed) |
| `FOLLOW_EXPORT_KEY` + variable `WEEKLY_FOLLOWERS` | Adds people who follow a topic to the free weekly email (see [Follow a topic by email](#follow-a-topic-by-email)). Off until `WEEKLY_FOLLOWERS` is `dry-run` or `send` |
| `BLUESKY_HANDLE`, `BLUESKY_APP_PASSWORD` | Daily auto-post of the top signal to Bluesky (use an app password) |
| `MASTODON_TOKEN` | Daily auto-post of the top signal to Mastodon (access token with `read:accounts`, `read:statuses` and `write:statuses`; set the variable `MASTODON_INSTANCE` if the account isn't on mastodon.social) |
| `THREADS_ACCESS_TOKEN`, `THREADS_SECRET_WRITER` | Daily auto-post of the top signal to Threads, and the key that lets the token renew itself. See [Threads setup](#threads-setup) |
| `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USERNAME` | The 16 Reddit communities. Reddit currently isn't issuing new keys to most accounts |

Public settings (name, site address, company details, prices, Stripe payment links, Google Tag Manager ID, optional cookieless GoatCounter analytics) live in [`config.json`](config.json).

## How it fits together

```
collect.py   fetch over 100 sources → language filter, paywall badges, merge duplicates,
             archive (30 days public, about 10 weeks private for Team), Nascent signals
summarize.py optional Claude check of new signals, "why it matters" lines + daily brief (cached; asked once each)
digest.py    team-api: private Team feeds · daily: paid email digests (subscribers read from Stripe),
             and on Mondays it calls rising.py
rising.py    the one free weekly email: what rose this week + top stories, for free digest subscribers
             and (when switched on) people who follow a topic, one email each
worker/      follow-a-topic endpoint: double opt-in list on Cloudflare Workers + D1 (not deployed by CI)
build.py     pricing, account, legal, topic pages, Atom feeds, sitemap, PWA manifest
```

State between runs (archive, AI summaries, first-seen dates) is read back from the published site, so the workflow never needs write access to the repository.

**Plans** (`/pricing/`): Free (weekly digest) · Pro £6/month or £60/year · Student £3/month · Team £29/month, each with a 30-day free trial. Checkout, billing and the customer portal are Stripe-hosted; Stripe is the subscriber list, so there's no database.

## Deploy (≈5 minutes)

1. Create a new **public** GitHub repository (e.g. `nascent`) and push this folder to `main`.
2. Repo **Settings → Pages → Build and deployment → Source: GitHub Actions**.
3. **Actions** tab → *Collect & publish* → **Run workflow**, with **first run** ticked this once. (Every other run needs the history on the live site and stops if it can't read it.)
4. Your portal is live at `https://<your-username>.github.io/nascent/` and refreshes itself every hour or so.

Optional: add a custom domain in Settings → Pages (GitHub provides free HTTPS).

## Run locally

```bash
python3 scripts/collect.py          # refresh site/data/ (~1 min)
python3 scripts/collect.py arxiv-ai nasa   # test specific sources
python3 -m http.server -d site 8000 # open http://localhost:8000
```

## Connecting your own tools or AI assistant (e.g. Freya)

The portal never talks to Freya, and Freya's server is never exposed. Freya **pulls** the public files instead:

- `https://nascent.today/data/feed.json` — structured feed (schema below)
- `https://nascent.today/data/latest.md` — Markdown digest grouped by topic, ideal for RAG / summarisation

Each card also has **Copy summary**, which copies the title, source, link and summary for pasting into notes, chat or an AI assistant.

```jsonc
{
  "generated": "2026-11-22T12:17:00Z",
  "topics":   { "ai": "AI & ML", ... },
  "trending": [{ "term": "world models", "count": 6 }],
  "sources":  [{ "id": "arxiv-ai", "ok": true, "count": 30, ... }],
  "items": [{
    "id": "3f2a…", "title": "…", "url": "https://…", "source": "arXiv · AI & ML",
    "kind": "research|news|solution|launch|discussion", "summary": "…",
    "published": "2026-11-22T09:00:00Z", "score": 412, "heat": 97,
    "comments": "https://…", "alt": "https://arxiv.org/abs/…",
    "authors": ["…"], "tags": ["…"], "topics": ["ai", "robotics"]
  }]
}
```

Minimal Freya ingestion (Python):

```python
import json, urllib.request
feed = json.load(urllib.request.urlopen("https://nascent.today/data/feed.json", timeout=20))
docs = [f"{i['title']}\n{i['summary']}\n{i['url']}" for i in feed["items"]]
# → embed / index `docs` in Freya's vector store on your own schedule
```

## Security model

- **No attack surface you own.** Static files on GitHub's CDN; nothing to log into, no API, no database. The one exception is optional: if you switch on [Follow a topic by email](#follow-a-topic-by-email), a small Cloudflare Worker holds the list of followers' email addresses.
- **Strict Content-Security-Policy**: only same-origin scripts, styles and data, plus Google Tag Manager/Analytics hosts when `analytics.gtm` is set. No inline script. Nothing is requested from Google until the visitor accepts the cookie banner (`site/assets/consent.js`).
- **Untrusted content is never rendered as HTML.** The collector strips markup to plain text; the front end uses `textContent` only, and allows only `http(s)` links, opened with `noopener noreferrer nofollow`.
- **Hardened collector**: https-only sources, per-host rate limits (honours arXiv's 3-second rule), 20 s timeouts, 5 MB response cap, XML DTD/entity rejection, per-source failure isolation, and it refuses to publish an empty feed.
- **Least-privilege CI**: the build job is read-only; only the deploy job can write to Pages. Dependabot keeps Actions up to date (you can additionally pin them to commit SHAs).
- **Privacy**: saved items and theme live in `localStorage` in the reader's browser only.

## Licence

MIT. Nascent is built on MCT (Media Collection Tool). Articles remain the property of their publishers; MCT shows titles, short excerpts and links back to the original.

## Signal pages and social posts

Every term that becomes a Nascent signal gets a permanent page at `/signals/<slug>/` (listed at `/signals/` and in the sitemap). The history is kept in `data/signals.json` for 180 days, an address that has been published always keeps working (it redirects, or says the term is no longer a signal: `aliases` in `data/signals.json`, and `data/retired.json`), and Claude writes a one-sentence explainer for each new signal.

**What counts as a signal** (`scripts/enrich.py`). A term from a headline becomes a signal only when it:

- reads as the name of one thing. Pairs built on verbs and filler ("look like", "model built"), headline formats ("deep dive"), people, organisations and places ("air force", "san francisco"), household names and long-standing fields ("machine learning", "public health") are never candidates;
- appears in at least three different stories from three source families, in at least two of the three kinds of source: research, code and discussion. News coverage doesn't count towards that, the same headline from several feeds counts once, and TechCrunch counts as news;
- is not already mostly a news story, and is rising rather than always around: its share of mentions from the last 7 days is at least 1.3 times the share for all stories;
- passes the AI check. Claude is shown the headlines and asked whether the term names something specific and new (`scripts/summarize.py`). Each term is asked about once, and the answers are kept in `data/state.json` under `verdicts`. While the API is down only terms already approved are shown; with no API key the check is skipped.

For anything that still gets through, add the exact term to [`scripts/signal_stoplist.txt`](scripts/signal_stoplist.txt). It is skipped from the next publish, and its signal page is replaced by a short note. If the AI check turns down a good one, add it to [`scripts/signal_allowlist.txt`](scripts/signal_allowlist.txt) and its page comes back with its history. The tests in `tests/test_signals.py` hold the real junk terms that prompted these rules.

`scripts/social.py` posts once a day (first refresh after 12:00 UTC, change with the `SOCIAL_POST_HOUR` variable) to whichever of Bluesky, Mastodon and Threads has secrets set. It posts one thing a day, the first of these that applies:

1. **Spotted early.** A signal that was flagged when none of the tracked news outlets had mentioned it, at least 5 days ago, and that at least 3 news stories mention now. Once per signal. `enrich.py` records the news count on the day a signal is first flagged (`first_news` in `data/signals.json`); only signals with a recorded 0 qualify, so signals flagged before 16 December 2026 never do.
2. **Weekly top 5**, on Fridays (change the day with the `SOCIAL_WEEKLY_DAY` variable, 0 = Monday; `off` for never): the week's strongest risers, ranked the same way as the Monday email, linking to the signals page. Skipped if fewer than three signals rose.
3. **The daily signal.** The strongest signal that mainstream outlets haven't picked up and that hasn't been posted in 14 days, linking to its signal page. A signal found in the same run has no page on the site yet, so the post goes to the next strongest one that has, or waits for the next refresh (until 20:00 UTC).
4. The day's top story with an AI summary, if there is no fresh signal.

Links carry UTM tags (`utm_campaign` is `early`, `weekly` or `daily`). To post straight away, run the *Publish* workflow manually and tick **Post today's signal now**.

Each platform runs on its own: if one fails (bad token, API down), the error goes in the build log and the others still post, and the site still publishes. The platform that failed is sent the same post again at up to six later refreshes that day. Threads sometimes refuses a post it accepts later, so there each go also waits 30 seconds before publishing, as Meta asks, and makes one fresh try without the separate link preview (its reason for refusing is in the build log). Nothing is posted twice: `data/state.json` remembers what went out, and each poster also checks the account's last 10 posts first (for the link, or for the headline of a weekly, spotted-early or story post) and waits for the next refresh if it can't read them. Text that is too long loses the source line first, then the third hashtag, then the question, then the end of the description.

**What a post says** (`scripts/social_text.py`). For the daily signal, Claude writes the opening line, one line on why it matters and, every other day, a question for readers. Its answer is only used if it passes a set of checks: length, the signal is named, no links, tags or emojis, and no figure that isn't in the source headlines. Otherwise, or without `ANTHROPIC_API_KEY`, the standard wording goes out ("Early signal: …" and the description from the signal's page).

**Hashtags.** Up to two broad ones that people follow (the list is `TAGS` in `scripts/social_text.py`) and then the signal's own name. Bluesky and Mastodon show them as links. Threads allows one topic per post, so it gets the broad subject, e.g. *Cybersecurity*.

**Pictures** (`scripts/cards.py`). Each current signal gets a picture with its name, score and where it was spotted, and the signals page gets one of the week's top risers. They are the link previews of those pages, and Bluesky posts carry them too. They are made by the Chrome on GitHub's runners; if that fails, `site/assets/og.png` is used.

**Results** (`scripts/social_report.py`). The Summary of every *Collect & publish* run shows how the last week's posts did, which hashtags got a response, which replies nobody has answered, and which posts a platform never took. The same numbers are in `data/social.json`. Likes and views on Threads need the `threads_manage_insights` permission on the token; without it they show as "not available".

### Threads setup

Uses Meta's official Threads API. The app stays in development mode, which is fine: it only ever posts for its own tester, the Nascent account, so it doesn't need Meta's app review.

1. **Threads account.** Make sure Nascent's Threads profile exists (it hangs off an Instagram account) and is **public**. Meta only extends a token's 90-day permission grant on refresh for public profiles.
2. **Create the app.** At [developers.facebook.com/apps](https://developers.facebook.com/apps) choose **Create app**, name it e.g. *Nascent poster*, and pick the use case **Access the Threads API**. No business portfolio is needed.
3. **Permissions.** Under **Use cases → Access the Threads API → Customize → Permissions**, add `threads_content_publish` (`threads_basic` is already there). If **Settings** asks for callback URLs (redirect, uninstall, delete), put `https://nascent.today/` in all three.
4. **Make the Nascent account a tester.** Under **App roles → Roles → Add people**, choose **Threads Tester** and enter Nascent's Threads username. Then, signed in to Threads as Nascent, accept the invite at **threads.com → Settings → Account → Website permissions → Invites**.
5. **Get a long-lived token.** Under **Use cases → Access the Threads API → Settings → User Token Generator**, click **Generate access token** next to the Nascent tester and approve. That gives a 60-day token. *(If you got a token another way, for example the OAuth login link, it's a 1-hour token. Exchange it for a 60-day one with your **Threads app secret** from **App settings → Basic**:*
   `curl -s "https://graph.threads.com/access_token?grant_type=th_exchange_token&client_secret=APP_SECRET&access_token=SHORT_TOKEN"`*.)*
   Check it points at the right account (this only reads, it doesn't post):
   ```bash
   read -rs T && curl -s "https://graph.threads.com/v1.0/me?fields=id,username&access_token=$T"; unset T
   ```
6. **Save it as a secret.** `gh secret set THREADS_ACCESS_TOKEN --repo lifehackerlimited/nascent`, then paste the token when it asks. It never goes in a file.
7. **Let it renew itself.** Tokens last 60 days. `.github/workflows/threads-token.yml` refreshes it on the 1st and 15th of each month and saves the new one over the secret. GitHub's built-in token can't write secrets, so make a [fine-grained personal access token](https://github.com/settings/personal-access-tokens/new) with access to **only** `lifehackerlimited/nascent`, permission **Secrets: Read and write** and nothing else, with the longest expiry allowed. Then run `gh secret set THREADS_SECRET_WRITER --repo lifehackerlimited/nascent` and paste it. Set a reminder to replace it before it expires.
8. **Check the refresh** a day or more after step 5 (Meta won't refresh a token less than 24 hours old): **Actions → Refresh Threads token → Run workflow**. It should say *Threads token refreshed*. If a scheduled refresh fails, GitHub emails you, and the token still has weeks left, so there's time to fix it. If it ever does lapse, Threads posts log `login failed` and are skipped until you repeat steps 5–6. Nothing else is affected.
9. **First post.** Run **Collect & publish** manually with **Post today's signal now** ticked and `threads` in the platform box, so it posts to Threads only. Do this after the day's automatic post: before it, a post by hand counts as the day's post for every platform.

## Refresh schedule

GitHub's scheduler skips most `schedule` runs on this repository, so `.github/workflows/heartbeat.yml` drives the refresh: each heartbeat starts *Collect & publish*, waits about an hour, then starts the next heartbeat. Only one heartbeat runs at a time; a backup cron restarts the loop every 6 hours if it ever stops. To pause refreshes, disable the *Refresh heartbeat* workflow in the Actions tab.

The heartbeat also starts the morning emails (*Email digests*, job `daily`) in the first hour after 07:00 UTC, and tries again the next two hours if that fails. **While the heartbeat is off no emails go out**, unless you run *Email digests* → `daily` by hand. *Check the morning emails went* looks each day at about 11:00 UTC and fails if they didn't, so GitHub emails you.

## Follow a topic by email

Readers need no account, so this is the way to hear from them again: a one-field form, "Email me when *X* signals rise", on every signal page, topic page and the signals index, and a sign-up box in the homepage hero ("Get the week's rising signals by email"). With no `follow.endpoint` in `config.json` it is off: no form appears and nothing about the site changes.

How it works:

- **Double opt-in.** The form sends the address to a small endpoint ([`worker/`](worker/), a Cloudflare Worker with a D1 database, both on Cloudflare's free plan). It emails a confirmation link through Resend. Nobody is on the list until they click it; addresses that never confirm are deleted after 7 days.
- **One-click unsubscribe** in every email (link and `List-Unsubscribe` header). Unsubscribing deletes the row.
- **Stored:** email, followed topics, timestamps, and the confirm and unsubscribe tokens. Nothing else ([`worker/schema.sql`](worker/schema.sql)).
- **One weekly email, on Mondays.** There are two free lists: free weekly digest subscribers (the Stripe list) and followers (this list). [`scripts/rising.py`](scripts/rising.py) builds one email for both and merges the lists by address, so nobody gets two. It has what the reader follows first, then what rose this week (from `data/signals.json`, each linking to its signal page), then the week's top stories, and one line about the paid plans. It is sent by the daily digest job ([`.github/workflows/digest.yml`](.github/workflows/digest.yml)) on Mondays, which the heartbeat starts (see above).
- **The right way out for each list.** A digest subscriber's email links to the Stripe billing portal. A follower's has the one-click unsubscribe. Someone on both lists gets both links and is told to use both; the one-click link alone stops the followed topics but not the free digest, because Stripe holds that subscription.

The switch is the repository variable `WEEKLY_FOLLOWERS`:

| Value | Free digest subscribers | Followers |
|---|---|---|
| unset or `off` (default) | get the Monday email, as always | not read, not emailed |
| `dry-run` | get the Monday email, as always | read, emails built and counted in the job log, none sent |
| `send` | get the Monday email | get it too, one each |

Preview the weekly email locally (made-up readers on each list, sends nothing, needs no keys):

```bash
python3 scripts/rising.py preview    # writes digest-preview/weekly-*.html; open them in a browser
```

Check the real lists without sending: **Actions → Email digests → Run workflow → `weekly-check`**. It builds the email for every free digest subscriber and confirmed follower, prints the counts (never the addresses) and sends nothing. The other choice, `daily`, is the real morning job and does send.

Tests (standard library and Node only, nothing to install):

```bash
python3 -m unittest discover -s tests -v     # signal filter, the weekly email and its switch, the digest job, built pages
cd worker && node --test test/               # tokens, opt-in, unsubscribe, the HTTP endpoint (Node 22.13+)
```

### Switching it on

Status on 17 December 2026: **on.** The endpoint is deployed at `https://nascent-follow.betttech.workers.dev` with its database and secrets, sends real confirmation emails, and the forms are on the site. `WEEKLY_FOLLOWERS` is `send`, so followers get the Monday email. The steps below are how it was done.

1. **Resend:** verify a sending domain and choose a sender, e.g. `Nascent <signals@nascent.today>`.
2. **Deploy the endpoint** (once, from `worker/`, with a free Cloudflare account):
   ```bash
   npx wrangler d1 create nascent-follow            # copy the database_id it prints into wrangler.toml
   npx wrangler d1 execute nascent-follow --remote --file schema.sql
   npx wrangler secret put RESEND_API_KEY
   npx wrangler secret put EXPORT_KEY               # any long random string, e.g. from: openssl rand -hex 32
   npx wrangler deploy                              # prints the endpoint address
   ```
   In `wrangler.toml` set `FOLLOW_FROM` to the sender. Leave `FOLLOW_SEND = "off"` for a first test: the endpoint accepts sign-ups but only logs "would send". Set it to `"on"` and deploy again to send real confirmation emails.
3. **Show the form:** put the endpoint address in `config.json` → `follow.endpoint` and push. The next publish adds the form to the pages and allows the browser to contact that one address (Content-Security-Policy `connect-src`).
4. **Weekly email:** add the secret `FOLLOW_EXPORT_KEY` (the same value as `EXPORT_KEY`) and the variable `WEEKLY_FOLLOWERS` = `dry-run`. Run *Email digests* by hand with `weekly-check` and read the log: it prints how many digest subscribers, followers and people on both lists it found and how many emails it built, and sends nothing. When that looks right, set `WEEKLY_FOLLOWERS` = `send`. Followers are included from the next Monday. The sender is `DIGEST_FROM`, the same as for the digests.

To switch it off again: set `WEEKLY_FOLLOWERS` to `off` (followers stop getting the weekly email; digest subscribers are not affected), empty `follow.endpoint` (removes the forms), and set `FOLLOW_SEND = "off"` (stops confirmation emails).
