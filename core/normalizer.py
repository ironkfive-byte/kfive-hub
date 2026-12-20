# -*- coding: utf-8 -*-
from __future__ import annotations

import re
from typing import Optional

# 이벤트 유형 판별 키워드 (우선순위 순)
EVENT_TYPE_RULES = [
    ("영통팬싸", [r"영통", r"영상통화", r"video\s*call", r"videocall", r"콜\s*이벤트"]),
    ("대면팬싸", [r"대면", r"팬싸", r"팬사인", r"사인회", r"fansign", r"fan\s*sign", r"오프라인\s*사인"]),
    ("럭키드로우", [r"럭키드로우", r"럭드", r"lucky\s*draw", r"luckydraw"]),
    ("시그", [r"시즌\s*그리팅", r"시그", r"season'?s\s*greeting"]),
    ("POB", [r"예약\s*판매", r"예판", r"특전", r"미공개\s*포토카드", r"포카", r"pob", r"pre-?order", r"benefit"]),
]

# 제목 앞머리 노이즈 태그 제거용
PREFIX_NOISE_RE = re.compile(
    r"^\s*(?:[\[\(【<](?:예약판매|예판|특전|단독|공지|이벤트|진행중|마감|NEW|HOT|PRE-ORDER|POB|EVENT|LUCKY\s*DRAW|대면|영통|팬싸)[\]\)】>]\s*)+",
    re.IGNORECASE,
)


def classify_event_type(title: str, summary: str = "", default: str = "기타") -> str:
    text = f"{title} {summary}"
    for label, patterns in EVENT_TYPE_RULES:
        for pat in patterns:
            if re.search(pat, text, re.IGNORECASE):
                return label
    return default


def extract_artist(title: str) -> str:
    """
    제목에서 아티스트명 추출.
    예: '[특전] (여자)아이들 - 7th Mini Album' -> '(여자)아이들'
        '[SEVENTEEN] 12th Mini Album 예약판매' -> 'SEVENTEEN'
    """
    cleaned = PREFIX_NOISE_RE.sub("", title).strip()

    # 1) [아티스트명] ... 패턴
    m = re.match(r"^[\[\(【]([가-힣A-Za-z0-9&.\-\s'’!]+?)[\]\)】]", cleaned)
    if m and len(m.group(1).strip()) <= 30:
        cand = m.group(1).strip()
        if not re.match(r"^(예판|특전|단독|공지|이벤트|포카|미공포|초동)$", cand):
            return cand

    # 2) '아티스트명 - 앨범명' 또는 '아티스트명 : 앨범명' 패턴
    m = re.match(r"^([가-힣A-Za-z0-9&.\(\)\s'’!]{2,32}?)\s*[-–—|/:]\s+", cleaned)
    if m:
        return m.group(1).strip()

    # 3) 공백 기준 앞 1~2어절 fallback
    tokens = cleaned.split()
    return " ".join(tokens[:2]) if tokens else "Unknown"


def parse_deadline_kst(text: str) -> Optional[str]:
    """
    텍스트에서 마감일시를 추출해 'YYYY-MM-DD HH:MM' (KST) 형식으로 정규화.
    구간('2026.05.01 ~ 2026.05.10 23:59')이 있으면 마지막 날짜(마감일)를 우선 채택.
    """
    if not text:
        return None
    matches = re.findall(
        r"(20\d{2})[.\-/년\s]+(\d{1,2})[.\-/월\s]+(\d{1,2})(?:일)?(?:\s*(?:\([월화수목금토일]\))?\s*(\d{1,2}):(\d{2}))?",
        text,
    )
    if not matches:
        return None
    y, mo, d, hh, mm = matches[-1]
    hour = int(hh) if hh else 23
    minute = int(mm) if mm else 59
    if not (1 <= int(mo) <= 12 and 1 <= int(d) <= 31 and 0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return f"{int(y):04d}-{int(mo):02d}-{int(d):02d} {hour:02d}:{minute:02d}"


def build_pob_summary(title: str, raw_summary: str = "", event_type: str = "기타") -> str:
    """저작권 안전: 본문 전문 대신 조건 요약 텍스트만 짧게 정리."""
    text = re.sub(r"\s+", " ", (raw_summary or "")).strip()
    if text:
        return text[:160] + ("..." if len(text) > 160 else "")
    return f"{event_type} 진행 (상세 특전 조건은 공식 판매처 링크 확인)"
