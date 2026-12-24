#!/usr/bin/env python3
"""
K-FIVE HUB — Official K-POP & J-POP MV + Live Chart MV Auto Collector (Strict Official-Channel Edition)
1. HOT K-POP MV Banner (`videos`):
   - Primary (YOUTUBE_API_KEY): KR trending music via YouTube Data API v3 (1 quota unit),
     keeping ONLY verified official K-POP agency/distributor MVs.
   - Official Agency RSS Merge (0 API quota): HYBE LABELS, JYP Entertainment, SMTOWN, 1theK.
2. HOT J-POP MV Banner (`jpop_videos`):
   - Primary (YOUTUBE_API_KEY): JP trending music via YouTube Data API v3 (1 quota unit),
     keeping ONLY verified official J-POP label/artist MVs (Sony Music, avex, Universal Music Japan,
     Warner Music Japan, King Records, Pony Canyon, Victor, Toy's Factory, Official channels, VEVO, etc.).
3. LIVE CHART Album MV Matcher (`chart_mvs`):
   - Matches Top 30 Circle Chart albums STRICTLY to official agency, distributor, official artist,
     or licensed '- Topic' channels. Unofficial fan/lyrics/re-upload channels are rejected.
Fault-isolated: preserves existing data/youtube_mvs.json on total failure and exits 0.
"""
import datetime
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

CHANNELS = [
    {"name": "HYBE LABELS", "id": "UC3IZKseVpdzPSBaWxBxundA"},
    {"name": "JYP Entertainment", "id": "UCaO6TYtlC8U5ttz62hTrZgg"},
    {"name": "SMTOWN", "id": "UCEf_Bc-KVd7onSeifS3py9g"},
    {"name": "1theK", "id": "UCweOkPb1wVVH0Q0Tlj4a5Pw"},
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

JPOP_OFFICIAL_CHANNEL_RE = re.compile(
    r"(sony\s*music|avex|universal\s*music|warner\s*music|king\s*records|pony\s*canyon|"
    r"victor\s*entertainment|toy'?s\s*factory|lantis|aniplex|sacra\s*music|b\s*zone|"
    r"being|polydor|emi\s*records|columbia\s*japan|j\s*storm|storm\s*labels|starto|"
    r"lapone|bmsg|ldh|stardust|amuse|a-sketch|space\s*shower|vap|teichiku|crown|"
    r"hybe\s*labels\s*japan|jyp\s*entertainment\s*japan|smtown|vevo|official|公式|"
    r"music|records|labels|entertainment)",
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


def fetch_trending_mvs_via_api(api_key, region_code="KR", channel_re=KPOP_OFFICIAL_CHANNEL_RE, allow_high_view_official_mv=False):
    params = urllib.parse.urlencode(
        {
            "part": "snippet,statistics",
            "chart": "mostPopular",
            "regionCode": region_code,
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

    raw_items = data.get("items", [])
    official_mvs = []
    high_view_mvs = []

    for it in raw_items:
        vid = (it.get("id") or "").strip()
        snip = it.get("snippet") or {}
        stats = it.get("statistics") or {}
        title = (snip.get("title") or "").strip()
        channel = (snip.get("channelTitle") or "Official").strip()
        published = (snip.get("publishedAt") or "").strip()
        views = int(stats.get("viewCount") or 0)

        if not vid or not title:
            continue
        if is_topic_or_auto_channel(channel):
            continue
        if FAN_OR_UNOFFICIAL_CHANNEL_RE.search(channel):
            continue
        if MV_EXCLUDE_RE.search(title) or MV_EXCLUDE_RE.search(channel):
            continue
        if not MV_INCLUDE_RE.search(title):
            continue

        entry = {
            "video_id": vid,
            "title": title,
            "channel": channel,
            "published": published,
            "views": views,
            "url": f"https://www.youtube.com/watch?v={vid}",
            "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
        }
        if channel_re.search(channel):
            official_mvs.append(entry)
        elif allow_high_view_official_mv and views >= 300000 and ("official" in title.lower() or "music video" in title.lower()):
            # Many top J-POP artists (e.g. YOASOBI, Kenshi Yonezu, Mrs. GREEN APPLE, Ado) use bare artist names as official channels
            high_view_mvs.append(entry)

    official_mvs.sort(key=lambda x: x.get("views", 0), reverse=True)
    high_view_mvs.sort(key=lambda x: x.get("views", 0), reverse=True)
    return official_mvs + high_view_mvs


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
        title = (snip.get("title") or "").strip()
        channel = (snip.get("channelTitle") or "").strip()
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


def build_chart_mvs(api_key, existing_chart_mvs):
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

    if not CHART_DATA_PATH.exists():
        print("[INFO] data/chart_data.json not found; skipping chart MV matching.")
        return chart_mvs

    try:
        chart_json = json.loads(CHART_DATA_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[WARN] Failed to read chart_data.json: {exc}")
        return chart_mvs

    items = chart_json.get("items") if isinstance(chart_json, dict) else []
    if not isinstance(items, list) or not items:
        return chart_mvs

    clean_cache = {}
    for k, v in chart_mvs.items():
        if "||" in k:
            a, t = k.split("||", 1)
            ck = make_chart_key(clean_artist_name(a), clean_album_title(t))
            if ck not in clean_cache:
                clean_cache[ck] = v

    api_calls = 0
    max_new_calls = 25

    for row in items[:30]:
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

        if not api_key or api_calls >= max_new_calls:
            continue

        try:
            matched = search_album_mv_via_api(api_key, artist, title)
            api_calls += 1
            if matched:
                chart_mvs[key] = matched
                clean_cache[ck] = matched
        except Exception as exc:
            print(f"[WARN] Chart MV search failed for {artist} - {title}: {exc}")
            if "403" in str(exc) or "429" in str(exc):
                break

    print(f"[OK] Official-only Chart MVs ready: {len(chart_mvs)} cached (new API searches: {api_calls})")
    return chart_mvs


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


def main():
    api_key = (os.environ.get("YOUTUBE_API_KEY") or "").strip()
    existing = load_existing_output()

    # 1. K-POP Official MVs
    api_kpop = []
    rss_kpop = []
    if api_key:
        try:
            api_kpop = fetch_trending_mvs_via_api(
                api_key,
                region_code="KR",
                channel_re=KPOP_OFFICIAL_CHANNEL_RE,
                allow_high_view_official_mv=False,
            )
            print(f"[OK] API strict official K-POP MVs found: {len(api_kpop)}")
        except Exception as exc:
            print(f"[WARN] YouTube API KR trending failed: {exc}")

    for ch in CHANNELS:
        try:
            rss_kpop.extend(fetch_channel_mvs_rss(ch))
        except Exception as exc:
            print(f"[WARN] RSS failed for {ch['name']}: {exc}")
    rss_kpop.sort(key=lambda x: x.get("published", ""), reverse=True)

    selected_kpop = select_diverse_mvs(api_kpop + rss_kpop, limit=6)
    if not selected_kpop:
        selected_kpop = existing.get("videos") or []

    # 2. J-POP Official MVs (1 API unit, excludes duplicates already shown in K-POP banner)
    kpop_ids = {v["video_id"] for v in selected_kpop if isinstance(v, dict) and v.get("video_id")}
    api_jpop = []
    if api_key:
        try:
            api_jpop = fetch_trending_mvs_via_api(
                api_key,
                region_code="JP",
                channel_re=JPOP_OFFICIAL_CHANNEL_RE,
                allow_high_view_official_mv=True,
            )
            print(f"[OK] API strict official J-POP MVs found: {len(api_jpop)}")
        except Exception as exc:
            print(f"[WARN] YouTube API JP trending failed: {exc}")

    selected_jpop = select_diverse_mvs(api_jpop, limit=6, exclude_ids=kpop_ids)
    if not selected_jpop:
        selected_jpop = existing.get("jpop_videos") or []

    # 3. LIVE CHART Official Album MVs
    chart_mvs = build_chart_mvs(api_key, existing.get("chart_mvs"))

    if not selected_kpop and not selected_jpop and not chart_mvs:
        print("[INFO] No MV entries fetched; preserving existing data/youtube_mvs.json.")
        return

    kst_now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
    payload = {
        "updated_at": kst_now.strftime("%Y-%m-%d %H:%M KST"),
        "source": "youtube_api_official_kpop_jpop_plus_rss" if api_key else "official_agency_rss",
        "videos": selected_kpop,
        "jpop_videos": selected_jpop,
        "chart_mvs": chart_mvs,
    }
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"[OK] Saved {len(selected_kpop)} K-POP MVs + {len(selected_jpop)} J-POP MVs + "
        f"{len(chart_mvs)} chart MVs to {OUTPUT_PATH}"
    )


if __name__ == "__main__":
    main()
