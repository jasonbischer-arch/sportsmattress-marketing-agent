"""Daily run: plan the week (Mondays, or whenever this week has no plan), post to each social account that's due,
and write the weekly blog post.

  python -m agent.run                    # normal daily run
  python -m agent.run --dry-run          # write everything, publish nothing (files go to out/)
  python -m agent.run --only x,blog      # limit to some channels
  python -m agent.run --force            # ignore the every-2-days and weekly schedule
  python -m agent.run --replan           # rebuild this week's plan
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import traceback
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config, data, db, images, mailer, publishers as pub, seo, writer

TZ = ZoneInfo("America/New_York")
SOCIAL = ["x", "facebook", "instagram", "reddit", "tiktok"]
CONFIGURED = {"x": pub.x_configured, "facebook": pub.facebook_configured, "instagram": pub.instagram_configured,
              "reddit": pub.reddit_configured, "tiktok": pub.tiktok_configured, "blog": pub.blog_configured}
OUT = Path("out")
summary: list[str] = []


def say(line: str) -> None:
    print(line, flush=True)
    summary.append(line)


def is_due(platform: str, today: dt.date) -> bool:
    last = db.last_success(platform)
    if last is None:
        # First posts: stagger the accounts across alternate days so they don't all post at once.
        return (today.toordinal() + SOCIAL.index(platform)) % config.POST_EVERY_DAYS == 0
    return (today - last.astimezone(TZ).date()).days >= config.POST_EVERY_DAYS


DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def blog_schedule() -> list[tuple[int, str]]:
    out = []
    for item in config.BLOG_SCHEDULE.split(","):
        day, _, slot = item.strip().lower().partition(":")
        if day[:3] in DAY_NAMES and slot in writer.BLOG_SLOTS:
            out.append((DAY_NAMES.index(day[:3]), slot))
    return sorted(out)


def blog_due(today: dt.date) -> str | None:
    """The blog slot due today: the latest scheduled day this week that has passed and has no post since."""
    monday = today - dt.timedelta(days=today.weekday())
    passed = [(monday + dt.timedelta(days=d), slot) for d, slot in blog_schedule() if monday + dt.timedelta(days=d) <= today]
    if not passed:
        return None
    target, slot = passed[-1]
    if (today - target).days > 1:          # a missed slot is retried the next day only, so posts don't go out stale
        return None
    last = db.last_success("blog")
    return slot if last is None or last.astimezone(TZ).date() < target else None


def blog_slot_for(today: dt.date) -> str:
    """For forced runs: today's slot, else the next one in the week."""
    sched = blog_schedule() or [(1, "waivers")]
    return next((slot for d, slot in sched if d >= today.weekday()), sched[0][1])


def get_plan(digest: dict, today: dt.date, recent: list[dict], replan: bool) -> dict:
    # One plan per NFL week. The site's data moves to the next week early Tuesday, so a new plan is made on Tuesday
    # (Monday still belongs to the previous week and its Monday-night game).
    plan = None if replan else db.get_plan(digest["season"], digest["week"])
    if plan is None:
        monday = today - dt.timedelta(days=today.weekday())
        say(f"Planning NFL Week {digest['week']} (from {today})")
        plan = writer.plan_week(digest, recent).model_dump()
        if not config.DRY_RUN:
            db.save_plan(monday, digest["season"], digest["week"], plan)
        else:
            OUT.mkdir(exist_ok=True)
            (OUT / "plan.json").write_text(__import__("json").dumps(plan, indent=2))
    return plan


def today_theme(plan: dict, today: dt.date) -> dict:
    name = writer.DAYS[today.weekday()]
    return next((d for d in plan["days"] if d["day"] == name), plan["days"][0])


def post_social(platform: str, digest: dict, day: dict, recent: list[dict], today: dt.date) -> None:
    base = {"platform": platform, "season": digest["season"], "nfl_week": digest["week"], "theme": day["theme"]}
    post = None
    try:
        post = writer.write_social(platform, digest, day, recent)
        eyebrow = f"Week {digest['week']} · PPR"
        card = post.card.model_dump()
        image_url = video = None
        # Dry runs put their images under dryrun/ so drafts can be reviewed on the dashboard.
        folder = f"dryrun/{today.isoformat()}" if config.DRY_RUN else today.isoformat()
        can_upload = db.enabled()
        png = images.render_card(card, eyebrow) if platform in ("facebook", "instagram", "tiktok") else None
        if platform == "tiktok":
            video = images.render_video(card, eyebrow)
        if config.DRY_RUN:
            OUT.mkdir(exist_ok=True)
            if png:
                (OUT / f"{platform}.png").write_bytes(png)
            if video:
                (OUT / "tiktok.mp4").write_bytes(video)
        if png and can_upload:
            image_url = db.upload_image(f"{folder}/{platform}.png", png)
        if video and can_upload and config.DRY_RUN:
            db.upload_image(f"{folder}/tiktok.mp4", video, "video/mp4")

        if config.DRY_RUN:
            (OUT / f"{platform}.txt").write_text((post.title + "\n\n" if platform == "reddit" else "") + post.text)
            say(f"- {platform}: dry run, written to out/{platform}.txt")
            db.log_post({**base, "status": "skipped", "title": post.title, "body": post.text, "error": "dry run",
                         "image_url": image_url})
            return

        if platform == "x":
            ext, url = pub.x_publish(post.text)
        elif platform == "facebook":
            ext, url = pub.facebook_publish(post.text, image_url)
        elif platform == "instagram":
            ext, url = pub.instagram_publish(post.text, image_url)
        elif platform == "reddit":
            ext, url = pub.reddit_publish(post.title, post.text)
        else:
            ext, url = pub.tiktok_publish(post.text, video)
        db.log_post({**base, "status": "posted", "title": post.title, "body": post.text, "url": url, "external_id": ext,
                     "image_url": image_url})
        say(f"- {platform}: posted {url}")
    except Exception as e:  # one platform failing never stops the others
        traceback.print_exc()
        db.log_post({**base, "status": "failed", "title": post.title if post else None, "body": post.text if post else None,
                     "error": f"{type(e).__name__}: {e}"})
        say(f"- {platform}: FAILED ({type(e).__name__}: {str(e)[:200]})")


def insert_image(md: str, heading: str, image_md: str) -> str:
    """Put the chart right after the paragraph that follows the named ## heading (or after the intro)."""
    lines = md.split("\n")
    want = heading.strip().lstrip("#").strip().lower()
    idx = next((i for i, l in enumerate(lines) if l.startswith("## ") and l[3:].strip().lower() == want), None)
    if idx is None:
        idx = next((i for i, l in enumerate(lines) if l.startswith("## ")), 0) - 1
    j = idx + 1
    while j < len(lines) and not lines[j].strip():
        j += 1
    while j < len(lines) and lines[j].strip() and not lines[j].startswith(("#", "|", "-", "*")):
        j += 1
    return "\n".join(lines[:j] + ["", image_md, ""] + lines[j:])


def post_blog(digest: dict, slot: str, recent: list[dict], today: dt.date, site_data: dict | None = None) -> None:
    base = {"platform": "blog", "season": digest["season"], "nfl_week": digest["week"], "theme": writer.BLOG_SLOTS[slot]["format"]}
    try:
        b = writer.write_blog(digest, slot, recent, db.recent_blog_titles())
        if site_data:
            b.markdown = seo.link_players(b.markdown, site_data)
        slug = re.sub(r"[^a-z0-9]+", "-", b.slug.lower()).strip("-")[:70] or f"week-{digest['week']}"
        eyebrow = f"Week {digest['week']} · {digest['season']}"
        cover = images.render_cover(b.cover_headline, eyebrow)
        chart = images.render_card(b.chart.model_dump(), f"Week {digest['week']} · PPR")
        row = {"slug": slug, "title": b.title[:140], "excerpt": b.description[:300], "body_md": b.markdown.strip()[:60000],
               "tags": [t[:40] for t in b.tags][:8], "status": config.BLOG_STATUS, "author_name": config.BLOG_AUTHOR, "kind": "article",
               "published_at": dt.datetime.now(dt.timezone.utc).isoformat() if config.BLOG_STATUS == "published" else None}
        if config.DRY_RUN:
            OUT.mkdir(exist_ok=True)
            (OUT / f"blog-{slug}.md").write_text(f"# {b.title}\n\n_{b.description}_\n\nTags: {', '.join(b.tags)}\n\n{b.markdown}")
            (OUT / "blog-cover.png").write_bytes(cover)
            (OUT / "blog-chart.png").write_bytes(chart)
            say(f"- blog: dry run, written to out/blog-{slug}.md")
            db.log_post({**base, "status": "skipped", "title": b.title, "body": b.description, "error": "dry run"})
            return
        row["cover_url"] = db.upload_image(f"blog/{today.isoformat()}-{slug}.png", cover)
        chart_url = db.upload_image(f"blog/{today.isoformat()}-{slug}-chart.png", chart)
        row["body_md"] = insert_image(row["body_md"], b.chart_after_heading, f"![{b.chart_alt}]({chart_url})")
        post_id, url = pub.blog_publish(row)
        say(f"- blog: {seo.indexnow([url, config.SITE_URL + 'forum/'])}")
        db.log_post({**base, "status": "posted", "title": b.title, "body": b.description, "url": url, "external_id": post_id,
                     "image_url": row["cover_url"]})
        say(f"- blog: {'published' if config.BLOG_STATUS == 'published' else 'saved as a draft in /write/'}: {url}")
    except Exception as e:
        traceback.print_exc()
        db.log_post({**base, "status": "failed", "error": f"{type(e).__name__}: {e}"})
        say(f"- blog: FAILED ({type(e).__name__}: {str(e)[:200]})")


def newsletter_due(today: dt.date) -> bool:
    target = today - dt.timedelta(days=today.weekday()) + dt.timedelta(days=config.NEWSLETTER_WEEKDAY)
    if today < target:
        return False
    last = db.last_success("email", title_prefix="Weekly:")
    return last is None or last.astimezone(TZ).date() < target


def send_welcomes() -> None:
    new = db.active_subscribers(only_unwelcomed=True)
    if not new:
        return
    try:
        n = mailer.send(new, mailer.WELCOME_SUBJECT, "What you'll get every Saturday, plus three tools to bookmark.",
                        mailer.welcome_body(db.latest_blog_post()))
        db.mark_welcomed([r["id"] for r in new])
        db.log_post({"platform": "email", "status": "posted", "title": f"Welcome: {n} new subscriber(s)", "body": mailer.WELCOME_SUBJECT})
        say(f"- email: welcomed {n} new subscriber(s)")
    except Exception as e:
        traceback.print_exc()
        db.log_post({"platform": "email", "status": "failed", "title": "Welcome", "error": f"{type(e).__name__}: {e}"})
        say(f"- email (welcome): FAILED ({type(e).__name__}: {str(e)[:200]})")


def send_newsletter(digest: dict, plan: dict, recent: list[dict], test_to: str = "") -> None:
    base = {"platform": "email", "season": digest["season"], "nfl_week": digest["week"], "theme": plan.get("summary")}
    try:
        nl = writer.write_newsletter(digest, plan, recent, db.latest_blog_post())
        if config.DRY_RUN:
            OUT.mkdir(exist_ok=True)
            page, text = mailer.render(nl.subject, nl.preheader, nl.body_md, "00000000-0000-0000-0000-000000000000")
            (OUT / "email.html").write_text(page)
            (OUT / "email.txt").write_text(f"Subject: {nl.subject}\nPreheader: {nl.preheader}\n\n{text}")
            say(f"- email: dry run, written to out/email.txt (subject: {nl.subject})")
            return
        if test_to:
            mailer.send([{"email": test_to, "token": "00000000-0000-0000-0000-000000000000"}], "[TEST] " + nl.subject, nl.preheader, nl.body_md)
            say(f"- email: test sent to {test_to} (subject: {nl.subject})")
            return
        subs = db.active_subscribers()
        if not subs:
            say("- email: no subscribers yet, nothing sent")
            return
        n = mailer.send(subs, nl.subject, nl.preheader, nl.body_md)
        db.log_post({**base, "status": "posted", "title": f"Weekly: {nl.subject}", "body": f"Sent to {n} subscribers.\n\n{nl.body_md}"})
        say(f"- email: weekly cheat sheet sent to {n} subscribers ({nl.subject})")
    except Exception as e:
        traceback.print_exc()
        db.log_post({**base, "status": "failed", "title": "Weekly", "error": f"{type(e).__name__}: {e}"})
        say(f"- email: FAILED ({type(e).__name__}: {str(e)[:200]})")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", default="", help="comma-separated: x,facebook,instagram,reddit,tiktok,blog,email")
    ap.add_argument("--test-email", default="", help="send this week's email only to this address (marked [TEST])")
    ap.add_argument("--force", action="store_true", help="post even if not due")
    ap.add_argument("--replan", action="store_true")
    ap.add_argument("--check", action="store_true", help="check each connected account's keys (reads only, posts nothing)")
    args = ap.parse_args()
    if args.check:
        results = pub.check_all()
        say("## Connection check")
        for line in results:
            say(line)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
                f.write("\n".join(summary) + "\n")
        if any("FAILED" in r for r in results):
            raise SystemExit(1)
        return
    if args.dry_run:
        config.DRY_RUN = True
    only = {s.strip() for s in args.only.split(",") if s.strip()}

    today = dt.datetime.now(TZ).date()
    site_data = data.fetch()
    digest = data.digest(site_data)
    recent = db.recent_posts()
    say(f"## Marketing run {today} · NFL Week {digest['week']} ({digest['phase']})" + (" · DRY RUN" if config.DRY_RUN else ""))
    plan = get_plan(digest, today, recent, args.replan)
    day = today_theme(plan, today)
    say(f"Today's theme ({day['pillar']}): {day['theme']}")

    for platform in SOCIAL + ["blog"]:
        if only and platform not in only:
            continue
        if not config.DRY_RUN and not CONFIGURED[platform]():
            say(f"- {platform}: not connected yet (no credentials), skipped")
            continue
        if platform == "blog":
            slot = blog_due(today) or (blog_slot_for(today) if args.force else None)
            if slot:
                post_blog(digest, slot, recent, today, site_data)
            else:
                say("- blog: not due today")
            continue
        if args.force or is_due(platform, today):
            post_social(platform, digest, day, recent, today)
        else:
            say(f"- {platform}: not due today")

    if not only or "email" in only or args.test_email:
        ok, why = mailer.configured()
        if not ok and not config.DRY_RUN:
            say(f"- email: not set up yet ({why}), skipped")
        else:
            if not config.DRY_RUN and not args.test_email:
                send_welcomes()
            if args.test_email or args.force or newsletter_due(today):
                send_newsletter(digest, plan, recent, test_to=args.test_email)

    if config.DRY_RUN and OUT.exists():
        # Print what would have gone out, so a dry run can be reviewed straight from the log.
        for f in sorted(OUT.iterdir()):
            if f.suffix in (".txt", ".md", ".json"):
                print(f"::group::{f.name}\n{f.read_text()}\n::endgroup::", flush=True)
                summary.append(f"\n<details><summary>{f.name}</summary>\n\n```\n{f.read_text()}\n```\n</details>")

    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write("\n".join(summary) + "\n")
    if any("FAILED" in s for s in summary):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
