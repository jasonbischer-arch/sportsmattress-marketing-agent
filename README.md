# The Sports Mattress marketing agent

Runs the marketing for [sportsmattress.io](https://sportsmattress.io/) every day, on its own:

| When | What |
|---|---|
| **Every day, 6pm Eastern** | Reads the site's live `data.json`, then posts to each social account that's due. |
| **Monday** (or the first run of any week) | Plans the week: a theme for each day, rotating content pillars, plus the week's blog topic. |
| **Every 2 days, per account** | X, Facebook, Instagram, Reddit and TikTok each get a post. First posts are staggered so they don't all land on the same day. |
| **Every day, 6pm** | Sends a welcome email to anyone who signed up on the site since the last run. |
| **Saturday, 6pm** (weekly) | Writes and sends the "Sunday cheat sheet" email to every subscriber: best matchups, usage risers, close start/sit calls, injuries, and the week's blog post. |
| **Wednesday** (weekly) | Writes a 900–1,400 word blog post with a cover image and adds it to the site's blog (the Supabase `posts` table, same as `/write/`). It's live at `sportsmattress.io/blog/<slug>/` right away, and the next site build pre-renders it for search. |

Everything is published automatically. The **dashboard** shows what went out, what failed and why, and this week's plan.

## How it works

```
data.json (site, rebuilt 5am) ──► agent/data.py  compact fact sheet: best/worst matchups, usage risers,
                                                  hot/cold players, team totals, injuries
                                        │
brand/brand.md (voice + hard rules) ──► agent/writer.py   Claude (claude-opus-5-5), structured output:
                                        │                  WeekPlan, SocialPost (+ image card), BlogPost
                                        ▼
                                  agent/images.py   branded 1080×1350 card (Pillow), 1080×1920 video (ffmpeg)
                                        ▼
                                  agent/publishers.py   X API v2, Reddit API, Meta Graph API (Facebook Page +
                                        │               Instagram), TikTok Content Posting API, site blog (posts table)
                                        ▼
                           Supabase (the-sports-mattress project)
                           posts (the site's blog) · marketing_posts · marketing_plans · marketing_tokens
                           storage bucket "marketing" (social images, blog covers)
                                        ▼
                                  dashboard/index.html  (GitHub Pages)
```

- **Every number comes from the site's data.** The writer gets only the fact sheet and is told never to invent stats.
  Rules (no betting advice, no guarantees, one link, hashtag limits) live in `brand/brand.md`. Edit that file to change
  the voice.
- **One channel failing never stops the others.** Failures are logged with the API's error message and show up red on
  the dashboard, and the GitHub run is marked failed so GitHub emails you.
- **Not connected yet = skipped.** Any platform without credentials is skipped quietly, so you can connect accounts
  one at a time.
- If a safety classifier ever declines a request, the API retries it on a fallback model inside the same call
  (`fallbacks: "default"`).

## Setup

### 1. Repository secrets and variables
In this repo: **Settings → Secrets and variables → Actions**.

| Secret | Where it comes from |
|---|---|
| `ANTHROPIC_API_KEY` | [platform.claude.com](https://platform.claude.com/) → API keys |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase → the-sports-mattress → Project Settings → API keys → `service_role` (secret, never put it in the dashboard) |

Blog options (repository **variables**, optional): `BLOG_STATUS` = `draft` to have each post wait in `/write/` for you
to review and publish (default `published`), and `BLOG_AUTHOR` for the byline (default "The Sports Mattress").
You can edit, unpublish or delete any agent post in `/write/` like your own.

Then add the platforms you want (any subset).

### Weekly email (Resend)
Visitors sign up on the site (home page, blog posts, footer); addresses go to the Supabase `subscribers` table.
1. Create a free account at [resend.com](https://resend.com/) and add the domain **sportsmattress.io** (Domains -> Add).
   Add the DNS records Resend shows at your domain registrar, then wait for "Verified".
2. Resend -> API Keys -> create a key with **Sending access**. Add it as secret `RESEND_API_KEY`.
3. Add variable `MAILING_ADDRESS`: a postal address for the footer (US law requires one in marketing email; a PO box
   or a virtual mailbox works).
4. Optional variable `EMAIL_FROM` (default `The Sports Mattress <cheatsheet@sportsmattress.io>`). Replies go to
   thesportsmattress@gmail.com.
5. Test: Actions -> Daily marketing run -> Run workflow -> put your address in **test_email**. Only you get it, marked [TEST].

### 2. X (Twitter)
1. [developer.x.com](https://developer.x.com/) → create a Project and App. Posting needs a tier that allows `POST /2/tweets`
   (check current tiers and limits; at one post every 2 days you need about 15 a month).
2. App settings → **User authentication settings** → app permissions **Read and write**.
3. Keys and tokens → generate **Access Token and Secret** for the brand account (after setting Read and write).
4. Secrets: `X_API_KEY`, `X_API_SECRET`, `X_ACCESS_TOKEN`, `X_ACCESS_SECRET`.

### 3. Facebook Page and Instagram
1. Create a Facebook **Page** for The Sports Mattress, and an Instagram **Professional (Business or Creator)** account
   linked to that Page.
2. [developers.facebook.com](https://developers.facebook.com/) → create an app (type Business) → add **Facebook Login for
   Business** and **Instagram**.
3. Get a long-lived **Page access token** with `pages_manage_posts`, `pages_read_engagement`, `instagram_basic` and
   `instagram_content_publish` (Graph API Explorer → user token → exchange for long-lived → `GET /me/accounts` gives a
   Page token that doesn't expire).
4. Your Instagram user ID: `GET /{page-id}?fields=instagram_business_account`.
5. Secret `FB_PAGE_TOKEN`; variables `FB_PAGE_ID` and `IG_USER_ID`. Optional variable `META_GRAPH_VERSION` (default `v23.0`).

Posting to a Page and Instagram account you own works with the app in development mode, since you're an admin.

### 4. Reddit
Reddit is strict about self-promotion, and brand accounts that post links to their own site in r/fantasyfootball get
banned. **Point the agent at your own subreddit** (create r/TheSportsMattress or similar) or your profile
(`u_yourname`). The posts are written as data-heavy, useful threads, not ads.
1. [reddit.com/prefs/apps](https://www.reddit.com/prefs/apps) → create app → type **script**.
2. Secrets: `REDDIT_CLIENT_ID` (under the app name), `REDDIT_CLIENT_SECRET`, `REDDIT_USERNAME`, `REDDIT_PASSWORD`
   (an account without two-factor login, since script apps use the password grant).
3. Variable `REDDIT_SUBREDDIT`, e.g. `TheSportsMattress` or `u_thesportsmattress`.
4. Read Reddit's Data API terms; commercial use may need Reddit's approval.

### 5. TikTok
1. [developers.tiktok.com](https://developers.tiktok.com/) → create an app → add **Content Posting API** (Direct Post) and
   **Login Kit** with scopes `user.info.basic` and `video.publish`.
2. Authorize your TikTok account once through Login Kit to get a **refresh token** (valid for a year; the agent stores
   each new one in Supabase, so you only do this once).
3. Secrets: `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_REFRESH_TOKEN`.
4. **Until TikTok audits the app, posts can only be private** (`SELF_ONLY`). The agent posts privately until then; after
   the audit passes, set variable `TIKTOK_PRIVACY` to `PUBLIC_TO_EVERYONE`.

### 6. Dashboard
**Settings → Pages → Source: GitHub Actions.** The `Publish dashboard` workflow deploys `dashboard/` on every change to it.
It reads the log with the site's public Supabase key; row level security lets that key read posts and plans only.
The page is marked `noindex`.

### 7. First run
**Actions → Daily marketing run → Run workflow** with **Dry run** ticked. It writes the plan, every post, the images, the
TikTok video and the blog post without publishing; download them from the run's **marketing-output** artifact and check
them. Then run it again without Dry run, or let the schedule take over.

To pause everything, set repository variable `DRY_RUN` to `1` (or disable the workflow).

## Run locally

```bash
pip install -r requirements.txt        # also needs ffmpeg for TikTok videos
export ANTHROPIC_API_KEY=...           # SUPABASE_SERVICE_ROLE_KEY optional for a dry run
python -m agent.run --dry-run --force  # writes everything to out/
```

Options: `--only x,blog`, `--force` (ignore the schedule), `--replan` (rebuild this week's plan).

## Costs
About 4–7 Claude calls a day (the plan once a week, one per due post, the blog once a week), each with a ~3K-token
fact sheet and a cached system prompt. GitHub Actions minutes are free for public repos. Supabase usage is a few rows a day.

## Not included (on purpose)
**Commenting on other people's posts.** The platforms' rules ban automated engagement on posts you don't own, and none
offers an official API for it at this scale. Accounts that do it get flagged as spam. A safe next step would be a daily
digest of relevant threads with draft replies for you to post yourself.
