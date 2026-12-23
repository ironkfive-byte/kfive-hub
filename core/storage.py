# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Tuple

from core.models import PobEvent, compute_status, make_unique_id, now_kst, now_kst_str
from core.normalizer import is_valid_kpop_event


class EventStorage:
    """
    pob_data.json 저장·병합·중복 제거·신규 감지·잡음 필터링·수동 이벤트 병합 및 상단 고정 정렬 담당.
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
            # 기존 누적 데이터에서도 쇼핑몰 자체 잡음/비K-POP 이벤트 자동 정화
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
        """config/manual_events.json의 수동 등록 이벤트(K-FIVE 단독 예판, 위버스샵 등) 로드."""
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
        """
        기존 데이터 + 자동 수집 결과 + 수동 이벤트를 중복·잡음 없이 병합·정렬 후 저장.
        Returns: (전체 병합 리스트, 이번 실행에서 처음 감지된 신규 이벤트 리스트)
        """
        now = now_kst()
        existing_map = self.load_existing()
        newly_added: List[PobEvent] = []

        # 1) 기존 데이터 마감 상태 갱신
        for ev in existing_map.values():
            ev.refresh_status(now=now)

        # 2) 자동 수집 결과 필터링 및 병합 (기존 수동 설정/제휴 링크는 보존)
        for ev in collected_events:
            if not is_valid_kpop_event(
                ev.album_title,
                ev.artist,
                ev.pob_summary,
                is_kfive_exclusive=ev.is_kfive_exclusive,
            ):
                continue
            ev.refresh_status(now=now)
            if ev.unique_id not in existing_map:
                existing_map[ev.unique_id] = ev
                newly_added.append(ev)
            else:
                prev = existing_map[ev.unique_id]
                if ev.deadline and not prev.deadline:
                    prev.deadline = ev.deadline
                if ev.pob_summary and len(ev.pob_summary) > len(prev.pob_summary):
                    prev.pob_summary = ev.pob_summary
                prev.refresh_status(now=now)

        # 3) 수동 이벤트(manual_events.json) 최우선 병합
        for mev in self.load_manual_events():
            if mev.unique_id not in existing_map:
                existing_map[mev.unique_id] = mev
                newly_added.append(mev)
            else:
                existing_map[mev.unique_id] = mev

        # 4) 상단 고정 우선순위 정렬:
        #    active 우선 -> is_kfive_exclusive -> is_sponsored -> 마감 임박순 -> 최신 수집순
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
