# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import re
from typing import Any, List
from urllib.parse import urljoin

from core.base_parser import BaseParser, ParserError
from core.models import PobEvent, compute_status, make_unique_id, now_kst_str
from core.normalizer import (
    build_pob_summary,
    classify_event_type,
    extract_artist,
    parse_deadline_kst,
)

# 버튼 문구만 단독 추출되는 것을 방지하기 위한 노이즈 필터
GENERIC_LINK_LABELS = {
    "이벤트 보기",
    "자세히 보기",
    "바로가기",
    "더보기",
    "view event",
    "more",
}


def _clean_text(raw: str) -> str:
    text = " ".join((raw or "").split()).strip()
    text = re.sub(r"\s*이벤트\s*보기\s*$", "", text).strip()
    return text


class Ktown4uParser(BaseParser):
    """
    케이타운포유(Ktown4u) 전용 파서 (/event 목록 대응, 이미지 미수집).
    1순위: __NEXT_DATA__ JSON 재귀 추출
    2순위: 이벤트 카드 및 eventinfo/eventsub/iteminfo 링크 HTML 추출
    """

    def _walk_next_data(self, node: Any, found: List[dict]) -> None:
        if isinstance(node, list):
            for elem in node:
                self._walk_next_data(elem, found)
            return
        if not isinstance(node, dict):
            return

        title = (
            node.get("eveName")
            or node.get("eventName")
            or node.get("title")
            or node.get("name")
            or node.get("subject")
        )
        eve_no = node.get("eveNo") or node.get("eve_no") or node.get("eventNo")
        raw_url = node.get("url") or node.get("link") or node.get("href") or ""

        if isinstance(title, str) and len(title.strip()) >= 4 and (eve_no or "eve_no=" in str(raw_url)):
            found.append(
                {
                    "title": _clean_text(title),
                    "artist": str(node.get("artistName") or node.get("artist") or "").strip(),
                    "raw_url": str(raw_url) if raw_url else f"/eventinfo?eve_no={eve_no}",
                    "raw_date": str(
                        node.get("endDate")
                        or node.get("endDt")
                        or node.get("period")
                        or node.get("eventPeriod")
                        or ""
                    ),
                }
            )

        for val in node.values():
            if isinstance(val, (dict, list)):
                self._walk_next_data(val, found)

    def collect(self) -> List[PobEvent]:
        targets = self.config.get("target_urls", [])
        link_pattern = (self.config.get("options") or {}).get("link_pattern")
        events: List[PobEvent] = []
        seen = set()

        for target in targets:
            url = target["url"] if isinstance(target, dict) else target
            soup = self.fetch_html(url)

            # 1) __NEXT_DATA__ 우선 탐색
            next_script = soup.select_one("script#__NEXT_DATA__")
            if next_script and next_script.string:
                try:
                    nd = json.loads(next_script.string)
                    candidates: List[dict] = []
                    self._walk_next_data(nd.get("props", {}).get("pageProps", nd), candidates)
                    for item in candidates:
                        title = item["title"]
                        if title.lower() in GENERIC_LINK_LABELS:
                            continue
                        source_url = urljoin(self.base_url + "/", item["raw_url"])
                        uid = make_unique_id(self.site_id, source_url)
                        if uid in seen:
                            continue
                        seen.add(uid)

                        artist = item["artist"] or extract_artist(title)
                        raw_date = item["raw_date"]
                        event_type = classify_event_type(title, raw_date, default="POB")
                        deadline = parse_deadline_kst(f"{raw_date} {title}")

                        events.append(
                            PobEvent(
                                unique_id=uid,
                                store_name=self.store_name,
                                artist=artist,
                                album_title=title,
                                event_type=event_type,
                                pob_summary=build_pob_summary(title, raw_date, event_type),
                                deadline=deadline,
                                status=compute_status(deadline),
                                source_url=source_url,
                                collected_at=now_kst_str(),
                            )
                        )
                except Exception:
                    pass

            if events:
                continue

            # 2) HTML 이벤트 카드 및 eventinfo/eventsub/iteminfo 링크 추출 (이미지 미수집)
            cards = soup.select(
                "a[href*='eventinfo'], a[href*='eventsub'], a[href*='iteminfo'], "
                "div.event-list li, ul.event_list li, div.goods-list li"
            )
            for node in cards:
                link_el = node if node.name == "a" else node.select_one("a[href]")
                if not link_el:
                    continue
                href = (link_el.get("href") or "").strip()
                if not href or href.startswith("javascript") or href == "#":
                    continue

                source_url = urljoin(self.base_url + "/", href)
                if link_pattern and not re.search(link_pattern, source_url):
                    continue

                title_el = (
                    node.select_one(".title, .tit, .subject, h2, h3, h4, strong, p")
                    if node.name != "a"
                    else None
                )
                title = _clean_text((title_el or link_el).get_text(" ", strip=True))

                # <a> 텍스트가 '이벤트 보기' 같은 버튼 문구뿐이면 부모 카드 텍스트에서 제목 추출
                if (len(title) < 4 or title.lower() in GENERIC_LINK_LABELS) and node.parent:
                    title = _clean_text(node.parent.get_text(" ", strip=True))
                if len(title) < 4 or title.lower() in GENERIC_LINK_LABELS:
                    continue

                uid = make_unique_id(self.site_id, source_url)
                if uid in seen:
                    continue
                seen.add(uid)

                date_el = node.select_one(".date, .period, .term, time") if node.name != "a" else None
                raw_date = date_el.get_text(" ", strip=True) if date_el else ""
                full_text = _clean_text(node.get_text(" ", strip=True))

                event_type = classify_event_type(title, full_text, default="POB")
                deadline = parse_deadline_kst(f"{raw_date} {title} {full_text}")

                events.append(
                    PobEvent(
                        unique_id=uid,
                        store_name=self.store_name,
                        artist=extract_artist(title),
                        album_title=title[:180],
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
