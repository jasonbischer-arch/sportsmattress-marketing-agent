"""Settings, all from environment variables (GitHub Actions secrets and variables)."""
from __future__ import annotations

import os


def env(name: str, default: str = "") -> str:
    # GitHub Actions passes unset variables as empty strings, so empty means "use the default".
    return (os.environ.get(name) or "").strip() or default


SITE_URL = env("SITE_URL", "https://sportsmattress.io/")
DATA_URL = env("DATA_URL", SITE_URL + "data.json")

MODEL = env("CLAUDE_MODEL", "claude-opus-5-5")

SUPABASE_URL = env("SUPABASE_URL", "https://wwqyqvkuaxchfcunajwt.supabase.co")
SUPABASE_SERVICE_KEY = env("SUPABASE_SERVICE_ROLE_KEY")

# Blog posts go into the site's own blog (Supabase "posts" table, the same one /write/ edits).
# BLOG_STATUS=draft saves them as drafts for you to review and publish from /write/.
BLOG_STATUS = env("BLOG_STATUS", "published")
BLOG_AUTHOR = env("BLOG_AUTHOR", "The Sports Mattress")
# Blog schedule: day:slot pairs. Days are mon..sun; slots are defined in writer.BLOG_SLOTS.
BLOG_SCHEDULE = env("BLOG_SCHEDULE", "tue:waivers,thu:startsit")

# How often each social account posts.
POST_EVERY_DAYS = int(env("POST_EVERY_DAYS", "2"))

# Set DRY_RUN=1 to write everything and log it without publishing anywhere.
DRY_RUN = env("DRY_RUN") in ("1", "true", "yes")

X = {k: env("X_" + k.upper()) for k in ("api_key", "api_secret", "access_token", "access_secret")}
REDDIT = {k: env("REDDIT_" + k.upper()) for k in ("client_id", "client_secret", "username", "password", "subreddit")}
META = {"page_id": env("FB_PAGE_ID"), "page_token": env("FB_PAGE_TOKEN"), "ig_user_id": env("IG_USER_ID"),
        "graph_version": env("META_GRAPH_VERSION", "v23.0")}
TIKTOK = {"client_key": env("TIKTOK_CLIENT_KEY"), "client_secret": env("TIKTOK_CLIENT_SECRET"),
          "refresh_token": env("TIKTOK_REFRESH_TOKEN"), "privacy": env("TIKTOK_PRIVACY", "SELF_ONLY")}

# Weekly email (Resend). MAILING_ADDRESS is the sender's postal address; US law requires it in marketing email.
RESEND_API_KEY = env("RESEND_API_KEY")
EMAIL_FROM = env("EMAIL_FROM", "The Sports Mattress <cheatsheet@sportsmattress.io>")
EMAIL_REPLY_TO = env("EMAIL_REPLY_TO", "thesportsmattress@gmail.com")
MAILING_ADDRESS = env("MAILING_ADDRESS")
NEWSLETTER_WEEKDAY = int(env("NEWSLETTER_WEEKDAY", "5"))   # 5 = Saturday

# IndexNow key; must match INDEXNOW_KEY in the site's build.py (published at https://sportsmattress.io/<key>.txt).
INDEXNOW_KEY = env("INDEXNOW_KEY", "487d1cbb19c3e3f58ab85735106480c2")
