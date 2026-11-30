"""The weekly "Sunday cheat sheet" email and the welcome email, sent through Resend.

Subscribers sign up on sportsmattress.io (Supabase table `subscribers`). Every email carries a personal unsubscribe
link (sportsmattress.io/unsubscribe/?t=<token>), a List-Unsubscribe header and the sender's postal address, which
US law (CAN-SPAM) requires in marketing email.
"""
from __future__ import annotations

import html
import re

import markdown as md
import requests

from . import config

RESEND = "https://api.resend.com"
BG, INK, MUTED, LINE, ACCENT = "#f2f4f8", "#141c2a", "#5a6680", "#dde2ec", "#1f4fa8"
SCALE = "linear-gradient(90deg,#e67c73,#f6b26b 35%,#ffd966 60%,#57bb8a)"


def configured() -> tuple[bool, str]:
    if not config.RESEND_API_KEY:
        return False, "no RESEND_API_KEY"
    if not config.MAILING_ADDRESS:
        return False, "no MAILING_ADDRESS (a postal address is required in marketing email)"
    return True, ""


def unsubscribe_url(token: str) -> str:
    return f"{config.SITE_URL}unsubscribe/?t={token}"


def _inline(html_body: str) -> str:
    """Email clients ignore <style> blocks, so style the Markdown output inline."""
    rules = {
        "h2": f"font:800 22px/1.2 'Barlow Condensed','Arial Narrow',Arial,sans-serif;text-transform:uppercase;letter-spacing:.02em;color:{INK};margin:28px 0 8px",
        "p": f"margin:0 0 14px;font:16px/1.6 Arial,Helvetica,sans-serif;color:{INK}",
        "li": f"margin:0 0 8px;font:16px/1.55 Arial,Helvetica,sans-serif;color:{INK}",
        "ul": "margin:0 0 14px;padding-left:22px",
        "a": f"color:{ACCENT};text-decoration:underline",
        "table": f"border-collapse:collapse;width:100%;margin:6px 0 16px;font:14px/1.4 Arial,Helvetica,sans-serif",
        "th": f"text-align:left;border-bottom:2px solid {LINE};padding:6px 8px;color:{MUTED}",
        "td": f"border-bottom:1px solid {LINE};padding:6px 8px;color:{INK}",
        "strong": f"color:{INK}",
    }
    for tag, style in rules.items():
        html_body = re.sub(rf"<{tag}(\s[^>]*)?>", lambda m, t=tag, s=style: f'<{t}{m.group(1) or ""} style="{s}">', html_body)
    return html_body


def render(subject: str, preheader: str, body_md: str, token: str) -> tuple[str, str]:
    """Returns (html, text) for one recipient."""
    unsub = unsubscribe_url(token)
    body = _inline(md.markdown(html.escape(body_md, quote=False), extensions=["tables", "sane_lists"]))
    address = html.escape(config.MAILING_ADDRESS)
    page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(subject)}</title></head>
<body style="margin:0;padding:0;background:{BG}">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">{html.escape(preheader)}&#8199;&#65279;&#847;&#8199;&#65279;&#847;</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{BG}"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;background:#ffffff;border:1px solid {LINE};border-radius:12px;overflow:hidden">
<tr><td style="height:6px;background:#57bb8a;background-image:{SCALE}"></td></tr>
<tr><td style="background:#111a2a;padding:20px 28px">
  <a href="{config.SITE_URL}" style="font:800 26px/1 'Barlow Condensed','Arial Narrow',Arial,sans-serif;letter-spacing:.02em;text-transform:uppercase;color:#ffd966;text-decoration:none">The Sports Mattress</a>
  <div style="font:13px/1.4 Arial,Helvetica,sans-serif;color:#9aa6bc;margin-top:6px">Matchups you can sleep on.</div>
</td></tr>
<tr><td style="padding:24px 28px 8px">{body}</td></tr>
<tr><td style="padding:8px 28px 28px">
  <a href="{config.SITE_URL}" style="display:inline-block;background:#141c2a;color:#ffffff;text-decoration:none;font:700 15px/1 Arial,Helvetica,sans-serif;padding:13px 20px;border-radius:8px">See this week's matchup charts</a>
</td></tr>
<tr><td style="border-top:1px solid {LINE};padding:18px 28px;font:12px/1.6 Arial,Helvetica,sans-serif;color:{MUTED}">
  You're getting this because you signed up at sportsmattress.io.
  <a href="{unsub}" style="color:{MUTED}">Unsubscribe</a> any time.<br>
  The Sports Mattress · {address}<br>
  For entertainment and research only. Not betting advice. Not affiliated with the NFL.
</td></tr></table></td></tr></table></body></html>"""
    text = (f"{body_md}\n\nThis week's matchup charts: {config.SITE_URL}\n\n---\n"
            f"You're getting this because you signed up at sportsmattress.io.\nUnsubscribe: {unsub}\n"
            f"The Sports Mattress · {config.MAILING_ADDRESS}\n")
    return page, text


def send(recipients: list[dict], subject: str, preheader: str, body_md: str) -> int:
    """Send to [{email, token}] in batches of 100. Returns how many were accepted."""
    sent = 0
    for i in range(0, len(recipients), 100):
        batch = []
        for r in recipients[i:i + 100]:
            page, text = render(subject, preheader, body_md, r["token"])
            batch.append({
                "from": config.EMAIL_FROM, "to": [r["email"]], "reply_to": config.EMAIL_REPLY_TO,
                "subject": subject, "html": page, "text": text,
                "headers": {"List-Unsubscribe": f"<{unsubscribe_url(r['token'])}>, <mailto:{config.EMAIL_REPLY_TO}?subject=unsubscribe>"},
            })
        resp = requests.post(f"{RESEND}/emails/batch", json=batch, timeout=60,
                             headers={"Authorization": f"Bearer {config.RESEND_API_KEY}"})
        if resp.status_code >= 400:
            raise RuntimeError(f"Resend -> {resp.status_code}: {resp.text[:400]}")
        sent += len(batch)
    return sent


WELCOME_SUBJECT = "You're in: the Sunday cheat sheet starts this Saturday"


def welcome_body(latest_post: dict | None) -> str:
    read = (f"\n\nWhile you wait, here's our latest: **[{latest_post['title']}]({config.SITE_URL}forum/{latest_post['slug']}/)**"
            if latest_post else "")
    return (
        "## Thanks for signing up\n\n"
        "Every Saturday at 6pm Eastern during the season you'll get one short email: the best matchups at every "
        "position, whose usage is climbing, the injury news that matters and our close start/sit calls. It's built on "
        "the same numbers as our matchup charts, so every call comes with the stat behind it."
        f"{read}\n\n"
        "## Three tools worth bookmarking\n\n"
        f"- **[Matchup charts]({config.SITE_URL}qb/)**: every defense ranked by what it allows to each position.\n"
        f"- **[Start / Sit]({config.SITE_URL}start-sit/)**: compare any two players and get a verdict with reasons.\n"
        f"- **[Trade Analyzer]({config.SITE_URL}trade/)**: see who wins a trade, including fantasy playoff schedules.\n\n"
        "Hit reply any time. A real person reads it."
    )
