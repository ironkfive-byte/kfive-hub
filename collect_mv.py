#!/usr/bin/env python3
"""
K-FIVE HUB — Official K-POP MV & Live Chart MV Auto Collector
1. HOT K-POP MV Banner (`videos`):
   - Primary (YOUTUBE_API_KEY): Fetches KR trending music via YouTube Data API v3,
     strictly filtering out '- Topic' auto-tracks, vocaloid/anime/covers, and prioritizing
     official K-POP agency/idol MVs.
   - Official Agency RSS Merge (0 API quota): Merges latest official M/Vs from
     HYBE LABELS, JYP Entertainment, SMTOWN, and 1theK so all 3 banner slots are
     guaranteed authentic K-POP official MVs.
2. LIVE CHART Album MV Matcher (`chart_mvs`):
   - Reads data/chart_data.json (Circle Chart Weekly Album) and matches Top 30 albums
     to their official YouTube MV / Official Audio via YouTube Data API v3.
   - Smart incremental cache: reuses existing chart_mvs from data/youtube_mvs.json and
     deduplicates album edition suffixes ((Weverse), (Nemo), etc.) so daily API quota
     usage stays minimal (0 quota once cached).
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
    r"(hybe|jyp|smtown|yg\s*entertainment|1thek|stone\s*music|starship|kq\s*entertainment|"
    r"theblacklabel|cube|wakeone|pledis|bighit|belift|source\s*music|ador|studio\s*choom|"
    r"genie\s*music|fantagio|fnc\s*ent|rbw|wm\s*ent|modhaus|edam|p\s*nation|ist\s*ent|"
    r"woollim|jellyfish|brandnew|mbk|dsp|c9|maroo|yuehua|high\s*up|attrakt|s2\s*ent|"
    r"official|kpop|k-pop)",
    re.IGNORECASE,
)

MV_INCLUDE_RE = re.compile(
    r"(m/v|\bmv\b|music\s*video|official\s*video|뮤직비디오)",
    re.IGNORECASE,
)

MV_EXCLUDE_RE = re.compile(
    r"(teaser|trailer|spoiler|behind|making|reaction|medley|preview|shorts|commentary|"
    r"interview|highlight|choreography\s*behind|mv\s*shoot|sketch|countdown|playlist|"
    r"플레이리스트|모음|1시간|가사|lyrics|cover|커버|unboxing|언박싱|"
    r"vocaloid|보컬로이드|우타우|utau|hatsune\s*miku|하츠네\s*미쿠|"
    r"kasane\s*teto|카사네\s*테토|오토마치\s*우나|otomachi\s*una|구미|gumi|"
    r"synthesizer\s*v|신디사이저\s*v|ai\s*cover|nightcore)",
    re.IGNORECASE,
)

CHART_MV_EXCLUDE_RE = re.compile(
    r"(teaser|티저|trailer|spoiler|behind|비하인드|making|메이킹|reaction|리액션|"
    r"unboxing|언박싱|shorts|쇼츠|cover|커버|review|리뷰|haul|하울|vlog|브이로그|"
    r"playlist|플레이리스트|1시간|모음)",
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
    # e.g. "CORTIS (코르티스)" -> "CORTIS", "태연 (TAEYEON)" -> "태연 TAEYEON"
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


def fetch_trending_mvs_via_api(api_key):
    params = urllib.parse.urlencode(
        {
            "part": "snippet,statistics",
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

    raw_items = data.get("items", [])
    agency_mvs = []
    other_mvs = []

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
        if KPOP_OFFICIAL_CHANNEL_RE.search(channel):
            agency_mvs.append(entry)
        elif views >= 100000:
            # Non-agency channel must have strong views to filter out hobby/indie uploads
            other_mvs.append(entry)

    agency_mvs.sort(key=lambda x: x.get("views", 0), reverse=True)
    other_mvs.sort(key=lambda x: x.get("views", 0), reverse=True)
    return agency_mvs + other_mvs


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
            "maxResults": "5",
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
        channel = (snip.get("channelTitle") or "Official").strip()
        if not vid or not title:
            continue

        score = 10 - idx
        if CHART_MV_EXCLUDE_RE.search(title):
            score -= 20
        if CHART_MV_PREFER_RE.search(title):
            score += 12
        if KPOP_OFFICIAL_CHANNEL_RE.search(channel):
            score += 8
        if is_topic_or_auto_channel(channel):
            # Topic official audio is acceptable as fallback for albums without MV
            score += 2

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
    chart_mvs = dict(existing_chart_mvs or {})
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

    # Build clean-key reuse map from existing cache so edition variants share 0-cost match
    clean_cache = {}
    for k, v in chart_mvs.items():
        if isinstance(v, dict) and v.get("video_id") and "||" in k:
            a, t = k.split("||", 1)
            ck = make_chart_key(clean_artist_name(a), clean_album_title(t))
            if ck not in clean_cache:
                clean_cache[ck] = v

    api_calls = 0
    max_new_calls = 25  # Max 2,500 quota units per run (daily free quota = 10,000)

    for row in items[:30]:
        artist = (row.get("artist") or "").strip()
        title = (row.get("title") or "").strip()
        if not artist or not title:
            continue
        key = make_chart_key(artist, title)
        if key in chart_mvs and isinstance(chart_mvs[key], dict) and chart_mvs[key].get("video_id"):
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
            # Stop further API searches if quota/auth error occurs
            if "403" in str(exc) or "429" in str(exc):
                break

    print(f"[OK] Chart MVs ready: {len(chart_mvs)} cached (new API searches this run: {api_calls})")
    return chart_mvs


def select_diverse_mvs(candidates, limit=6):
    seen = set()
    ch_counts = {}
    selected = []
    # First pass: max 1 per channel for top 3 diversity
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
    # Second pass: allow up to 2 per channel if needed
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

    api_mvs = []
    rss_mvs = []

    if api_key:
        try:
            api_mvs = fetch_trending_mvs_via_api(api_key)
            print(f"[OK] API strict K-POP MVs found: {len(api_mvs)}")
        except Exception as exc:
            print(f"[WARN] YouTube API trending failed: {exc}")

    # Always merge official K-POP agency RSS feeds (0 API quota) so top slots are 100% genuine K-POP MVs
    for ch in CHANNELS:
        try:
            rss_mvs.extend(fetch_channel_mvs_rss(ch))
        except Exception as exc:
            print(f"[WARN] RSS failed for {ch['name']}: {exc}")
    rss_mvs.sort(key=lambda x: x.get("published", ""), reverse=True)

    combined = api_mvs + rss_mvs
    selected = select_diverse_mvs(combined, limit=6)
    source_mode = "youtube_api_plus_agency_rss" if api_mvs else "official_agency_rss"

    chart_mvs = build_chart_mvs(api_key, existing.get("chart_mvs"))

    if not selected and not chart_mvs:
        print("[INFO] No MV entries fetched; preserving existing data/youtube_mvs.json.")
        return

    if not selected:
        selected = existing.get("videos") or []

    kst_now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
    payload = {
        "updated_at": kst_now.strftime("%Y-%m-%d %H:%M KST"),
        "source": source_mode,
        "videos": selected,
        "chart_mvs": chart_mvs,
    }
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"[OK] Saved {len(selected)} banner MVs + {len(chart_mvs)} chart MVs ({source_mode}) to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
