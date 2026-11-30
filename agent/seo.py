"""Small SEO helpers: link player mentions to their pages, and tell IndexNow about new pages."""
from __future__ import annotations

import re

import requests

from . import config

LINK = re.compile(r"\[[^\]]*\]\([^)]*\)|https?://\S+")


def player_index(data: dict) -> list[tuple[str, str]]:
    """(name as written, page URL) for full names and unambiguous 'J. Smith' short names, longest first."""
    full, short = {}, {}
    for p in data.get("players", []):
        if not p.get("slug") or p.get("g", 0) < 3 or (p.get("ppg") or {}).get("ppr", 0) < 3:   # same rule as the site's player pages
            continue
        url = f"{config.SITE_URL}player/{p['slug']}/"
        full[p["name"]] = url
        parts = p["name"].split(" ", 1)
        if len(parts) == 2:
            short.setdefault(f"{parts[0][0]}. {parts[1]}", set()).add(url)
    pairs = list(full.items()) + [(n, next(iter(u))) for n, u in short.items() if len(u) == 1 and n not in full]
    return sorted(pairs, key=lambda x: -len(x[0]))


def link_players(md: str, data: dict, limit: int = 20) -> str:
    """Link the first mention of each player (outside headings, tables' header rows and existing links)."""
    linked_urls, count = set(), 0
    lines = md.split("\n")
    for name, url in player_index(data):
        if count >= limit or url in linked_urls:
            continue
        pat = re.compile(rf"(?<![\w\[/]){re.escape(name)}(?![\w\]])")
        for i, line in enumerate(lines):
            if line.lstrip().startswith(("#", "![")) or re.match(r"^\s*\|?\s*:?-{3,}", line):
                continue
            # only replace in the parts of the line that aren't already links
            pieces, last, done = [], 0, False
            for m in LINK.finditer(line):
                seg = line[last:m.start()]
                if not done:
                    seg, n = pat.subn(f"[{name}]({url})", seg, count=1)
                    done = n > 0
                pieces += [seg, m.group(0)]
                last = m.end()
            tail = line[last:]
            if not done:
                tail, n = pat.subn(f"[{name}]({url})", tail, count=1)
                done = n > 0
            if done:
                lines[i] = "".join(pieces) + tail
                linked_urls.add(url)
                count += 1
                break
    return "\n".join(lines)


def indexnow(urls: list[str]) -> str:
    """Submit URLs to IndexNow (Bing, Yandex, Seznam, Naver...). Returns a short status line; never raises."""
    host = re.sub(r"^https?://|/$", "", config.SITE_URL)
    try:
        r = requests.post("https://api.indexnow.org/indexnow", timeout=20, json={
            "host": host, "key": config.INDEXNOW_KEY, "keyLocation": f"{config.SITE_URL}{config.INDEXNOW_KEY}.txt", "urlList": urls})
        return f"IndexNow HTTP {r.status_code}"
    except requests.RequestException as e:
        return f"IndexNow failed: {type(e).__name__}"
