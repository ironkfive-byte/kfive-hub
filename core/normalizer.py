# -*- coding: utf-8 -*-
from __future__ import annotations

import re
from typing import Optional

# 이벤트 유형 판별 키워드 (우선순위 순)
EVENT_TYPE_RULES = [
    ("영통팬싸", [r"영통", r"영상통화", r"video\s*call", r"videocall", r"콜\s*이벤트", r"meet\s*&\s*call"]),
    ("대면팬싸", [r"대면", r"팬싸", r"팬사인", r"사인회", r"fansign", r"fan\s*sign", r"오프라인\s*사인"]),
    ("럭키드로우", [r"럭키드로우", r"럭드", r"lucky\s*draw", r"luckydraw"]),
    ("시그", [r"시즌\s*그리팅", r"시그", r"season'?s\s*greeting", r"seasons\s*greeting"]),
    ("POB", [r"예약\s*판매", r"예판", r"특전", r"미공개\s*포토카드", r"포토카드", r"포카", r"photocard", r"\bpob\b", r"pre-?order", r"benefit"]),
]

# 제목 앞머리 노이즈 태그 제거용
PREFIX_NOISE_RE = re.compile(
    r"^\s*(?:[\[\(【<](?:예약판매|예판|특전|단독|공지|이벤트|진행중|마감|NEW|HOT|PRE-ORDER|POB|EVENT|LUCKY\s*DRAW|대면|영통|팬싸)[\]\)】>]\s*)+",
    re.IGNORECASE,
)

# 1) 쇼핑몰 자체 프로모션·비음반/비굿즈 잡음 차단 블랙리스트
NON_KPOP_NOISE_PATTERNS = [
    r"집에서", r"집으로", r"K-?카페", r"PAYCO", r"결제\s*혜택", r"쿠폰", r"프로모션",
    r"균일가", r"유통기한", r"유통기한\s*임박", r"K-?BEAUTY", r"K-?뷰티", r"Lip\s*Balm",
    r"스텔라\s*블레이드", r"Stellar\s*Blade", r"World\s*Pass", r"THE\s*HYUNDAI",
    r"출석\s*체크", r"적립금", r"배송\s*지연", r"배송\s*안내", r"리뷰\s*이벤트",
    r"특가\s*이벤트", r"할인전", r"당첨자\s*발표", r"당첨자발표", r"\bWINNER\b",
    r"휴무\s*안내", r"회원\s*가입", r"신규\s*가입", r"카드\s*혜택", r"무이자",
    r"Artist\s*Collection", r"BEST\s*OF\s*K-?BEAUTY", r"Neonaire",
]

# 2) 실제 K-POP 아티스트·앨범·특전·팬싸·시그·굿즈 허용 화이트리스트
KPOP_ALLOW_PATTERNS = [
    r"포토카드", r"포카", r"photocard", r"\bpob\b", r"미공개", r"특전",
    r"팬싸", r"팬사인", r"사인회", r"fan\s*sign", r"fansign",
    r"영통", r"영상통화", r"video\s*call", r"videocall", r"meet\s*&\s*call",
    r"럭키드로우", r"럭드", r"lucky\s*draw", r"luckydraw",
    r"시즌\s*그리팅", r"season'?s\s*greeting", r"seasons\s*greeting", r"시그",
    r"쇼케이스", r"showcase", r"예약\s*판매", r"예판", r"pre-?order",
    r"앨범", r"album", r"미니\s*\d*집", r"정규\s*\d*집", r"싱글", r"\bmini\b", r"\bsingle\b",
    r"poca", r"digipack", r"응원봉", r"light\s*stick", r"official\s*md",
    r"스페셜\s*이벤트", r"special\s*event", r"special\s*offline", r"fan\s*event",
    r"발매\s*기념", r"포토부스", r"하이바이", r"폴라로이드", r"콘서트", r"concert",
    r"팬미팅", r"fanmeeting", r"포토북", r"photobook", r"포토\s*이벤트", r"스페셜\s*포토",
    r"사진관", r"무드등", r"오너먼트", r"묵찌빠", r"손거울", r"키캡",
]

# 3) 제목이 아티스트명 단독으로 올라오는 공식 이벤트 배너용 주요 K-POP 아티스트 화이트리스트
KNOWN_KPOP_ARTISTS = [
    r"SUPER\s*JUNIOR", r"The\s*Wind", r"더윈드", r"온앤오프", r"\bONF\b", r"\bEXO\b", r"\bLISA\b",
    r"\bBTS\b", r"방탄소년단", r"BLACKPINK", r"블랙핑크", r"\bIVE\b", r"아이브", r"SEVENTEEN", r"세븐틴",
    r"Stray\s*Kids", r"스트레이\s*키즈", r"\bNCT\b", r"ENHYPEN", r"엔하이픈", r"\bTXT\b", r"투모로우바이투게더",
    r"TWICE", r"트와이스", r"ITZY", r"있지", r"NMIXX", r"엔믹스", r"ATEEZ", r"에이티즈",
    r"aespa", r"에스파", r"LE\s*SSERAFIM", r"르세라핌", r"NewJeans", r"뉴진스", r"ILLIT", r"아일릿",
    r"BABYMONSTER", r"베이비몬스터", r"ZEROBASEONE", r"제로베이스원", r"RIIZE", r"라이즈",
    r"\bTWS\b", r"투어스", r"BOYNEXTDOOR", r"보이넥스트도어", r"DAY6", r"데이식스",
    r"THEBLACKLABEL", r"ENOCH", r"에녹", r"WENDY", r"웬디", r"ARTMS", r"아르테미스",
    r"HIGHLIGHT", r"하이라이트", r"B1A4", r"오마이걸", r"OH\s*MY\s*GIRL", r"KISS\s*OF\s*LIFE",
    r"MONSTA\s*X", r"몬스타엑스", r"TREASURE", r"트레저", r"SHINee", r"샤이니", r"Red\s*Velvet",
    r"AHOF", r"아홉", r"KickFlip", r"킥플립", r"NEXZ", r"넥스지", r"LUN8", r"루네이트",
    r"NOWZ", r"나우즈", r"i-?dle", r"아이들", r"VERIVERY", r"베리베리", r"NiziU", r"니쥬",
    r"SF9", r"성한빈", r"배진영", r"ALPHA\s*DRIVE\s*ONE",
]


def is_valid_kpop_event(
    title: str,
    artist: str = "",
    summary: str = "",
    is_kfive_exclusive: bool = False,
) -> bool:
    """
    실제 K-POP 아티스트·앨범·특전(POB)·팬싸·영통·시즌그리팅 이벤트만 통과시키고
    쇼핑몰 자체 프로모션(쿠폰, 결제혜택, K-뷰티, 카페, 게임, 당첨자발표 등)은 차단.
    """
    if is_kfive_exclusive:
        return True

    text = f"{artist or ''} {title or ''} {summary or ''}".strip()
    if len(text) < 2:
        return False

    # 블랙리스트 최우선 차단
    for pat in NON_KPOP_NOISE_PATTERNS:
        if re.search(pat, text, re.IGNORECASE):
            return False

    # K-POP 핵심 이벤트 키워드 통과
    for pat in KPOP_ALLOW_PATTERNS:
        if re.search(pat, text, re.IGNORECASE):
            return True

    # 아티스트명 단독 배너 통과
    for pat in KNOWN_KPOP_ARTISTS:
        if re.search(pat, text, re.IGNORECASE):
            return True

    return False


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
        if not re.match(r"^(예판|특전|단독|공지|이벤트|포카|미공포|초동|온라인몰|NOTICE)$", cand, re.IGNORECASE):
            return cand

    # 2) '아티스트명 - 앨범명' 또는 '아티스트명 : 앨범명' 패턴
    m = re.match(r"^([가-힣A-Za-z0-9&.()\s'’!]{2,32}?)\s*[-–—|/:]\s+", cleaned)
    if m:
        return m.group(1).strip()

    # 3) 공백 기준 앞 1~2어절 fallback
    tokens = cleaned.split()
    return " ".join(tokens[:2]) if tokens else "Unknown"


def parse_deadline_kst(text: str) -> Optional[str]:
    """
    텍스트에서 마감일시를 추출해 'YYYY-MM-DD HH:MM' (KST) 형식으로 정규화.
    1) 구간 표기('2026.12.07 ~ 01.10 KST', '2026.12.04 ~ 12.28', '2026.05.01 ~ 2026.05.10 23:59')를
       최우선 파싱하여 종료일에 연도가 생략된 경우에도 시작 연도 및 연말->연초(+1년)를 정확히 보정.
    2) 구간 표기가 없으면 기존처럼 YYYY.MM.DD 패턴 중 마지막 날짜를 채택.
    """
    if not text:
        return None

    # 1) 구간 표기 우선: 시작일(YYYY.MM.DD) ~ 종료일([YYYY.]MM.DD [HH:MM])
    range_pat = re.compile(
        r"(20\d{2})[.\-/년\s]+(\d{1,2})[.\-/월\s]+(\d{1,2})(?:일)?"
        r"(?:\s*(?:\([^)]*\))?\s*\d{1,2}:\d{2})?"
        r"\s*[~～\-–—]\s*"
        r"(?:(20\d{2})[.\-/년\s]+)?"
        r"(\d{1,2})[.\-/월\s]+(\d{1,2})(?:일)?"
        r"(?:\s*(?:\([^)]*\))?\s*(\d{1,2}):(\d{2}))?",
        re.IGNORECASE,
    )
    range_matches = range_pat.findall(text)
    if range_matches:
        sy_s, sm_s, sd_s, ey_s, em_s, ed_s, hh, mm = range_matches[-1]
        sy, sm = int(sy_s), int(sm_s)
        em, ed = int(em_s), int(ed_s)
        if ey_s:
            ey = int(ey_s)
        else:
            # 시작월이 종료월보다 크면 연말->연초 전환으로 보고 +1년 보정 (예: 2026.12.07 ~ 01.10 -> 2027-01-10)
            ey = sy + 1 if em < sm else sy
        hour = int(hh) if hh else 23
        minute = int(mm) if mm else 59
        if 1 <= em <= 12 and 1 <= ed <= 31 and 0 <= hour <= 23 and 0 <= minute <= 59:
            return f"{ey:04d}-{em:02d}-{ed:02d} {hour:02d}:{minute:02d}"

    # 2) 단일/다중 YYYY.MM.DD 패턴 fallback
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
