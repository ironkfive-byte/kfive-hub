#!/usr/bin/env python3
"""
K-FIVE HUB — Official K-POP & J-POP MV + Live Chart MV Auto Collector
1. HOT K-POP MV Banner (`videos`):
   - KR trending official K-POP MVs + official agency RSS (HYBE, JYP, SMTOWN, 1theK).
2. HOT J-POP MV Banner (`jpop_videos`):
   - Slot #1 (Guaranteed LAPONE Popularity Rotation):
     Collects popular official MVs across LAPONE artists (JO1, INI, ME:I, DXTEEN, IS:SUE),
     ranks them by real YouTube viewCount (popularity), and rotates through the ranked list
     one step per run (`lapone_rotation_idx`: #1 -> #2 -> #3 -> ... -> #1) so it never gets
     stuck on a single song.
   - Slots #2–#3: Popular J-POP Idol official MVs sorted by view count (popularity).
3. LIVE CHART Album MV Matcher (`chart_mvs`):
   - Matches Top 30 Circle Chart albums STRICTLY to official agency, distributor, official artist,
     or licensed '- Topic' channels.
Fault-isolated: preserves existing data/youtube_mvs.json on total failure and exits 0.
"""
import datetime
import html
import json
import os
import pathlib
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

BASE_DIR = pathlib.Path(__file__).resolve().parent
OUTPUT_PATH = BASE_DIR / "data" / "youtube_mvs.json"
CHART_DATA_PATH = BASE_DIR / "data" / "chart_data.json"
WEEKLY_CONFIG_PATH = BASE_DIR / "config" / "weekly_candidates.json"
VOTE_API_URL = "https://chart.i-5.co.kr/api/vote"

CHANNELS = [
    {"name": "HYBE LABELS", "id": "UC3IZKseVpdzPSBaWxBxundA"},
    {"name": "JYP Entertainment", "id": "UCaO6TYtlC8U5ttz62hTrZgg"},
    {"name": "SMTOWN", "id": "UCEf_Bc-KVd7onSeifS3py9g"},
    {"name": "1theK", "id": "UCweOkPb1wVVH0Q0Tlj4a5Pw"},
]

LAPONE_RSS_CHANNELS = [
    {"name": "JO1", "id": "UCsmXiDP8S40uBeJYxvyulmA"},
]

KPOP_OFFICIAL_CHANNEL_RE = re.compile(
    r"(hybe|jyp|smtown|yg\s*entertainment|yg\s*plus|1thek|stone\s*music|starship|"
    r"kq\s*entertainment|theblacklabel|cube|wakeone|pledis|bighit|belift|source\s*music|"
    r"ador|studio\s*choom|genie\s*music|bugs|kakao|cj\s*enm|mnet|m2|kbs\s*kpop|mbckpop|"
    r"sbs\s*kpop|fantagio|fnc\s*ent|rbw|wm\s*ent|modhaus|edam|p\s*nation|ist\s*ent|"
    r"woollim|jellyfish|brandnew|mbk|dsp|c9|maroo|yuehua|high\s*up|attrakt|s2\s*ent|"
    r"antenna|aomg|h1ghr|more\s*vision|at\s*area|konnect|swing|beat\s*interactive|"
    r"superbell|universal\s*music|sony\s*music|warner\s*music|vevo|"
    r"official|entertainment|records|labels)",
    re.IGNORECASE,
)

LAPONE_OFFICIAL_CHANNELS = {
    "jo1",
    "ini",
    "mei",
    "dxteen",
    "issue",
    "laponeentertainment",
    "laponegirls",
    "lapone",
    "jo1official",
    "iniofficial",
    "meiofficial",
    "dxteenofficial",
    "issueofficial",
}

# Strict mainstream clean J-POP whitelist ONLY (brand-safety lockdown: no unknown/unverified channels)
JPOP_SAFE_WHITELIST_RE = re.compile(
    r"(jo1|\bini\b|me:i|dxteen|is:sue|lapone|"
    r"niziu|nexz|&team|aoen|hybe\s*labels\s*japan|jyp\s*entertainment\s*japan|"
    r"snow\s*man|sixtones|king\s*&\s*prince|naniwa\s*danshi|なにわ男子|travis\s*japan|"
    r"be:first|mazzel|\bhana\b|bmsg|"
    r"nogizaka46|乃木坂46|sakurazaka46|櫻坂46|hinatazaka46|日向坂46|"
    r"number_i|imp\.|fruits\s*zipper|candy\s*tune|cutie\s*street|kawaii\s*lab|"
    r"\bxg\b|xgalx|perfume|yoasobi|mrs\.?\s*green\s*apple|official髭男dism|da-ice)",
    re.IGNORECASE,
)

# Brand-safety NSFW / explicit / 18+ blocklist (applied to BOTH K-POP and J-POP MVs)
NSFW_BLOCK_RE = re.compile(
    r"(19금|18\+|r-?18|\br18\b|nsfw|uncensored|explicit|naked|nude|adult\s*only|erotic|"
    r"sexy\s*ver|성인|노출|모자이크|에로|エロ|裸|モザイク|セクシー|成人|過激|官能|全裸|下着|水着)",
    re.IGNORECASE,
)

FAN_OR_UNOFFICIAL_CHANNEL_RE = re.compile(
    r"(fan|sub|subs|lyric|lyrics|가사|번역|직캠|fancam|cover|커버|歌ってみた|弾いてみた|"
    r"archive|clip|clips|edit|edits|reaction|리액션|unboxing|언박싱|vlog|브이로그|"
    r"shorts|쇼츠|playlist|플레이리스트|nightcore|sped\s*up|slowed|karaoke|노래방|"
    r"mr\s*removed|color\s*coded)",
    re.IGNORECASE,
)

MV_INCLUDE_RE = re.compile(
    r"(m/v|\bmv\b|music\s*video|official\s*video|뮤직비디오|ミュージックビデオ)",
    re.IGNORECASE,
)

MV_EXCLUDE_RE = re.compile(
    r"(teaser|trailer|spoiler|behind|making|reaction|medley|preview|shorts|commentary|"
    r"interview|highlight|choreography\s*behind|mv\s*shoot|sketch|countdown|playlist|"
    r"플레이리스트|모음|1시간|가사|lyrics|cover|커버|歌ってみた|弾いてみた|unboxing|언박싱|"
    r"vocaloid|보컬로이드|우타우|utau|hatsune\s*miku|하츠네\s*미쿠|初音ミク|"
    r"kasane\s*teto|카사네\s*테토|重音テト|오토마치\s*우나|otomachi\s*una|구미|gumi|"
    r"synthesizer\s*v|신디사이저\s*v|ai\s*cover|nightcore|color\s*coded)",
    re.IGNORECASE,
)

CHART_MV_EXCLUDE_RE = re.compile(
    r"(teaser|티저|trailer|spoiler|behind|비하인드|making|메이킹|reaction|리액션|"
    r"unboxing|언박싱|shorts|쇼츠|cover|커버|review|리뷰|haul|하울|vlog|브이로그|"
    r"playlist|플레이리스트|1시간|모음|가사|lyrics|color\s*coded|fancam|직캠|"
    r"sped\s*up|slowed|nightcore|karaoke|노래방)",
    re.IGNORECASE,
)

CHART_MV_PREFER_RE = re.compile(
    r"(m/v|\bmv\b|music\s*video|official\s*video|official\s*audio|performance\s*video|"
    r"special\s*clip|track\s*video|뮤직비디오)",
    re.IGNORECASE,
)

ALBUM_EDITION_RE = re.compile(
    r"\s*[\(\[](?:weverse|nemo|poca|kit|ki\s*t|lp|smc|cd|tape|platform|meta|qr|"
    r"digipack|jewel|smart|minirecord|ever|keytag|vinyl|cassette|smini|plve|"
    r"ver\.?|version|limited|special)[^\)\]]*[\)\]]",
    re.IGNORECASE,
)

NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
}


def make_chart_key(artist, title):
    a = re.sub(r"\s+", " ", (artist or "").strip().lower())
    t = re.sub(r"\s+", " ", (title or "").strip().lower())
    return f"{a}||{t}"


def clean_artist_name(artist):
    text = (artist or "").strip()
    text = re.sub(r"[\(\)\[\]]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def clean_album_title(title):
    text = (title or "").strip()
    text = ALBUM_EDITION_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def is_topic_or_auto_channel(channel_name):
    ch = (channel_name or "").strip().lower()
    return ch.endswith("- topic") or ch == "release - topic" or ch.endswith(" topic")


def normalize_token(text):
    return re.sub(r"[^a-z0-9가-힣]", "", (text or "").lower())


def is_lapone_official_channel(channel_name):
    if not channel_name or FAN_OR_UNOFFICIAL_CHANNEL_RE.search(channel_name):
        return False
    if is_topic_or_auto_channel(channel_name):
        return False
    norm = normalize_token(channel_name)
    return norm in LAPONE_OFFICIAL_CHANNELS or "lapone" in norm


def is_age_restricted_item(item):
    cd = (item or {}).get("contentDetails") or {}
    cr = cd.get("contentRating") or {}
    return str(cr.get("ytRating") or "").strip() == "ytAgeRestricted"


def is_nsfw_text(title="", channel="", description=""):
    combined = f"{title or ''} {channel or ''} {description or ''}"
    return bool(NSFW_BLOCK_RE.search(combined))


def is_safe_jpop_whitelist_channel(channel_name):
    ch = (channel_name or "").strip()
    if not ch:
        return False
    if is_topic_or_auto_channel(ch) or FAN_OR_UNOFFICIAL_CHANNEL_RE.search(ch):
        return False
    if is_nsfw_text(channel=ch):
        return False
    if is_lapone_official_channel(ch):
        return True
    return bool(JPOP_SAFE_WHITELIST_RE.search(ch))


def is_official_artist_channel(channel_name, artist_name):
    ch_norm = normalize_token(channel_name)
    if not ch_norm or len(ch_norm) < 2:
        return False
    raw_parts = re.split(r"[\(\)\[\],/&]+", artist_name or "")
    parts = [normalize_token(p) for p in raw_parts if len(normalize_token(p)) >= 2]
    for p in parts:
        if ch_norm == p:
            return True
        if ch_norm == f"{p}official" or ch_norm == f"official{p}" or ch_norm == f"{p}music":
            return True
    return False


def is_verified_official_chart_channel(channel_name, artist_name):
    ch = (channel_name or "").strip()
    if not ch:
        return False
    if FAN_OR_UNOFFICIAL_CHANNEL_RE.search(ch):
        return False
    if is_topic_or_auto_channel(ch):
        return True
    if KPOP_OFFICIAL_CHANNEL_RE.search(ch):
        return True
    if is_official_artist_channel(ch, artist_name):
        return True
    return False


def fetch_video_safety_and_views_map(api_key, video_ids):
    """Fetches real viewCount + contentDetails (ytAgeRestricted check) for up to 50 IDs in 1 unit."""
    ids = [v for v in video_ids if v][:50]
    if not ids:
        return {}, set()
    params = urllib.parse.urlencode(
        {
            "part": "statistics,contentDetails",
            "id": ",".join(ids),
            "key": api_key,
        }
    )
    url = f"https://www.googleapis.com/youtube/v3/videos?{params}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; KFiveHubBot/1.0)"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    views_out = {}
    blocked_ids = set()
    for it in data.get("items", []):
        vid = (it.get("id") or "").strip()
        if not vid:
            continue
        if is_age_restricted_item(it):
            blocked_ids.add(vid)
            continue
        views = int(((it.get("statistics") or {}).get("viewCount")) or 0)
        views_out[vid] = views
    return views_out, blocked_ids


def fetch_video_views_map(api_key, video_ids):
    views_out, _ = fetch_video_safety_and_views_map(api_key, video_ids)
    return views_out


def fetch_trending_kpop_mvs_via_api(api_key):
    params = urllib.parse.urlencode(
        {
            "part": "snippet,statistics,contentDetails",
            "chart": "mostPopular",
            "regionCode": "KR",
            "videoCategoryId": "10",
            "maxResults": "50",
            "key": api_key,
        }
    )
    url = f"https://www.googleapis.com/youtube/v3/videos?{params}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; KFiveHubBot/1.0)"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    agency_mvs = []
    for it in data.get("items", []):
        vid = (it.get("id") or "").strip()
        snip = it.get("snippet") or {}
        stats = it.get("statistics") or {}
        title = html.unescape((snip.get("title") or "").strip())
        channel = html.unescape((snip.get("channelTitle") or "Official").strip())
        published = (snip.get("publishedAt") or "").strip()
        views = int(stats.get("viewCount") or 0)

        if not vid or not title:
            continue
        if is_age_restricted_item(it):
            continue
        desc = (snip.get("description") or "")[:400]
        if is_nsfw_text(title, channel, desc):
            continue
        if is_topic_or_auto_channel(channel) or FAN_OR_UNOFFICIAL_CHANNEL_RE.search(channel):
            continue
        if MV_EXCLUDE_RE.search(title) or MV_EXCLUDE_RE.search(channel):
            continue
        if not MV_INCLUDE_RE.search(title):
            continue
        if not KPOP_OFFICIAL_CHANNEL_RE.search(channel):
            continue

        agency_mvs.append(
            {
                "video_id": vid,
                "title": title,
                "channel": channel,
                "published": published,
                "views": views,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
            }
        )

    agency_mvs.sort(key=lambda x: x.get("views", 0), reverse=True)
    return agency_mvs


def fetch_lapone_ranked_mvs_via_api(api_key):
    """Fetches popular official MVs across LAPONE artists (JO1, INI, ME:I, DXTEEN, IS:SUE),
    sorted by real viewCount (popularity) for clean rotation across runs."""
    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    params = urllib.parse.urlencode(
        {
            "part": "snippet",
            "type": "video",
            "videoEmbeddable": "true",
            "safeSearch": "strict",
            "order": "viewCount",
            "publishedAfter": since,
            "maxResults": "25",
            "q": '(JO1 OR INI OR "ME:I" OR DXTEEN OR "IS:SUE") ("Official MV" OR "Music Video")',
            "key": api_key,
        }
    )
    url = f"https://www.googleapis.com/youtube/v3/search?{params}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; KFiveHubBot/1.0)"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    candidates = []
    seen_ids = set()
    for it in data.get("items", []):
        vid = ((it.get("id") or {}).get("videoId") or "").strip()
        snip = it.get("snippet") or {}
        title = html.unescape((snip.get("title") or "").strip())
        channel = html.unescape((snip.get("channelTitle") or "").strip())
        published = (snip.get("publishedAt") or "").strip()
        if not vid or vid in seen_ids or not title or not channel:
            continue
        if not is_lapone_official_channel(channel):
            continue
        if not MV_INCLUDE_RE.search(title) or MV_EXCLUDE_RE.search(title):
            continue
        seen_ids.add(vid)
        candidates.append(
            {
                "video_id": vid,
                "title": title,
                "channel": channel,
                "published": published,
                "views": 0,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
            }
        )

    if candidates:
        try:
            views_map, blocked_ids = fetch_video_safety_and_views_map(api_key, [c["video_id"] for c in candidates])
            candidates = [c for c in candidates if c["video_id"] not in blocked_ids and not is_nsfw_text(c["title"], c["channel"])]
            for c in candidates:
                c["views"] = views_map.get(c["video_id"], 0)
        except Exception as exc:
            print(f"[WARN] Failed to fetch LAPONE view counts: {exc}")

    # Sort by popularity (viewCount descending), then interleave top song per artist first
    # so rotation cycles cleanly across JO1, INI, ME:I, DXTEEN, IS:SUE by rank
    candidates.sort(key=lambda x: x.get("views", 0), reverse=True)
    primary_per_artist = []
    secondary = []
    seen_ch = set()
    for c in candidates:
        ch_key = normalize_token(c["channel"])
        if ch_key not in seen_ch:
            seen_ch.add(ch_key)
            primary_per_artist.append(c)
        else:
            secondary.append(c)
    return (primary_per_artist + secondary)[:10]


def fetch_trending_jpop_idol_mvs_via_api(api_key):
    """Fetches JP trending MVs STRICTLY from the clean mainstream J-POP whitelist ONLY.
    Rejects any ytAgeRestricted, NSFW, or non-whitelisted channel (no broad fallback)."""
    params = urllib.parse.urlencode(
        {
            "part": "snippet,statistics,contentDetails",
            "chart": "mostPopular",
            "regionCode": "JP",
            "videoCategoryId": "10",
            "maxResults": "50",
            "key": api_key,
        }
    )
    url = f"https://www.googleapis.com/youtube/v3/videos?{params}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; KFiveHubBot/1.0)"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    safe_mvs = []
    for it in data.get("items", []):
        vid = (it.get("id") or "").strip()
        snip = it.get("snippet") or {}
        stats = it.get("statistics") or {}
        title = html.unescape((snip.get("title") or "").strip())
        channel = html.unescape((snip.get("channelTitle") or "").strip())
        desc = (snip.get("description") or "")[:400]
        published = (snip.get("publishedAt") or "").strip()
        views = int(stats.get("viewCount") or 0)

        if not vid or not title or not channel:
            continue
        if is_age_restricted_item(it):
            continue
        if is_nsfw_text(title, channel, desc):
            continue
        if not is_safe_jpop_whitelist_channel(channel):
            continue
        if MV_EXCLUDE_RE.search(title) or MV_EXCLUDE_RE.search(channel):
            continue
        if not MV_INCLUDE_RE.search(title):
            continue

        safe_mvs.append(
            {
                "video_id": vid,
                "title": title,
                "channel": channel,
                "published": published,
                "views": views,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
            }
        )

    safe_mvs.sort(key=lambda x: x.get("views", 0), reverse=True)
    return safe_mvs


def search_popular_jpop_idol_mvs_fallback(api_key):
    """Reliable popular J-POP idol MV search (used whenever JP trending has fewer than 2 idol MVs)."""
    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=180)).strftime("%Y-%m-%dT%H:%M:%SZ")
    queries = [
        "Snow Man OR SixTONES OR 乃木坂46 OR NiziU OR BE:FIRST Official MV",
        "FRUITS ZIPPER OR なにわ男子 OR Number_i OR 櫻坂46 OR &TEAM Music Video",
    ]
    results = []
    seen_ids = set()

    for q_str in queries:
        params = urllib.parse.urlencode(
            {
                "part": "snippet",
                "type": "video",
                "videoEmbeddable": "true",
                "safeSearch": "strict",
                "regionCode": "JP",
                "order": "viewCount",
                "publishedAfter": since,
                "maxResults": "20",
                "q": q_str,
                "key": api_key,
            }
        )
        url = f"https://www.googleapis.com/youtube/v3/search?{params}"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; KFiveHubBot/1.0)"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            print(f"[WARN] J-POP idol fallback query failed: {exc}")
            continue

        for it in data.get("items", []):
            vid = ((it.get("id") or {}).get("videoId") or "").strip()
            snip = it.get("snippet") or {}
            title = html.unescape((snip.get("title") or "").strip())
            channel = html.unescape((snip.get("channelTitle") or "").strip())
            published = (snip.get("publishedAt") or "").strip()
            if not vid or vid in seen_ids or not title or not channel:
                continue
            if not is_safe_jpop_whitelist_channel(channel):
                continue
            if is_nsfw_text(title, channel):
                continue
            if not MV_INCLUDE_RE.search(title) or MV_EXCLUDE_RE.search(title):
                continue
            seen_ids.add(vid)
            results.append(
                {
                    "video_id": vid,
                    "title": title,
                    "channel": channel,
                    "published": published,
                    "views": 0,
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                }
            )
        if len(results) >= 6:
            break

    if results:
        try:
            views_map, blocked_ids = fetch_video_safety_and_views_map(api_key, [r["video_id"] for r in results])
            results = [r for r in results if r["video_id"] not in blocked_ids]
            for r in results:
                r["views"] = views_map.get(r["video_id"], 0)
            results.sort(key=lambda x: x.get("views", 0), reverse=True)
        except Exception as exc:
            print(f"[WARN] Failed to fetch J-POP fallback view counts: {exc}")
    return results


def fetch_channel_mvs_rss(channel):
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel['id']}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; KFiveHubBot/1.0)"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        xml_bytes = resp.read()

    root = ET.fromstring(xml_bytes)
    items = []
    for entry in root.findall("atom:entry", NS):
        vid_el = entry.find("yt:videoId", NS)
        title_el = entry.find("atom:title", NS)
        pub_el = entry.find("atom:published", NS)
        if vid_el is None or title_el is None:
            continue
        video_id = (vid_el.text or "").strip()
        title = (title_el.text or "").strip()
        published = (pub_el.text or "").strip() if pub_el is not None else ""
        if not video_id or not title:
            continue
        if not MV_INCLUDE_RE.search(title) or MV_EXCLUDE_RE.search(title):
            continue
        items.append(
            {
                "video_id": video_id,
                "title": title,
                "channel": channel["name"],
                "published": published,
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "thumbnail": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
            }
        )
    return items


def search_album_mv_via_api(api_key, artist, album):
    q_artist = clean_artist_name(artist)
    q_album = clean_album_title(album)
    query = f"{q_artist} {q_album} official MV".strip()
    params = urllib.parse.urlencode(
        {
            "part": "snippet",
            "type": "video",
            "videoEmbeddable": "true",
            "safeSearch": "strict",
            "maxResults": "8",
            "q": query,
            "key": api_key,
        }
    )
    url = f"https://www.googleapis.com/youtube/v3/search?{params}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; KFiveHubBot/1.0)"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    items = data.get("items", [])
    best = None
    best_score = -999

    for idx, it in enumerate(items):
        vid = ((it.get("id") or {}).get("videoId") or "").strip()
        snip = it.get("snippet") or {}
        title = html.unescape((snip.get("title") or "").strip())
        channel = html.unescape((snip.get("channelTitle") or "").strip())
        if not vid or not title or not channel:
            continue

        if not is_verified_official_chart_channel(channel, artist):
            continue
        if CHART_MV_EXCLUDE_RE.search(title):
            continue

        score = 10 - idx
        if CHART_MV_PREFER_RE.search(title):
            score += 14
        if KPOP_OFFICIAL_CHANNEL_RE.search(channel):
            score += 10
        elif is_official_artist_channel(channel, artist):
            score += 8
        elif is_topic_or_auto_channel(channel):
            score += 4

        if score > best_score:
            best_score = score
            best = {
                "video_id": vid,
                "title": title,
                "channel": channel,
            }

    return best


def load_existing_output():
    if not OUTPUT_PATH.exists():
        return {}
    try:
        return json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def build_chart_mvs(api_key, existing_chart_mvs, existing_missed=None):
    chart_mvs = {}
    purged_count = 0
    for k, v in (existing_chart_mvs or {}).items():
        if not isinstance(v, dict) or not v.get("video_id"):
            continue
        artist_part = k.split("||", 1)[0] if "||" in k else ""
        if is_verified_official_chart_channel(v.get("channel", ""), artist_part):
            chart_mvs[k] = v
        else:
            purged_count += 1
    if purged_count:
        print(f"[INFO] Purged {purged_count} non-official cached chart entries.")

    # 7-day miss cache so albums without an official MV don't waste quota on every run
    now_ts = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
    miss_ttl = 7 * 86400
    missed_cache = {}
    for mk, mts in (existing_missed or {}).items():
        try:
            ts_val = int(mts)
            if now_ts - ts_val < miss_ttl:
                missed_cache[mk] = ts_val
        except Exception:
            continue

    if not CHART_DATA_PATH.exists():
        print("[INFO] data/chart_data.json not found; skipping chart MV matching.")
        return chart_mvs, missed_cache

    try:
        chart_json = json.loads(CHART_DATA_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[WARN] Failed to read chart_data.json: {exc}")
        return chart_mvs, missed_cache

    items = chart_json.get("items") if isinstance(chart_json, dict) else []
    if not isinstance(items, list) or not items:
        return chart_mvs, missed_cache

    clean_cache = {}
    for k, v in chart_mvs.items():
        if "||" in k:
            a, t = k.split("||", 1)
            ck = make_chart_key(clean_artist_name(a), clean_album_title(t))
            if ck not in clean_cache:
                clean_cache[ck] = v

    api_calls = 0
    max_new_calls = 35

    for row in items[:100]:
        artist = (row.get("artist") or "").strip()
        title = (row.get("title") or "").strip()
        if not artist or not title:
            continue
        key = make_chart_key(artist, title)
        if key in chart_mvs:
            continue

        ck = make_chart_key(clean_artist_name(artist), clean_album_title(title))
        if ck in clean_cache:
            chart_mvs[key] = clean_cache[ck]
            continue

        if key in missed_cache or ck in missed_cache:
            continue

        if not api_key or api_calls >= max_new_calls:
            continue

        try:
            matched = search_album_mv_via_api(api_key, artist, title)
            api_calls += 1
            if matched:
                chart_mvs[key] = matched
                clean_cache[ck] = matched
            else:
                missed_cache[key] = now_ts
                missed_cache[ck] = now_ts
        except Exception as exc:
            print(f"[WARN] Chart MV search failed for {artist} - {title}: {exc}")
            if "403" in str(exc) or "429" in str(exc):
                break

    print(f"[OK] Official-only Chart MVs ready (Top 100): {len(chart_mvs)} cached, {len(missed_cache)} missed-skip (new API searches: {api_calls})")
    return chart_mvs, missed_cache


def select_diverse_mvs(candidates, limit=6, exclude_ids=None):
    seen = set(exclude_ids or [])
    ch_counts = {}
    selected = []
    for item in candidates:
        vid = item["video_id"]
        ch = item["channel"]
        if vid in seen or ch_counts.get(ch, 0) >= 1:
            continue
        seen.add(vid)
        ch_counts[ch] = ch_counts.get(ch, 0) + 1
        selected.append(item)
        if len(selected) >= limit:
            return selected
    for item in candidates:
        vid = item["video_id"]
        ch = item["channel"]
        if vid in seen or ch_counts.get(ch, 0) >= 2:
            continue
        seen.add(vid)
        ch_counts[ch] = ch_counts.get(ch, 0) + 1
        selected.append(item)
        if len(selected) >= limit:
            break
    return selected




def get_kst_iso_week_key(kst_dt):
    iso = kst_dt.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def resolve_weekly_winner_artist(kst_now):
    """Determines active Week's Winner artist:
    1. winner_override in config/weekly_candidates.json (manual pin)
    2. Previous week's #1 winner from live Cloudflare D1 (/api/vote)
    3. launch_winner fallback from config/weekly_candidates.json"""
    cfg = {}
    if WEEKLY_CONFIG_PATH.exists():
        try:
            cfg = json.loads(WEEKLY_CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"[WARN] Failed to read weekly_candidates.json: {exc}")

    override = (cfg.get("winner_override") or "").strip()
    if override:
        return override, cfg

    candidates = cfg.get("candidates") or []
    id_to_name = {}
    for c in candidates:
        if isinstance(c, dict) and c.get("id") and c.get("name"):
            id_to_name[c["id"]] = c["name"]

    # Check live Cloudflare D1 API for last week's #1 winner
    try:
        req = urllib.request.Request(
            VOTE_API_URL,
            headers={"User-Agent": "Mozilla/5.0 (compatible; KFiveHubBot/1.0)"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            vdata = json.loads(resp.read().decode("utf-8"))
        prev_wid = (vdata.get("prev_winner_id") or "").strip()
        if prev_wid:
            return id_to_name.get(prev_wid, prev_wid), cfg
    except Exception as exc:
        print(f"[INFO] Live vote API lookup skipped/unavailable: {exc}")

    launch = (cfg.get("launch_winner") or "Stray Kids").strip()
    return launch, cfg


def fetch_artist_discography_mvs(api_key, artist_name):
    """Fetches official MVs for an artist (debut/1st album -> latest, chronological order),
    strictly filtered to verified official agency/artist channels."""
    queries = [
        f'"{artist_name}" "M/V"',
        f'"{artist_name}" "Official MV" OR "Music Video"',
    ]
    found = {}

    for q_str in queries:
        params = urllib.parse.urlencode(
            {
                "part": "snippet",
                "type": "video",
                "videoEmbeddable": "true",
                "safeSearch": "strict",
                "order": "viewCount",
                "maxResults": "40",
                "q": q_str,
                "key": api_key,
            }
        )
        url = f"https://www.googleapis.com/youtube/v3/search?{params}"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; KFiveHubBot/1.0)"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            print(f"[WARN] Discography search failed for {artist_name}: {exc}")
            continue

        for it in data.get("items", []):
            vid = ((it.get("id") or {}).get("videoId") or "").strip()
            snip = it.get("snippet") or {}
            title = html.unescape((snip.get("title") or "").strip())
            channel = html.unescape((snip.get("channelTitle") or "").strip())
            published = (snip.get("publishedAt") or "").strip()
            if not vid or vid in found or not title or not channel:
                continue
            if is_topic_or_auto_channel(channel) or FAN_OR_UNOFFICIAL_CHANNEL_RE.search(channel):
                continue
            if not is_verified_official_chart_channel(channel, artist_name):
                continue
            if not MV_INCLUDE_RE.search(title) or MV_EXCLUDE_RE.search(title):
                continue
            # Ensure artist name actually appears in title or channel
            norm_a = normalize_token(artist_name)
            if norm_a and norm_a not in normalize_token(title) and norm_a not in normalize_token(channel):
                continue
            found[vid] = {
                "video_id": vid,
                "title": title,
                "channel": channel,
                "published": published,
                "year": published[:4] if len(published) >= 4 else "",
                "views": 0,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
            }
        if len(found) >= 35:
            break

    items = list(found.values())
    if items:
        try:
            views_map = fetch_video_views_map(api_key, [x["video_id"] for x in items])
            for x in items:
                x["views"] = views_map.get(x["video_id"], 0)
        except Exception as exc:
            print(f"[WARN] Discography viewCount fetch failed: {exc}")

    # Keep top 35 by popularity, then sort chronologically (1st album/debut -> latest)
    items.sort(key=lambda x: x.get("views", 0), reverse=True)
    items = items[:35]
    items.sort(key=lambda x: x.get("published", ""))
    return items


def build_weekly_winner_data(api_key, existing_winner, kst_now):
    week_key = get_kst_iso_week_key(kst_now)
    winner_artist, _ = resolve_weekly_winner_artist(kst_now)
    if not winner_artist:
        return existing_winner or {}

    # Reuse cached discography if same artist & same week (0 API quota!)
    if (
        isinstance(existing_winner, dict)
        and existing_winner.get("artist") == winner_artist
        and existing_winner.get("week_key") == week_key
        and len(existing_winner.get("videos") or []) >= 8
    ):
        print(f"[OK] Weekly winner cached ({winner_artist}, {len(existing_winner['videos'])} MVs, 0 quota)")
        return existing_winner

    if not api_key:
        return existing_winner or {"artist": winner_artist, "week_key": week_key, "videos": []}

    videos = fetch_artist_discography_mvs(api_key, winner_artist)
    if not videos and isinstance(existing_winner, dict) and existing_winner.get("videos"):
        return existing_winner

    print(f"[OK] Weekly winner discography collected: {winner_artist} ({len(videos)} official MVs, debut -> latest)")
    return {
        "artist": winner_artist,
        "week_key": week_key,
        "updated_at": kst_now.strftime("%Y-%m-%d %H:%M KST"),
        "videos": videos,
    }


def main():
    api_key = (os.environ.get("YOUTUBE_API_KEY") or "").strip()
    existing = load_existing_output()

    # 1. K-POP Official MVs
    api_kpop = []
    rss_kpop = []
    if api_key:
        try:
            api_kpop = fetch_trending_kpop_mvs_via_api(api_key)
            print(f"[OK] API strict official K-POP MVs found: {len(api_kpop)}")
        except Exception as exc:
            print(f"[WARN] YouTube API KR trending failed: {exc}")

    for ch in CHANNELS:
        try:
            rss_kpop.extend(fetch_channel_mvs_rss(ch))
        except Exception as exc:
            print(f"[WARN] RSS failed for {ch['name']}: {exc}")
    rss_kpop.sort(key=lambda x: x.get("published", ""), reverse=True)

    raw_kpop_pool = select_diverse_mvs(api_kpop + rss_kpop, limit=12)
    if not raw_kpop_pool:
        raw_kpop_pool = existing.get("videos") or []
    prev_kpop_rot = existing.get("kpop_rotation_idx")
    if isinstance(prev_kpop_rot, int) and len(raw_kpop_pool) > 3:
        kpop_rot = (prev_kpop_rot + 3) % len(raw_kpop_pool)
    else:
        kpop_rot = 0
    selected_kpop = (raw_kpop_pool[kpop_rot:] + raw_kpop_pool[:kpop_rot]) if raw_kpop_pool else []

    # 2. J-POP Official MVs:
    #    Slot #1 = LAPONE Entertainment Popularity Rotation (cycles #1 -> #2 -> #3 ... across JO1/INI/ME:I/DXTEEN/IS:SUE)
    #    Slots #2 & #3 = Popular J-POP Idol official MVs sorted by viewCount (popularity)
    kpop_ids = {v["video_id"] for v in selected_kpop if isinstance(v, dict) and v.get("video_id")}

    lapone_ranked = []
    if api_key:
        try:
            lapone_ranked = fetch_lapone_ranked_mvs_via_api(api_key)
            print(f"[OK] LAPONE popularity-ranked MVs found via API: {len(lapone_ranked)}")
        except Exception as exc:
            print(f"[WARN] LAPONE API search failed: {exc}")
    if not lapone_ranked:
        for ch in LAPONE_RSS_CHANNELS:
            try:
                lapone_ranked.extend(fetch_channel_mvs_rss(ch))
            except Exception as exc:
                print(f"[WARN] LAPONE RSS failed for {ch['name']}: {exc}")

    # Filter out any video already in K-POP banner
    lapone_pool = [c for c in lapone_ranked if c["video_id"] not in kpop_ids]
    prev_idx = existing.get("lapone_rotation_idx")
    if isinstance(prev_idx, int) and lapone_pool:
        next_idx = (prev_idx + 1) % len(lapone_pool)
    else:
        next_idx = 0

    lapone_pick = lapone_pool[next_idx] if lapone_pool else None

    idol_trending = []
    if api_key:
        try:
            idol_trending = fetch_trending_jpop_idol_mvs_via_api(api_key)
            print(f"[OK] JP trending strict-whitelist MVs: {len(idol_trending)}")
        except Exception as exc:
            print(f"[WARN] YouTube API JP trending failed: {exc}")

    exclude_for_idol = set(kpop_ids)
    if lapone_pick:
        exclude_for_idol.add(lapone_pick["video_id"])

    # LAPONE artists are INCLUDED (not excluded) in popular J-POP slots #2 & #3 as requested
    all_idol_candidates = list(idol_trending)
    if len(all_idol_candidates) < 6 and api_key:
        try:
            fb_idols = search_popular_jpop_idol_mvs_fallback(api_key)
            all_idol_candidates.extend(fb_idols)
            print(f"[OK] Fallback strict-whitelist J-POP idol MVs fetched: {len(fb_idols)}")
        except Exception as exc:
            print(f"[WARN] Fallback J-POP idol search failed: {exc}")

    # Strict brand-safety: ONLY whitelisted channels + LAPONE, ZERO unverified fallback
    idol_picks = select_diverse_mvs(all_idol_candidates + lapone_ranked, limit=11, exclude_ids=exclude_for_idol)
    prev_jpop_rot = existing.get("jpop_rotation_idx")
    if isinstance(prev_jpop_rot, int) and len(idol_picks) > 2:
        jpop_rot = (prev_jpop_rot + 2) % len(idol_picks)
    else:
        jpop_rot = 0
    rotated_idols = (idol_picks[jpop_rot:] + idol_picks[:jpop_rot]) if idol_picks else []

    selected_jpop = []
    if lapone_pick:
        selected_jpop.append(lapone_pick)
    selected_jpop.extend(rotated_idols)
    selected_jpop = selected_jpop[:12]

    if not selected_jpop:
        # Even when falling back to cache on total outage, purge any non-whitelisted or NSFW J-POP entry
        selected_jpop = [
            v for v in (existing.get("jpop_videos") or [])
            if isinstance(v, dict)
            and is_safe_jpop_whitelist_channel(v.get("channel", ""))
            and not is_nsfw_text(v.get("title", ""), v.get("channel", ""))
        ]

    # 3. LIVE CHART Official Album MVs
    chart_mvs, chart_mvs_missed = build_chart_mvs(api_key, existing.get("chart_mvs"), existing.get("chart_mvs_missed"))

    # 4. WEEKLY PICK #1 Winner Full Discography MVs (Debut -> Latest)
    kst_now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
    weekly_winner = build_weekly_winner_data(api_key, existing.get("weekly_winner"), kst_now)

    if not selected_kpop and not selected_jpop and not chart_mvs:
        print("[INFO] No MV entries fetched; preserving existing data/youtube_mvs.json.")
        return

    payload = {
        "updated_at": kst_now.strftime("%Y-%m-%d %H:%M KST"),
        "source": "youtube_api_kpop_jpop_lapone_rotation_plus_rss" if api_key else "official_agency_rss",
        "lapone_rotation_idx": next_idx,
        "kpop_rotation_idx": kpop_rot,
        "jpop_rotation_idx": jpop_rot,
        "videos": selected_kpop,
        "jpop_videos": selected_jpop,
        "chart_mvs": chart_mvs,
        "chart_mvs_missed": chart_mvs_missed,
        "weekly_winner": weekly_winner,
    }
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"[OK] Saved {len(selected_kpop)} K-POP MVs + {len(selected_jpop)} J-POP MVs "
        f"(LAPONE rotation #{next_idx + 1}/{len(lapone_pool)}) + {len(chart_mvs)} chart MVs"
    )


if __name__ == "__main__":
    main()
