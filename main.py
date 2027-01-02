# -*- coding: utf-8 -*-
"""
K-POP 글로벌 특전(POB)·팬싸·럭키드로우 비교 허브(chart.i-5.co.kr) 자동 수집기
- sites.json 기반 플러그인 실행 + 사이트별 완전 장애 격리
- config/manual_events.json 수동 이벤트 자동 병합 + 상단 고정 정렬
- 디스코드 웹훅(Discord Webhook) Embed 알림 (글로벌 팬덤 채널 / 관리자 에러 경보 분리)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import List

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from core.base_parser import ParserError
from core.models import PobEvent, now_kst_str
from core.notifier import DiscordNotifier
from core.storage import EventStorage
from parsers import get_parser

BASE_DIR = Path(__file__).resolve().parent
SITES_CONFIG_PATH = BASE_DIR / "config" / "sites.json"
MANUAL_EVENTS_PATH = BASE_DIR / "config" / "manual_events.json"
OUTPUT_DATA_PATH = BASE_DIR / "data" / "pob_data.json"
RUN_STATUS_PATH = BASE_DIR / "data" / "run_status.json"


def main() -> int:
    if not SITES_CONFIG_PATH.exists():
        print(f"[치명적 오류] 설정 파일이 없습니다: {SITES_CONFIG_PATH}")
        return 1

    cfg = json.loads(SITES_CONFIG_PATH.read_text(encoding="utf-8"))
    global_settings = cfg.get("global_settings", {})
    sites = cfg.get("sites", [])

    notifier = DiscordNotifier(
        hub_base_url=global_settings.get("hub_base_url", "https://chart.i-5.co.kr")
    )
    storage = EventStorage(OUTPUT_DATA_PATH, MANUAL_EVENTS_PATH)

    all_collected: List[PobEvent] = []
    site_statuses = []

    print("=" * 64)
    print(f" K-POP POB 허브 데이터 수집 시작 ({now_kst_str()} KST)")
    print("=" * 64)

    for site in sites:
        store_name = site.get("store_name", site.get("id", "Unknown"))
        if not site.get("enabled", True):
            print(f"[-] {store_name}: 비활성화(enabled=false) - 건너뜀")
            continue

        # 사이트별 완전 장애 격리 블록
        try:
            parser = get_parser(site, global_settings)
            events = parser.collect()
            all_collected.extend(events)
            site_statuses.append({
                "id": site["id"],
                "store_name": store_name,
                "status": "ok",
                "collected_count": len(events),
                "error": None,
                "checked_at": now_kst_str(),
            })
            print(f"[OK] {store_name}: {len(events)}건 수집 성공")
        except (ParserError, Exception) as exc:
            err_msg = str(exc)
            site_statuses.append({
                "id": site.get("id", "unknown"),
                "store_name": store_name,
                "status": "error",
                "collected_count": 0,
                "error": err_msg,
                "checked_at": now_kst_str(),
            })
            print(f"[ERROR] {store_name}: 수집 실패 -> {err_msg}")
            notifier.notify_admin_error(store_name, err_msg)

    # 기존 데이터 + 자동 수집 + 수동 이벤트(K-FIVE 단독 등) 병합·정렬·저장
    merged, newly_added = storage.merge_and_save(all_collected)

    # 실행 상태 로그 병합 저장 (로컬 PC 수집기가 기록한 국내 몰 상태를 덮어쓰지 않고 보존 + id 키 통일)
    RUN_STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    existing_rs_sites = []
    if RUN_STATUS_PATH.exists():
        try:
            prev_rs = json.loads(RUN_STATUS_PATH.read_text(encoding="utf-8"))
            existing_rs_sites = prev_rs.get("sites") or prev_rs.get("results") or []
        except Exception:
            existing_rs_sites = []

    updated_map = {s["id"]: s for s in site_statuses if s.get("id")}
    merged_rs_sites = []
    seen_rs_ids = set()
    for prev_s in existing_rs_sites:
        sid = prev_s.get("id") or prev_s.get("site_id")
        if not sid or sid in seen_rs_ids:
            continue
        seen_rs_ids.add(sid)
        if sid in updated_map:
            merged_rs_sites.append(updated_map[sid])
        else:
            norm_s = dict(prev_s)
            norm_s["id"] = sid
            norm_s.pop("site_id", None)
            merged_rs_sites.append(norm_s)
    for s in site_statuses:
        sid = s.get("id")
        if sid and sid not in seen_rs_ids:
            seen_rs_ids.add(sid)
            merged_rs_sites.append(s)

    now_str = now_kst_str()
    RUN_STATUS_PATH.write_text(
        json.dumps(
            {
                "updated_at": now_str,
                "last_run_at": now_str,
                "total_events": len(merged),
                "newly_added_count": len(newly_added),
                "sites": merged_rs_sites,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # 신규 이벤트 글로벌 팬덤 채널 디스코드 Embed 알림 발송
    if newly_added:
        print(f"\n[알림] 신규 이벤트 {len(newly_added)}건 감지 -> 디스코드 팬덤 채널 발송")
        notifier.notify_new_events(newly_added)
    else:
        print("\n[안내] 이번 회차 신규 감지 이벤트 없음")

    print("-" * 64)
    print(f"수집 완료 | 누적 {len(merged)}건 / 이번 신규 {len(newly_added)}건 | 저장: {OUTPUT_DATA_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
