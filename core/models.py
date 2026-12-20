# -*- coding: utf-8 -*-
from __future__ import annotations

import hashlib
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")


def now_kst() -> datetime:
    return datetime.now(KST)


def now_kst_str() -> str:
    return now_kst().strftime("%Y-%m-%d %H:%M")


def make_unique_id(store_id: str, source_url: str) -> str:
    """판매처 ID + 공식 이벤트 URL 기반 16자리 SHA-256 중복 방지 해시."""
    raw = f"{store_id.strip().lower()}::{source_url.strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def compute_status(deadline: Optional[str], now: Optional[datetime] = None) -> str:
    """KST 기준 마감일 경과 시 자동으로 closed 반환."""
    if not deadline:
        return "active"
    ref = now or now_kst()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(deadline.strip(), fmt).replace(tzinfo=KST)
            if fmt == "%Y-%m-%d":
                dt = dt.replace(hour=23, minute=59)
            return "closed" if ref > dt else "active"
        except ValueError:
            continue
    return "active"


@dataclass
class PobEvent:
    unique_id: str
    store_name: str
    artist: str
    album_title: str
    event_type: str               # POB / 영통팬싸 / 대면팬싸 / 럭키드로우 / 시그 / 기타
    pob_summary: str
    deadline: Optional[str]       # YYYY-MM-DD HH:MM (KST) 또는 None
    status: str                   # active / closed
    source_url: str
    collected_at: str             # YYYY-MM-DD HH:MM (KST)
    # --- 웹 허브 상단 고정 및 수익화 확장 필드 ---
    is_kfive_exclusive: bool = False
    is_sponsored: bool = False
    affiliate_url: Optional[str] = None

    def refresh_status(self, now: Optional[datetime] = None) -> None:
        self.status = compute_status(self.deadline, now=now)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "PobEvent":
        return cls(
            unique_id=data["unique_id"],
            store_name=data.get("store_name", ""),
            artist=data.get("artist", "Unknown"),
            album_title=data.get("album_title", ""),
            event_type=data.get("event_type", "기타"),
            pob_summary=data.get("pob_summary", ""),
            deadline=data.get("deadline"),
            status=data.get("status", "active"),
            source_url=data.get("source_url", ""),
            collected_at=data.get("collected_at", now_kst_str()),
            is_kfive_exclusive=bool(data.get("is_kfive_exclusive", False)),
            is_sponsored=bool(data.get("is_sponsored", False)),
            affiliate_url=data.get("affiliate_url") or None,
        )
