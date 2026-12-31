# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime
import re
from typing import List, Optional, Tuple
from urllib.parse import urljoin

from core.base_parser import BaseParser, ParserError
from core.models import PobEvent, compute_status, make_unique_id, now_kst, now_kst_str
from core.normalizer import (
    build_pob_summary,
    classify_event_type,
    extract_artist,
    parse_deadline_kst,
)

ENDED_RE = re.compile(
    r"(?:상태\s*[:：]?\s*종료|진행\s*종료|이벤트\s*종료|응모\s*마감|당첨자\s*발표\s*보기|\b종료\b|sold\s*out|closed)",
    re.IGNORECASE,
)

PERIOD_END_RE = re.compile(
    r"[~～]\s*(?:(20\d{2})[.\-/]\s*)?(\d{1,2})[.\-/]\s*(\d{1,2})(?:\s*\([^)]*\))?(?:\s*(\d{1,2})\s*[:시]\s*(\d{2}))?",
    re.IGNORECASE,
)


def _extract_period_end(text: str, ref_now: datetime.datetime) -> Optional[str]:
    if not text:
        return None
    for ln in [l.strip() for l in text.splitlines() if l.strip()][:60]:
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
    return parse_deadline_kst(text[:1500])


def _has_past_title_date(title: str, today_date: datetime.date) -> bool:
    t = str(title or "")
    m2 = re.search(r"[\[\(](2[5-7])(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])[\]\)]", t)
    if m2:
        try:
            if datetime.date(2000 + int(m2.group(1)), int(m2.group(2)), int(m2.group(3))) < today_date:
                return True
        except ValueError:
            pass
    return False


class EverlineParser(BaseParser):
    """
    에버라인(everlineshop.com/events) 전용 Playwright 크롬 파서.
    - 403 WAF 봇 차단 우회 및 JS 렌더링 후 실제 '진행중 / 종료' 상태와 응모 마감일(~ YYYY.MM.DD HH:MM) 직접 판독.
    """

    def collect(self) -> List[PobEvent]:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise ParserError(
                "[에버라인 (Everline)] playwright 미설치 — collect_pob.yml에 playwright 설치 단계를 추가해 주세요."
            ) from exc

        targets = self.config.get("target_urls", [])
        list_url = "https://everlineshop.com/events"
        if targets:
            first = targets[0]
            list_url = first["url"] if isinstance(first, dict) else str(first)

        detail_limit = int(self.config.get("detail_check_limit", 25))
        now = now_kst()
        today_date = now.date()
        collected: List[PobEvent] = []
        seen_ids = set()

        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
            )
            context = browser.new_context(
                locale="ko-KR",
                timezone_id="Asia/Seoul",
                viewport={"width": 1366, "height": 900},
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
            )
            page = context.new_page()
            try:
                resp = page.goto(list_url, wait_until="networkidle", timeout=30000)
                if resp and resp.status >= 400:
                    raise ParserError(
                        f"[에버라인 (Everline)] 브라우저 접속 차단 (HTTP {resp.status}) — 해외 IP 차단 시 로컬 PC 수집 필요"
                    )
                page.wait_for_timeout(1800)

                # Extract all event cards / links on /events
                raw_cards = page.evaluate(
                    """() => {
                        const out = [];
                        const seen = new Set();
                        const links = document.querySelectorAll("a[href*='/events/']");
                        for (const a of links) {
                            const href = a.getAttribute("href") || "";
                            if (!href || href === "/events" || href === "/events/" || seen.has(href)) continue;
                            seen.add(href);
                            const box = a.closest("article, li, div") || a;
                            const text = (box.innerText || a.innerText || "").trim();
                            const titleEl = box.querySelector("h2, h3, h4, p, [class*='title']") || a;
                            const title = (titleEl.innerText || text.split("\\n")[0] || "").trim();
                            out.push({ href, title, text });
                        }
                        return out;
                    }"""
                )

                detail_checks = 0
                for card in (raw_cards or []):
                    href = str(card.get("href") or "").strip()
                    title = " ".join(str(card.get("title") or "").split())
                    card_text = str(card.get("text") or "")
                    if not href or not title:
                        continue

                    source_url = urljoin(self.base_url + "/", href)
                    uid = make_unique_id(self.site_id, source_url)
                    if uid in seen_ids:
                        continue
                    seen_ids.add(uid)

                    is_closed = bool(ENDED_RE.search(card_text))
                    deadline = _extract_period_end(card_text, now)

                    if not deadline and _has_past_title_date(title, today_date):
                        is_closed = True

                    # Inspect detail page in Chromium for non-closed items lacking a confirmed deadline
                    if not is_closed and not deadline and detail_checks < detail_limit:
                        detail_checks += 1
                        try:
                            dresp = page.goto(source_url, wait_until="domcontentloaded", timeout=20000)
                            if dresp and dresp.status >= 400:
                                is_closed = True
                            else:
                                page.wait_for_timeout(1200)
                                dtext = page.evaluate("() => (document.body && document.body.innerText) ? document.body.innerText.slice(0, 3500) : ''")
                                if "404" in dtext[:120] or "could not be found" in dtext[:200].lower():
                                    is_closed = True
                                else:
                                    if ENDED_RE.search(dtext):
                                        is_closed = True
                                    d_dl = _extract_period_end(dtext, now)
                                    if d_dl:
                                        deadline = d_dl
                        except Exception:
                            pass

                    event_type = classify_event_type(title, card_text, default="기타")
                    status = "closed" if is_closed else compute_status(deadline, now=now)

                    collected.append(
                        PobEvent(
                            unique_id=uid,
                            store_name=self.store_name,
                            artist=extract_artist(title),
                            album_title=title,
                            event_type=event_type,
                            pob_summary=build_pob_summary(title, "", event_type),
                            deadline=deadline,
                            status=status,
                            source_url=source_url,
                            collected_at=now_kst_str(),
                        )
                    )
            finally:
                browser.close()

        if not collected:
            raise ParserError("[에버라인 (Everline)] 수집된 항목이 0건입니다.")
        return collected
