"""Publishing to each platform through its official API.

Each publisher has configured() and publish(...) -> (external_id, public_url).
"""
from __future__ import annotations

import time

import requests
from requests_oauthlib import OAuth1Session

from . import db
from .config import META, REDDIT, SITE_URL, TIKTOK, X

UA = "web:sportsmattress-marketing:1.0 (by The Sports Mattress)"


def _check(r: requests.Response) -> dict:
    if r.status_code >= 400:
        raise RuntimeError(f"{r.request.method} {r.url.split('?')[0]} -> {r.status_code}: {r.text[:500]}")
    return r.json() if r.text else {}


# ------------------------------------------------------------------ X

def x_configured() -> bool:
    return all(X.values())


def x_publish(text: str) -> tuple[str, str]:
    s = OAuth1Session(X["api_key"], X["api_secret"], X["access_token"], X["access_secret"])
    data = _check(s.post("https://api.x.com/2/tweets", json={"text": text}, timeout=30))
    tid = data["data"]["id"]
    return tid, f"https://x.com/i/web/status/{tid}"


# ------------------------------------------------------------------ Reddit

def reddit_configured() -> bool:
    return all(REDDIT.values())


def reddit_publish(title: str, text: str) -> tuple[str, str]:
    tok = _check(requests.post("https://www.reddit.com/api/v1/access_token", timeout=30,
                               auth=(REDDIT["client_id"], REDDIT["client_secret"]), headers={"User-Agent": UA},
                               data={"grant_type": "password", "username": REDDIT["username"], "password": REDDIT["password"]}))
    if "access_token" not in tok:
        raise RuntimeError(f"Reddit login failed: {tok}")
    r = _check(requests.post("https://oauth.reddit.com/api/submit", timeout=30,
                             headers={"User-Agent": UA, "Authorization": f"bearer {tok['access_token']}"},
                             data={"sr": REDDIT["subreddit"], "kind": "self", "title": title[:300], "text": text,
                                   "api_type": "json", "resubmit": "true", "sendreplies": "true"}))
    errors = r.get("json", {}).get("errors")
    if errors:
        raise RuntimeError(f"Reddit rejected the post: {errors}")
    d = r["json"]["data"]
    return d.get("name", ""), d.get("url", "")


# ------------------------------------------------------------------ Facebook and Instagram (Meta Graph API)

def _graph(path: str) -> str:
    return f"https://graph.facebook.com/{META['graph_version']}/{path}"


def facebook_configured() -> bool:
    return bool(META["page_id"] and META["page_token"])


def facebook_publish(text: str, image_url: str) -> tuple[str, str]:
    d = _check(requests.post(_graph(f"{META['page_id']}/photos"), timeout=60,
                             data={"url": image_url, "caption": text, "access_token": META["page_token"]}))
    post_id = d.get("post_id") or d["id"]
    return post_id, f"https://www.facebook.com/{post_id}"


def instagram_configured() -> bool:
    return bool(META["ig_user_id"] and META["page_token"])


def instagram_publish(caption: str, image_url: str) -> tuple[str, str]:
    tok = META["page_token"]
    c = _check(requests.post(_graph(f"{META['ig_user_id']}/media"), timeout=60,
                             data={"image_url": image_url, "caption": caption, "access_token": tok}))
    cid = c["id"]
    for _ in range(20):                       # wait for Instagram to fetch and process the image
        st = _check(requests.get(_graph(cid), params={"fields": "status_code", "access_token": tok}, timeout=30))
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") == "ERROR":
            raise RuntimeError(f"Instagram could not process the image: {st}")
        time.sleep(3)
    p = _check(requests.post(_graph(f"{META['ig_user_id']}/media_publish"), timeout=60,
                             data={"creation_id": cid, "access_token": tok}))
    mid = p["id"]
    link = _check(requests.get(_graph(mid), params={"fields": "permalink", "access_token": tok}, timeout=30))
    return mid, link.get("permalink", "")


# ------------------------------------------------------------------ TikTok (Content Posting API)

def tiktok_configured() -> bool:
    return bool(TIKTOK["client_key"] and TIKTOK["client_secret"] and (TIKTOK["refresh_token"] or db.get_token("tiktok")))


def _tiktok_access_token() -> str:
    # TikTok rotates refresh tokens, so the newest one lives in Supabase; the secret is only the first one.
    stored = db.get_token("tiktok") or {}
    refresh = stored.get("refresh_token") or TIKTOK["refresh_token"]
    d = _check(requests.post("https://open.tiktokapis.com/v2/oauth/token/", timeout=30,
                             headers={"Content-Type": "application/x-www-form-urlencoded"},
                             data={"client_key": TIKTOK["client_key"], "client_secret": TIKTOK["client_secret"],
                                   "grant_type": "refresh_token", "refresh_token": refresh}))
    if "access_token" not in d:
        raise RuntimeError(f"TikTok token refresh failed: {d}")
    db.save_token("tiktok", {"refresh_token": d.get("refresh_token", refresh), "open_id": d.get("open_id")})
    return d["access_token"]


def tiktok_publish(caption: str, video: bytes) -> tuple[str, str]:
    token = _tiktok_access_token()
    h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}
    info = _check(requests.post("https://open.tiktokapis.com/v2/post/publish/creator_info/query/", headers=h, timeout=30))
    options = (info.get("data") or {}).get("privacy_level_options") or []
    privacy = TIKTOK["privacy"] if TIKTOK["privacy"] in options else ("SELF_ONLY" if "SELF_ONLY" in options else options[0])
    init = _check(requests.post("https://open.tiktokapis.com/v2/post/publish/video/init/", headers=h, timeout=30, json={
        "post_info": {"title": caption[:2200], "privacy_level": privacy, "disable_comment": False,
                      "disable_duet": False, "disable_stitch": False},
        "source_info": {"source": "FILE_UPLOAD", "video_size": len(video), "chunk_size": len(video), "total_chunk_count": 1},
    }))
    data = init["data"]
    up = requests.put(data["upload_url"], data=video, timeout=120,
                      headers={"Content-Type": "video/mp4", "Content-Range": f"bytes 0-{len(video) - 1}/{len(video)}"})
    if up.status_code >= 400:
        raise RuntimeError(f"TikTok upload failed: {up.status_code} {up.text[:300]}")
    return data["publish_id"], f"https://www.tiktok.com/ (publish_id {data['publish_id']}, privacy {privacy})"


# ------------------------------------------------------------------ Blog (the site's own blog in Supabase)

def blog_configured() -> bool:
    return db.enabled()


def blog_publish(row: dict) -> tuple[str, str]:
    base = row["slug"]
    for n in range(2, 20):                    # slugs are unique; add -2, -3... if this one is taken
        if not db.slug_taken(row["slug"]):
            break
        row["slug"] = f"{base}-{n}"
    saved = db.insert_blog_post(row)
    return saved["id"], f"{SITE_URL}forum/{saved['slug']}/"


# ------------------------------------------------------------------ connection check (reads only, never posts)

def check_all() -> list[str]:
    out = []

    def run(name, configured, fn):
        if not configured():
            out.append(f"- {name}: not connected (no keys)")
            return
        try:
            out.append(f"- {name}: OK, {fn()}")
        except Exception as e:
            out.append(f"- {name}: FAILED, {type(e).__name__}: {str(e)[:300]}")

    def fb():
        d = _check(requests.get(_graph(META["page_id"]), params={"fields": "name", "access_token": META["page_token"]}, timeout=30))
        dbg = _check(requests.get(_graph("me"), params={"fields": "id,name", "access_token": META["page_token"]}, timeout=30))
        kind = "Page token" if dbg.get("id") == META["page_id"] else "NOT a Page token (use the access_token from me/accounts)"
        return f"page '{d.get('name')}', {kind}"

    def ig():
        d = _check(requests.get(_graph(META["ig_user_id"]), params={"fields": "username", "access_token": META["page_token"]}, timeout=30))
        return f"@{d.get('username')}"

    def rd():
        tok = _check(requests.post("https://www.reddit.com/api/v1/access_token", timeout=30, auth=(REDDIT["client_id"], REDDIT["client_secret"]),
                                   headers={"User-Agent": UA}, data={"grant_type": "password", "username": REDDIT["username"], "password": REDDIT["password"]}))
        if "access_token" not in tok:
            raise RuntimeError(str(tok))
        return f"logged in as u/{REDDIT['username']}, will post to {REDDIT['subreddit']}"

    def tt():
        token = _tiktok_access_token()
        info = _check(requests.post("https://open.tiktokapis.com/v2/post/publish/creator_info/query/", timeout=30,
                                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}))
        d = info.get("data") or {}
        return f"@{d.get('creator_username')}, privacy options {d.get('privacy_level_options')}"

    def xx():
        s = OAuth1Session(X["api_key"], X["api_secret"], X["access_token"], X["access_secret"])
        d = _check(s.get("https://api.x.com/2/users/me", timeout=30))
        return f"@{d['data']['username']}"

    run("facebook", facebook_configured, fb)
    run("instagram", instagram_configured, ig)
    run("reddit", reddit_configured, rd)
    run("tiktok", tiktok_configured, tt)
    run("x", x_configured, xx)
    return out
