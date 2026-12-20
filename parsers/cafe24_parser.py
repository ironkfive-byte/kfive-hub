# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import List
from urllib.parse import urlencode, urljoin, urlparse, parse_qs, urlunparse

from core.base_parser import BaseParser, ParserError
from core.models import PobEvent, compute_status, make_unique_id, now_kst_str
from core.normalizer import (
    build_pob_summary,
    classify_event_type,
    extract_artist,
    parse_deadline_kst,
)


def _with_page_param(url: str, page: int, param_name: str = "page") -> str:
    if page <= 1:
        return url
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    qs[param_name] = [str(page)]
    new_query = urlencode(qs, doseq=True)
    return urlunparse(parsed._replace(query=new_query))


class Cafe24CommonParser(BaseParser):
    """
    국내 음반몰 범용 파서 (카페24 · 고도몰 · 메이크샵 공통 대응).
    sites.json의 target_urls와 selectors 설정만으로 여러 몰을 코드 수정 없이 수집.
    """

    def collect(self) -> List[PobEvent]:
        targets = self.config.get("target_urls", [])
        selectors_map = self.config.get("selectors", {})
        max_pages = int(self.config.get("max_pages", 1))
        page_param = self.config.get("page_param", "page")

        collected: List[PobEvent] = []
        seen_ids = set()

        for target in targets:
            if isinstance(target, str):
                target = {"url": target, "mode": "board", "default_event_type": "기타"}

            url = target["url"]
            mode = target.get("mode", "board")
            default_type = target.get("default_event_type", "기타")
            sel = selectors_map.get(mode, {})
            item_sel = sel.get("item_list")
            if not item_sel:
                raise ParserError(f"[{self.store_name}] '{mode}' 모드의 item_list 선택자가 누락되었습니다.")

            for page in range(1, max_pages + 1):
                page_url = _with_page_param(url, page, param_name=page_param)
                soup = self.fetch_html(page_url)
                rows = soup.select(item_sel)
                if not rows:
                    break

                for row in rows:
                    title_el = row.select_one(sel["title"]) if sel.get("title") else None
                    link_el = row.select_one(sel["link"]) if sel.get("link") else title_el
                    if not title_el or not link_el:
                        continue

                    title = " ".join(title_el.get_text(" ", strip=True).split())
                    href = (link_el.get("href") or "").strip()
                    if not title or not href or href.startswith("javascript"):
                        continue

                    source_url = urljoin(self.base_url + "/", href)
                    uid = make_unique_id(self.site_id, source_url)
                    if uid in seen_ids:
                        continue
                    seen_ids.add(uid)

                    raw_date = ""
                    if sel.get("date"):
                        date_el = row.select_one(sel["date"])
                        if date_el:
                            raw_date = date_el.get_text(" ", strip=True)

                    raw_summary = ""
                    if sel.get("summary"):
                        sum_els = row.select(sel["summary"])
                        raw_summary = " / ".join(
                            el.get_text(" ", strip=True) for el in sum_els if el.get_text(strip=True)
                        )

                    event_type = classify_event_type(title, raw_summary, default=default_type)
                    deadline = parse_deadline_kst(f"{title} {raw_summary} {raw_date}")

                    collected.append(
                        PobEvent(
                            unique_id=uid,
                            store_name=self.store_name,
                            artist=extract_artist(title),
                            album_title=title,
                            event_type=event_type,
                            pob_summary=build_pob_summary(title, raw_summary, event_type),
                            deadline=deadline,
                            status=compute_status(deadline),
                            source_url=source_url,
                            collected_at=now_kst_str(),
                        )
                    )

        if not collected:
            raise ParserError(
                f"[{self.store_name}] 수집된 항목이 0건입니다. 사이트 구조(CSS 선택자) 변경 여부를 점검하세요."
            )
        return collected
