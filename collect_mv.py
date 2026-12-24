#!/usr/bin/env python3
"""
K-FIVE HUB — Official K-POP MV Auto Collector (YouTube Data API v3 Primary + Official RSS Fallback)
1. Primary (when YOUTUBE_API_KEY secret is set):
   Fetches Korea's most popular Music videos (regionCode=KR, videoCategoryId=10) via YouTube Data API v3,
   filtering for official K-POP MVs across ALL labels/channels.
2. Fallback (zero API key or quota fallback):
   Fetches latest official M/V uploads from HYBE, JYP, SMTOWN, and 1theK RSS feeds.
Fault-isolated: if all sources fail, preserves existing data/youtube_mvs.json and exits 0.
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

CHANNELS = [
    {"name": "HYBE LABELS", "id": "UC3IZKseVpdzPSBaWxBxundA"},
    {"name": "JYP Entertainment", "id": "UCaO6TYtlC8U5ttz62hTrZgg"},
    {"name": "SMTOWN", "id": "UCEf_Bc-KVd7onSeifS3py9g"},
    {"name": "1theK", "id": "UCweOkPb1wVVH0Q0Tlj4a5Pw"},
]

MV_INCLUDE_RE = re.compile(r"(m/v|\bmv\b|music\s*video|official\s*video|뮤직비디오)", re.IGNORECASE)
MV_EXCLUDE_RE = re.compile(
    r"(teaser|trailer|spoiler|behind|making|reaction|medley|preview|shorts|commentary|interview|highlight|choreography\s*behind|mv\s*shoot|sketch|countdown|playlist|플레이리스트|모음|1시간|가사|lyrics|cover|커버)",
    re.IGNORECASE,
)

NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
}


def fetch_trending_mvs_via_api(api_key):
    params = urllib.parse.urlencode(
        {
            "part": "snippet,statistics",
            "chart": "mostPopular",
            "regionCode": "KR",
            "videoCategoryId": "10",
            "maxResults": "30",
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
    music_fallback = []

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
        if MV_EXCLUDE_RE.search(title):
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
        if MV_INCLUDE_RE.search(title):
            official_mvs.append(entry)
        else:
            music_fallback.append(entry)

    # Prefer strict official MVs first; fill remaining slots from top trending KR music if fewer than 6
    combined = official_mvs + music_fallback
    seen = set()
    ch_counts = {}
    selected = []
    for item in combined:
        vid = item["video_id"]
        ch = item["channel"]
        if vid in seen or ch_counts.get(ch, 0) >= 2:
            continue
        seen.add(vid)
        ch_counts[ch] = ch_counts.get(ch, 0) + 1
        selected.append(item)
        if len(selected) >= 6:
            break
    return selected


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


def main():
    api_key = (os.environ.get("YOUTUBE_API_KEY") or "").strip()
    selected = []
    source_mode = "rss"

    if api_key:
        try:
            selected = fetch_trending_mvs_via_api(api_key)
            if selected:
                source_mode = "youtube_api_kr_trending"
                print(f"[OK] Fetched {len(selected)} trending KR MVs via YouTube API v3")
        except Exception as exc:
            print(f"[WARN] YouTube API failed, falling back to RSS: {exc}")

    if not selected:
        all_items = []
        for ch in CHANNELS:
            try:
                all_items.extend(fetch_channel_mvs_rss(ch))
            except Exception as exc:
                print(f"[WARN] RSS failed for {ch['name']}: {exc}")
        all_items.sort(key=lambda x: x.get("published", ""), reverse=True)
        seen = set()
        ch_counts = {}
        for item in all_items:
            vid = item["video_id"]
            ch = item["channel"]
            if vid in seen or ch_counts.get(ch, 0) >= 2:
                continue
            seen.add(vid)
            ch_counts[ch] = ch_counts.get(ch, 0) + 1
            selected.append(item)
            if len(selected) >= 6:
                break

    if not selected:
        print("[INFO] No MV entries fetched; preserving existing data/youtube_mvs.json.")
        return

    kst_now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
    payload = {
        "updated_at": kst_now.strftime("%Y-%m-%d %H:%M KST"),
        "source": source_mode,
        "videos": selected,
    }
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"[OK] Saved {len(selected)} MVs ({source_mode}) to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
