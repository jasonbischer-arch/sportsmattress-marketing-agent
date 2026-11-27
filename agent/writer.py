"""Everything the agent writes, through the Claude API with structured outputs."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import anthropic
from pydantic import BaseModel, Field

from .config import MODEL

BRAND = (Path(__file__).resolve().parent.parent / "brand" / "brand.md").read_text()
client = anthropic.Anthropic(max_retries=4)

SYSTEM = (
    "You are the in-house digital marketer for The Sports Mattress, a free fantasy football research site. "
    "You plan and write its social posts and blog. Follow the brand guide exactly.\n\n" + BRAND
)

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


# ------------------------------------------------------------------ schemas

class DayPlan(BaseModel):
    day: Literal["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    pillar: str = Field(description="Content pillar from the brand guide")
    theme: str = Field(description="One-line angle for the day's posts, specific to this week's data")
    link: str = Field(description="The sportsmattress.io page posts should point to")


class BlogPlan(BaseModel):
    title: str
    angle: str
    outline: list[str]


class WeekPlan(BaseModel):
    summary: str = Field(description="Two sentences: the story of this fantasy week and how we'll cover it")
    days: list[DayPlan]
    blog: BlogPlan


class CardRow(BaseModel):
    label: str = Field(description="Short, e.g. 'C. Beck (ARI) vs WAS'")
    value: str = Field(description="Short number, e.g. '21.2 PPG allowed' or '#32'")
    tone: float = Field(description="0 = tough/bad (red) ... 1 = great (green), for the color chip")


class Card(BaseModel):
    headline: str = Field(description="Max 6 words, e.g. 'Week 12 QB matchups to target'")
    subhead: str = Field(description="Max 12 words")
    rows: list[CardRow] = Field(description="3 to 6 rows")


class SocialPost(BaseModel):
    title: str = Field(description="Reddit post title; for other platforms a short internal label")
    text: str = Field(description="The post body exactly as it will be published, including any link and hashtags")
    card: Card


class BlogPost(BaseModel):
    title: str = Field(description="SEO title, 45-65 characters, main search phrase first")
    slug: str = Field(description="lowercase-words-with-hyphens, max 60 chars")
    description: str = Field(description="Excerpt and meta description, 140-160 characters")
    tags: list[str] = Field(description="3 to 6 short tags")
    cover_headline: str = Field(description="Max 6 words for the cover image, e.g. 'Week 13 matchups to target'")
    markdown: str = Field(description="Body in Markdown, 900-1400 words, starting with an intro paragraph (no H1)")


# ------------------------------------------------------------------ calls

def _parse(prompt: str, schema: type[BaseModel], effort: str = "medium", max_tokens: int = 16000):
    resp = client.messages.parse(
        model=MODEL,
        max_tokens=max_tokens,
        system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": prompt}],
        output_format=schema,
        output_config={"effort": effort},
        # If a safety classifier declines, retry on a fallback model inside the same call.
        extra_headers={"anthropic-beta": "server-side-fallback-2026-07-01"},
        extra_body={"fallbacks": "default"},
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError(f"Model declined: {getattr(resp.stop_details, 'category', None)}")
    if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
        raise RuntimeError(f"No usable output (stop_reason={resp.stop_reason})")
    return resp.parsed_output


def _facts(digest: dict) -> str:
    return "<fact_sheet>\n" + json.dumps(digest, separators=(",", ":")) + "\n</fact_sheet>"


def _recent(recent: list[dict]) -> str:
    if not recent:
        return "<recent_posts>none yet</recent_posts>"
    lines = [f"- [{r['platform']}] {(r.get('title') or '')[:80]} | {(r.get('body') or '')[:160]}" for r in recent[:20]]
    return "<recent_posts>\n" + "\n".join(lines) + "\n</recent_posts>"


def plan_week(digest: dict, recent: list[dict]) -> WeekPlan:
    prompt = (f"{_facts(digest)}\n{_recent(recent)}\n\n"
              f"Plan this week's marketing for NFL Week {digest['week']} ({digest['season']}, phase: {digest['phase']}). "
              "Give one entry per day, Monday through Sunday, rotating the content pillars so no pillar repeats two days in "
              "a row, and timing them to the fantasy week (waivers and usage early in the week, matchups and start/sit "
              "Wednesday to Saturday, a Sunday-morning last-call). Social accounts post every other day, so each day's theme "
              "must stand on its own. Also plan one blog post for this week that targets what fantasy players search for "
              "(for example 'Week N fantasy matchups', 'Week N waiver wire usage risers', 'rest-of-season schedule').")
    return _parse(prompt, WeekPlan, effort="high")


PLATFORM_RULES = {
    "x": "X (Twitter): max 260 characters INCLUDING the link (a link counts as 23 characters) and hashtags. Punchy: one "
         "number-led hook, one line of advice, the link, then at most 2 hashtags like #FantasyFootball.",
    "facebook": "Facebook Page: 60-120 words. A hook line, 3-5 short lines or bullets with the key numbers, then a "
                "plain call to action with the link. No hashtags needed.",
    "instagram": "Instagram (image post, the card is the image): caption 60-150 words. Hook first line, the key numbers, "
                 "'Full charts: link in bio.' and 3 hashtags at the end. No URLs in the caption.",
    "reddit": "Reddit text post in the brand's own community. Write a genuinely useful, data-heavy post: a clear title "
              "(max 120 chars, no clickbait, no emojis), then a body of 120-300 words in Reddit Markdown with a short "
              "table or bullet list of the numbers and one sentence on method. Put a single link at the end "
              "('Full charts, updated daily: <link>'). No hashtags. No marketing language.",
    "tiktok": "TikTok (the card becomes a short video): caption max 150 characters plus 3 hashtags like #fantasyfootball "
              "#nfl #fantasyfootballadvice. No URLs. Hook-style first words.",
}


def write_social(platform: str, digest: dict, day: dict, recent: list[dict]) -> SocialPost:
    prompt = (f"{_facts(digest)}\n{_recent(recent)}\n\n"
              f"Today's theme ({day['pillar']}): {day['theme']}\nLink to use: {day['link']}\n\n"
              f"Write today's post for {PLATFORM_RULES[platform]}\n\n"
              "Also fill in the image card: a headline, a subhead and 3-6 rows of the key numbers from the fact sheet, "
              "with tone 1 for great matchups / rising usage and 0 for tough ones.")
    post = _parse(prompt, SocialPost)
    if platform == "x" and _x_len(post.text) > 280:
        retry = prompt + f"\n\nYour last draft was {_x_len(post.text)} characters, over the limit. Shorten it:\n{post.text}"
        post = _parse(retry, SocialPost)
        if _x_len(post.text) > 280:
            raise RuntimeError("X post still too long after a rewrite")
    return post


def _x_len(text: str) -> int:
    import re
    return len(re.sub(r"https?://\S+", "x" * 23, text))


def write_blog(digest: dict, plan: dict, recent: list[dict]) -> BlogPost:
    prompt = (f"{_facts(digest)}\n{_recent(recent)}\n\n"
              f"Write this week's blog post.\nPlanned title: {plan['title']}\nAngle: {plan['angle']}\n"
              f"Outline: {json.dumps(plan['outline'])}\n\n"
              "Requirements: 900-1400 words of Markdown. Use H2 sections (##), at least one Markdown table of numbers "
              "from the fact sheet, and concrete start/sit or roster advice in each section. Link to the relevant "
              "sportsmattress.io pages inline (2-4 links total, full URLs). Write for search: put the main phrase "
              "(e.g. 'Week 12 fantasy football matchups') at the start of a title of at most 65 characters, in the first "
              "paragraph and in one H2. Only cover games that haven't kicked off yet. End with a short "
              "'Bottom line' section. Every number must come from the fact sheet.")
    post = _parse(prompt, BlogPost, effort="high", max_tokens=16000)
    if len(post.title) > 70:
        post.title = _parse(f"Shorten this blog title to at most 65 characters, keeping the main search phrase first:\n"
                            f"{post.title}", ShortTitle, effort="low").title
    return post


class ShortTitle(BaseModel):
    title: str
