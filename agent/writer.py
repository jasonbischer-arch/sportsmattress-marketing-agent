"""Everything the agent writes, through the Claude API with structured outputs."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import anthropic
from pydantic import BaseModel, Field, ValidationError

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


class WeekPlan(BaseModel):
    summary: str = Field(description="Two sentences: the story of this fantasy week and how we'll cover it")
    days: list[DayPlan]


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
    chart: Card = Field(description="In-article graphic summarizing the post's key numbers (3-6 rows)")
    chart_after_heading: str = Field(description="Exact text of the ## heading the graphic goes right after")
    chart_alt: str = Field(description="Alt text for the graphic, describing what it shows")
    markdown: str = Field(description="Body in Markdown, 900-1400 words, starting with an intro paragraph (no H1)")


# ------------------------------------------------------------------ calls

def _parse(prompt: str, schema: type[BaseModel], effort: str = "medium", max_tokens: int = 64000):
    # Streaming lets us give the model plenty of room (reasoning + a long post) without HTTP timeouts.
    try:
        with client.messages.stream(
            model=MODEL,
            max_tokens=max_tokens,
            system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": prompt}],
            output_format=schema,
            output_config={"effort": effort},
            # If a safety classifier declines, retry on a fallback model inside the same call.
            extra_headers={"anthropic-beta": "server-side-fallback-2026-07-01"},
            extra_body={"fallbacks": "default"},
        ) as stream:
            resp = stream.get_final_message()
    except ValidationError as e:
        raise RuntimeError(f"Model output wasn't complete JSON (likely cut off): {str(e)[:200]}") from None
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


def _past_blogs(titles: list[str]) -> str:
    return "<past_blog_posts newest_first>\n" + ("\n".join(f"- {t}" for t in titles) or "none yet") + "\n</past_blog_posts>"


def plan_week(digest: dict, recent: list[dict], past_blogs: list[str] | None = None) -> WeekPlan:
    prompt = (f"{_facts(digest)}\n{_recent(recent)}\n{_past_blogs(past_blogs or [])}\n\n"
              f"Plan this week's marketing for NFL Week {digest['week']} ({digest['season']}, phase: {digest['phase']}). "
              "The plan covers this NFL week, from today through next Monday's night game. Give one entry per day name "
              "(Monday through Sunday; Monday means the coming Monday-night game day), rotating the content pillars so no "
              "pillar repeats two days in a row, and timing them to the fantasy week (waivers and usage Tuesday and "
              "Wednesday, matchups and start/sit Thursday to Saturday, a Sunday last call, Monday night). Social accounts post every other day, so each day's theme "
              "must stand on its own. The blog runs on a fixed schedule (Tuesday: waivers and usage risers; Thursday: start/sit "
              "and matchups), so on those days point the social theme at that post's topic. "
              f"Today is {digest.get('now_eastern')}; only cover games that haven't kicked off. Social posts go out at "
              "6pm Eastern each day, so build each day's theme around games that kick off after 6pm Eastern on that day "
              "or later in the week (never a game that starts before 6pm that day), or around angles that don't depend "
              "on a single game (usage, trades, playoff schedules).")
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
              f"Today's theme ({day['pillar']}): {day['theme']}\nLink to use: {day['link']}\n"
              f"It is {digest.get('now_eastern')} Eastern and this post publishes right away. If the theme is about a "
              "game that has already kicked off (it won't be in the fact sheet), don't mention that game: write about "
              "the closest upcoming angle in the fact sheet that fits the same pillar instead.\n\n"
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


# The blog's fixed weekly slots. Topics stay the same; the players, angles and titles change with the data each week.
BLOG_SLOTS = {
    "waivers": {
        "format": "Waiver wire and usage risers",
        "keyword": "week {week} waiver wire",
        "brief": (
            "The Tuesday waiver post, published before most leagues run waivers. Lead with the single most important "
            "usage change of the week. Cover: target-share risers (WR/TE/RB), rush-share risers (RB), and snap-share "
            "jumps, using target_share_risers, rush_share_risers and snap_share_risers. Group pickups by position, give "
            "each a clear priority (add now / worth a bid / deep-league stash) and what to expect, and use each player's "
            "next opponent and the Weeks 15-17 playoff schedule (playoff_schedule_weeks_15_17) when it helps. Players "
            "with pos_rank_hint 'low' are the likeliest to be available; say 'if he's on your wire' rather than claiming "
            "roster rates. Add a short 'Who to drop or sell' section from cold_last_3. Include a table of the share "
            "changes (season vs last 3)."),
    },
    "startsit": {
        "format": "Start/sit and matchups",
        "keyword": "week {week} start sit",
        "brief": (
            "The Thursday start/sit and matchups post, published before Thursday Night Football. Lead with the biggest "
            "edge of the week. Cover the best and worst matchups at QB, RB, WR and TE (best_matchups and "
            "toughest_matchups), then 6-10 close start/sit calls where recent form and matchup disagree (hot_last_3, "
            "cold_last_3, usage), each settled with a clear call and the numbers. Note game environment where it matters "
            "(highest_implied_team_totals, weather) and injuries (injury_watch). Order sections by kickoff where useful "
            "(Thursday night first). Include a table summarizing the calls."),
    },
}


def write_blog(digest: dict, slot: str, recent: list[dict], past_blogs: list[str] | None = None) -> BlogPost:
    spec = BLOG_SLOTS[slot]
    keyword = spec["keyword"].format(week=digest["week"])
    prompt = (f"{_facts(digest)}\n{_recent(recent)}\n{_past_blogs(past_blogs or [])}\n\n"
              f"Write this week's {spec['format']} blog post for NFL Week {digest['week']}. It publishes "
              f"{digest.get('now_eastern')} Eastern.\nTarget search phrase: {keyword}\nBrief: {spec['brief']}\n\n"
              "Requirements:\n"
              "- 900-1400 words of Markdown, written like a person (follow 'Writing like a person' in the brand guide).\n"
              "- SEO: the target search phrase at the start of a title of at most 65 characters, in the first 100 words, "
              "and in one ## heading. Use 4-7 ## headings that read like things people search for. Excerpt 140-160 "
              "characters that makes someone want to click.\n"
              "- Include at least one Markdown table of numbers from the fact sheet.\n"
              "- 2-4 inline links to the relevant sportsmattress.io pages (full URLs), worked naturally into sentences.\n"
              "- End with a short FAQ section (## heading with 'FAQ' in it) of 2-3 questions people search, each answered "
              "in 1-2 sentences with a number.\n"
              "- Every number must come from the fact sheet. Only cover games that haven't kicked off.\n"
              "- Pick a fresh lead and title: don't reuse the title, opening or headline players of a past blog post "
              "unless the data has clearly changed.\n"
              "- Fill in the chart graphic with the post's key numbers and say which ## heading it goes under.")
    post = _parse(prompt, BlogPost, effort="high")
    if len(post.title) > 70:
        post.title = _parse(f"Shorten this blog title to at most 65 characters, keeping the main search phrase first:\n"
                            f"{post.title}", ShortTitle, effort="low").title
    return post


class Newsletter(BaseModel):
    subject: str = Field(description="Max 55 characters, specific and number-led, no clickbait, no emojis")
    preheader: str = Field(description="Preview text after the subject, max 100 characters")
    body_md: str = Field(description="The email body in Markdown, 300-500 words")


def write_newsletter(digest: dict, plan: dict, recent: list[dict], latest_post: dict | None) -> Newsletter:
    post = (f"This week's blog post: {latest_post['title']} ({digest['site']}forum/{latest_post['slug']}/)"
            if latest_post else "No blog post yet this week.")
    prompt = (f"{_facts(digest)}\n{_recent(recent)}\n\n"
              f"Write this week's 'Sunday cheat sheet' email. It goes out {digest.get('now_eastern')} Eastern to people "
              "who signed up on the site. Write like a sharp friend in the league chat (follow 'Writing like a person' in "
              "the brand guide).\n"
              f"Week's story: {plan.get('summary', '')}\n{post}\n\n"
              "Structure, in Markdown with ## headings:\n"
              "1. One or two sentences on the biggest edge of the week, with its number.\n"
              "2. '## Best matchups' - one line per position (QB, RB, WR, TE) with the player, opponent and number.\n"
              "3. '## Usage risers' - 2-3 players whose role is growing, with the share change.\n"
              "4. '## Close calls' - 2-3 start/sit decisions settled with a number.\n"
              "5. '## Injury watch' - only if the fact sheet lists relevant injuries.\n"
              "6. One line linking the blog post if there is one.\n"
              "Only games that haven't kicked off. Every number from the fact sheet. 300-500 words. Links are full URLs to "
              "sportsmattress.io. No sign-off line; the footer is added automatically.")
    return _parse(prompt, Newsletter, effort="high")


class ShortTitle(BaseModel):
    title: str
