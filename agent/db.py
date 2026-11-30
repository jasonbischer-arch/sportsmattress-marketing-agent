"""Supabase access over its REST API (PostgREST and Storage), with the service-role key."""
from __future__ import annotations

import datetime as dt

import requests

from .config import SUPABASE_SERVICE_KEY, SUPABASE_URL


def _h(extra: dict | None = None) -> dict:
    h = {"apikey": SUPABASE_SERVICE_KEY}
    if SUPABASE_SERVICE_KEY.startswith("eyJ"):          # legacy service_role JWT; new sb_secret_ keys go in apikey only
        h["Authorization"] = f"Bearer {SUPABASE_SERVICE_KEY}"
    h.update(extra or {})
    return h


def enabled() -> bool:
    return bool(SUPABASE_SERVICE_KEY)


def _rest(method: str, table: str, params: dict | None = None, json=None, prefer: str = "") -> list:
    r = requests.request(method, f"{SUPABASE_URL}/rest/v1/{table}", params=params, json=json, timeout=30,
                         headers=_h({"Prefer": prefer} if prefer else None))
    if r.status_code >= 400:
        raise RuntimeError(f"Supabase {method} {table} -> {r.status_code}: {r.text[:400]}")
    return r.json() if r.text else []


def log_post(row: dict) -> None:
    if not enabled():
        print("[db] (no Supabase key) would log:", {k: row.get(k) for k in ("platform", "status", "url", "error")})
        return
    row = {k: v for k, v in row.items() if v is not None}
    if row.get("error"):
        row["error"] = str(row["error"])[:1000]
    _rest("POST", "marketing_posts", json=row, prefer="return=minimal")


def recent_posts(limit: int = 30) -> list[dict]:
    if not enabled():
        return []
    return _rest("GET", "marketing_posts", params={"select": "platform,status,title,body,created_at,theme",
                                                    "order": "created_at.desc", "limit": str(limit)})


def last_success(platform: str, title_prefix: str = "") -> dt.datetime | None:
    if not enabled():
        return None
    params = {"select": "created_at", "platform": f"eq.{platform}", "status": "eq.posted", "order": "created_at.desc", "limit": "1"}
    if title_prefix:
        params["title"] = f"like.{title_prefix}*"
    rows = _rest("GET", "marketing_posts", params=params)
    return dt.datetime.fromisoformat(rows[0]["created_at"].replace("Z", "+00:00")) if rows else None


def get_plan(season: int, nfl_week: int) -> dict | None:
    """The plan for this NFL week (plans follow the NFL week, which turns over on Tuesday morning)."""
    if not enabled():
        return None
    rows = _rest("GET", "marketing_plans", params={"select": "plan", "season": f"eq.{season}", "nfl_week": f"eq.{nfl_week}",
                                                    "order": "created_at.desc", "limit": "1"})
    return rows[0]["plan"] if rows else None


def save_plan(week_start: dt.date, season: int, week: int, plan: dict) -> None:
    if not enabled():
        return
    _rest("POST", "marketing_plans", json={"week_start": week_start.isoformat(), "season": season, "nfl_week": week, "plan": plan},
          prefer="resolution=merge-duplicates,return=minimal")


def get_token(platform: str) -> dict | None:
    if not enabled():
        return None
    rows = _rest("GET", "marketing_tokens", params={"select": "data", "platform": f"eq.{platform}"})
    return rows[0]["data"] if rows else None


def save_token(platform: str, data: dict) -> None:
    if not enabled():
        return
    _rest("POST", "marketing_tokens", json={"platform": platform, "data": data,
                                            "updated_at": dt.datetime.now(dt.timezone.utc).isoformat()},
          prefer="resolution=merge-duplicates,return=minimal")


def upload_image(path: str, data: bytes, content_type: str = "image/png") -> str:
    """Upload to the public 'marketing' bucket and return its public URL."""
    r = requests.post(f"{SUPABASE_URL}/storage/v1/object/marketing/{path}", data=data, timeout=60,
                      headers=_h({"Content-Type": content_type, "x-upsert": "true"}))
    if r.status_code >= 400:
        raise RuntimeError(f"Supabase storage upload {path} -> {r.status_code}: {r.text[:300]}")
    return f"{SUPABASE_URL}/storage/v1/object/public/marketing/{path}"


def slug_taken(slug: str) -> bool:
    return bool(_rest("GET", "posts", params={"select": "id", "slug": f"eq.{slug}"}))


def insert_blog_post(row: dict) -> dict:
    """Add a post to the site's blog (bypasses RLS with the service key). Returns the inserted row."""
    rows = _rest("POST", "posts", json=row, prefer="return=representation")
    return rows[0]


def recent_blog_titles(limit: int = 8) -> list[str]:
    if not enabled():
        return []
    rows = _rest("GET", "posts", params={"select": "title", "order": "created_at.desc", "limit": str(limit)})
    return [r["title"] for r in rows]


def active_subscribers(only_unwelcomed: bool = False) -> list[dict]:
    if not enabled():
        return []
    params = {"select": "id,email,token", "status": "eq.active", "order": "id"}
    if only_unwelcomed:
        params["welcomed_at"] = "is.null"
    return _rest("GET", "subscribers", params=params)


def mark_welcomed(ids: list[int]) -> None:
    if ids and enabled():
        _rest("PATCH", "subscribers", params={"id": f"in.({','.join(map(str, ids))})"},
              json={"welcomed_at": dt.datetime.now(dt.timezone.utc).isoformat()}, prefer="return=minimal")


def latest_blog_post() -> dict | None:
    if not enabled():
        return None
    rows = _rest("GET", "posts", params={"select": "title,slug", "status": "eq.published", "order": "published_at.desc", "limit": "1"})
    return rows[0] if rows else None
