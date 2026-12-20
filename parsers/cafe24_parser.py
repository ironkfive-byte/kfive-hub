# -*- coding: utf-8 -*-
from __future__ import annotations

import re
from typing import List, Optional
from urllib.parse import parse_qs, urlencode, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup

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


def _clean_title(raw: str) -> str:
    """Cafe24 숨김 접두사('상품명 :', '관심상품 등록 전') 및 중복 공백 제거."""
    text = " ".join((raw or "").split()).strip()
    text = re.sub(r"^상품명\s*:\s*", "", text)
    text = re.sub(r"^관심상품\s*등록\s*전\s*", "", text)
    return text.strip()


def _select_first_nonempty(node, selector_csv: str):
    """쉼표로 구분된 다중 CSS 선택자 중 텍스트가 있는 첫 요소를 반환."""
    if not selector_csv:
        return None
    for sel in (s.strip() for s in selector_csv.split(",") if s.strip()):
        el = node.select_one(sel)
        if el and _clean_title(el.get_text(" ", strip=True)):
            return el
    return node.select_one(selector_csv)


def _select_first_link(node, selector_csv: str):
    """쉼표로 구분된 다중 CSS 선택자 중 유효한 href가 있는 첫 <a> 요소를 반환."""
    if node.name == "a" and (node.get("href") or "").strip():
        href = node.get("href", "").strip()
        if not href.startswith(("javascript", "#")):
            return node
    if not selector_csv:
        return None
    for sel in (s.strip() for s in selector_csv.split(",") if s.strip()):
        el = node.select_one(sel)
        if el and el.get("href"):
            href = el.get("href", "").strip()
            if href and not href.startswith(("javascript", "#")):
                return el
    return None


class Cafe24CommonParser(BaseParser):
    """
    국내 음반몰 범용 파서 (카페24 · 고도몰 · 메이크샵 공통 대응, 이미지 미수집).
    - target_urls 개별 장애 격리 (1개 URL 실패 시 다음 URL 계속 수집)
    - 다중 CSS 선택자 실패 시 link_pattern 기반 <a> 태그 안전 폴백
    """

    def _fallback_extract_by_link_pattern(
        self,
        soup: BeautifulSoup,
        page_url: str,
        link_pattern: str,
        default_type: str,
        seen_ids: set,
    ) -> List[PobEvent]:
        """CSS 선택자가 0건일 때 link_pattern 정규식에 맞는 공식 링크만 메타데이터로 추출."""
        if not link_pattern:
            return []

        items: List[PobEvent] = []
        for a in soup.find_all("a", href=True):
            href = (a.get("href") or "").strip()
            if not href or href.startswith(("javascript", "#")):
                continue
            source_url = urljoin(page_url, href)
            if not re.search(link_pattern, source_url):
                continue

            title = _clean_title(a.get_text(" ", strip=True))
            if len(title) < 4 and a.parent:
                title = _clean_title(a.parent.get_text(" ", strip=True))
            if len(title) < 4:
                continue

            uid = make_unique_id(self.site_id, source_url)
            if uid in seen_ids:
                continue
            seen_ids.add(uid)

            event_type = classify_event_type(title, "", default=default_type)
            deadline = parse_deadline_kst(title)
            items.append(
                PobEvent(
                    unique_id=uid,
                    store_name=self.store_name,
                    artist=extract_artist(title),
                    album_title=title[:180],
                    event_type=event_type,
                    pob_summary=build_pob_summary(title, "", event_type),
                    deadline=deadline,
                    status=compute_status(deadline),
                    source_url=source_url,
                    collected_at=now_kst_str(),
                )
            )
        return items

    def collect(self) -> List[PobEvent]:
        targets = self.config.get("target_urls", [])
        selectors_map = self.config.get("selectors", {})
        max_pages = int(self.config.get("max_pages", 1))
        page_param = self.config.get("page_param", "page")

        collected: List[PobEvent] = []
        seen_ids = set()
        last_err: Optional[Exception] = None

        for target in targets:
            if isinstance(target, str):
                target = {"url": target, "mode": "board", "default_event_type": "기타"}

            url = target["url"]
            mode = target.get("mode", "board")
            default_type = target.get("default_event_type", "기타")
            sel = selectors_map.get(mode, {})
            item_sel = sel.get("item_list")
            link_pattern = sel.get("link_pattern", "")
            if not item_sel and not link_pattern:
                raise ParserError(f"[{self.store_name}] '{mode}' 모드의 item_list 선택자가 누락되었습니다.")

            target_added = 0
            for page in range(1, max_pages + 1):
                page_url = _with_page_param(url, page, param_name=page_param)
                try:
                    soup = self.fetch_html(page_url)
                except Exception as exc:
                    last_err = exc
                    break

                rows = soup.select(item_sel) if item_sel else []
                page_added = 0

                for row in rows:
                    title_el = _select_first_nonempty(row, sel.get("title", "")) if sel.get("title") else None
                    link_el = _select_first_link(row, sel.get("link", "")) if sel.get("link") else title_el
                    if not link_el:
                        continue

                    raw_title = (
                        title_el.get_text(" ", strip=True)
                        if title_el
                        else link_el.get_text(" ", strip=True)
                    )
                    title = _clean_title(raw_title)
                    href = (link_el.get("href") or "").strip()
                    if len(title) < 3 or not href or href.startswith(("javascript", "#")):
                        continue

                    source_url = urljoin(page_url, href)
                    if link_pattern and not re.search(link_pattern, source_url):
                        continue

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
                            _clean_title(el.get_text(" ", strip=True))
                            for el in sum_els
                            if el.get_text(strip=True)
                        )

                    event_type = classify_event_type(title, raw_summary, default=default_type)
                    deadline = parse_deadline_kst(f"{title} {raw_summary} {raw_date}")

                    collected.append(
                        PobEvent(
                            unique_id=uid,
                            store_name=self.store_name,
                            artist=extract_artist(title),
                            album_title=title[:180],
                            event_type=event_type,
                            pob_summary=build_pob_summary(title, raw_summary, event_type),
                            deadline=deadline,
                            status=compute_status(deadline),
                            source_url=source_url,
                            collected_at=now_kst_str(),
                        )
                    )
                    page_added += 1
                    target_added += 1

                # CSS 선택자로 0건이면 같은 페이지에서 link_pattern 안전 폴백 시도
                if page_added == 0 and link_pattern:
                    fb_items = self._fallback_extract_by_link_pattern(
                        soup, page_url, link_pattern, default_type, seen_ids
                    )
                    collected.extend(fb_items)
                    page_added += len(fb_items)
                    target_added += len(fb_items)

                if page_added == 0:
                    break

            # 동일 몰의 이전 target_url에서 충분히 수집됐고 다음 URL이 동일 모드의 미러(예: 모바일/PC)면 계속 병합(중복은 unique_id로 제거)
            _ = target_added

        if not collected:
            detail = f" ({last_err})" if last_err else ""
            raise ParserError(
                f"[{self.store_name}] 수집된 항목이 0건입니다. 사이트 구조(CSS 선택자) 변경 여부를 점검하세요.{detail}"
            )
        return collected
