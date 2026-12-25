"""
K-FIVE HUB — Official Album & Artist Cover Auto-Collector (Apple iTunes Search API)
Automatically fills missing album covers for LIVE CHART (Top 100) and POB HUB artists
into data/covers_manifest.json with zero API key and zero cost.
Preserves all existing covers and skips missed queries for 7 days.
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

USER_AGENT = "Mozilla/5.0 (compatible; KFiveHubCovers/1.0; +https://chart.i-5.co.kr)"
MAX_NEW_LOOKUPS = 60
MISS_TTL_SEC = 7 * 86400


def norm_cover_key(s: str) -> str:
    s = str(s or "").lower()
    s = re.sub(r"[`'\"]", "", s)
    s = re.sub(r"[\s\(\)\[\]\-_·•.,:/&×+~!*＜＞<>]+", "", s)
    return s


def clean_album_query(title: str) -> str:
    s = str(title or "").strip()
    s = re.sub(r"\((?:Weverse|Nemo|Poca|Kit|KiT|PLVE|SMC|Platform|Tape|LP|CD|Meta|Qr|QR|Digipack|Jewel|Photobook|Standard|Compact|Limited|Ver\.?)[^)]*\)", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\[[^\]]*\]", "", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def clean_artist_query(artist: str) -> str:
    s = str(artist or "").strip()
    # Skip pure dates/notice prefixes
    if re.match(r"^[\[\(]?\d{2,4}[\./\-]?\d{0,2}[\./\-]?\d{0,2}[\]\)]?$", s):
        return ""
    if re.search(r"특전|프리뷰|preview|포토카드|사인회|시간변경|공지|이벤트|당첨|마감", s, re.IGNORECASE):
        return ""
    m = re.search(r"\(([A-Za-z0-9\s\.\-&'!]+)\)", s)
    if m and len(m.group(1).strip()) >= 2:
        return m.group(1).strip()
    return re.sub(r"\([^)]*\)", "", s).strip()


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
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as exc:
            print(f"[WARN] iTunes lookup failed ({country}, {term}): {exc}")
            continue
        results = data.get("results") or []
        for item in results:
            art = item.get("artworkUrl100") or item.get("artworkUrl60") or ""
            if art:
                return re.sub(r"\d+x\d+bb", "600x600bb", art)
    return ""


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

    lookups = 0
    added_albums = 0
    added_artists = 0

    # 1. LIVE CHART Top 100 Albums (highest priority)
    if CHART_PATH.exists():
        try:
            chart_data = json.loads(CHART_PATH.read_text(encoding="utf-8"))
            items = chart_data.get("items") or []
            for row in items[:100]:
                if lookups >= MAX_NEW_LOOKUPS:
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

                q_artist = clean_artist_query(artist) or artist
                q_album = clean_album_query(title) or title
                art_url = itunes_search_artwork(f"{q_artist} {q_album}", entity="album")
                lookups += 1
                time.sleep(0.35)
                if not art_url and q_artist:
                    art_url = itunes_search_artwork(q_artist, entity="album")
                    lookups += 1
                    time.sleep(0.35)

                if art_url:
                    if ak:
                        albums_map[ak] = art_url
                    if ak_clean:
                        albums_map[ak_clean] = art_url
                    art_k = norm_cover_key(artist)
                    if art_k and art_k not in artists_map:
                        artists_map[art_k] = art_url
                    added_albums += 1
                else:
                    missed[miss_key] = now_ts
        except Exception as exc:
            print(f"[WARN] Failed reading chart_data.json: {exc}")

    # 2. POB HUB Active Artists missing cover
    if POB_PATH.exists() and lookups < MAX_NEW_LOOKUPS:
        try:
            pob_data = json.loads(POB_PATH.read_text(encoding="utf-8"))
            events = pob_data.get("events") if isinstance(pob_data, dict) else pob_data
            seen_artists = set()
            for ev in (events or []):
                if lookups >= MAX_NEW_LOOKUPS:
                    break
                if ev.get("status") == "closed":
                    continue
                raw_artist = str(ev.get("artist") or "").strip()
                if not raw_artist or raw_artist in seen_artists:
                    continue
                seen_artists.add(raw_artist)

                k_full = norm_cover_key(raw_artist)
                ko_part = re.sub(r"\s*\([^)]*\).*$", "", raw_artist).strip()
                k_ko = norm_cover_key(ko_part)
                if (k_full and k_full in artists_map) or (k_ko and k_ko in artists_map):
                    continue

                q_artist = clean_artist_query(raw_artist)
                if not q_artist:
                    continue
                miss_key = "art:" + k_full
                if miss_key in missed:
                    continue

                art_url = itunes_search_artwork(q_artist, entity="album")
                lookups += 1
                time.sleep(0.35)
                if art_url:
                    if k_full:
                        artists_map[k_full] = art_url
                    if k_ko:
                        artists_map[k_ko] = art_url
                    added_artists += 1
                else:
                    missed[miss_key] = now_ts
        except Exception as exc:
            print(f"[WARN] Failed reading pob_data.json: {exc}")

    kst_now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
    manifest["updated_at"] = kst_now.strftime("%Y-%m-%d %H:%M KST")
    manifest["artists"] = artists_map
    manifest["albums"] = albums_map
    manifest["_missed"] = missed

    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[OK] Covers updated: +{added_albums} chart albums, +{added_artists} POB artists (total albums={len(albums_map)}, artists={len(artists_map)}, lookups={lookups})")


if __name__ == "__main__":
    main()
