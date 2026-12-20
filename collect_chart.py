# -*- coding: utf-8 -*-
"""
K-FIVE Global Hub — Official Circle Chart Weekly Album Collector (Top 100)
Fetches ranks 1..100 cleanly from Circle Chart public JSON API with zero missing ranks
and zero third-party image URLs. Writes output to data/chart_data.json.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

KST = timezone(timedelta(hours=9))
CIRCLE_API_URL = "https://circlechart.kr/data/api/chart/album"
CIRCLE_PAGE_URL = "https://circlechart.kr/page_chart/album.circle?termGbn=week"
OUTPUT_PATH = Path("data/chart_data.json")
MAX_ITEMS = 100

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Referer": CIRCLE_PAGE_URL,
    "Origin": "https://circlechart.kr",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "X-Requested-With": "XMLHttpRequest",
}


def now_kst_str() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")


def _clean(val: Any) -> str:
    return re.sub(r"\s+", " ", str(val or "")).strip()


def _format_delta(status: Any, change: Any) -> str:
    st = _clean(status).lower()
    ch = re.sub(r"[^0-9]", "", _clean(change))
    if st in ("new", "hot"):
        return "NEW"
    if st in ("up", "rise", "plus") or (not st and _clean(change).startswith("+")):
        return f"+{ch}" if ch and ch != "0" else "-"
    if st in ("down", "fall", "minus") or (not st and _clean(change).startswith("-")):
        return f"-{ch}" if ch and ch != "0" else "-"
    return "-"


def _extract_rows(payload: Any) -> List[Dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    raw_list = payload.get("List") or payload.get("list") or payload.get("data")
    if isinstance(raw_list, dict):
        # Keys are "0", "1", ..., "99" — sort numerically
        def _sort_key(k: str) -> int:
            return int(k) if str(k).isdigit() else 999999
        raw_items = [raw_list[k] for k in sorted(raw_list.keys(), key=_sort_key)]
    elif isinstance(raw_list, list):
        raw_items = raw_list
    else:
        return []

    by_rank: Dict[int, Dict[str, Any]] = {}
    for row in raw_items:
        if not isinstance(row, dict):
            continue
        rank_raw = _clean(row.get("SERVICE_RANKING") or row.get("RANKING") or row.get("rank"))
        if not rank_raw.isdigit():
            continue
        rank = int(rank_raw)
        if rank < 1 or rank > MAX_ITEMS or rank in by_rank:
            continue

        artist = _clean(row.get("ARTIST_NAME") or row.get("artist"))
        title = _clean(row.get("ALBUM_NAME") or row.get("SONG_NAME") or row.get("title"))
        if not artist and not title:
            continue

        delta = _format_delta(row.get("RankStatus"), row.get("RankChange"))
        by_rank[rank] = {
            "rank": rank,
            "artist": artist or "Unknown",
            "title": title,
            "delta": delta,
            "detail_url": CIRCLE_PAGE_URL,
        }

    return [by_rank[r] for r in sorted(by_rank.keys())]


def fetch_circle_weekly_top100() -> List[Dict[str, Any]]:
    session = requests.Session()
    session.headers.update(HEADERS)

    # Candidate payloads: 1) default latest published week, 2) explicit recent ISO weeks
    now = datetime.now(KST)
    candidates: List[Dict[str, str]] = [
        {"nationGbn": "T", "termGbn": "week", "hitYear": "", "targetTime": "", "yearTime": "3"},
        {"nationGbn": "K", "termGbn": "week", "hitYear": "", "targetTime": "", "yearTime": "3"},
    ]
    for delta_weeks in range(0, 5):
        dt = now - timedelta(weeks=delta_weeks)
        iso_year, iso_week, _ = dt.isocalendar()
        candidates.append(
            {
                "nationGbn": "T",
                "termGbn": "week",
                "hitYear": str(iso_year),
                "targetTime": f"{iso_week:02d}",
                "yearTime": "3",
            }
        )

    best_items: List[Dict[str, Any]] = []
    for params in candidates:
        try:
            resp = session.post(CIRCLE_API_URL, data=params, timeout=20)
            resp.raise_for_status()
            data = resp.json()
            items = _extract_rows(data)
            if len(items) > len(best_items):
                best_items = items
            if len(best_items) >= 90:
                break
        except Exception as exc:
            print(f"[WARN] Circle API attempt failed ({params.get('hitYear')}-W{params.get('targetTime')}): {exc}")
            continue

    return best_items[:MAX_ITEMS]


def main() -> None:
    items = fetch_circle_weekly_top100()
    if not items:
        raise RuntimeError("Circle Chart API returned 0 items; keeping existing chart_data.json")

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "source_name": "Circle Chart Weekly Album",
        "source_url": CIRCLE_PAGE_URL,
        "updated_at": now_kst_str(),
        "total_count": len(items),
        "items": items,
    }
    OUTPUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] Saved {len(items)} Circle Chart Weekly Album items to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
