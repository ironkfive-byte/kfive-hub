# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from core.models import PobEvent, compute_status, make_unique_id, now_kst, now_kst_str
from core.normalizer import is_valid_kpop_event

# Unrefreshed no-deadline events older than this many days auto-expire to prevent 403/404 zombies (e.g. Everline)
STALE_NO_DEADLINE_MAX_DAYS = 3


def _has_past_title_date(title: str, today_date: datetime.date) -> bool:
    t = str(title or "")
    m = re.search(r"(?:20)?(2[5-7])[/.\-](0?[1-9]|1[0-2])[/.\-](0?[1-9]|[12]\d|3[01])", t)
    if m:
        try:
            if datetime.date(2000 + int(m.group(1)), int(m.group(2)), int(m.group(3))) < today_date:
                return True
        except ValueError:
            pass
    m2 = re.search(r"[\[\(](2[5-7])(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])[\]\)]", t)
    if m2:
        try:
            if datetime.date(2000 + int(m2.group(1)), int(m2.group(2)), int(m2.group(3))) < today_date:
                return True
        except ValueError:
            pass
    return False


def _parse_collected_date(collected_at: Optional[str]) -> Optional[datetime.date]:
    if not collected_at:
        return None
    m = re.search(r"(20\d{2})-(\d{2})-(\d{2})", str(collected_at))
    if not m:
        return None
    try:
        return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


class EventStorage:
    """
    pob_data.json 저장·병합·중복 제거·신규 감지·잡음 필터링·종료/좀비 자동 정리·수동 이벤트 병합 담당.
    """

    def __init__(self, data_path: Path, manual_events_path: Path):
        self.data_path = data_path
        self.manual_events_path = manual_events_path

    def load_existing(self) -> Dict[str, PobEvent]:
        if not self.data_path.exists():
            return {}
        raw = json.loads(self.data_path.read_text(encoding="utf-8"))
        items = raw.get("events", raw) if isinstance(raw, dict) else raw
        result: Dict[str, PobEvent] = {}
        for row in items:
            ev = PobEvent.from_dict(row)
            if not is_valid_kpop_event(
                ev.album_title,
                ev.artist,
                ev.pob_summary,
                is_kfive_exclusive=ev.is_kfive_exclusive,
            ):
                continue
            result[ev.unique_id] = ev
        return result

    def load_manual_events(self) -> List[PobEvent]:
        if not self.manual_events_path.exists():
            return []
        raw = json.loads(self.manual_events_path.read_text(encoding="utf-8"))
        items = raw.get("events", raw) if isinstance(raw, dict) else raw
        now = now_kst()
        events: List[PobEvent] = []
        for row in items:
            if not row.get("enabled", True):
                continue
            uid = row.get("unique_id") or make_unique_id(
                row.get("store_id", row.get("store_name", "manual")),
                row.get("source_url", row.get("album_title", "")),
            )
            deadline = row.get("deadline")
            events.append(
                PobEvent(
                    unique_id=uid,
                    store_name=row["store_name"],
                    artist=row["artist"],
                    album_title=row["album_title"],
                    event_type=row.get("event_type", "POB"),
                    pob_summary=row.get("pob_summary", ""),
                    deadline=deadline,
                    status=compute_status(deadline, now=now),
                    source_url=row["source_url"],
                    collected_at=row.get("collected_at") or now_kst_str(),
                    is_kfive_exclusive=bool(row.get("is_kfive_exclusive", False)),
                    is_sponsored=bool(row.get("is_sponsored", False)),
                    affiliate_url=row.get("affiliate_url") or None,
                )
            )
        return events

    def merge_and_save(self, collected_events: List[PobEvent]) -> Tuple[List[PobEvent], List[PobEvent]]:
        now = now_kst()
        today_date = now.date()
        existing_map = self.load_existing()
        newly_added: List[PobEvent] = []

        # 1) 기존 데이터 마감 상태 갱신 + 과거 제목 날짜 자동 종료
        for ev in existing_map.values():
            if ev.status != "closed":
                ev.refresh_status(now=now)
                if not ev.deadline and not ev.is_kfive_exclusive and _has_past_title_date(ev.album_title, today_date):
                    ev.status = "closed"

        # 2) 자동 수집 결과 필터링 및 병합
        refreshed_stores: Set[str] = set()
        fresh_ids_by_store: Dict[str, Set[str]] = {}

        for ev in collected_events:
            refreshed_stores.add(ev.store_name)
            fresh_ids_by_store.setdefault(ev.store_name, set()).add(ev.unique_id)

            if not is_valid_kpop_event(
                ev.album_title,
                ev.artist,
                ev.pob_summary,
                is_kfive_exclusive=ev.is_kfive_exclusive,
            ):
                continue

            if ev.status != "closed":
                ev.refresh_status(now=now)
                if not ev.deadline and _has_past_title_date(ev.album_title, today_date):
                    ev.status = "closed"

            if ev.unique_id not in existing_map:
                existing_map[ev.unique_id] = ev
                if ev.status == "active":
                    newly_added.append(ev)
            else:
                prev = existing_map[ev.unique_id]
                prev.collected_at = ev.collected_at
                if ev.deadline:
                    prev.deadline = ev.deadline
                if ev.pob_summary and len(ev.pob_summary) > len(prev.pob_summary):
                    prev.pob_summary = ev.pob_summary
                if ev.status == "closed":
                    prev.status = "closed"
                else:
                    prev.refresh_status(now=now)
                    if not prev.deadline and _has_past_title_date(prev.album_title, today_date):
                        prev.status = "closed"

        # 2-b) 목록에서 내려간 글 + 수집 차단(403 등)으로 3일 이상 갱신 안 된 무마감 좀비 이벤트 자동 종료
        for uid, ev in existing_map.items():
            if ev.is_kfive_exclusive or ev.status == "closed":
                continue
            if ev.store_name in refreshed_stores:
                if uid not in fresh_ids_by_store.get(ev.store_name, set()) and not ev.deadline:
                    ev.status = "closed"
            elif not ev.deadline:
                cdate = _parse_collected_date(ev.collected_at)
                if cdate and (today_date - cdate).days >= STALE_NO_DEADLINE_MAX_DAYS:
                    ev.status = "closed"

        # 3) 수동 이벤트(manual_events.json) 최우선 병합
        for mev in self.load_manual_events():
            if mev.unique_id not in existing_map:
                existing_map[mev.unique_id] = mev
                newly_added.append(mev)
            else:
                existing_map[mev.unique_id] = mev

        # 4) 상단 고정 우선순위 정렬
        def sort_key(e: PobEvent):
            status_rank = 0 if e.status == "active" else 1
            kfive_rank = 0 if e.is_kfive_exclusive else 1
            sponsor_rank = 0 if e.is_sponsored else 1
            deadline_key = e.deadline if e.deadline else "9999-12-31 23:59"
            return (status_rank, kfive_rank, sponsor_rank, deadline_key, e.collected_at)

        merged_list = sorted(existing_map.values(), key=sort_key)

        self.data_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "updated_at": now_kst_str(),
            "total_count": len(merged_list),
            "active_count": sum(1 for e in merged_list if e.status == "active"),
            "events": [e.to_dict() for e in merged_list],
        }
        self.data_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return merged_list, newly_added
