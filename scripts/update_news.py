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
KOREAN_NEWS_QUERIES = [
    '국내 기관투자자 해외 사모펀드 출자 대체투자',
    '한국 사모펀드 펀드레이징 기관투자자 연기금',
    '아시아 사모펀드 세컨더리 대체투자 시장',
    '국민연금 해외투자 사모펀드 대체투자',
]
# Korean-language news must come from established Korean business/general newsrooms.
KOREAN_MAJOR_PUBLISHERS = (
    '연합뉴스', '뉴시스', '뉴스1', '한국경제', '매일경제', '서울경제',
    '조선일보', '중앙일보', '동아일보', '한겨레', '한국일보', '서울신문',
    '머니투데이', '이데일리', '파이낸셜뉴스', '아시아경제', '전자신문',
    'Korea Economic Daily', 'Maeil Business', 'Seoul Economic Daily',
    'Yonhap', 'Newsis', 'News1', 'Chosun', 'JoongAng', 'Dong-A',
    'Hankyoreh', 'Korea Times', 'Edaily', 'MoneyToday', 'Financial News',
    'Asia Business Daily', 'ETNews',
)
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; DaishinDashboard/1.0)"}

# Canonical article URLs for known stories. Avoid linking to publisher homepages
# or Google News redirect wrappers when a verified article page is available.
CANONICAL_ARTICLE_URLS = {
    "nps singapore office becomes asia-pacific alternative investment hub":
        "https://en.sedaily.com/market/2026/12/15/nps-singapore-office-becomes-asia-pacific-alternative",
}

def canonical_article_url(title, url):
    normalized = re.sub(r"\s+", " ", (title or "").lower()).strip()
    for headline, article_url in CANONICAL_ARTICLE_URLS.items():
        if headline in normalized:
            return article_url
    return url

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
            url = canonical_article_url(title, url)
            rows.append({"title":title,"desc":summary(desc,title),"url":url,"date":date,"published_ts":stamp,"source":source_name})
    return rows

def article_page_title(url, fallback):
    """Read the publisher page title so the dashboard headline matches the linked article."""
    if not url or not url.startswith("https://"):
        return fallback
    try:
        req=urllib.request.Request(url,headers=HEADERS)
        with urllib.request.urlopen(req,timeout=15) as response:
            raw=response.read(300000).decode("utf-8",errors="replace")
        patterns=[r'<meta[^>]+property=[\"\']og:title[\"\'][^>]+content=[\"\']([^\"\']+)',
                  r'<meta[^>]+content=[\"\']([^\"\']+)[\"\'][^>]+property=[\"\']og:title[\"\']',
                  r'<title[^>]*>(.*?)</title>']
        for pattern in patterns:
            m=re.search(pattern,raw,re.I|re.S)
            if m:
                value=clean_text(m.group(1))
                if value: return value
    except Exception as exc:
        print(f"Article title fetch failed ({url}): {exc}")
    return fallback

def display_headline(article_title, publisher):
    """Keep the article's actual headline and append its publisher after a dash."""
    title = clean_text(article_title)
    publisher = clean_text(publisher)
    if not publisher:
        return title
    # Avoid duplicate publisher suffixes if the source page already includes one.
    suffix = re.compile(r"\s+[–—-]\s+" + re.escape(publisher) + r"\s*$", re.I)
    title = suffix.sub("", title).strip()
    return f"{title} - {publisher}"

def is_major_korean_publisher(name):
    normalized = (name or "").casefold()
    return any(candidate.casefold() in normalized for candidate in KOREAN_MAJOR_PUBLISHERS)

def collect(queries, locales):
    merged={}
    for query in queries:
        for lang,gl,ceid,suffix in locales:
            try:
                for row in fetch(query,lang,gl,ceid):
                    rec=merged.setdefault(row["url"],{"url":row["url"],"date":row["date"],"published_ts":row["published_ts"],"source":row["source"]})
                    rec["title_"+suffix]=row["title"]
                    rec["desc_"+suffix]=row["desc"]
                    if row["published_ts"]>rec.get("published_ts",0):
                        rec["published_ts"]=row["published_ts"]; rec["date"]=row["date"]
                    if row.get("source") and not rec.get("source"):
                        rec["source"]=row["source"]
            except Exception as exc: print(f"RSS fetch failed ({suffix}, {query}): {exc}")
    result=[]
    for rec in merged.values():
        rec.setdefault("title_en",rec.get("title_ko","")); rec.setdefault("title_ko",rec.get("title_en",""))
        exact_title=article_page_title(rec.get("url"), rec.get("title_en") or rec.get("title_ko") or "")
        headline=display_headline(exact_title, rec.get("source", ""))
        rec["title_en"]=headline
        rec["title_ko"]=headline
        rec.setdefault("desc_en",rec.get("desc_ko", "")); rec.setdefault("desc_ko",rec.get("desc_en", ""))
        result.append(rec)
    return sorted(result,key=lambda x:x.get("published_ts",0),reverse=True)

def main():
    locales_en=[("en-US","US","US:en","en")]
    locales_ko=[("ko","KR","KR:ko","ko")]
    reports=collect(REPORT_QUERIES, locales_en + locales_ko)
    report=None
    for item in reports:
        title=(item.get("title_en","")+" "+item.get("title_ko","")).lower()
        if any(k in title for k in ("report","outlook","research","preview","전망","보고서")):
            report={**item,"kind":"research"}; break
    if report is None and reports:
        report={**reports[0],"kind":"research"}

    # Four news slots: target one or two Korean-language stories from major Korean
    # publishers, then fill the remaining slots with the latest international coverage.
    korean_candidates=collect(KOREAN_NEWS_QUERIES, locales_ko)
    korean_candidates=[x for x in korean_candidates if is_major_korean_publisher(x.get("source"))]
    international_candidates=collect(NEWS_QUERIES, locales_en)
    international_candidates=[x for x in international_candidates if not is_major_korean_publisher(x.get("source"))]

    report_url=report.get("url") if report else None
    korean_candidates=[x for x in korean_candidates if x.get("url") != report_url]
    international_candidates=[x for x in international_candidates if x.get("url") != report_url]
    selected_korean=korean_candidates[:2]
    selected=[]
    seen=set()
    for item in selected_korean + international_candidates:
        if item.get("url") in seen: continue
        selected.append({**item,"kind":"news"}); seen.add(item.get("url"))
        if len(selected)==4: break

    items=([report] if report else [])+selected
    Path("data").mkdir(exist_ok=True)
    Path("data/news.json").write_text(json.dumps({"updated_at":datetime.now(timezone.utc).isoformat(),"items":items},ensure_ascii=False,indent=2),encoding="utf-8")
    korean_count=sum(1 for x in selected if is_major_korean_publisher(x.get("source")))
    print(f"Wrote {len(items)} items ({1 if report else 0} report, {len(selected)} news, {korean_count} Korean major-media stories)")

if __name__=="__main__": main()
