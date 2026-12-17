#!/usr/bin/env python3
"""Refresh one latest private-markets research report and four latest news items."""
import json, re, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

REPORT_QUERIES = [
    'private equity private markets outlook report 2027 fundraising',
    'Asia private equity fundraising report 2027 placement agent',
]
NEWS_QUERIES = [
    'Asia private equity fundraising GP LP placement agent',
    'private markets LP fundraising secondaries continuation funds',
    'Asia Pacific private equity fund close fundraising',
    'institutional investors private markets allocation Asia',
]
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; DaishinDashboard/1.0)"}

class TextOnly(HTMLParser):
    def __init__(self): super().__init__(); self.parts=[]
    def handle_data(self, data): self.parts.append(data)

def clean_text(value):
    parser=TextOnly()
    try: parser.feed(value or ""); text=" ".join(parser.parts)
    except Exception: text=re.sub(r"<[^>]+>"," ",value or "")
    text=unescape(text)
    text=re.sub(r"https?://\S+", "", text)
    text=re.sub(r"\s+", " ", text).strip(" \t\r\n|–—-:")
    return text

def summary(value, title):
    text=clean_text(value)
    # Google News descriptions may contain only a title/source wrapper; never expose HTML.
    if not text or text.lower()==title.lower():
        text="Read the source for the latest developments and implications for private-markets fundraising."
    return text[:230].rsplit(" ",1)[0] if len(text)>230 else text

def fetch(query, hl="en-US", gl="US", ceid="US:en"):
    params=urllib.parse.urlencode({"q":query,"hl":hl,"gl":gl,"ceid":ceid})
    req=urllib.request.Request("https://news.google.com/rss/search?"+params,headers=HEADERS)
    with urllib.request.urlopen(req,timeout=25) as response: root=ET.fromstring(response.read())
    rows=[]
    for item in root.findall("./channel/item"):
        title=clean_text(item.findtext("title") or "")
        url=(item.findtext("link") or "").strip()
        desc=item.findtext("description") or ""
        pub=item.findtext("pubDate") or ""
        try: dt=parsedate_to_datetime(pub); stamp=dt.timestamp(); date=dt.strftime("%d %b %Y")
        except Exception: stamp=0; date=pub
        source=item.find("source"); source_name=clean_text(source.text if source is not None else "")
        if title and url.startswith("http"):
            rows.append({"title":title,"desc":summary(desc,title),"url":url,"date":date,"published_ts":stamp,"source":source_name})
    return rows

def collect(queries):
    merged={}
    for query in queries:
        for lang,gl,ceid,suffix in [("en-US","US","US:en","en"),("ko","KR","KR:ko","ko")]:
            try:
                for row in fetch(query,lang,gl,ceid):
                    rec=merged.setdefault(row["url"],{"url":row["url"],"date":row["date"],"published_ts":row["published_ts"],"source":row["source"]})
                    rec["title_"+suffix]=row["title"]
                    rec["desc_"+suffix]=row["desc"]
                    if row["published_ts"]>rec.get("published_ts",0):
                        rec["published_ts"]=row["published_ts"]; rec["date"]=row["date"]
            except Exception as exc: print(f"RSS fetch failed ({suffix}, {query}): {exc}")
    result=[]
    for rec in merged.values():
        rec.setdefault("title_en",rec.get("title_ko","")); rec.setdefault("title_ko",rec.get("title_en",""))
        rec.setdefault("desc_en",rec.get("desc_ko", "")); rec.setdefault("desc_ko",rec.get("desc_en", ""))
        result.append(rec)
    return sorted(result,key=lambda x:x.get("published_ts",0),reverse=True)

def main():
    reports=collect(REPORT_QUERIES)
    news=collect(NEWS_QUERIES)
    report=None
    for item in reports:
        title=(item.get("title_en","")+" "+item.get("title_ko","")).lower()
        if any(k in title for k in ("report","outlook","research","preview","전망","보고서")):
            report={**item,"kind":"research"}; break
    if report is None and reports:
        report={**reports[0],"kind":"research"}
    # A report-like article should not also appear in the four news slots.
    filtered=[]
    for item in news:
        if report and item["url"]==report["url"]: continue
        filtered.append({**item,"kind":"news"})
    items=([report] if report else [])+filtered[:4]
    Path("data").mkdir(exist_ok=True)
    Path("data/news.json").write_text(json.dumps({"updated_at":datetime.now(timezone.utc).isoformat(),"items":items},ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"Wrote {len(items)} items ({1 if report else 0} report, {min(4,len(filtered))} news)")
if __name__=="__main__": main()
