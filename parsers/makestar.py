# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, List, Optional
from urllib.parse import urljoin

from core.base_parser import BaseParser, ParserError
from core.models import KST, PobEvent, compute_status, make_unique_id, now_kst_str
from core.normalizer import (
    build_pob_summary,
    classify_event_type,
    extract_artist,
    parse_deadline_kst,
)


def _iso_to_kst_str(raw: Any) -> Optional[str]:
    if not raw:
        return None
    s = str(raw).strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=KST)
        return dt.astimezone(KST).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return parse_deadline_kst(s)


def _clean_text(raw: str) -> str:
    return " ".join((raw or "").split()).strip()


class MakestarParser(BaseParser):
    """
    메이크스타(Makestar) 전용 파서 (makestar.com 개편 구조 대응, 이미지 미수집).
    1순위: 옵션에 api_endpoint가 설정된 경우 공식 JSON API 수집
    2순위: 웹페이지(__NEXT_DATA__ 재귀 탐색 -> /product/{id}·/projects/ HTML 링크 폴백)
    """

    def collect(self) -> List[PobEvent]:
        options = self.config.get("options", {})
        api_url = (options.get("api_endpoint") or "").strip()
        collected: List[PobEvent] = []
        last_err: Optional[Exception] = None

        if api_url:
            try:
                collected = self._collect_from_api(api_url, options)
            except Exception as exc:
                last_err = exc

        if not collected:
            try:
                collected = self._collect_from_html()
            except Exception as exc:
                last_err = exc

        if not collected:
            detail = str(last_err) if last_err else "수집 항목 0건"
            raise ParserError(f"[{self.store_name}] API 및 HTML 폴백 모두 실패: {detail}")
        return collected

    def _collect_from_api(self, api_url: str, options: dict) -> List[PobEvent]:
        max_pages = int(self.config.get("max_pages", 2))
        page_size = int(options.get("page_size", 20))
        only_open = bool(options.get("only_open", True))

        events: List[PobEvent] = []
        seen = set()

        for page in range(1, max_pages + 1):
            params = {
                "category": "kpop",
                "page": page,
                "size": page_size,
            }
            if only_open:
                params["status"] = "open"

            data = self.fetch_json(api_url, params=params, headers={"Accept": "application/json"})
            items = self._extract_items(data)
            if not items:
                break

            for item in items:
                ev = self._parse_item_dict(item)
                if ev and ev.unique_id not in seen:
                    seen.add(ev.unique_id)
                    events.append(ev)

        return events

    @staticmethod
    def _extract_items(data: Any) -> list:
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ("results", "items", "projects", "products", "events", "data", "list"):
                val = data.get(key)
                if isinstance(val, list):
                    return val
                if isinstance(val, dict):
                    for sub in ("results", "items", "projects", "products", "events", "list"):
                        if isinstance(val.get(sub), list):
                            return val[sub]
        return []

    def _walk_next_data(self, node: Any, found: List[dict]) -> None:
        """Next.js __NEXT_DATA__ 내부 중첩 구조에서 이벤트/상품 dict 재귀 탐색."""
        if isinstance(node, list):
            for elem in node:
                self._walk_next_data(elem, found)
            return
        if not isinstance(node, dict):
            return

        has_title = any(
            isinstance(node.get(k), str) and len(node.get(k, "").strip()) >= 4
            for k in ("title", "name", "productName", "eventName", "project_title")
        )
        has_id_or_url = any(
            node.get(k) not in (None, "")
            for k in ("productId", "product_id", "project_id", "slug", "url", "href")
        ) or (node.get("id") is not None and str(node.get("id")).isdigit())

        if has_title and has_id_or_url:
            found.append(node)

        for val in node.values():
            if isinstance(val, (dict, list)):
                self._walk_next_data(val, found)

    def _parse_item_dict(self, item: dict) -> Optional[PobEvent]:
        title = _clean_text(
            str(
                item.get("title")
                or item.get("name")
                or item.get("productName")
                or item.get("eventName")
                or item.get("project_title")
                or ""
            )
        )
        if len(title) < 4:
            return None

        raw_url = item.get("url") or item.get("href") or ""
        if not raw_url:
            pid = item.get("productId") or item.get("product_id") or item.get("id")
            slug = item.get("slug") or item.get("project_id")
            if pid and str(pid).isdigit():
                raw_url = f"/product/{pid}"
            elif slug:
                raw_url = f"/projects/{slug}"

        if not raw_url:
            return None

        source_url = urljoin(self.base_url + "/", str(raw_url))
        link_pattern = (self.config.get("options") or {}).get("link_pattern")
        if link_pattern and not re.search(link_pattern, source_url) and "/projects/" not in source_url:
            return None

        artist_raw = (
            item.get("artist_name")
            or item.get("artistName")
            or (item.get("artist", {}).get("name") if isinstance(item.get("artist"), dict) else item.get("artist"))
            or extract_artist(title)
        )
        raw_summary = item.get("subtitle") or item.get("summary") or item.get("benefit") or ""
        deadline = _iso_to_kst_str(
            item.get("end_date")
            or item.get("endDate")
            or item.get("closed_at")
            or item.get("deadline")
            or title
        )
        event_type = classify_event_type(title, str(raw_summary), default="POB")

        return PobEvent(
            unique_id=make_unique_id(self.site_id, source_url),
            store_name=self.store_name,
            artist=str(artist_raw).strip() or extract_artist(title),
            album_title=title,
            event_type=event_type,
            pob_summary=build_pob_summary(title, str(raw_summary), event_type),
            deadline=deadline,
            status=compute_status(deadline),
            source_url=source_url,
            collected_at=now_kst_str(),
        )

    def _collect_from_html(self) -> List[PobEvent]:
        events: List[PobEvent] = []
        seen = set()
        last_err: Optional[Exception] = None

        for target in self.config.get("target_urls", []):
            url = target["url"] if isinstance(target, dict) else target
            try:
                soup = self.fetch_html(url)
            except Exception as exc:
                last_err = exc
                continue

            # 1) Next.js __NEXT_DATA__ 재귀 탐색
            next_script = soup.select_one("script#__NEXT_DATA__")
            if next_script and next_script.string:
                try:
                    nd = json.loads(next_script.string)
                    candidates: List[dict] = []
                    self._walk_next_data(nd.get("props", {}).get("pageProps", nd), candidates)
                    for item in candidates:
                        ev = self._parse_item_dict(item)
                        if ev and ev.unique_id not in seen:
                            seen.add(ev.unique_id)
                            events.append(ev)
                except Exception:
                    pass

            if events:
                break

            # 2) makestar.com /product/{id} 및 구 /projects/ 링크 폴백 (이미지 미수집)
            for a in soup.select("a[href*='/product/'], a[href*='/projects/']"):
                href = (a.get("href") or "").strip()
                if not href or href.startswith("javascript"):
                    continue
                title = _clean_text(a.get_text(" ", strip=True))
                if len(title) < 4 and a.parent:
                    title = _clean_text(a.parent.get_text(" ", strip=True))
                if len(title) < 4:
                    continue

                source_url = urljoin(self.base_url + "/", href)
                uid = make_unique_id(self.site_id, source_url)
                if uid in seen:
                    continue
                seen.add(uid)

                ev_type = classify_event_type(title, default="POB")
                dl = parse_deadline_kst(title)
                events.append(
                    PobEvent(
                        unique_id=uid,
                        store_name=self.store_name,
                        artist=extract_artist(title),
                        album_title=title[:180],
                        event_type=ev_type,
                        pob_summary=build_pob_summary(title, "", ev_type),
                        deadline=dl,
                        status=compute_status(dl),
                        source_url=source_url,
                        collected_at=now_kst_str(),
                    )
                )

            if events:
                break

        if not events and last_err:
            raise last_err
        return events
