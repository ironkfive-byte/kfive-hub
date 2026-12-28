#!/usr/bin/env python3
"""
K-FIVE HUB - Artist Official & Personal YouTube Free RSS Collector ($0)
Reads data/artist_youtube_channels.json, auto-resolves @handle -> UC... channel_id,
fetches official YouTube RSS feeds, and writes data/artist_youtube.json.
"""

import json
import os
import re
import sys
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHANNELS_FILE = os.path.join(ROOT_DIR, "data", "artist_youtube_channels.json")
OUTPUT_FILE = os.path.join(ROOT_DIR, "data", "artist_youtube.json")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}

NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
}


def fetch_text(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def resolve_channel_id(entry: dict) -> str:
    cid = str(entry.get("channel_id") or "").strip()
    if cid.startswith("UC") and len(cid) >= 20:
        return cid

    url = str(entry.get("channel_url") or "").strip()
    if not url:
        return ""

    # Direct /channel/UC... URL
    m_direct = re.search(r"/channel/(UC[a-zA-Z0-9_-]{18,})", url)
    if m_direct:
        return m_direct.group(1)

    # Resolve @handle or custom URL from YouTube channel HTML
    try:
        html = fetch_text(url)
        patterns = [
            r'"externalId"\s*:\s*"(UC[a-zA-Z0-9_-]{18,})"',
            r'"channelId"\s*:\s*"(UC[a-zA-Z0-9_-]{18,})"',
            r'https://www\.youtube\.com/channel/(UC[a-zA-Z0-9_-]{18,})',
            r'itemprop="identifier"\s+content="(UC[a-zA-Z0-9_-]{18,})"',
        ]
        for pat in patterns:
            m = re.search(pat, html)
            if m:
                return m.group(1)
    except Exception as exc:
        print(f"[WARN] Failed to resolve channel_id for {url}: {exc}", file=sys.stderr)
    return ""


def fetch_channel_rss(channel_id: str, artist: str, channel_name: str, is_personal: bool, limit: int) -> list:
    rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    out = []
    try:
        xml_text = fetch_text(rss_url)
        root = ET.fromstring(xml_text)
        entries = root.findall("atom:entry", NS)
        for item in entries[:limit]:
            vid_el = item.find("yt:videoId", NS)
            title_el = item.find("atom:title", NS)
            pub_el = item.find("atom:published", NS)
            author_el = item.find("atom:author/atom:name", NS)

            video_id = (vid_el.text or "").strip() if vid_el is not None else ""
            title = (title_el.text or "").strip() if title_el is not None else ""
            published_at = (pub_el.text or "").strip() if pub_el is not None else ""
            author = (author_el.text or "").strip() if author_el is not None else ""

            if not video_id or not title:
                continue

            out.append({
                "video_id": video_id,
                "title": title,
                "artist": artist,
                "channel": channel_name or author or artist,
                "published_at": published_at,
                "is_personal": bool(is_personal),
                "url": f"https://www.youtube.com/watch?v={video_id}",
            })
    except Exception as exc:
        print(f"[WARN] Failed RSS for {artist} ({channel_id}): {exc}", file=sys.stderr)
    return out


def main() -> int:
    if not os.path.exists(CHANNELS_FILE):
        print(f"[ERROR] Missing {CHANNELS_FILE}", file=sys.stderr)
        return 1

    with open(CHANNELS_FILE, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    channels = cfg.get("channels") or []
    limit = int(cfg.get("max_videos_per_channel") or 6)

    seen_ids = set()
    all_videos = []
    ok_channels = 0

    for entry in channels:
        artist = str(entry.get("artist") or "").strip()
        channel_name = str(entry.get("channel_name") or "").strip()
        is_personal = bool(entry.get("is_personal", False))
        if not artist:
            continue

        cid = resolve_channel_id(entry)
        if not cid:
            print(f"[SKIP] Could not resolve channel_id for {artist} ({entry.get('channel_url')})")
            continue

        vids = fetch_channel_rss(cid, artist, channel_name, is_personal, limit)
        if vids:
            ok_channels += 1
            for v in vids:
                if v["video_id"] not in seen_ids:
                    seen_ids.add(v["video_id"])
                    all_videos.append(v)
        print(f"[OK] {artist} ({cid}): {len(vids)} videos")

    # Sort newest first
    all_videos.sort(key=lambda x: x.get("published_at") or "", reverse=True)

    payload = {
        "updated_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
        "channel_count": ok_channels,
        "video_count": len(all_videos),
        "videos": all_videos,
    }

    os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(f"[DONE] Saved {len(all_videos)} videos from {ok_channels} channels -> {OUTPUT_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
