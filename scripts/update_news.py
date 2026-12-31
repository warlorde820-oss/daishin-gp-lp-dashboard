#!/usr/bin/env python3
"""Daishin PA Dashboard 2.0.1 - resilient RSS collector."""
import json
import re
from difflib import SequenceMatcher
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

REPORT_QUERIES = [
    "private equity private markets outlook report fundraising",
    "Asia private equity fundraising report placement agent",
]
INTL_QUERIES = [
    "Asia private equity fundraising GP LP placement agent",
    "private markets LP fundraising secondaries continuation funds",
    "Asia Pacific private equity fund close fundraising",
    "institutional investors private markets allocation Asia",
]
KOREAN_QUERIES = [
    "국내 기관투자자 해외 사모펀드 출자 대체투자",
    "한국 사모펀드 펀드레이징 기관투자자 연기금",
    "아시아 사모펀드 세컨더리 대체투자 시장",
    "국민연금 해외투자 사모펀드 대체투자",
]
KOREAN_PUBLISHERS = (
    "연합뉴스", "뉴시스", "뉴스1", "한국경제", "매일경제", "서울경제",
    "조선일보", "중앙일보", "동아일보", "한겨레", "한국일보", "서울신문",
    "머니투데이", "이데일리", "파이낸셜뉴스", "아시아경제", "전자신문",
    "Korea Economic Daily", "Maeil Business", "Seoul Economic Daily",
    "Yonhap", "Newsis", "News1", "Chosun", "JoongAng", "Dong-A",
    "Hankyoreh", "Korea Times", "Edaily", "MoneyToday", "Financial News",
    "Asia Business Daily", "ETNews",
)
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; DaishinPAResearchBot/2.0.1)",
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}
OUT = Path("data/news.json")
TIMEOUT = 25
RETRIES = 3
FEED_PAUSE = 3
MAX_ITEMS = 50


def clean(value):
    value = re.sub(r"<[^>]*>", " ", value or "")
    value = re.sub(r"&nbsp;|&#160;", " ", value, flags=re.I)
    value = re.sub(r"&amp;", "&", value, flags=re.I)
    value = re.sub(r"&quot;", '"', value, flags=re.I)
    value = re.sub(r"&#39;|&apos;", "'", value, flags=re.I)
    return re.sub(r"\s+", " ", value).strip()


def valid_url(url):
    try:
        p = urllib.parse.urlparse(url or "")
        return p.scheme in ("http", "https") and bool(p.hostname)
    except Exception:
        return False


def korean_publisher(source):
    source = (source or "").casefold()
    return any(x.casefold() in source for x in KOREAN_PUBLISHERS)

def headline_fingerprint(title):
    """Normalize headlines so syndicated copies from different outlets compare equally."""
    title = clean(title).casefold()
    # Google News commonly appends the publisher after a spaced dash.
    title = re.split(r"\\s+[–—-]\\s+", title, maxsplit=1)[0]
    title = re.sub(r"\\[[^\\]]*\\]|【[^】]*】", " ", title)
    return re.sub(r"[^가-힣a-z0-9]", "", title)


def is_duplicate_headline(candidate, accepted):
    title = headline_fingerprint(candidate.get("title_ko") or candidate.get("title_en") or "")
    if not title:
        return False
    for prior in accepted:
        other = headline_fingerprint(prior.get("title_ko") or prior.get("title_en") or "")
        if not other:
            continue
        if title == other or SequenceMatcher(None, title, other).ratio() >= 0.68:
            return True
    return False


def fetch_feed(query, locale):
    hl, gl, ceid = locale
    params = urllib.parse.urlencode({"q": query, "hl": hl, "gl": gl, "ceid": ceid})
    url = "https://news.google.com/rss/search?" + params
    for attempt in range(RETRIES):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
                root = ET.fromstring(response.read(2_500_000))
            rows = []
            for node in root.findall("./channel/item"):
                title = clean(node.findtext("title"))
                link = (node.findtext("link") or "").strip()
                pub = node.findtext("pubDate") or ""
                source_node = node.find("source")
                source = clean(source_node.text if source_node is not None else "")
                try:
                    dt = parsedate_to_datetime(pub)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    stamp, date = dt.timestamp(), dt.strftime("%d %b %Y")
                except Exception:
                    stamp, date = 0, pub
                if title and valid_url(link):
                    rows.append({
                        "url": link, "date": date, "published_ts": stamp,
                        "source": source, "title": title, "desc": clean(node.findtext("description")) or title,
                    })
            return rows, True
        except urllib.error.HTTPError as exc:
            print(f"RSS HTTP {exc.code}: {query} (attempt {attempt + 1}/{RETRIES})")
            if attempt == RETRIES - 1 or exc.code not in (429, 500, 502, 503, 504):
                return [], False
            retry = exc.headers.get("Retry-After") if exc.headers else None
            try:
                wait = min(60, int(retry)) if retry else 8 * (2 ** attempt)
            except ValueError:
                wait = 8 * (2 ** attempt)
            time.sleep(wait)
        except (urllib.error.URLError, TimeoutError, ET.ParseError) as exc:
            print(f"RSS error: {query}: {exc}")
            if attempt == RETRIES - 1:
                return [], False
            time.sleep(8 * (2 ** attempt))
        except Exception as exc:
            print(f"Unexpected RSS error: {query}: {exc}")
            return [], False
    return [], False


def collect(queries, locale, kind):
    by_url = {}
    for i, query in enumerate(queries):
        if i:
            time.sleep(FEED_PAUSE)
        rows, ok = fetch_feed(query, locale)
        print(f"{kind}: feed {i + 1}/{len(queries)}: {len(rows)} items; {'OK' if ok else 'FAILED'}")
        for row in rows:
            item = by_url.setdefault(row["url"], {
                "url": row["url"], "date": row["date"],
                "published_ts": row["published_ts"], "source": row["source"], "kind": kind,
            })
            suffix = "ko" if kind == "korean" else "en"
            item[f"title_{suffix}"] = row["title"]
            item[f"desc_{suffix}"] = row["desc"]
            if row["published_ts"] > item.get("published_ts", 0):
                item["published_ts"], item["date"] = row["published_ts"], row["date"]
    result = list(by_url.values())
    for item in result:
        item.setdefault("title_en", item.get("title_ko", ""))
        item.setdefault("title_ko", item.get("title_en", ""))
        item.setdefault("desc_en", item.get("desc_ko", ""))
        item.setdefault("desc_ko", item.get("desc_en", ""))
    return sorted(result, key=lambda x: x.get("published_ts", 0), reverse=True)


def load_existing():
    if not OUT.exists():
        return {"updated_at": None, "items": []}
    try:
        data = json.loads(OUT.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise ValueError("Unexpected JSON structure")
        return data
    except Exception as exc:
        raise RuntimeError(f"Cannot safely read existing {OUT}: {exc}") from exc


def merge(fresh, old):
    merged = {}
    for item in fresh + old:
        if not isinstance(item, dict) or not valid_url(item.get("url")):
            continue
        if item["url"] not in merged:
            merged[item["url"]] = item
        else:
            for key, value in item.items():
                if not merged[item["url"]].get(key) and value:
                    merged[item["url"]][key] = value
    return sorted(merged.values(), key=lambda x: x.get("published_ts", 0), reverse=True)[:MAX_ITEMS]


def main():
    print("Daishin PA Dashboard 2.0.1 - News Engine Stabilization")
    existing = load_existing()
    old = existing["items"]
    print(f"Existing records: {len(old)}")

    reports = collect(REPORT_QUERIES, ("en-US", "US", "US:en"), "research")
    intl = collect(INTL_QUERIES, ("en-US", "US", "US:en"), "news")
    korean = collect(KOREAN_QUERIES, ("ko", "KR", "KR:ko"), "korean")

    report = next((x for x in reports if any(
        word in (x.get("title_en", "") + x.get("title_ko", "")).casefold()
        for word in ("report", "outlook", "research", "preview", "전망", "보고서")
    )), reports[0] if reports else None)
    if report:
        report["kind"] = "research"

    korean = [x for x in korean if korean_publisher(x.get("source"))]
    intl = [x for x in intl if not korean_publisher(x.get("source"))]
    fresh_news, seen = [], set()
    accepted_korean = []
    # Keep at most two genuinely distinct Korean stories; syndicated copies of
    # the same event are treated as one story even when publisher URLs differ.
    for item in korean:
        if item["url"] in seen or is_duplicate_headline(item, accepted_korean):
            continue
        seen.add(item["url"])
        item["kind"] = "news"
        fresh_news.append(item)
        accepted_korean.append(item)
        if len(accepted_korean) >= 2:
            break
    # Fill remaining slots with international stories, also suppressing near-identical headlines.
    for item in intl:
        if item["url"] in seen or is_duplicate_headline(item, fresh_news):
            continue
        seen.add(item["url"])
        item["kind"] = "news"
        fresh_news.append(item)
        if len(fresh_news) >= 8:
            break

    fresh = ([report] if report else []) + fresh_news
    print(f"New items: {len(fresh)} (research={1 if report else 0}, news={len(fresh_news)})")

    # Critical safeguard: zero results must never erase the current database.
    if not fresh:
        if old:
            print("No fresh results. Existing news.json preserved byte-for-byte.")
            return 0
        print("ERROR: no fresh results and no backup records; refusing empty-feed write.")
        return 1

    final_items = merge(fresh, old)
    output = {"updated_at": datetime.now(timezone.utc).isoformat(), "items": final_items}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    json.loads(tmp.read_text(encoding="utf-8"))  # validate before replacement
    tmp.replace(OUT)
    print(f"Saved {len(final_items)} records; retained prior records where not duplicated.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
