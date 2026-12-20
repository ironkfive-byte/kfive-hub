# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import List
from urllib.parse import urljoin

from core.base_parser import BaseParser, ParserError
from core.models import PobEvent, compute_status, make_unique_id, now_kst_str
from core.normalizer import (
    build_pob_summary,
    classify_event_type,
    extract_artist,
    parse_deadline_kst,
)


class Ktown4uParser(BaseParser):
    """
    케이타운포유(Ktown4u) 전용 파서.
    이벤트 목록 카드 및 상품 상세 링크에서 메타데이터만 추출 (이미지 미수집).
    """

    def collect(self) -> List[PobEvent]:
        targets = self.config.get("target_urls", [])
        events: List[PobEvent] = []
        seen = set()

        for target in targets:
            url = target["url"] if isinstance(target, dict) else target
            soup = self.fetch_html(url)

            # 케타포 이벤트 카드/링크 다중 선택자 대응
            cards = soup.select(
                "div.event-list li, ul.event_list li, div.goods-list li, "
                "a[href*='eventsub'], a[href*='iteminfo']"
            )
            for node in cards:
                link_el = node if node.name == "a" else node.select_one("a[href]")
                if not link_el:
                    continue
                href = (link_el.get("href") or "").strip()
                if not href or href.startswith("javascript") or href == "#":
                    continue

                title_el = node.select_one(".title, .tit, .subject, h3, h4, strong") if node.name != "a" else None
                title = " ".join((title_el or link_el).get_text(" ", strip=True).split())
                if len(title) < 4:
                    continue

                source_url = urljoin(self.base_url + "/", href)
                uid = make_unique_id(self.site_id, source_url)
                if uid in seen:
                    continue
                seen.add(uid)

                date_el = node.select_one(".date, .period, .term, time") if node.name != "a" else None
                raw_date = date_el.get_text(" ", strip=True) if date_el else ""
                full_text = node.get_text(" ", strip=True)

                event_type = classify_event_type(title, full_text, default="POB")
                deadline = parse_deadline_kst(f"{raw_date} {title} {full_text}")

                events.append(
                    PobEvent(
                        unique_id=uid,
                        store_name=self.store_name,
                        artist=extract_artist(title),
                        album_title=title,
                        event_type=event_type,
                        pob_summary=build_pob_summary(title, raw_date, event_type),
                        deadline=deadline,
                        status=compute_status(deadline),
                        source_url=source_url,
                        collected_at=now_kst_str(),
                    )
                )

        if not events:
            raise ParserError(
                f"[{self.store_name}] 수집된 이벤트가 0건입니다. 사이트 개편 또는 차단 여부를 점검하세요."
            )
        return events
