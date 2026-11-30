"""Turn the site's live data.json into a compact fact sheet for the writer.

Every number in a post comes from here, so posts never invent stats. Rank 32 means the defense allows the
most fantasy points at that position (the best matchup for the offense); rank 1 is the toughest.
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import requests

from .config import DATA_URL, SITE_URL

TZ = ZoneInfo("America/New_York")   # kickoff times in data.json are Eastern

POSITIONS = ["QB", "RB", "WR", "TE"]
FMT = "ppr"


def fetch() -> dict:
    r = requests.get(DATA_URL, timeout=30, headers={"User-Agent": "sportsmattress-marketing-agent"})
    r.raise_for_status()
    return r.json()


def upcoming(kick: str | None) -> bool:
    """True if this week's game hasn't kicked off yet (games already played are dropped from the fact sheet)."""
    if not kick:
        return False
    try:
        return dt.datetime.fromisoformat(kick).replace(tzinfo=TZ) > dt.datetime.now(TZ)
    except ValueError:
        return True


def _matchups(data: dict, pos: str) -> list[dict]:
    rows = []
    for row in data["positions"][pos]["rows"]:
        d = row.get("def") or {}
        if not row.get("opp") or not d.get("rank") or not upcoming(row.get("kick")):
            continue
        rows.append({
            "team": row["team"], "players": row["players"], "opp": row["opp"], "away": row["away"], "kick": row.get("kick"),
            "opp_rank": d["rank"][FMT], "opp_allows_ppg": d["fppg"][FMT],
            "last_week": d.get("pa") and {"pts": d["pa"]["pts"][FMT], "who": d["pa"].get("who"), "vs": d["pa"].get("vs")},
        })
    rows.sort(key=lambda r: -r["opp_rank"])
    return rows


def _usage_risers(data: dict, n: int = 8) -> list[dict]:
    out = []
    for p in data["players"]:
        s, r = p.get("season") or {}, p.get("recent") or {}
        if p.get("g", 0) < 4 or (p.get("inj") or {}).get("status") in ("IR", "Out"):
            continue
        key = "rushShare" if p["pos"] == "RB" else "tgtShare"
        if p["pos"] == "QB" or s.get(key) is None or r.get(key) is None:
            continue
        delta = r[key] - s[key]
        out.append({"name": p["name"], "pos": p["pos"], "team": p["team"],
                    "opp": p.get("opp") if upcoming(p.get("kick")) else None, "metric": key,
                    "season": round(s[key], 3), "last3": round(r[key], 3), "change": round(delta, 3),
                    "snap_recent": r.get("snap"), "ppg": p["ppg"].get(FMT), "l3_ppg": (p.get("l3") or {}).get(FMT)})
    out.sort(key=lambda x: -x["change"])
    return out[:n]


def _share_risers(data: dict, key: str, positions: tuple, n: int = 8, min_recent: float = 0.0) -> list[dict]:
    """Biggest jumps in a usage share (last 3 games vs season) among healthy players."""
    out = []
    for p in data["players"]:
        if p["pos"] not in positions or p.get("g", 0) < 4 or (p.get("inj") or {}).get("status") in ("IR", "Out"):
            continue
        s, r = p.get("season") or {}, p.get("recent") or {}
        if s.get(key) is None or r.get(key) is None or r[key] < min_recent:
            continue
        out.append({"name": p["name"], "pos": p["pos"], "team": p["team"], "next_opp": p.get("opp") if upcoming(p.get("kick")) else None,
                    "season": round(s[key], 3), "last3": round(r[key], 3), "change": round(r[key] - s[key], 3),
                    "snap_last3": r.get("snap"), "ppg": p["ppg"].get(FMT), "l3_ppg": (p.get("l3") or {}).get(FMT),
                    "pos_rank_hint": "low" if p["ppg"].get(FMT, 0) < 10 else "mid" if p["ppg"].get(FMT, 0) < 15 else "high"})
    out.sort(key=lambda x: -x["change"])
    return out[:n]


def _hot_cold(data: dict, n: int = 6) -> tuple[list[dict], list[dict]]:
    pool = []
    for p in data["players"]:
        ppg, l3 = p["ppg"].get(FMT), (p.get("l3") or {}).get(FMT)
        if not ppg or not l3 or p.get("g", 0) < 5 or ppg < 8:
            continue
        pool.append({"name": p["name"], "pos": p["pos"], "team": p["team"],
                     "opp": p.get("opp") if upcoming(p.get("kick")) else None,
                     "season_ppg": ppg, "last3_ppg": l3, "diff": round(l3 - ppg, 1)})
    pool.sort(key=lambda x: -x["diff"])
    return pool[:n], pool[::-1][:n]


def _playoff_schedule(data: dict, weeks=(15, 16, 17), n: int = 6) -> dict:
    """Weeks 15-17 (fantasy playoffs) strength of schedule by position: the average PPR points per game that each
    team's playoff opponents allow to that position. Higher = easier."""
    if data["week"] > max(weeks):
        return {}
    out = {}
    for pos in POSITIONS:
        allowed = {t: v["fppg"][FMT] for t, v in data["defenses"][pos].items()}
        rows = []
        for team, t in data["teams"].items():
            opps = [(w, o) for w, o, *_ in t.get("sched", []) if w in weeks and o in allowed]
            if len(opps) < 2:                                     # skip teams with a playoff-week bye
                continue
            avg = sum(allowed[o] for _, o in opps) / len(opps)
            rows.append({"team": team, "opponents": [f"Wk{w} {o}" for w, o in opps], "avg_allowed": round(avg, 2)})
        rows.sort(key=lambda r: -r["avg_allowed"])
        out[pos] = {"easiest": rows[:n], "hardest": rows[-4:][::-1]}
    return out


def digest(data: dict) -> dict:
    """The facts the writer may use this week."""
    teams = data["teams"]
    slate = sorted(({"team": t, "opp": v.get("opp"), "implied_pts": v.get("implied"), "total": v.get("total"),
                     "spread": v.get("spread"), "kick": v.get("kick"), "weather": v.get("wx")}
                    for t, v in teams.items() if v.get("opp") and v.get("implied") and upcoming(v.get("kick"))), key=lambda g: -(g["implied_pts"] or 0))
    injuries = [{"name": p["name"], "pos": p["pos"], "team": p["team"], "status": p["inj"].get("status"),
                 "injury": p["inj"].get("injury")}
                for p in data["players"] if p.get("inj") and p["inj"].get("status") not in ("IR",) and p.get("depth", 9) <= 2
                and upcoming(p.get("kick"))]
    hot, cold = _hot_cold(data)
    out = {
        "season": data["season"], "week": data["week"], "phase": data.get("phase"), "scoring": "PPR", "updated": data["updated"],
        "now_eastern": dt.datetime.now(TZ).strftime("%A %Y-%m-%d %H:%M"),
        "note": "Only games that haven't kicked off yet are listed. Never write about a game that has already been played "
                "as if it's upcoming. opp is null when the player's game this week is already over.",
        "site": SITE_URL,
        "links": {"matchups": SITE_URL + "qb/", "rb": SITE_URL + "rb/", "wr": SITE_URL + "wr/", "te": SITE_URL + "te/",
                  "start_sit": SITE_URL + "start-sit/", "trade": SITE_URL + "trade/", "players": SITE_URL + "players/",
                  "schedule": SITE_URL + "schedule/", "teams": SITE_URL + "teams/", "forum": SITE_URL + "forum/"},
        "rank_note": "opp_rank 32 = defense allows the MOST points at that position (great matchup); 1 = toughest.",
        "best_matchups": {pos: _matchups(data, pos)[:6] for pos in POSITIONS},
        "toughest_matchups": {pos: _matchups(data, pos)[-4:] for pos in POSITIONS},
        "highest_implied_team_totals": slate[:8],
        "usage_risers": _usage_risers(data),
        "target_share_risers": _share_risers(data, "tgtShare", ("WR", "TE", "RB"), min_recent=0.12),
        "rush_share_risers": _share_risers(data, "rushShare", ("RB",), n=6, min_recent=0.25),
        "snap_share_risers": _share_risers(data, "snap", ("WR", "TE", "RB"), n=6, min_recent=0.5),
        "usage_note": "Shares are last 3 games vs season. We don't know league roster rates, so frame adds as 'grab him if he's available'. pos_rank_hint: low (<10 PPG) players are the likeliest to be on waivers.",
        "hot_last_3": hot, "cold_last_3": cold,
        "injury_watch": injuries[:15],
        "playoff_schedule_weeks_15_17": _playoff_schedule(data),
    }
    return out
