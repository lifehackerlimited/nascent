# Show HN launch

**When:** **Tuesday 8 Dec 2026, between 1pm and 3pm UK time** (8–10am US Eastern).
**Where:** https://news.ycombinator.com/submit, signed in to your own Hacker News account.
**Who posts:** you. Write and reply in the first person.

## Before the day

- [ ] **Account:** use your own Hacker News account. A brand-new account looks suspicious, so if you don't have one yet, create it now and leave a few genuine comments on other posts over the next few days.
- [ ] **Profile:** add one line to the "about" field, e.g. "Founder of Nascent (nascent.today). Kent, UK."
- [ ] **Block out time:** keep 3–4 hours free after posting to reply to comments.
- [ ] **Check the site the morning of the launch:** open https://nascent.today/signals/ and make sure the list looks sensible. If a weak signal has crept in, tell me and I'll filter it out before you post.

## The submission

**Title** (71 characters; the limit is 80):

```text
Show HN: Nascent – an open-source radar for emerging tech, 100+ sources
```

**URL:**

```text
https://nascent.today/?utm_source=hn
```

Leave the "text" box empty. With a URL, Hacker News expects your explanation as the first comment instead.

## First comment (post it straight after submitting)

```text
Hi HN, I built Nascent as an extension of my master's project (a "media collection tool").

It pulls from 100+ public sources every few hours: arXiv, bioRxiv, OpenAlex, Hugging Face, GitHub, university newsrooms, lab blogs, HN, Lobsters, Mastodon, Bluesky, Product Hunt and more. It merges duplicate coverage, tags topics, and adds a one-line "why it matters" summary.

The part I'd most like feedback on is "signals": phrases that start appearing across independent source groups, in papers or code, before they're mostly a news story. Each one gets its own page, and the scoring rules are on nascent.today/signals/#how-scoring-works. It's deliberately simple: phrase counting with thresholds, not embeddings, then a Claude model turns down terms that aren't specific and new. It still lets some noise through, so I'd love ideas for making it smarter.

How it's built: there's no server or database. A stdlib-only Python collector runs on GitHub Actions and publishes a static site to GitHub Pages. State between runs is read back from the published site, so CI never needs write access to the repo. The one-line summaries come from a Claude model, capped per run. The code is MIT-licensed: https://github.com/lifehackerlimited/nascent

The site is free with no ads and no sign-up. There's an optional paid email digest (daily, filtered to your keywords) to cover running costs, and the full feed is a public JSON file if you'd rather build your own.

Happy to answer anything about the pipeline or the signal scoring.
```

## On the day

1. Post the link, then the first comment, within a minute of each other.
2. **Never ask anyone to upvote**, and don't share the direct link asking for votes. Hacker News detects voting rings and buries the post. It's fine to tell people "I've posted on Hacker News", without a link or a request.
3. Reply to every comment, quickly and plainly. Thank critics, agree when they're right, and say what you'll change. "Good catch, I'll fix that today" goes down well.
4. Common questions to be ready for:
   - **"How is this different from Techmeme / HN itself / an RSS reader?"** It covers research and code (arXiv, bioRxiv, GitHub, Hugging Face) as well as news, and the signals look *across* them for ideas before the news picks them up.
   - **"Why does signal X look like noise?"** Agree, say the filter is simple by design, and ask what rule would have caught it. Send me the term and I'll filter it.
   - **"What does the AI do?"** Plain code collects, merges, scores and finds candidate signals. A Claude model then turns down candidates that aren't specific and new, and writes the one-line summaries, signal descriptions and daily brief.
   - **"How do you pay for it?"** Optional paid digests. Hosting is free (GitHub Pages) and the AI summaries cost very little.
5. In the evening, share what happened: send me the post link and I'll read the comments and turn the useful feedback into fixes.

## If it doesn't take off

Most Show HN posts get little attention, and that's normal. Hacker News allows one repost of the same project after a few weeks if the first one got no real discussion. Next time, try a different angle, e.g. "Show HN: Spotting tech trends in arXiv and GitHub before the news (open source)".

## After Hacker News

Product Hunt about a week later (e.g. 15–16 Dec, or January after the holidays). The images are in `marketing/product-hunt/`. Ask me to recapture them a day or two before, so they show current stories.
