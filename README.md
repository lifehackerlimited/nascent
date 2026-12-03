# Nascent

**Technology, at the moment it's born.** Catch it before it hits the mainstream at [nascent.today](https://nascent.today). A free, open-source media outlet for the frontier: the latest **research, news, analysis, open-source solutions, launches, learning material and community discussion** on emerging technology, collected from ~140 public sources every few hours and presented in one calm, fast feed.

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
| **Learn** | Explainers & courses | YouTube: Two Minute Papers, 3Blue1Brown, Computerphile, Fireship, Veritasium, Scott Manley, Real Engineering, MIT OpenCourseWare, Stanford Online, freeCodeCamp · freeCodeCamp News, Class Central, EdSurge, Hechinger Report, Lil'Log, fast.ai, Towards Data Science |
| **Discussions** | Communities | Hacker News, Lobsters, Slashdot, Tildes (~tech, ~science, ~comp), Mastodon trending links (mastodon.social, Fosstodon, Hachyderm, Infosec.Exchange, mstdn.science), Bluesky feeds (Science, Tech, Machine Learning, Quantum, SciGuy Space, #cybersecurity), Reddit (r/MachineLearning, LocalLLaMA, singularity, Futurology, QuantumComputing, space, robotics, biotech, energy, netsec, hardware, programming, EverythingScience, edtech) |

Source types: `rss` (any RSS/Atom feed, including any Substack's `/feed`), `arxiv`, `openalex`, `biorxiv`, `youtube`, `reddit`, `hn`, `lobsters`, `hf_papers`, `hf_models`, `github`, `devto`, `producthunt`, `mastodon`, `bluesky`. General-interest sources use `require_topic` so only emerging-tech items get through. Every item is auto-tagged into topics (AI, Quantum, Space, Bio & Health, Energy & Climate, Robotics, Security, Chips & Hardware, Software, Materials & Physics, Education).

**Why not Google Scholar?** It has no API and its terms forbid automated scraping (it also blocks it). Nascent uses **OpenAlex** instead: an open index of 250M+ scholarly works covering the same journals, conferences and repositories, plus arXiv, bioRxiv and medRxiv for preprints.

### Keys and settings

Secrets go in **Settings → Secrets and variables → Actions → Secrets**. They're only used by the GitHub jobs and never reach the website. Everything works without them; each one switches a feature on.

| Secret | Switches on |
|---|---|
| `ANTHROPIC_API_KEY` | AI "why it matters" lines and the daily brief (`scripts/summarize.py`, Claude Opus 5.5 by default; set the variable `NASCENT_AI_MODEL` to change model) |
| `STRIPE_KEY` | Email digests and Team API feeds. Use a Stripe **restricted key** with *read* access to Customers, Subscriptions, Checkout Sessions and Prices only |
| `RESEND_API_KEY` + variable `DIGEST_FROM` | Sending digests (e.g. `Nascent <digest@nascent.today>`, on a domain verified in Resend) |
| `ARCHIVE_KEY` | The private 180-day archive for Team plans. Any long random string: `openssl rand -hex 32 \| gh secret set ARCHIVE_KEY` |
| `OPENALEX_API_KEY` | Reliable scholarly search (anonymous OpenAlex search is often throttled) |
| `PRODUCTHUNT_TOKEN` | Product Hunt votes and topics (otherwise the public RSS feed) |
| `BLUESKY_HANDLE`, `BLUESKY_APP_PASSWORD` | Daily auto-post of the top signal to Bluesky (use an app password) |
| `MASTODON_TOKEN` | Daily auto-post of the top signal to Mastodon (access token with `read:accounts`, `read:statuses` and `write:statuses`; set the variable `MASTODON_INSTANCE` if the account isn't on mastodon.social) |
| `THREADS_ACCESS_TOKEN`, `THREADS_SECRET_WRITER` | Daily auto-post of the top signal to Threads, and the key that lets the token renew itself. See [Threads setup](#threads-setup) |
| `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USERNAME` | The 16 Reddit communities. Reddit currently isn't issuing new keys to most accounts |

Public settings (name, site address, company details, prices, Stripe payment links, Google Tag Manager ID, optional cookieless GoatCounter analytics) live in [`config.json`](config.json).

## How it fits together

```
collect.py   fetch ~140 sources → language filter, paywall badges, merge duplicates,
             archive (30 days public, 180 days private for Team), Nascent signals
summarize.py optional Claude "why it matters" + daily brief (cached; each story summarised once)
digest.py    team-api: private Team feeds · daily: email digests (subscribers read from Stripe)
build.py     pricing, account, legal, topic pages, Atom feeds, sitemap, PWA manifest
```

State between runs (archive, AI summaries, first-seen dates) is read back from the published site, so the workflow never needs write access to the repository.

**Plans** (`/pricing/`): Free (weekly digest) · Pro £6/month or £60/year · Student £3/month · Team £29/month, each with a 30-day free trial. Checkout, billing and the customer portal are Stripe-hosted; Stripe is the subscriber list, so there's no database.

## Deploy (≈5 minutes)

1. Create a new **public** GitHub repository (e.g. `nascent`) and push this folder to `main`.
2. Repo **Settings → Pages → Build and deployment → Source: GitHub Actions**.
3. **Actions** tab → *Collect & publish* → **Run workflow**.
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

- **No attack surface you own.** Static files on GitHub's CDN; nothing to log into, no API, no database.
- **Strict Content-Security-Policy**: only same-origin scripts, styles and data, plus Google Tag Manager/Analytics hosts when `analytics.gtm` is set. No inline script. Nothing is requested from Google until the visitor accepts the cookie banner (`site/assets/consent.js`).
- **Untrusted content is never rendered as HTML.** The collector strips markup to plain text; the front end uses `textContent` only, and allows only `http(s)` links, opened with `noopener noreferrer nofollow`.
- **Hardened collector**: https-only sources, per-host rate limits (honours arXiv's 3-second rule), 20 s timeouts, 5 MB response cap, XML DTD/entity rejection, per-source failure isolation, and it refuses to publish an empty feed.
- **Least-privilege CI**: the build job is read-only; only the deploy job can write to Pages. Dependabot keeps Actions up to date (you can additionally pin them to commit SHAs).
- **Privacy**: saved items and theme live in `localStorage` in the reader's browser only.

## Licence

MIT. Nascent is built on MCT (Media Collection Tool). Articles remain the property of their publishers; MCT shows titles, short excerpts and links back to the original.

## Signal pages and social posts

Every term that becomes a Nascent signal gets a permanent page at `/signals/<slug>/` (listed at `/signals/` and in the sitemap). The history is kept in `data/signals.json` for 180 days, and Claude writes a one-sentence explainer for each new signal.

`scripts/social.py` posts once a day (first refresh after 12:00 UTC, change with the `SOCIAL_POST_HOUR` variable) to whichever of Bluesky, Mastodon and Threads has secrets set. It picks the strongest signal that mainstream outlets haven't picked up and that hasn't been posted in 14 days, linking to its signal page with UTM tags. To post straight away, run the *Publish* workflow manually and tick **Post today's signal now**.

Each platform runs on its own: if one fails (bad token, API down), the error goes in the build log and the others still post, and the site still publishes. Nothing is posted twice: `data/state.json` remembers what went out, and each poster also checks the account's last 10 posts for the link first. On Threads the post is just the headline and the link (with a link preview card), trimmed to Threads' 500-character limit.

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
9. **First post.** Run **Collect & publish** manually with **Post today's signal now** ticked and `threads` in the platform box, so it posts to Threads only.

## Refresh schedule

GitHub's scheduler skips most `schedule` runs on this repository, so `.github/workflows/heartbeat.yml` drives the refresh: each heartbeat starts *Collect & publish*, waits about an hour, then starts the next heartbeat. Only one heartbeat runs at a time; a backup cron restarts the loop every 6 hours if it ever stops. To pause refreshes, disable the *Refresh heartbeat* workflow in the Actions tab.

