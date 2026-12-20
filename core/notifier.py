# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import time
from typing import Any, Dict, List

import requests

from core.models import PobEvent, now_kst_str


class DiscordNotifier:
    """
    디스코드 웹훅(Discord Webhook) 알림 발송 모듈 (무료).
    - DISCORD_FAN_WEBHOOK_URL: 글로벌 팬덤 채널용 신규 특전 Embed 카드 발송
    - DISCORD_ADMIN_WEBHOOK_URL: 관리자 비공개 채널용 파서 오류·수집 0건 경고 발송
    """

    COLOR_KFIVE = 0x9B59B6      # K-FIVE 단독 보라색
    COLOR_SPONSORED = 0xF1C40F  # 스폰서 골드
    COLOR_DEFAULT = 0x5865F2    # 일반 신규 이벤트(디스코드 블루)
    COLOR_ERROR = 0xE74C3C      # 관리자 에러 경고(레드)

    def __init__(self, hub_base_url: str = "https://chart.i-5.co.kr"):
        self.fan_webhook_url = os.getenv("DISCORD_FAN_WEBHOOK_URL", "").strip()
        self.admin_webhook_url = os.getenv("DISCORD_ADMIN_WEBHOOK_URL", "").strip()
        self.hub_base_url = hub_base_url.rstrip("/")

    def _post_webhook(self, webhook_url: str, payload: Dict[str, Any], label: str) -> bool:
        if not webhook_url:
            print(f"[Discord {label} 웹훅 미설정 - 콘솔 미리보기]")
            for emb in payload.get("embeds", []):
                print(f"  제목: {emb.get('title')}")
                if emb.get("description"):
                    print(f"  설명: {emb.get('description')[:140]}")
                for f in emb.get("fields", []):
                    print(f"   - {f['name']}: {f['value']}")
            print()
            return False

        try:
            resp = requests.post(webhook_url, json=payload, timeout=12)
            # 디스코드 레이트리밋(429) 자동 대기 후 1회 재시도
            if resp.status_code == 429:
                retry_after = float(resp.json().get("retry_after", 1.5))
                time.sleep(min(retry_after, 5.0))
                resp = requests.post(webhook_url, json=payload, timeout=12)
            resp.raise_for_status()
            return True
        except Exception as exc:
            print(f"[Discord {label} 웹훅 발송 실패] {exc}")
            return False

    def _build_event_embed(self, ev: PobEvent) -> Dict[str, Any]:
        if ev.is_kfive_exclusive:
            color = self.COLOR_KFIVE
            prefix = "⭐ [K-FIVE EXCLUSIVE] "
        elif ev.is_sponsored:
            color = self.COLOR_SPONSORED
            prefix = "✨ [FEATURED] "
        else:
            color = self.COLOR_DEFAULT
            prefix = "🆕 "

        deadline_txt = ev.deadline or "상세 페이지 확인"
        summary_line = f"\n> {ev.pob_summary}" if ev.pob_summary else ""

        return {
            "title": f"{prefix}[{ev.event_type}] {ev.artist}",
            "url": self.hub_base_url,
            "description": f"**{ev.album_title}**{summary_line}",
            "color": color,
            "fields": [
                {"name": "🏪 판매처 (Store)", "value": ev.store_name, "inline": True},
                {"name": "⏰ 마감 (KST)", "value": deadline_txt, "inline": True},
                {
                    "name": "🔗 한눈에 비교하기",
                    "value": f"[K-POP POB 허브 바로가기]({self.hub_base_url})",
                    "inline": False,
                },
            ],
            "footer": {"text": f"K-POP POB Hub · chart.i-5.co.kr | {ev.collected_at} KST"},
        }

    def notify_new_events(self, new_events: List[PobEvent], max_individual: int = 5) -> None:
        """
        신규 이벤트 감지 시 글로벌 팬덤 채널로 Embed 카드 발송.
        - 5건 이하: 이벤트별 개별 Embed 카드 발송 (디스코드 1회 최대 10개 Embed 지원)
        - 6건 이상: 도배 방지를 위해 요약 리스트 Embed 카드 1장으로 묶음 발송
        """
        active_new = [e for e in new_events if e.status == "active"]
        if not active_new:
            return

        if len(active_new) <= max_individual:
            embeds = [self._build_event_embed(ev) for ev in active_new]
            payload = {
                "username": "K-POP POB Alert",
                "embeds": embeds,
            }
            self._post_webhook(self.fan_webhook_url, payload, label="팬덤채널")
            time.sleep(0.5)
        else:
            lines = []
            for ev in active_new[:15]:
                dl = ev.deadline or "마감 미기재"
                icon = "⭐" if ev.is_kfive_exclusive else "•"
                lines.append(
                    f"{icon} **[{ev.event_type}] {ev.artist}** — {ev.store_name} (`~{dl}`)"
                )
            if len(active_new) > 15:
                lines.append(f"... 외 **{len(active_new) - 15}건** 추가 업데이트")

            summary_embed = {
                "title": f"🆕 신규 K-POP 특전·팬싸·럭키드로우 {len(active_new)}건 업데이트",
                "url": self.hub_base_url,
                "description": "\n".join(lines),
                "color": self.COLOR_DEFAULT,
                "fields": [
                    {
                        "name": "🔗 전체 리스트 & 마감순 비교",
                        "value": f"[chart.i-5.co.kr 에서 바로 확인하기]({self.hub_base_url})",
                        "inline": False,
                    }
                ],
                "footer": {"text": f"K-POP POB Hub · {now_kst_str()} KST"},
            }
            payload = {
                "username": "K-POP POB Alert",
                "embeds": [summary_embed],
            }
            self._post_webhook(self.fan_webhook_url, payload, label="팬덤채널")

    def notify_admin_error(self, store_name: str, error_detail: str) -> None:
        """특정 판매처 파서 오류 또는 수집 0건 발생 시 관리자 비공개 채널로 경고 발송."""
        embed = {
            "title": f"🚨 [{store_name}] 사이트 구조 변경 또는 수집 실패 - 점검 필요",
            "description": f"```{error_detail[:500]}```",
            "color": self.COLOR_ERROR,
            "fields": [
                {"name": "점검 대상", "value": store_name, "inline": True},
                {"name": "발생 시각 (KST)", "value": now_kst_str(), "inline": True},
                {
                    "name": "조치 안내",
                    "value": "`config/sites.json`의 URL/선택자 또는 개별 파서 상태를 확인하세요.",
                    "inline": False,
                },
            ],
            "footer": {"text": "K-POP POB Collector · Admin Monitor"},
        }
        payload = {
            "username": "POB Collector Monitor",
            "embeds": [embed],
        }
        self._post_webhook(self.admin_webhook_url, payload, label="관리자경보")
