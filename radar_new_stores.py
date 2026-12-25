"""
K-FIVE HUB — New / Unlisted Store Radar (신규 판매처 키워드 레이더)
Scans public Google News RSS feeds for K-POP fansign, video call, POB, and lucky draw events,
filters out the 15 stores already tracked in config/sites.json, deduplicates against
data/radar_seen.json, and sends alerts to DISCORD_ADMIN_WEBHOOK_URL (never auto-publishes
unverified links directly to the public hub).
"""

import datetime
import html
import json
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITES_CONFIG = ROOT / "config" / "sites.json"
SEEN_PATH = ROOT / "data" / "radar_seen.json"
LOG_PATH = ROOT / "data" / "radar_latest.json"

USER_AGENT = "Mozilla/5.0 (compatible; KFiveHubRadar/1.0; +https://chart.i-5.co.kr)"

QUERIES = [
    "케이팝 팬싸인회 특전 예약판매",
    "영상통화 팬싸인회 미공포 응모",
    "아이돌 럭키드로우 팝업 이벤트",
    "KPOP fansign video call POB event",
]

POSITIVE_RE = re.compile(
    r"(팬싸|팬사인회|영통|영상통화|미공포|특전|럭키드로우|럭드|예약판매|pre-?order|fansign|lucky\s*draw|pob)",
    re.IGNORECASE,
)

NEGATIVE_RE = re.compile(
    r"(주가|주식|실적|영업이익|증권|목표가|공시|부동산|정치|선거|사건|사고|날씨|축구|야구|중고|번개장터|당근|양도)",
    re.IGNORECASE,
)


def load_known_domains() -> set[str]:
    domains = {"i-5.co.kr", "chart.i-5.co.kr"}
    if not SITES_CONFIG.exists():
        return domains
    try:
        data = json.loads(SITES_CONFIG.read_text(encoding="utf-8"))
        for site in data.get("sites", []):
            base = str(site.get("base_url") or "")
            parsed = urllib.parse.urlparse(base)
            host = (parsed.netloc or "").lower().replace("www.", "").replace("m.", "")
            if host:
                domains.add(host)
            sid = str(site.get("id") or "").lower().strip()
            if sid:
                domains.add(sid)
            sname = str(site.get("store_name") or "").lower()
            for token in re.findall(r"[a-z가-힣0-9]{2,}", sname):
                domains.add(token)
    except Exception as exc:
        print(f"[WARN] Could not parse sites.json: {exc}")
    return domains


def load_seen() -> dict:
    if not SEEN_PATH.exists():
        return {"seen": []}
    try:
        d = json.loads(SEEN_PATH.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("seen"), list):
            return d
    except Exception:
        pass
    return {"seen": []}


def fetch_google_news_rss(query: str) -> list[dict]:
    encoded = urllib.parse.quote(query)
    url = f"https://news.google.com/rss/search?q={encoded}+when:3d&hl=ko&gl=KR&ceid=KR:ko"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read()
    root = ET.fromstring(raw)
    items = []
    for item in root.findall("./channel/item"):
        title = html.unescape((item.findtext("title") or "").strip())
        link = (item.findtext("link") or "").strip()
        pub_date = (item.findtext("pubDate") or "").strip()
        source_el = item.find("source")
        source_name = (source_el.text or "").strip() if source_el is not None else ""
        source_url = (source_el.attrib.get("url") or "").strip() if source_el is not None else ""
        if title and link:
            items.append({
                "title": title,
                "link": link,
                "pub_date": pub_date,
                "source_name": source_name,
                "source_url": source_url,
                "query": query,
            })
    return items


def is_known_store(item: dict, known_tokens: set[str]) -> bool:
    hay = (item["title"] + " " + item["source_name"] + " " + item["source_url"]).lower()
    # Skip articles that only mention already-tracked domains
    for tok in known_tokens:
        if "." in tok and tok in hay:
            return True
    return False


def post_discord(webhook_url: str, items: list[dict], kst_str: str) -> None:
    if not webhook_url or not items:
        return
    lines = [f"**[K-FIVE 신규 판매처·행사 레이더] {kst_str}**", "기존 15개 판매처 외 공개 검색에서 포착된 신규 행사 소식입니다. (확인 후 정식 반영 여부를 결정해 주세요.)"]
    for i, it in enumerate(items[:8], 1):
        src = f" ({it['source_name']})" if it.get("source_name") else ""
        lines.append(f"{i}. {it['title']}{src}\n{it['link']}")
    payload = json.dumps({"content": "\n\n".join(lines)[:1950]}).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        print(f"[OK] Discord admin webhook status: {resp.status}")


def main() -> None:
    kst_now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
    kst_str = kst_now.strftime("%Y-%m-%d %H:%M KST")
    known_tokens = load_known_domains()
    seen_data = load_seen()
    seen_set = set(seen_data.get("seen", []))

    fresh_hits = []
    for q in QUERIES:
        try:
            rows = fetch_google_news_rss(q)
        except Exception as exc:
            print(f"[WARN] RSS query failed ({q}): {exc}")
            continue
        for it in rows:
            key = it["link"]
            if key in seen_set:
                continue
            text = it["title"]
            if not POSITIVE_RE.search(text) or NEGATIVE_RE.search(text):
                continue
            if is_known_store(it, known_tokens):
                continue
            seen_set.add(key)
            fresh_hits.append(it)

    # Keep seen history bounded to last 500 entries
    seen_list = list(seen_set)[-500:]
    SEEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    SEEN_PATH.write_text(json.dumps({"updated_at": kst_str, "seen": seen_list}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    LOG_PATH.write_text(json.dumps({"updated_at": kst_str, "count": len(fresh_hits), "items": fresh_hits[:30]}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    webhook_url = os.environ.get("DISCORD_ADMIN_WEBHOOK_URL", "").strip()
    if fresh_hits and webhook_url:
        try:
            post_discord(webhook_url, fresh_hits, kst_str)
        except Exception as exc:
            print(f"[WARN] Discord alert failed: {exc}")
    elif fresh_hits:
        print(f"[INFO] {len(fresh_hits)} new hits saved to data/radar_latest.json (DISCORD_ADMIN_WEBHOOK_URL not set).")
    else:
        print("[OK] No new unlisted store events detected.")


if __name__ == "__main__":
    main()
