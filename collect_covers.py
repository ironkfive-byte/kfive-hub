"""
K-FIVE HUB — Official Album & Artist Portrait Auto-Collector
1. LIVE CHART (Top 100): Apple iTunes Search API -> official album jackets (albums)
2. POB HUB Artists: Deezer Artist API -> Wikipedia Artist Photo -> official artist portraits (artists)
   - Automatically upgrades previously saved iTunes album jackets in `artists` to official artist portraits.
   - Never overwrites admin-managed photos (stored separately in Cloudflare D1 `admin_overrides`).
Zero API key, zero cost, 7-day miss cache.
"""

import datetime
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MANIFEST_PATH = ROOT / "data" / "covers_manifest.json"
CHART_PATH = ROOT / "data" / "chart_data.json"
POB_PATH = ROOT / "data" / "pob_data.json"

USER_AGENT = "Mozilla/5.0 (compatible; KFiveHubCovers/2.0; +https://chart.i-5.co.kr)"
MAX_ALBUM_LOOKUPS = 40
MAX_ARTIST_LOOKUPS = 80
MISS_TTL_SEC = 7 * 86400

# Common Korean / partial POB artist names -> canonical search name
ARTIST_ALIASES = {
    "온앤오프": "ONF",
    "투피엠": "2PM",
    "더윈드": "The Wind",
    "키키": "KiiiKiii",
    "키빗업": "KEYVITUP",
    "엑스러브": "XLOV",
    "앰퍼샌드원": "AMPERS&ONE",
    "앳하트": "AtHeart",
    "배진영": "BAE JIN YOUNG",
    "싸이커스": "xikers",
    "리노": "Lee Know",
    "이서연": "Lee Seoyeon",
    "연준": "YEONJUN",
    "르세라핌": "LE SSERAFIM",
    "프로미스나인": "fromis_9",
    "베리베리": "VERIVERY",
    "올아워즈": "ALL(H)OURS",
    "오드유스": "ODD YOUTH",
    "라이즈": "RIIZE",
    "엔시티드림": "NCT DREAM",
    "세븐틴": "SEVENTEEN",
    "스트레이키즈": "Stray Kids",
    "투모로우바이투게더": "TOMORROW X TOGETHER",
    "투어스": "TWS",
    "트와이스": "TWICE",
    "하이라이트": "HIGHLIGHT",
    "보이넥스트도어": "BOYNEXTDOOR",
    "엔하이픈": "ENHYPEN",
    "에이티즈": "ATEEZ",
    "아이브": "IVE",
    "에스파": "aespa",
    "제로베이스원": "ZEROBASEONE",
    "아일릿": "ILLIT",
    "베이비몬스터": "BABYMONSTER",
    "엔믹스": "NMIXX",
    "키스오브라이프": "KISS OF LIFE",
    "킥플립": "KickFlip",
    "하츠투하츠": "Hearts2Hearts",
    "미야오": "MEOVV",
    "이즈나": "izna",
    "트레저": "TREASURE",
    "더보이즈": "THE BOYZ",
    "몬스타엑스": "MONSTA X",
    "크래비티": "CRAVITY",
    "피원하모니": "P1Harmony",
    "드리핀": "DRIPPIN",
    "템페스트": "TEMPEST",
    "이븐": "EVNNE",
    "티아이오티": "TIOT",
    "트리플에스": "tripleS",
    "큐더블유이알": "QWER",
    "데이식스": "DAY6",
    "엑스디너리히어로즈": "Xdinary Heroes",
    "엔플라잉": "N.Flying",
    "슈퍼주니어": "SUPER JUNIOR",
    "샤이니": "SHINee",
    "엑소": "EXO",
    "레드벨벳": "Red Velvet",
    "잇지": "ITZY",
    "여자아이들": "(G)I-DLE",
    "스테이씨": "STAYC",
    "빌리": "Billlie",
    "케플러": "Kep1er",
    "유니스": "UNIS",
    "리센느": "RESCENE",
    "영파씨": "YOUNG POSSE",
    "방탄소년단": "BTS",
    "블랙핑크": "BLACKPINK",
    "뉴진스": "NewJeans",
    "아이유": "IU",
    "태연": "TAEYEON",
    "백현": "BAEKHYUN",
    "도영": "DOYOUNG",
    "재현": "JAEHYUN",
    "마크": "MARK",
    "텐": "TEN",
    "해찬": "HAECHAN",
    "정국": "Jung Kook",
    "지민": "Jimin",
    "진": "Jin",
    "제이홉": "j-hope",
    "뷔": "V",
    "지드래곤": "G-DRAGON",
    "로제": "ROSÉ",
    "제니": "JENNIE",
    "리사": "LISA",
    "지수": "JISOO",
    "조유리": "JO YURI",
    "최예나": "YENA",
    "권은비": "KWON EUNBI",
    "강다니엘": "KANG DANIEL",
    "박지훈": "PARK JIHOON",
    "김재환": "KIM JAE HWAN",
    "하성운": "HA SUNG WOON",
    "정세운": "JEONG SEWOON",
    "이채연": "LEE CHAE YEON",
    "김우석": "KIM WOO SEOK",
    "한승우": "HAN SEUNG WOO",
    "홍지윤": "Hong Ji Yun",
    "홀린": "WhOLLiN",
    "크록티칼": "ChRocktikal",
}

NON_ARTIST_RE = re.compile(
    r"^(?:20\d{2}\s*SM|SEASON'?S?\s*GREETINGS?|PHOTOCARD\s*EVENT|SPECIAL\s*EVENT|"
    r"LUCKY\s*DRAW(?:\s*EVENT)?|POP[\-\s]?UP(?:\s*STORE)?|MD\s*EVENT|EVENT|NOTICE|공지|이벤트)$",
    re.IGNORECASE,
)

TRAILING_ALBUM_NOISE_RE = re.compile(
    r"\s+(?:THE|1ST|2ND|3RD|[4-9]TH|10TH|FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|SEVENTH|EIGHTH|"
    r"MINI|FULL|SINGLE|ALBUM|EP|LP|VOL\.?\s*\d*|PART\.?\s*\d*|VER\.?|"
    r"['\"\[‘“][^'\"\]]*).*$",
    re.IGNORECASE,
)


def norm_cover_key(s: str) -> str:
    s = str(s or "").lower()
    s = re.sub(r"[`'\"]", "", s)
    s = re.sub(r"[\s\(\)\[\]\-_·•.,:/&×+~!*＜＞<>]+", "", s)
    return s


def clean_album_query(title: str) -> str:
    s = str(title or "").strip()
    s = re.sub(
        r"\((?:Weverse|Nemo|Poca|Kit|KiT|PLVE|SMC|Platform|Tape|LP|CD|Meta|Qr|QR|"
        r"Digipack|Jewel|Photobook|Standard|Compact|Limited|Ver\.?)[^)]*\)",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"\[[^\]]*\]", "", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def clean_artist_candidates(raw_artist: str) -> list[str]:
    """Return ordered list of clean search queries for an artist."""
    s = str(raw_artist or "").strip()
    if not s:
        return []
    # Strip leading date/notice brackets
    s = re.sub(r"^(?:\[[^\]]*\]|\([^)]*\))\s*", "", s).strip()
    if not s or NON_ARTIST_RE.match(s):
        return []
    if re.match(r"^[\[\(]?\d{2,4}[\./\-]?\d{0,2}[\./\-]?\d{0,2}[\]\)]?$", s):
        return []
    if re.search(r"특전|프리뷰|preview|포토카드|사인회|시간변경|공지|당첨|마감|lucky\s*draw|special\s*event|photocard\s*event", s, re.IGNORECASE):
        return []

    candidates: list[str] = []

    # 1. Parenthesized English/canonical name e.g. "키키 (KiiiKiii)"
    m = re.search(r"\(([A-Za-z0-9\s\.\-&'!_]+)\)", s)
    if m and len(m.group(1).strip()) >= 2:
        eng = m.group(1).strip()
        if eng.lower() not in ("the", "lee", "kim", "park", "choi"):
            candidates.append(eng)

    # 2. Strip unclosed or closed parentheses e.g. "더윈드 (The" -> "더윈드"
    base = re.sub(r"\s*\([^)]*\)?", "", s).strip()
    base = re.sub(r"\s*\[[^\]]*\]?", "", base).strip()

    # 3. Strip trailing album words e.g. "fromis_9 THE", "VERIVERY 8th", "ALL(H)OURS SIXTH", "YEONJUN 'NO LABELS"
    base_no_noise = TRAILING_ALBUM_NOISE_RE.sub("", base).strip()
    base_no_noise = re.sub(r"['\"\[‘“]+$", "", base_no_noise).strip()

    # Check alias table on both base and base_no_noise
    for probe in (base_no_noise, base, s):
        k = norm_cover_key(probe)
        if k in ARTIST_ALIASES:
            candidates.append(ARTIST_ALIASES[k])

    for probe in (base_no_noise, base):
        if probe and len(probe) >= 2 and not NON_ARTIST_RE.match(probe):
            candidates.append(probe)

    # Deduplicate preserving order
    seen = set()
    out = []
    for c in candidates:
        ck = norm_cover_key(c)
        if ck and ck not in seen:
            seen.add(ck)
            out.append(c)
    return out


def fetch_json(url: str, timeout: int = 12) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def itunes_search_artwork(term: str, entity: str = "album") -> str:
    if not term or len(term) < 2:
        return ""
    for country in ("KR", "US"):
        params = urllib.parse.urlencode({
            "term": term,
            "media": "music",
            "entity": entity,
            "country": country,
            "limit": 5,
        })
        url = f"https://itunes.apple.com/search?{params}"
        try:
            data = fetch_json(url, timeout=12)
        except Exception as exc:
            print(f"[WARN] iTunes lookup failed ({country}, {term}): {exc}")
            continue
        for item in (data.get("results") or []):
            art = item.get("artworkUrl100") or item.get("artworkUrl60") or ""
            if art:
                return re.sub(r"\d+x\d+bb", "600x600bb", art)
    return ""


def is_valid_deezer_portrait(url: str) -> bool:
    if not url or not url.startswith("http"):
        return False
    # Filter out Deezer's blank/default gray silhouette placeholder
    if "/images/artist//" in url or "d41d8cd98f00b204e9800998ecf8427e" in url:
        return False
    return True


def deezer_search_artist_portrait(term: str) -> str:
    """Fetch official artist profile photo (portrait/group photo, NOT album cover) from Deezer API."""
    if not term or len(term) < 2:
        return ""
    params = urllib.parse.urlencode({"q": term, "limit": 8})
    url = f"https://api.deezer.com/search/artist?{params}"
    try:
        data = fetch_json(url, timeout=12)
    except Exception as exc:
        print(f"[WARN] Deezer artist lookup failed ({term}): {exc}")
        return ""

    results = data.get("data") or []
    if not results:
        return ""

    target_k = norm_cover_key(term)
    best_exact = None
    best_close = None

    for item in results:
        pic = item.get("picture_xl") or item.get("picture_big") or item.get("picture_medium") or ""
        if not is_valid_deezer_portrait(pic):
            continue
        name = str(item.get("name") or "")
        nk = norm_cover_key(name)
        fans = int(item.get("nb_fan") or 0)

        if nk == target_k:
            if best_exact is None or fans > best_exact[0]:
                best_exact = (fans, pic)
        elif target_k and nk and (target_k in nk or nk in target_k):
            # Avoid matching tiny 2-char substrings into unrelated long names
            if min(len(target_k), len(nk)) >= 3:
                if best_close is None or fans > best_close[0]:
                    best_close = (fans, pic)

    if best_exact:
        return best_exact[1]
    if best_close:
        return best_close[1]
    return ""


def wikipedia_search_artist_portrait(term: str) -> str:
    """Fallback: fetch official press/publicity thumbnail from English or Korean Wikipedia."""
    if not term or len(term) < 2:
        return ""
    queries = [
        ("en", f"{term} (group)"),
        ("en", f"{term} (singer)"),
        ("en", term),
        ("ko", f"{term} (음악 그룹)"),
        ("ko", f"{term} (가수)"),
        ("ko", term),
    ]
    music_hint_re = re.compile(
        r"south korean|k-pop|boy band|girl group|singer|rapper|vocalist|musical group|"
        r"대한민국|보이 그룹|걸 그룹|가수|래퍼|아이돌|음악 그룹",
        re.IGNORECASE,
    )
    for lang, q in queries:
        params = urllib.parse.urlencode({
            "action": "query",
            "titles": q,
            "redirects": "1",
            "prop": "pageimages|extracts",
            "exintro": "1",
            "explaintext": "1",
            "exsentences": "2",
            "pithumbsize": "600",
            "format": "json",
        })
        url = f"https://{lang}.wikipedia.org/w/api.php?{params}"
        try:
            data = fetch_json(url, timeout=10)
        except Exception:
            continue
        pages = (data.get("query") or {}).get("pages") or {}
        for page_id, page in pages.items():
            if str(page_id) == "-1":
                continue
            thumb = (page.get("thumbnail") or {}).get("source") or ""
            extract = str(page.get("extract") or "")
            if not thumb or thumb.lower().endswith(".svg") or thumb.lower().endswith(".svg.png"):
                continue
            if music_hint_re.search(extract):
                return thumb
    return ""


def find_official_artist_portrait(raw_artist: str) -> str:
    candidates = clean_artist_candidates(raw_artist)
    for q in candidates:
        pic = deezer_search_artist_portrait(q)
        time.sleep(0.25)
        if pic:
            return pic
    for q in candidates[:2]:
        pic = wikipedia_search_artist_portrait(q)
        time.sleep(0.2)
        if pic:
            return pic
    return ""


def is_already_portrait(url: str) -> bool:
    u = str(url or "").lower()
    if not u:
        return False
    # Deezer artist portraits or Wikipedia/Wikimedia portraits are already artist photos
    return any(host in u for host in ("dzcdn.net/images/artist", "deezer.com", "wikimedia.org", "wikipedia.org"))


def load_manifest() -> dict:
    if MANIFEST_PATH.exists():
        try:
            d = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                d.setdefault("artists", {})
                d.setdefault("albums", {})
                d.setdefault("_missed", {})
                return d
        except Exception:
            pass
    return {"artists": {}, "albums": {}, "_missed": {}}


def main() -> None:
    manifest = load_manifest()
    artists_map: dict = manifest["artists"]
    albums_map: dict = manifest["albums"]
    now_ts = int(datetime.datetime.now(datetime.timezone.utc).timestamp())

    # Prune expired misses
    missed: dict = {}
    for k, ts in (manifest.get("_missed") or {}).items():
        try:
            if now_ts - int(ts) < MISS_TTL_SEC:
                missed[k] = int(ts)
        except Exception:
            continue

    album_lookups = 0
    artist_lookups = 0
    added_albums = 0
    added_artists = 0
    upgraded_artists = 0

    # 1. LIVE CHART Top 100 Albums -> Official Album Jackets (iTunes)
    if CHART_PATH.exists():
        try:
            chart_data = json.loads(CHART_PATH.read_text(encoding="utf-8"))
            items = chart_data.get("items") or []
            for row in items[:100]:
                if album_lookups >= MAX_ALBUM_LOOKUPS:
                    break
                artist = str(row.get("artist") or "").strip()
                title = str(row.get("title") or "").strip()
                if not artist or not title:
                    continue
                ak = norm_cover_key(title)
                ak_clean = norm_cover_key(clean_album_query(title))
                if (ak and ak in albums_map) or (ak_clean and ak_clean in albums_map):
                    continue
                miss_key = "alb:" + (ak_clean or ak)
                if miss_key in missed:
                    continue

                cands = clean_artist_candidates(artist)
                q_artist = cands[0] if cands else artist
                q_album = clean_album_query(title) or title
                art_url = itunes_search_artwork(f"{q_artist} {q_album}", entity="album")
                album_lookups += 1
                time.sleep(0.35)
                if not art_url and q_artist:
                    art_url = itunes_search_artwork(q_artist, entity="album")
                    album_lookups += 1
                    time.sleep(0.35)

                if art_url:
                    if ak:
                        albums_map[ak] = art_url
                    if ak_clean:
                        albums_map[ak_clean] = art_url
                    added_albums += 1
                else:
                    missed[miss_key] = now_ts
        except Exception as exc:
            print(f"[WARN] Failed reading chart_data.json: {exc}")

    # 2. POB HUB Active Artists -> Official Artist Portraits (Deezer -> Wikipedia)
    #    Automatically fills missing artists AND upgrades old iTunes album covers to artist portraits.
    if POB_PATH.exists():
        try:
            pob_data = json.loads(POB_PATH.read_text(encoding="utf-8"))
            events = pob_data.get("events") if isinstance(pob_data, dict) else pob_data
            seen_artists = set()
            for ev in (events or []):
                if artist_lookups >= MAX_ARTIST_LOOKUPS:
                    break
                if ev.get("status") == "closed":
                    continue
                raw_artist = str(ev.get("artist") or "").strip()
                if not raw_artist or raw_artist in seen_artists:
                    continue
                seen_artists.add(raw_artist)

                cands = clean_artist_candidates(raw_artist)
                if not cands:
                    continue

                k_full = norm_cover_key(raw_artist)
                ko_part = re.sub(r"\s*\([^)]*\)?.*$", "", raw_artist).strip()
                k_ko = norm_cover_key(ko_part)
                k_clean = norm_cover_key(cands[0])

                existing_url = artists_map.get(k_full) or artists_map.get(k_ko) or artists_map.get(k_clean) or ""
                if is_already_portrait(existing_url):
                    # Propagate existing portrait to any missing alias keys
                    for k in (k_full, k_ko, k_clean):
                        if k and not is_already_portrait(artists_map.get(k, "")):
                            artists_map[k] = existing_url
                    continue

                miss_key = "portrait:" + (k_clean or k_full)
                if miss_key in missed:
                    continue

                portrait_url = find_official_artist_portrait(raw_artist)
                artist_lookups += 1
                if portrait_url:
                    was_existing = bool(existing_url)
                    for k in (k_full, k_ko, k_clean):
                        if k:
                            artists_map[k] = portrait_url
                    if was_existing:
                        upgraded_artists += 1
                    else:
                        added_artists += 1
                else:
                    missed[miss_key] = now_ts
        except Exception as exc:
            print(f"[WARN] Failed reading pob_data.json: {exc}")

    kst_now = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=9)
    manifest["updated_at"] = kst_now.strftime("%Y-%m-%d %H:%M KST")
    manifest["artists"] = artists_map
    manifest["albums"] = albums_map
    manifest["_missed"] = missed

    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"[OK] Covers updated: +{added_albums} chart albums, +{added_artists} new artist portraits, "
        f"~{upgraded_artists} upgraded to portraits "
        f"(total albums={len(albums_map)}, artists={len(artists_map)}, lookups={album_lookups + artist_lookups})"
    )


if __name__ == "__main__":
    main()
