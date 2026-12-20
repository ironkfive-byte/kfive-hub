# -*- coding: utf-8 -*-
from __future__ import annotations

import random
import time
from abc import ABC, abstractmethod
from typing import Any, List, Tuple

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from core.models import PobEvent


class ParserError(RuntimeError):
    """특정 판매처 수집 실패 시 장애 격리 및 관리자 알림용 예외."""


DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}


class BaseParser(ABC):
    """모든 판매처 파서가 상속받는 공통 베이스 클래스."""

    def __init__(self, site_config: dict, global_settings: dict):
        self.config = site_config
        self.global_settings = global_settings
        self.site_id: str = site_config["id"]
        self.store_name: str = site_config["store_name"]
        self.base_url: str = site_config["base_url"].rstrip("/")
        self.timeout: int = int(global_settings.get("request_timeout_sec", 15))
        self.delay_range: Tuple[float, float] = tuple(
            site_config.get("delay_range", global_settings.get("default_delay_range", [2.0, 5.0]))
        )
        self.session = self._build_session(int(global_settings.get("max_retries", 2)))
        self._request_count = 0

    def _build_session(self, max_retries: int) -> requests.Session:
        session = requests.Session()
        session.headers.update(DEFAULT_HEADERS)
        retry = Retry(
            total=max_retries,
            backoff_factor=1.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
        )
        adapter = HTTPAdapter(max_retries=retry)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        return session

    def _polite_delay(self) -> None:
        """첫 요청 이후 매 요청 전 랜덤 2~5초 딜레이 적용 (서버 부하·차단 방지)."""
        if self._request_count > 0:
            low, high = self.delay_range
            time.sleep(random.uniform(low, high))
        self._request_count += 1

    def fetch_html(self, url: str, params: dict | None = None) -> BeautifulSoup:
        self._polite_delay()
        try:
            resp = self.session.get(url, params=params, timeout=self.timeout)
            resp.raise_for_status()
            if not resp.encoding or resp.encoding.lower() == "iso-8859-1":
                resp.encoding = resp.apparent_encoding or "utf-8"
            return BeautifulSoup(resp.text, "lxml")
        except Exception as exc:
            raise ParserError(f"[{self.store_name}] HTML 요청 실패 ({url}): {exc}") from exc

    def fetch_json(self, url: str, params: dict | None = None, headers: dict | None = None) -> Any:
        self._polite_delay()
        try:
            resp = self.session.get(url, params=params, headers=headers, timeout=self.timeout)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            raise ParserError(f"[{self.store_name}] JSON 요청 실패 ({url}): {exc}") from exc

    @abstractmethod
    def collect(self) -> List[PobEvent]:
        """판매처에서 표준 PobEvent 리스트를 수집해 반환."""
        raise NotImplementedError
