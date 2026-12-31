# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime
import re
from typing import List, Optional, Tuple
from urllib.parse import urlencode, urljoin, urlparse, parse_qs, urlunparse

from core.base_parser import BaseParser, ParserError
from core.models import PobEvent, compute_status, make_unique_id, now_kst, now_kst_str
from core.normalizer import (
    build_pob_summary,
    classify_event_type,
    extract_artist,
    parse_deadline_kst,
)

ENDED_TEXT_RE = re.compile(
    r"(?:상태\s*[:：]?\s*종료|진행\s*종료|이벤트\s*종료|종료된\s*이벤트|"
    r"응모\s*마감|모집\s*마감|판매\s*마감|행사\s*마감|마감되었습니다|마감\s*완료|"
    r"당첨자\s*발표\s*보기|sold\s*out|품절|일시품절|판매종료|closed\s*event)",
    re.IGNORECASE,
)

ROW_ENDED_BADGE_RE = re.compile(
    r"(?:^|\s|\[)(?:종료|마감|품절|일시품절|판매종료|sold\s*out|ended|closed)(?:\s|\]|$)",
    re.IGNORECASE,
)

PERIOD_END_RE = re.compile(
    r"[~～]\s*(?:(20\d{2})[.\-/]\s*)?(\d{1,2})[.\-/]\s*(\d{1,2})(?:\s*\([^)]*\))?(?:\s*(\d{1,2})\s*[:시]\s*(\d{2}))?",
    re.IGNORECASE,
)

# Matches board post dates like "2026-09-15", "2026.12.29", "26/12/30", "12-28"
POST_DATE_RE = re.compile(
    r"(?:(20\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})|\b(2[4-7])[.\-/](\d{1,2})[.\-/](\d{1,2})\b)"
)

BOARD_MAX_AGE_DAYS = 7


def _with_page_param(url: str, page: int, param_name: str = "page") -> str:
    if page <= 1:
        return url
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    qs[param_name] = [str(page)]
    new_query = urlencode(qs, doseq=True)
    return urlunparse(parsed._replace(query=new_query))


def _parse_post_date(raw_text: str) -> Optional[datetime.date]:
    """Extract board post creation date (YYYY-MM-DD / YY.MM.DD) from list row."""
    if not raw_text:
        return None
    m = POST_DATE_RE.search(raw_text)
    if not m:
        return None
    try:
        if m.group(1):
            return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if m.group(4):
            return datetime.date(2000 + int(m.group(4)), int(m.group(5)), int(m.group(6)))
    except ValueError:
        return None
    return None


def _extract_title_past_date(title: str, today_date: datetime.date) -> bool:
    """Return True if title carries an explicit event date tag that is already in the past."""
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


def _parse_period_end_from_text(text: str, ref_now: datetime.datetime) -> Optional[str]:
    if not text:
        return None
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    priority_lines = [
        ln for ln in lines
        if any(k in ln for k in ("기간", "응모", "판매", "마감", "예약", "period", "deadline"))
    ]
    for ln in priority_lines[:15] + lines[:40]:
        m = PERIOD_END_RE.search(ln)
        if not m:
            continue
        yr_s, mo_s, dy_s, hr_s, mn_s = m.groups()
        try:
            yr = int(yr_s) if yr_s else ref_now.year
            mo, dy = int(mo_s), int(dy_s)
            hr = int(hr_s) if hr_s is not None else 23
            mn = int(mn_s) if mn_s is not None else 59
            if not (1 <= mo <= 12 and 1 <= dy <= 31 and 0 <= hr <= 23 and 0 <= mn <= 59):
                continue
            if not yr_s and ref_now.month >= 11 and mo <= 2:
                yr = ref_now.year + 1
            return datetime.datetime(yr, mo, dy, hr, mn).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            continue
    return None


class Cafe24CommonParser(BaseParser):
    """
    국내 음반몰 범용 파서 (카페24 · 고도몰 · 메이크샵 · 에버라인 공통 대응).
    - 게시판(board) 공지: 작성일이 7일 초과된 옛날 공지(통이미지 포스터 포함)는 자동 종료(closed) 처리.
    - 상품(product) 목록: 품절/SOLD OUT/판매종료 배지·이미지 alt 감지 시 자동 종료(closed) 처리.
    - 상세 페이지 조회: 404/410 또는 '상태: 종료'/'당첨자 발표'/'~ 마감일' 직접 판독.
    """

    def _inspect_detail_page(self, source_url: str, ref_now: datetime.datetime) -> Tuple[Optional[str], bool, Optional[datetime.date]]:
        """Returns (deadline_kst, is_closed, post_date_from_detail)."""
        try:
            soup = self.fetch_html(source_url)
        except Exception as exc:
            err_s = str(exc)
            # 404 / 410 dead link -> immediately close!
            if "404" in err_s or "410" in err_s:
                return None, True, None
            return None, False, None

        for tag in soup.select("script, style, noscript, footer"):
            tag.decompose()

        body_text = soup.get_text("\n", strip=True)
        head_chunk = body_text[:4500]

        is_closed = bool(ENDED_TEXT_RE.search(head_chunk))
        # Check sold-out button/image alt tags on product pages
        if not is_closed:
            for img in soup.select("img[alt]"):
                alt = str(img.get("alt") or "")
                if any(k in alt.lower() for k in ("품절", "sold out", "soldout", "종료")):
                    is_closed = True
                    break

        deadline = _parse_period_end_from_text(head_chunk, ref_now)
        if not deadline:
            deadline = parse_deadline_kst(head_chunk[:2000])
        detail_post_date = _parse_post_date(head_chunk[:800])
        return deadline, is_closed, detail_post_date

    def collect(self) -> List[PobEvent]:
        targets = self.config.get("target_urls", [])
        selectors_map = self.config.get("selectors", {})
        max_pages = int(self.config.get("max_pages", 1))
        page_param = self.config.get("page_param", "page")
        detail_check_limit = int(self.config.get("detail_check_limit", 35))
        board_max_age = int(self.config.get("board_max_age_days", BOARD_MAX_AGE_DAYS))

        now = now_kst()
        today_date = now.date()
        collected: List[PobEvent] = []
        seen_ids = set()
        detail_checks = 0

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

                    row_text = row.get_text(" ", strip=True)
                    row_classes = " ".join(row.get("class") or []).lower()
                    is_closed = bool(
                        ROW_ENDED_BADGE_RE.search(row_text)
                        or ENDED_TEXT_RE.search(row_text)
                        or any(k in row_classes for k in ("soldout", "sold-out", "ended", "closed", "end"))
                    )
                    if not is_closed:
                        for img in row.select("img[alt], img[src]"):
                            alt_src = (str(img.get("alt") or "") + " " + str(img.get("src") or "")).lower()
                            if any(k in alt_src for k in ("soldout", "sold_out", "품절", "ico_product_soldout")):
                                is_closed = True
                                break

                    event_type = classify_event_type(title, raw_summary, default=default_type)
                    deadline = parse_deadline_kst(f"{title} {raw_summary} {raw_date}")

                    # 1) Past date in title with no explicit future deadline -> closed
                    if not deadline and _extract_title_past_date(title, today_date):
                        is_closed = True

                    # 2) Board mode: check post date on list row (old > 7 days notices -> closed!)
                    post_date = _parse_post_date(raw_date) or _parse_post_date(row_text)
                    if mode == "board" and not deadline and post_date:
                        if (today_date - post_date).days > board_max_age:
                            is_closed = True

                    # 3) Inspect detail page when deadline is missing and not yet closed
                    if not is_closed and not deadline and detail_checks < detail_check_limit:
                        detail_checks += 1
                        d_deadline, d_closed, d_post_date = self._inspect_detail_page(source_url, now)
                        if d_deadline:
                            deadline = d_deadline
                        if d_closed:
                            is_closed = True
                        elif mode == "board" and not deadline and d_post_date:
                            if (today_date - d_post_date).days > board_max_age:
                                is_closed = True

                    status = "closed" if is_closed else compute_status(deadline, now=now)

                    collected.append(
                        PobEvent(
                            unique_id=uid,
                            store_name=self.store_name,
                            artist=extract_artist(title),
                            album_title=title,
                            event_type=event_type,
                            pob_summary=build_pob_summary(title, raw_summary, event_type),
                            deadline=deadline,
                            status=status,
                            source_url=source_url,
                            collected_at=now_kst_str(),
                        )
                    )

        if not collected:
            raise ParserError(
                f"[{self.store_name}] 수집된 항목이 0건입니다. 사이트 구조(CSS 선택자) 변경 여부를 점검하세요."
            )
        return collected
