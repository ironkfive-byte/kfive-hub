#!/usr/bin/env python3
"""
K-FIVE HUB — Official Agency & Distributor Real-Time Release + Comeback News Collector
- Primary: Uses YouTube Data API v3 `playlistItems.list` on each agency's uploads playlist
  (`UU...`), costing only 1 quota unit per channel (~26 units/run, <3% of free daily quota)
  so GitHub Actions runners are NEVER blocked by YouTube RSS throttling.
- Fallback: Falls back automatically to public YouTube RSS if YOUTUBE_API_KEY is unset.
- Collects Korean K-POP comeback / debut / album release press news via Google News RSS
  and extracts release dates for the K-FIVE HUB Calendar tab.
- Optionally sends newly discovered rookie debuts & comebacks to DISCORD_ADMIN_WEBHOOK_URL.
"""
import datetime
import html
import json
import os
import pathlib
import re
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

BASE_DIR = pathlib.Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_PATH = DATA_DIR / "label_releases.json"
CHANNEL_CACHE_PATH = DATA_DIR / "label_channel_cache.json"
NOTIFIED_PATH = DATA_DIR / "label_notified.json"
NEWS_I18N_CACHE_PATH = DATA_DIR / "label_news_i18n_cache.json"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
KST = datetime.timezone(datetime.timedelta(hours=9))

LABEL_CHANNELS = [
    # Major 4 + THEBLACKLABEL
    {"group": "HYBE", "name": "HYBE LABELS", "id": "UC3IZKseVpdzPSBaWxBxundA"},
    {"group": "SM", "name": "SMTOWN", "id": "UCEf_Bc-KVd7onSeifS3py9g"},
    {"group": "JYP", "name": "JYP Entertainment", "id": "UCaO6TYtlC8U5ttz62hTrZgg"},
    {"group": "YG·THEBLACK", "name": "YG ENTERTAINMENT", "handle": "@YGEntertainment"},
    {"group": "YG·THEBLACK", "name": "THEBLACKLABEL", "id": "UCg8ZzloDPTrOiGztK0C9txQ"},
    {"group": "YG·THEBLACK", "name": "BABYMONSTER", "handle": "@officialBABYMONSTER"},
    {"group": "YG·THEBLACK", "name": "TREASURE", "handle": "@OfficialTreasure"},
    # Key Mid-Tier Agencies
    {"group": "STARSHIP", "name": "starshipTV", "id": "UCYDmx2Sfpnaxg488yBpZIGg"},
    {"group": "CUBE·KQ", "name": "CUBE Entertainment", "handle": "@theunitedcube"},
    {"group": "CUBE·KQ", "name": "KQ ENTERTAINMENT", "id": "UCQdq-lqPEq_yZ_wP_kuVB9Q"},
    {"group": "중견 기획사", "name": "FNCEnt", "handle": "@FNCEnt"},
    {"group": "중견 기획사", "name": "RBW", "handle": "@RBW_Official"},
    {"group": "중견 기획사", "name": "Woollim", "handle": "@woolliment"},
    {"group": "중견 기획사", "name": "WM Entertainment", "handle": "@WM_ENTERTAINMENT"},
    {"group": "중견 기획사", "name": "P NATION", "handle": "@PNATION"},
    {"group": "중견 기획사", "name": "KISS OF LIFE (S2)", "handle": "@KISSOFLIFE_S2"},
    {"group": "중견 기획사", "name": "tripleS (MODHAUS)", "handle": "@tripleSofficial"},
    {"group": "중견 기획사", "name": "ARTMS (MODHAUS)", "handle": "@official_artms"},
    # LAPONE (J-POP Core)
    {"group": "LAPONE", "name": "JO1", "id": "UCsmXiDP8S40uBeJYxvyulmA"},
    {"group": "LAPONE", "name": "INI", "handle": "@INI_official"},
    {"group": "LAPONE", "name": "ME:I", "handle": "@official_me_i_"},
    {"group": "LAPONE", "name": "DXTEEN", "handle": "@DXTEEN"},
    # Major Korean Music Distributors (Covers 80-90% of Rookie & Indie Agencies)
    {"group": "유통사·신인", "name": "1theK", "id": "UCweOkPb1wVVH0Q0Tlj4a5Pw"},
    {"group": "유통사·신인", "name": "Stone Music", "handle": "@StoneMusicEnt"},
    {"group": "유통사·신인", "name": "GENIE MUSIC", "handle": "@genie"},
    {"group": "유통사·신인", "name": "Danal Entertainment", "id": "UCpmctTnUfbeoycGhieZQAmw"},
]

PROMO_INCLUDE_RE = re.compile(
    r"(m/v|\bmv\b|music\s*video|official\s*video|뮤직비디오|ミュージックビデオ|"
    r"teaser|티저|trailer|트레일러|highlight\s*medley|하이라이트\s*메들리|"
    r"album\s*sampler|track\s*sampler|debut\s*film|데뷔|comeback|컴백|"
    r"performance\s*video|퍼포먼스|special\s*clip|live\s*clip|"
    r"concept\s*film|mood\s*sampler|title\s*track|pre-?release|선공개|track\s*video|"
    r"visualizer|비주얼라이저|lyric\s*video|official\s*film)",
    re.IGNORECASE,
)

PROMO_EXCLUDE_RE = re.compile(
    r"(#shorts|\bshorts\b|vlog|브이로그|behind|비하인드|making|메이킹|"
    r"reaction|리액션|unboxing|언박싱|interview|인터뷰|episode|\bep\.\s*\d+|"
    r"challenge|챌린지|fancam|직캠|playlist|플레이리스트|1시간|모음|"
    r"dance\s*practice|안무\s*연습|recording|녹음|jacket\s*shoot|자켓\s*촬영|"
    r"audition|오디션|notice|안내|merch|md\s*preview|season'?s\s*greetings|"
    r"greetings|christmas\s*message|new\s*year\s*message|happy\s*birthday|"
    r"ost\s*part|드라마\s*ost|배우|actor|actress|profile\s*film|프로필\s*필름|"
    r"프로필\s*티저|화보|선수|스포츠|예능|스케치|sketch)",
    re.IGNORECASE,
)

TEASER_RE = re.compile(
    r"(teaser|티저|trailer|트레일러|medley|메들리|sampler|샘플러|"
    r"concept\s*film|mood\s*film|spoiler|preview|pre-?release|선공개)",
    re.IGNORECASE,
)

DEBUT_RE = re.compile(
    r"(debut|데뷔|1st\s*(mini|single|album|ep)|첫\s*번째\s*(미니|싱글|앨범))",
    re.IGNORECASE,
)

MV_RE = re.compile(
    r"(m/v|\bmv\b|music\s*video|official\s*video|뮤직비디오|ミュージックビデオ|track\s*video)",
    re.IGNORECASE,
)

PERF_RE = re.compile(
    r"(performance|퍼포먼스|special\s*clip|live\s*clip|choreography|stage\s*video|visualizer|lyric\s*video)",
    re.IGNORECASE,
)

NEWS_QUERIES = [
    {"kind": "신인 데뷔", "q": '"신인" ("데뷔" OR "데뷔 앨범") (걸그룹 OR 보이그룹 OR 아이돌)'},
    {"kind": "컴백", "q": '"컴백 확정" OR "컴백" ("미니앨범" OR "정규앨범" OR "싱글 앨범")'},
    {"kind": "앨범 발매", "q": '("미니앨범 발매" OR "정규앨범 발매" OR "신보 발매") K팝 OR 아이돌'},
]

NEWS_EXCLUDE_RE = re.compile(
    r"(주가|코스피|코스닥|실적|영업이익|매출|증권|목표가|열애|결혼|논란|사과|학폭|소송|사망|부고|정치|대통령|"
    r"예능|편스토랑|런닝맨|유퀴즈|놀면\s*뭐하니|나\s*혼자\s*산다|아는\s*형님|복면가왕|드라마|영화|시사회|제작발표회|포토타임|화보|광고\s*모델|시청률|하차|출연\s*확정|MC\s*발탁|요리|먹방)",
    re.IGNORECASE,
)


def http_get(url, timeout=15):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def load_json(path, default):
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return default


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def resolve_channel_id(handle, cache, api_key=""):
    key = handle.strip().lower()
    if key in cache and str(cache[key]).startswith("UC"):
        return cache[key]
    clean_handle = handle.strip().lstrip("@")
    # 1. Try YouTube Data API v3 forHandle (1 quota unit, never blocked)
    if api_key:
        try:
            q = urllib.parse.urlencode(
                {"part": "id", "forHandle": clean_handle, "key": api_key}
            )
            data = json.loads(http_get(f"https://www.googleapis.com/youtube/v3/channels?{q}", timeout=15))
            items = data.get("items") or []
            if items and items[0].get("id", "").startswith("UC"):
                cid = items[0]["id"]
                cache[key] = cid
                return cid
        except Exception as e:
            print(f"[WARN] API resolve handle {handle} failed: {e}")
    # 2. Fallback HTML scrape
    try:
        body = http_get(f"https://www.youtube.com/@{clean_handle}", timeout=15)
        for pat in (
            r'"externalId"\s*:\s*"(UC[a-zA-Z0-9_-]{20,})"',
            r'"channelId"\s*:\s*"(UC[a-zA-Z0-9_-]{20,})"',
            r'channel_id=(UC[a-zA-Z0-9_-]{20,})',
        ):
            m = re.search(pat, body)
            if m:
                cid = m.group(1)
                cache[key] = cid
                return cid
    except Exception as e:
        print(f"[WARN] HTML resolve handle {handle} failed: {e}")
    return None


def classify_video(title):
    if DEBUT_RE.search(title) and not TEASER_RE.search(title):
        return "DEBUT"
    if TEASER_RE.search(title):
        return "TEASER"
    if MV_RE.search(title):
        return "MV"
    if PERF_RE.search(title):
        return "PERFORMANCE"
    return "TEASER"


def extract_artist_from_title(title, channel_name):
    cleaned = html.unescape(title or "").strip()
    cleaned = re.sub(r"^\[[^\]]{1,24}\]\s*", "", cleaned)
    cleaned = re.sub(r"^\([^)]{1,24}\)\s*", "", cleaned)
    for sep in (" - ", " | ", "｜", " ‘", " '", ' "', "「", "『"):
        if sep in cleaned:
            cand = cleaned.split(sep, 1)[0].strip()
            if 1 <= len(cand) <= 36:
                return cand
    if channel_name in ("JO1", "INI", "ME:I", "DXTEEN", "BABYMONSTER", "TREASURE"):
        return channel_name
    return cleaned[:24].strip() or channel_name


def parse_iso_to_kst(iso_str):
    try:
        dt = datetime.datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        dt_kst = dt.astimezone(KST)
        return dt_kst.isoformat(), dt_kst.strftime("%Y-%m-%d")
    except Exception:
        now = datetime.datetime.now(KST)
        return now.isoformat(), now.strftime("%Y-%m-%d")


def filter_and_format_video(vid, title, pub_raw, label_info, cutoff):
    title = unicodedata.normalize("NFKC", html.unescape((title or "").strip()))
    if not vid or not title:
        return None
    if PROMO_EXCLUDE_RE.search(title):
        return None
    if not PROMO_INCLUDE_RE.search(title):
        return None

    pub_kst, ymd = parse_iso_to_kst(pub_raw)
    try:
        dt_obj = datetime.datetime.fromisoformat(pub_kst)
        if dt_obj < cutoff:
            return None
    except Exception:
        pass

    return {
        "video_id": vid,
        "title": title,
        "artist": extract_artist_from_title(title, label_info["name"]),
        "channel": label_info["name"],
        "label_group": label_info["group"],
        "release_type": classify_video(title),
        "published_at": pub_kst,
        "ymd": ymd,
        "thumbnail": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
        "url": f"https://www.youtube.com/watch?v={vid}",
    }


def fetch_youtube_api_uploads(channel_id, label_info, api_key, cutoff_days=60):
    """Fetch latest uploads via YouTube Data API v3 playlistItems (1 quota unit/call)."""
    if not api_key or not channel_id.startswith("UC"):
        return []
    uploads_playlist = "UU" + channel_id[2:]
    q = urllib.parse.urlencode(
        {
            "part": "snippet",
            "playlistId": uploads_playlist,
            "maxResults": 12,
            "key": api_key,
        }
    )
    url = f"https://www.googleapis.com/youtube/v3/playlistItems?{q}"
    items = []
    cutoff = datetime.datetime.now(KST) - datetime.timedelta(days=cutoff_days)
    try:
        data = json.loads(http_get(url, timeout=15))
        for entry in data.get("items") or []:
            sn = entry.get("snippet") or {}
            res = sn.get("resourceId") or {}
            vid = (res.get("videoId") or "").strip()
            title = sn.get("title") or ""
            pub_raw = sn.get("publishedAt") or ""
            formatted = filter_and_format_video(vid, title, pub_raw, label_info, cutoff)
            if formatted:
                items.append(formatted)
    except Exception as e:
        print(f"[WARN] API playlistItems failed for {label_info['name']} ({channel_id}): {e}")
    return items


def fetch_youtube_rss(channel_id, label_info, cutoff_days=60):
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    items = []
    try:
        xml_text = http_get(url, timeout=15)
        root = ET.fromstring(xml_text)
    except Exception as e:
        print(f"[WARN] RSS fetch failed for {label_info['name']} ({channel_id}): {e}")
        return items

    ns = {
        "atom": "http://www.w3.org/2005/Atom",
        "yt": "http://www.youtube.com/xml/schemas/2015",
    }
    cutoff = datetime.datetime.now(KST) - datetime.timedelta(days=cutoff_days)

    for entry in root.findall("atom:entry", ns):
        vid_el = entry.find("yt:videoId", ns)
        title_el = entry.find("atom:title", ns)
        pub_el = entry.find("atom:published", ns)
        if vid_el is None or title_el is None:
            continue
        vid = (vid_el.text or "").strip()
        title = title_el.text or ""
        pub_raw = (pub_el.text or "").strip() if pub_el is not None else ""
        formatted = filter_and_format_video(vid, title, pub_raw, label_info, cutoff)
        if formatted:
            items.append(formatted)
    return items


def extract_date_from_news_title(title, fallback_dt):
    year = fallback_dt.year
    m = re.search(r"(202[5-9])\s*[년.\-/]\s*(\d{1,2})\s*[월.\-/]\s*(\d{1,2})\s*일?", title)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}", True
    m = re.search(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일", title)
    if m:
        mo, d = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            y = year + 1 if (fallback_dt.month == 12 and mo <= 2) else year
            return f"{y:04d}-{mo:02d}-{d:02d}", True
    return fallback_dt.strftime("%Y-%m-%d"), False


def extract_artist_from_news(title):
    t = re.sub(r"^\[[^\]]+\]\s*", "", title).strip()
    t = re.sub(r"\s*[-|·]\s*[^-|·]+$", "", t).strip()
    m = re.match(r"^['\"‘“]?([A-Za-z0-9가-힣&·\s]{2,18}?)['\"’”]?(?:,|·|\s+(?:컴백|데뷔|신보|미니|정규|싱글|앨범|첫))", t)
    if m:
        cand = m.group(1).strip()
        if len(cand) >= 2 and cand not in ("신인", "걸그룹", "보이그룹", "아이돌", "오늘", "내일"):
            return cand
    return "K-POP"


def fetch_comeback_news(max_items=24):
    news_items = []
    seen_titles = set()
    now_kst = datetime.datetime.now(KST)

    for qinfo in NEWS_QUERIES:
        encoded = urllib.parse.quote(qinfo["q"])
        url = f"https://news.google.com/rss/search?q={encoded}+when:7d&hl=ko&gl=KR&ceid=KR:ko"
        try:
            xml_text = http_get(url, timeout=15)
            root = ET.fromstring(xml_text)
        except Exception as e:
            print(f"[WARN] News RSS fetch failed ({qinfo['kind']}): {e}")
            continue

        for item in root.findall("./channel/item")[:15]:
            raw_title = html.unescape((item.findtext("title") or "").strip())
            link = (item.findtext("link") or "").strip()
            pub_date = (item.findtext("pubDate") or "").strip()
            source = html.unescape((item.findtext("source") or "").strip())
            if not raw_title or not link:
                continue
            if NEWS_EXCLUDE_RE.search(raw_title):
                continue

            clean_title = raw_title
            if source and clean_title.endswith(" - " + source):
                clean_title = clean_title[: -(len(source) + 3)].strip()

            norm_key = re.sub(r"[\s\W]+", "", clean_title)[:28]
            if norm_key in seen_titles:
                continue
            seen_titles.add(norm_key)

            try:
                dt = datetime.datetime.strptime(pub_date, "%a, %d %b %Y %H:%M:%S %Z")
                dt_kst = dt.replace(tzinfo=datetime.timezone.utc).astimezone(KST)
            except Exception:
                dt_kst = now_kst

            clean_title = unicodedata.normalize("NFKC", clean_title)
            release_ymd, has_explicit_date = extract_date_from_news_title(clean_title, dt_kst)
            # Guard against far-future misparsed dates (>120 days ahead -> use publish date)
            try:
                rel_dt = datetime.datetime.strptime(release_ymd, "%Y-%m-%d").replace(tzinfo=KST)
                if (rel_dt - now_kst).days > 120 or (now_kst - rel_dt).days > 60:
                    release_ymd = dt_kst.strftime("%Y-%m-%d")
                    has_explicit_date = False
            except Exception:
                release_ymd = dt_kst.strftime("%Y-%m-%d")
                has_explicit_date = False

            artist = extract_artist_from_news(clean_title)
            # Deduplicate same-issue news across different press outlets (artist key OR shared rare tokens)
            if artist != "K-POP":
                issue_key = f"issue::{re.sub(r'[^a-z0-9가-힣]', '', artist.lower())}"
                if issue_key in seen_titles:
                    continue
                seen_titles.add(issue_key)
            sig_tokens = [
                tok for tok in re.findall(r"[A-Za-z]{3,}|[가-힣]{2,}", clean_title)
                if tok.lower() not in ("kpop", "new", "the", "and", "for")
                and tok not in ("신인", "걸그룹", "보이그룹", "아이돌", "컴백", "데뷔", "앨범", "발매", "확정", "미니앨범", "정규앨범", "싱글", "공개", "티저", "신곡", "오늘", "내일", "단독", "공식")
            ]
            overlap_hit = False
            for prev_item in news_items:
                prev_toks = prev_item.get("_sig_tokens") or set()
                if len(set(sig_tokens) & prev_toks) >= 2:
                    overlap_hit = True
                    break
            if overlap_hit:
                continue
            news_items.append(
                {
                    "title": clean_title,
                    "artist": artist,
                    "kind": qinfo["kind"],
                    "source": source or "K-POP News",
                    "url": link,
                    "published_at": dt_kst.isoformat(),
                    "ymd": release_ymd,
                    "has_explicit_date": has_explicit_date,
                    "_sig_tokens": set(sig_tokens),
                }
            )

    news_items.sort(key=lambda x: x["published_at"], reverse=True)
    for it in news_items:
        it.pop("_sig_tokens", None)
    return news_items[:max_items]



def translate_ko_text(text, target_lang):
    """Free Google Translate endpoint (no API key) for Korean news headlines -> en / ja / zh-CN."""
    if not text:
        return ""
    try:
        q = urllib.parse.urlencode(
            {"client": "gtx", "sl": "ko", "tl": target_lang, "dt": "t", "q": text}
        )
        raw = http_get(f"https://translate.googleapis.com/translate_a/single?{q}", timeout=10)
        parsed = json.loads(raw)
        if isinstance(parsed, list) and parsed and isinstance(parsed[0], list):
            translated = "".join(seg[0] for seg in parsed[0] if isinstance(seg, list) and seg and seg[0])
            return translated.strip() or text
    except Exception as e:
        print(f"[WARN] Translate ({target_lang}) failed: {e}")
    return text


def enrich_news_translations(news_items):
    cache = load_json(NEWS_I18N_CACHE_PATH, {})
    changed = False
    for n in news_items:
        ko_title = n.get("title", "").strip()
        if not ko_title:
            continue
        cached = cache.get(ko_title)
        if isinstance(cached, dict) and cached.get("en") and cached.get("jp") and cached.get("cn"):
            n["title_en"] = cached["en"]
            n["title_jp"] = cached["jp"]
            n["title_cn"] = cached["cn"]
        else:
            en_t = translate_ko_text(ko_title, "en")
            jp_t = translate_ko_text(ko_title, "ja")
            cn_t = translate_ko_text(ko_title, "zh-CN")
            n["title_en"] = en_t
            n["title_jp"] = jp_t
            n["title_cn"] = cn_t
            cache[ko_title] = {"en": en_t, "jp": jp_t, "cn": cn_t}
            changed = True
    if changed:
        # Keep cache bounded to latest 300 headlines
        if len(cache) > 300:
            keys = list(cache.keys())[-300:]
            cache = {k: cache[k] for k in keys}
        save_json(NEWS_I18N_CACHE_PATH, cache)
    return news_items


def build_calendar_releases(releases, news_items):
    cal = []
    seen = set()
    for n in news_items:
        if not n.get("has_explicit_date"):
            continue
        key = (n["ymd"], re.sub(r"\s+", "", n["artist"]).lower(), n["kind"])
        if key in seen:
            continue
        seen.add(key)
        cal.append(
            {
                "ymd": n["ymd"],
                "artist": n["artist"],
                "title": n["title"],
                "title_en": n.get("title_en", ""),
                "title_jp": n.get("title_jp", ""),
                "title_cn": n.get("title_cn", ""),
                "kind": n["kind"],
                "label": n["source"],
                "url": n["url"],
            }
        )
    for r in releases:
        if r["release_type"] not in ("MV", "DEBUT"):
            continue
        kind = "신인 데뷔" if r["release_type"] == "DEBUT" else "신곡·앨범 발매"
        key = (r["ymd"], re.sub(r"\s+", "", r["artist"]).lower())
        if key in seen:
            continue
        seen.add(key)
        cal.append(
            {
                "ymd": r["ymd"],
                "artist": r["artist"],
                "title": r["title"],
                "kind": kind,
                "label": r["channel"],
                "url": r["url"],
                "video_id": r["video_id"],
            }
        )
    cal.sort(key=lambda x: x["ymd"], reverse=True)
    return cal[:120]


def send_discord_alert(new_releases, new_news):
    webhook = os.environ.get("DISCORD_ADMIN_WEBHOOK_URL", "").strip()
    if not webhook or (not new_releases and not new_news):
        return
    lines = ["**[K-FIVE HUB] 신인 데뷔 · 소속사 신곡 실시간 감지**"]
    if new_releases:
        lines.append("\n**[공식 유튜브 신곡·티저]**")
        for r in new_releases[:8]:
            lines.append(f"- [{r['label_group']} / {r['release_type']}] {r['title']} ({r['url']})")
    if new_news:
        lines.append("\n**[컴백·신인 데뷔 공식 기사]**")
        for n in new_news[:6]:
            lines.append(f"- [{n['kind']} · {n['ymd']}] {n['title']}")
    payload = json.dumps({"content": "\n".join(lines)[:1950]}).encode("utf-8")
    try:
        req = urllib.request.Request(
            webhook,
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": UA},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            print(f"[INFO] Discord alert sent: HTTP {resp.status}")
    except Exception as e:
        print(f"[WARN] Discord alert failed: {e}")


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    api_key = (os.environ.get("YOUTUBE_API_KEY") or "").strip()
    print(f"[INFO] YOUTUBE_API_KEY configured: {'YES' if api_key else 'NO (RSS fallback)'}")

    cache = load_json(CHANNEL_CACHE_PATH, {})
    notified = set(load_json(NOTIFIED_PATH, []))

    all_releases = []
    seen_vids = set()
    for info in LABEL_CHANNELS:
        cid = info.get("id")
        if not cid and info.get("handle"):
            cid = resolve_channel_id(info["handle"], cache, api_key=api_key)
        if not cid:
            continue
        entries = fetch_youtube_api_uploads(cid, info, api_key, cutoff_days=60) if api_key else []
        if not entries:
            entries = fetch_youtube_rss(cid, info, cutoff_days=60)
        print(f"[INFO] {info['group']} / {info['name']}: {len(entries)} items")
        for item in entries:
            if item["video_id"] in seen_vids:
                continue
            core_t = re.sub(r"#[\w가-힣]+", "", item["title"])
            core_t = re.sub(r"[^a-z0-9가-힣ぁ-んァ-ヶ一-龯]", "", core_t.lower())[:36]
            dup_key = f"{item['channel'].lower()}::{core_t}"
            if core_t and dup_key in seen_vids:
                continue
            seen_vids.add(item["video_id"])
            if core_t:
                seen_vids.add(dup_key)
            all_releases.append(item)

    all_releases.sort(key=lambda x: x["published_at"], reverse=True)
    all_releases = all_releases[:150]

    news_items = enrich_news_translations(fetch_comeback_news(max_items=24))
    calendar_releases = build_calendar_releases(all_releases, news_items)

    save_json(CHANNEL_CACHE_PATH, cache)

    if not all_releases and not news_items and OUTPUT_PATH.exists():
        print("[WARN] Both YouTube and News returned 0 items; preserving existing data/label_releases.json")
        return

    now_kst = datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")
    output = {
        "updated_at": now_kst,
        "total_releases": len(all_releases),
        "total_news": len(news_items),
        "label_groups": [
            "HYBE",
            "SM",
            "JYP",
            "YG·THEBLACK",
            "STARSHIP",
            "CUBE·KQ",
            "중견 기획사",
            "LAPONE",
            "유통사·신인",
        ],
        "releases": all_releases,
        "news": news_items,
        "calendar_releases": calendar_releases,
    }
    save_json(OUTPUT_PATH, output)
    print(f"[OK] Saved {len(all_releases)} releases, {len(news_items)} news, {len(calendar_releases)} calendar items -> {OUTPUT_PATH}")

    fresh_releases = [
        r for r in all_releases
        if r["video_id"] not in notified and r["release_type"] in ("MV", "DEBUT")
    ]
    fresh_news = [
        n for n in news_items
        if n["url"] not in notified and n.get("has_explicit_date")
    ]
    if notified:
        send_discord_alert(fresh_releases, fresh_news)
    for r in all_releases:
        notified.add(r["video_id"])
    for n in news_items:
        notified.add(n["url"])
    save_json(NOTIFIED_PATH, sorted(notified)[-600:])


if __name__ == "__main__":
    main()
