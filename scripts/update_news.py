#!/usr/bin/env python3
import json, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

QUERIES = ['"private equity" fundraising Asia', '"placement agent" private markets',
           '"private markets" LP fundraising secondaries', '"private equity" fund close Asia Pacific']
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; DaishinDashboard/1.0)"}

def fetch(query, hl, gl, ceid):
    params = urllib.parse.urlencode({"q": query, "hl": hl, "gl": gl, "ceid": ceid})
    req = urllib.request.Request("https://news.google.com/rss/search?" + params, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=25) as response:
        root = ET.fromstring(response.read())
    rows = []
    for item in root.findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        desc = (item.findtext("description") or "").strip()
        pub = (item.findtext("pubDate") or "").strip()
        source = item.find("source")
        source_name = source.text.strip() if source is not None and source.text else ""
        try:
            dt = parsedate_to_datetime(pub); date = dt.strftime("%d %b %Y"); stamp = dt.timestamp()
        except Exception:
            date, stamp = pub, 0
        if title and link:
            rows.append({"title": title, "desc": desc, "url": link, "date": date,
                         "published_ts": stamp, "source": source_name})
    return rows

def main():
    merged = {}
    for query in QUERIES:
        for hl, gl, ceid, suffix in [("en-US","US","US:en","en"),("ko","KR","KR:ko","ko")]:
            try:
                for row in fetch(query, hl, gl, ceid):
                    rec = merged.setdefault(row["url"], {"url":row["url"],"date":row["date"],
                        "published_ts":row["published_ts"],"source":row["source"]})
                    rec["title_"+suffix] = row["title"]; rec["desc_"+suffix] = row["desc"]
                    if row["published_ts"] > rec.get("published_ts",0):
                        rec["published_ts"] = row["published_ts"]; rec["date"] = row["date"]
            except Exception as exc:
                print(f"RSS fetch failed ({suffix}): {exc}")
    items = sorted(merged.values(), key=lambda x:x.get("published_ts",0), reverse=True)[:30]
    for item in items:
        item.setdefault("title_en", item.get("title_ko",""))
        item.setdefault("title_ko", item.get("title_en",""))
        item.setdefault("desc_en", "")
        item.setdefault("desc_ko", "")
    Path("data").mkdir(exist_ok=True)
    Path("data/news.json").write_text(json.dumps({
        "updated_at":datetime.now(timezone.utc).isoformat(),"items":items
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(items)} items")

if __name__ == "__main__": main()
