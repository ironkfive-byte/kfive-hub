# -*- coding: utf-8 -*-
"""
공개 K-POP 음반·음원 차트 순위 자동 수집기 (collect_chart.py)
- 저작권·차단 안전 원칙: 비공개 API·앨범 커버 이미지 미사용, 사실 메타데이터만 수집
- 1순위: 써클차트(circlechart.kr) 공개 주간 앨범 차트
- 2순위(자동 폴백): Apple iTunes K-POP 공개 RSS 피드 (해외 IP 차단·개편 대비)
- 장애 격리: 모든 출처 실패 시 기존 data/chart_data.json을 보존하고 정상 종료(exit 0)
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

KST = ZoneInfo("Asia/Seoul")
BASE_DIR = Path(__file__).resolve().parent
CHART_DATA_PATH = BASE_DIR / "data" / "chart_data.json"
TOP_LIMIT = 30

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}


def now_kst_label() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")


def load_previous_ranks(path: Path) -> Dict[str, int]:
    """기존 chart_data.json에서 (artist::title) -> 이전 순위 맵 로드 (변동폭 자동 계산용)."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        prev_map: Dict[str, int] = {}
        for item in data.get("items", []):
            key = f"{str(item.get('artist', '')).strip().lower()}::{str(item.get('title', '')).strip().lower()}"
            if key and isinstance(item.get("rank"), int):
                prev_map[key] = item["rank"]
        return prev_map
    except Exception:
        return {}


def compute_delta(rank: int, artist: str, title: str, prev_ranks: Dict[str, int]) -> str:
    if not prev_ranks:
        return "-"
    key = f"{artist.strip().lower()}::{title.strip().lower()}"
    prev = prev_ranks.get(key)
    if prev is None:
        return "NEW"
    diff = prev - rank
    if diff > 0:
        return f"+{diff}"
    if diff < 0:
        return str(diff)
    return "-"


def format_circle_delta(row: dict) -> str:
    """써클차트 응답의 순위 변동 필드를 '+2 / -1 / NEW / -' 형식으로 정규화."""
    status = str(row.get("RankStatus") or row.get("rank_status") or "").strip().lower()
    change = str(row.get("RankChange") or row.get("rank_change") or "0").strip()
    if status in ("new", "n"):
        return "NEW"
    try:
        num = abs(int(change))
    except ValueError:
        return "-"
    if num == 0 or status in ("same", "s", ""):
        return "-"
    if status in ("up", "u", "+"):
        return f"+{num}"
    if status in ("down", "d", "-"):
        return f"-{num}"
    return "-"


def fetch_circle_weekly_album(limit: int = TOP_LIMIT) -> Tuple[str, str, List[Dict[str, Any]]]:
    """1순위: 써클차트(circlechart.kr) 공개 주간 앨범 차트 메타데이터 수집."""
    source_name = "Circle Chart Weekly Album"
    source_url = "https://circlechart.kr/page_chart/album.circle?termGbn=week"
    api_url = "https://circlechart.kr/data/api/chart/album"

    now = datetime.now(KST)
    iso_year, iso_week, _ = now.isocalendar()
    # 최근 주차가 아직 미집계일 수 있어 직전 주차까지 순차 시도
    candidate_weeks = [(iso_year, max(1, iso_week - 1)), (iso_year, max(1, iso_week - 2))]

    session = requests.Session()
    session.headers.update({**HEADERS, "Referer": source_url})

    for year, week in candidate_weeks:
        payload = {
            "nationGbn": "T",
            "serviceGbn": "ALL",
            "targetTime": f"{week:02d}",
            "hitYear": str(year),
            "termGbn": "week",
            "yearTime": "3",
        }
        resp = session.post(api_url, data=payload, timeout=15)
        resp.raise_for_status()
        body = resp.json()

        raw_list = body.get("List") or body.get("list") or {}
        rows = list(raw_list.values()) if isinstance(raw_list, dict) else (raw_list if isinstance(raw_list, list) else [])
        if not rows:
            continue

        items: List[Dict[str, Any]] = []
        for idx, row in enumerate(rows[:limit], 1):
            rank_raw = row.get("SERVICE_RANKING") or row.get("rank") or idx
            try:
                rank = int(rank_raw)
            except (TypeError, ValueError):
                rank = idx
            artist = str(row.get("ARTIST_NAME") or row.get("artist") or "").strip()
            title = str(row.get("ALBUM_NAME") or row.get("SONG_NAME") or row.get("title") or "").strip()
            if not artist or not title:
                continue
            items.append({
                "rank": rank,
                "artist": artist,
                "title": title,
                "delta": format_circle_delta(row),
                "detail_url": source_url,
            })

        if items:
            items.sort(key=lambda x: x["rank"])
            return source_name, source_url, items

    raise RuntimeError("써클차트 주간 앨범 응답이 비어 있습니다.")


def fetch_itunes_kpop_rss(prev_ranks: Dict[str, int], limit: int = TOP_LIMIT) -> Tuple[str, str, List[Dict[str, Any]]]:
    """2순위(폴백): Apple iTunes 공식 K-POP 공개 Top Albums RSS JSON 피드 (이미지 미수집)."""
    source_name = "iTunes K-POP Top Albums (KR)"
    source_url = "https://music.apple.com/kr/charts"
    rss_url = f"https://itunes.apple.com/kr/rss/topalbums/limit={limit}/genre=51/json"

    resp = requests.get(rss_url, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    data = resp.json()

    entries = data.get("feed", {}).get("entry", [])
    if isinstance(entries, dict):
        entries = [entries]
    if not entries:
        raise RuntimeError("iTunes K-POP RSS 항목이 비어 있습니다.")

    items: List[Dict[str, Any]] = []
    for rank, entry in enumerate(entries[:limit], 1):
        artist = str(entry.get("im:artist", {}).get("label", "")).strip()
        title = str(entry.get("im:name", {}).get("label", "")).strip()
        link_obj = entry.get("link")
        if isinstance(link_obj, list) and link_obj:
            detail_url = str(link_obj[0].get("attributes", {}).get("href", source_url)).strip()
        elif isinstance(link_obj, dict):
            detail_url = str(link_obj.get("attributes", {}).get("href", source_url)).strip()
        else:
            detail_url = source_url

        if not artist or not title:
            continue
        items.append({
            "rank": rank,
            "artist": artist,
            "title": title,
            "delta": compute_delta(rank, artist, title, prev_ranks),
            "detail_url": detail_url,
        })

    if not items:
        raise RuntimeError("iTunes K-POP RSS에서 유효한 순위 항목을 파싱하지 못했습니다.")
    return source_name, source_url, items


def notify_admin_chart_error(error_summary: str) -> None:
    """관리자 디스코드 웹훅이 설정된 경우 차트 수집 실패 경고만 비공개 발송."""
    webhook = os.getenv("DISCORD_ADMIN_WEBHOOK_URL", "").strip()
    if not webhook:
        return
    payload = {
        "username": "POB Collector Monitor",
        "embeds": [
            {
                "title": "🚨 [K-POP 차트 수집기] 모든 공개 차트 수집 실패 - 기존 데이터 유지",
                "description": f"```{error_summary[:500]}```",
                "color": 0xE74C3C,
                "footer": {"text": f"collect_chart.py · {now_kst_label()}"},
            }
        ],
    }
    try:
        requests.post(webhook, json=payload, timeout=10)
    except Exception:
        pass


def main() -> int:
    print("=" * 64)
    print(f" K-POP 공개 차트 순위 수집 시작 ({now_kst_label()})")
    print("=" * 64)

    prev_ranks = load_previous_ranks(CHART_DATA_PATH)
    errors: List[str] = []
    result: Optional[Tuple[str, str, List[Dict[str, Any]]]] = None

    # 1순위: 써클차트 공개 주간 앨범 차트
    try:
        result = fetch_circle_weekly_album(limit=TOP_LIMIT)
        print(f"[OK] 1순위 수집 성공: {result[0]} ({len(result[2])}건)")
    except Exception as exc:
        msg = f"Circle Chart 실패: {exc}"
        errors.append(msg)
        print(f"[WARN] {msg} -> 2순위 공개 RSS 폴백 시도")

    # 2순위: iTunes K-POP 공개 RSS 피드 폴백
    if result is None:
        try:
            result = fetch_itunes_kpop_rss(prev_ranks=prev_ranks, limit=TOP_LIMIT)
            print(f"[OK] 2순위 폴백 수집 성공: {result[0]} ({len(result[2])}건)")
        except Exception as exc:
            msg = f"iTunes K-POP RSS 실패: {exc}"
            errors.append(msg)
            print(f"[ERROR] {msg}")

    # 모든 출처 실패 시 기존 chart_data.json 유지 + 워크플로우 정상 종료(장애 격리)
    if result is None:
        summary = " / ".join(errors)
        print(f"[장애 격리] 차트 수집 실패로 기존 {CHART_DATA_PATH.name} 유지 후 정상 종료합니다.")
        notify_admin_chart_error(summary)
        return 0

    source_name, source_url, items = result
    output_payload = {
        "updated_at": now_kst_label(),
        "source_name": source_name,
        "source_url": source_url,
        "items": items,
    }

    CHART_DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    CHART_DATA_PATH.write_text(
        json.dumps(output_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[완료] {CHART_DATA_PATH} 저장 완료 ({source_name}, {len(items)}건)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
