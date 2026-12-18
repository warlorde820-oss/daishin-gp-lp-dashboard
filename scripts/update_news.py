#!/usr/bin/env python3
"""
Daishin PA Dashboard 2.0
Daily Private Markets News & Research Collector

Features:
- Google News RSS collection
- Global PE / VC / APAC fundraising news
- Korean major-media news
- Research report collection
- Original publisher URL resolution
- Article URL validation
- Duplicate removal
- Publisher headline extraction
- JSON output for PA Dashboard
"""

import json
import re
import urllib.parse
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path


# ============================================================
# 1. NEWS SEARCH QUERIES
# ============================================================

REPORT_QUERIES = [
    "private equity private markets outlook report 2027 fundraising",
    "Asia private equity fundraising report 2027 placement agent",
]

NEWS_QUERIES = [
    "Asia private equity fundraising GP LP placement agent",
    "private markets LP fundraising secondaries continuation funds",
    "Asia Pacific private equity fund close fundraising",
    "institutional investors private markets allocation Asia",
]

KOREAN_NEWS_QUERIES = [
    "국내 기관투자자 해외 사모펀드 출자 대체투자",
    "한국 사모펀드 펀드레이징 기관투자자 연기금",
    "아시아 사모펀드 세컨더리 대체투자 시장",
    "국민연금 해외투자 사모펀드 대체투자",
]


# ============================================================
# 2. APPROVED KOREAN MEDIA SOURCES
# ============================================================

KOREAN_MAJOR_PUBLISHERS = (
    "연합뉴스",
    "뉴시스",
    "뉴스1",
    "한국경제",
    "매일경제",
    "서울경제",
    "조선일보",
    "중앙일보",
    "동아일보",
    "한겨레",
    "한국일보",
    "서울신문",
    "머니투데이",
    "이데일리",
    "파이낸셜뉴스",
    "아시아경제",
    "전자신문",
    "Korea Economic Daily",
    "Maeil Business",
    "Seoul Economic Daily",
    "Yonhap",
    "Newsis",
    "News1",
    "Chosun",
    "JoongAng",
    "Dong-A",
    "Hankyoreh",
    "Korea Times",
    "Edaily",
    "MoneyToday",
    "Financial News",
    "Asia Business Daily",
    "ETNews",
)


# ============================================================
# 3. HTTP CONFIGURATION
# ============================================================

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36 "
        "DaishinDashboard/2.0"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,"
        "application/xml;q=0.9,*/*;q=0.8"
    ),
}


REQUEST_TIMEOUT = 20

MAX_HTML_SIZE = 500000

MAX_REPORTS = 1

MAX_NEWS = 4

MAX_KOREAN_NEWS = 2


# ============================================================
# 4. KNOWN CANONICAL ARTICLE URLS
# ============================================================

CANONICAL_ARTICLE_URLS = {

    "nps singapore office becomes asia-pacific alternative investment hub":
        "https://en.sedaily.com/market/2026/12/15/nps-singapore-office-becomes-asia-pacific-alternative",

}


# ============================================================
# 5. HTML TEXT CLEANER
# ============================================================

class TextOnly(HTMLParser):

    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def clean_text(value):

    parser = TextOnly()

    try:
        parser.feed(value or "")
        text = " ".join(parser.parts)

    except Exception:
        text = re.sub(r"<[^>]+>", " ", value or "")

    text = unescape(text)

    text = re.sub(r"https?://\S+", "", text)

    text = re.sub(r"\s+", " ", text)

    return text.strip(" \t\r\n|–—-:")


# ============================================================
# 6. URL UTILITIES
# ============================================================

def is_google_news_url(url):

    try:

        host = (
            urllib.parse.urlparse(url).hostname or ""
        ).lower()

        return (
            host == "news.google.com"
            or host.endswith(".news.google.com")
        )

    except Exception:
        return True


def is_valid_http_url(url):

    try:

        parsed = urllib.parse.urlparse(url)

        return (
            parsed.scheme == "https"
            and bool(parsed.hostname)
        )

    except Exception:
        return False


def canonical_article_url(title, url):

    normalized = re.sub(
        r"\s+",
        " ",
        (title or "").lower()
    ).strip()

    for headline, article_url in CANONICAL_ARTICLE_URLS.items():

        if headline in normalized:
            return article_url

    return url


def is_article_path(url):

    try:

        parsed = urllib.parse.urlparse(url)

        path = parsed.path.strip("/")

        if not path:
            return False

        # Avoid storing a publisher homepage as an article.
        return True

    except Exception:
        return False


# ============================================================
# 7. ORIGINAL ARTICLE URL RESOLUTION
# ============================================================

def resolve_article_url(url):
    """
    Resolve Google News redirects.

    Return:
        Verified publisher article URL
        None if URL cannot be resolved or validated
    """

    if not is_valid_http_url(url):
        return None

    if is_google_news_url(url):
        original_url = url

    else:
        original_url = url

    try:

        req = urllib.request.Request(
            original_url,
            headers=HEADERS
        )

        with urllib.request.urlopen(
            req,
            timeout=REQUEST_TIMEOUT
        ) as response:

            final_url = response.geturl()

            status = getattr(
                response,
                "status",
                200
            )

            content_type = (
                response.headers.get(
                    "Content-Type",
                    ""
                ).lower()
            )

            if status < 200 or status >= 400:
                return None

            if is_google_news_url(final_url):
                return None

            if not is_valid_http_url(final_url):
                return None

            if not is_article_path(final_url):
                return None

            if content_type and not (
                "text/html" in content_type
                or "application/xhtml+xml" in content_type
            ):
                return None

            html = response.read(
                MAX_HTML_SIZE
            ).decode(
                "utf-8",
                errors="replace"
            )

        # Extract canonical URL from publisher HTML.
        canonical_patterns = [

            r'<link[^>]+rel=["\']canonical["\']'
            r'[^>]+href=["\']([^"\']+)',

            r'<meta[^>]+property=["\']og:url["\']'
            r'[^>]+content=["\']([^"\']+)',

            r'<meta[^>]+content=["\']([^"\']+)'
            r'[^>]+property=["\']og:url["\']',

        ]

        for pattern in canonical_patterns:

            match = re.search(
                pattern,
                html,
                re.I
            )

            if match:

                candidate = urllib.parse.urljoin(
                    final_url,
                    unescape(match.group(1))
                )

                if (
                    is_valid_http_url(candidate)
                    and not is_google_news_url(candidate)
                    and is_article_path(candidate)
                ):

                    return candidate

        return final_url

    except Exception as exc:

        print(
            f"URL validation failed: {url} | {exc}"
        )

        return None


# ============================================================
# 8. ARTICLE PAGE TITLE EXTRACTION
# ============================================================

def article_page_title(url, fallback):
    """
    Extract the original publisher article title.
    """

    if not is_valid_http_url(url):
        return fallback

    try:

        req = urllib.request.Request(
            url,
            headers=HEADERS
        )

        with urllib.request.urlopen(
            req,
            timeout=REQUEST_TIMEOUT
        ) as response:

            final_url = response.geturl()

            if is_google_news_url(final_url):
                return fallback

            raw = response.read(
                MAX_HTML_SIZE
            ).decode(
                "utf-8",
                errors="replace"
            )

        patterns = [

            r'<meta[^>]+property=["\']og:title["\']'
            r'[^>]+content=["\']([^"\']+)',

            r'<meta[^>]+content=["\']([^"\']+)'
            r'[^>]+property=["\']og:title["\']',

            r'<title[^>]*>(.*?)</title>',

        ]

        for pattern in patterns:

            match = re.search(
                pattern,
                raw,
                re.I | re.S
            )

            if match:

                value = clean_text(
                    match.group(1)
                )

                if value:
                    return value

    except Exception as exc:

        print(
            f"Article title fetch failed: {url} | {exc}"
        )

    return fallback


# ============================================================
# 9. NEWS SUMMARY
# ============================================================

def summary(value, title):

    text = clean_text(value)

    if (
        not text
        or text.lower() == title.lower()
    ):

        text = (
            "Read the original publisher article "
            "for the latest developments and "
            "private-markets implications."
        )

    if len(text) > 230:

        text = text[:230].rsplit(
            " ",
            1
        )[0]

    return text


# ============================================================
# 10. DISPLAY HEADLINE
# ============================================================

def display_headline(article_title, publisher):

    title = clean_text(article_title)

    publisher = clean_text(publisher)

    if not publisher:
        return title

    suffix = re.compile(
        r"\s+[–—-]\s+"
        + re.escape(publisher)
        + r"\s*$",
        re.I
    )

    title = suffix.sub(
        "",
        title
    ).strip()

    return f"{title} - {publisher}"


# ============================================================
# 11. GOOGLE NEWS RSS FETCH
# ============================================================

def fetch(
    query,
    hl="en-US",
    gl="US",
    ceid="US:en"
):

    params = urllib.parse.urlencode({

        "q": query,
        "hl": hl,
        "gl": gl,
        "ceid": ceid,

    })

    rss_url = (
        "https://news.google.com/rss/search?"
        + params
    )

    req = urllib.request.Request(
        rss_url,
        headers=HEADERS
    )

    rows = []

    try:

        with urllib.request.urlopen(
            req,
            timeout=REQUEST_TIMEOUT
        ) as response:

            root = ET.fromstring(
                response.read()
            )

    except Exception as exc:

        print(
            f"RSS request failed: {query} | {exc}"
        )

        return rows

    for item in root.findall(
        "./channel/item"
    ):

        title = clean_text(
            item.findtext("title") or ""
        )

        url = (
            item.findtext("link") or ""
        ).strip()

        desc = (
            item.findtext("description") or ""
        )

        pub = (
            item.findtext("pubDate") or ""
        )

        try:

            dt = parsedate_to_datetime(pub)

            stamp = dt.timestamp()

            date = dt.strftime(
                "%d %b %Y"
            )

        except Exception:

            stamp = 0

            date = pub

        source = item.find("source")

        source_name = clean_text(
            source.text
            if source is not None
            else ""
        )

        if not title or not url.startswith("http"):
            continue

        # Apply known canonical URL mapping.
        url = canonical_article_url(
            title,
            url
        )

        # Resolve Google News redirect.
        resolved_url = resolve_article_url(
            url
        )

        if not resolved_url:

            print(
                "Skipping unresolved article: "
                + title
            )

            continue

        rows.append({

            "title": title,

            "desc": summary(
                desc,
                title
            ),

            "url": resolved_url,

            "date": date,

            "published_ts": stamp,

            "source": source_name,

        })

    return rows


# ============================================================
# 12. KOREAN MEDIA VALIDATION
# ============================================================

def is_major_korean_publisher(name):

    normalized = (
        name or ""
    ).casefold()

    return any(

        candidate.casefold() in normalized

        for candidate in KOREAN_MAJOR_PUBLISHERS

    )


# ============================================================
# 13. MULTI-LANGUAGE NEWS COLLECTION
# ============================================================

def collect(queries, locales):

    merged = {}

    for query in queries:

        for lang, gl, ceid, suffix in locales:

            try:

                for row in fetch(
                    query,
                    lang,
                    gl,
                    ceid
                ):

                    url = row["url"]

                    rec = merged.setdefault(

                        url,

                        {

                            "url": url,

                            "date": row["date"],

                            "published_ts":
                                row["published_ts"],

                            "source": row["source"],

                        }

                    )

                    rec["title_" + suffix] = (
                        row["title"]
                    )

                    rec["desc_" + suffix] = (
                        row["desc"]
                    )

                    if (
                        row["published_ts"]
                        > rec.get("published_ts", 0)
                    ):

                        rec["published_ts"] = (
                            row["published_ts"]
                        )

                        rec["date"] = row["date"]

                    if (
                        row.get("source")
                        and not rec.get("source")
                    ):

                        rec["source"] = row["source"]

            except Exception as exc:

                print(
                    f"Collection failed: "
                    f"{suffix}, {query} | {exc}"
                )

    result = []

    for rec in merged.values():

        rec.setdefault(
            "title_en",
            rec.get("title_ko", "")
        )

        rec.setdefault(
            "title_ko",
            rec.get("title_en", "")
        )

        original_title = (
            rec.get("title_en")
            or rec.get("title_ko")
            or ""
        )

        # Extract actual publisher headline.
        exact_title = article_page_title(
            rec["url"],
            original_title
        )

        headline = display_headline(
            exact_title,
            rec.get("source", "")
        )

        rec["title_en"] = headline

        rec["title_ko"] = headline

        rec.setdefault(
            "desc_en",
            rec.get("desc_ko", "")
        )

        rec.setdefault(
            "desc_ko",
            rec.get("desc_en", "")
        )

        result.append(rec)

    return sorted(

        result,

        key=lambda x: x.get(
            "published_ts",
            0
        ),

        reverse=True

    )


# ============================================================
# 14. MAIN NEWS COLLECTION PROCESS
# ============================================================

def main():

    print("=" * 60)

    print(
        "DAISHIN PA DASHBOARD 2.0 NEWS UPDATE"
    )

    print("=" * 60)

    locales_en = [

        (
            "en-US",
            "US",
            "US:en",
            "en"
        )

    ]

    locales_ko = [

        (
            "ko",
            "KR",
            "KR:ko",
            "ko"
        )

    ]

    # --------------------------------------------------------
    # Research Report
    # --------------------------------------------------------

    print("\n[1] Collecting research reports...")

    reports = collect(
        REPORT_QUERIES,
        locales_en + locales_ko
    )

    report = None

    for item in reports:

        title = (

            item.get("title_en", "")
            + " "
            + item.get("title_ko", "")

        ).lower()

        if any(

            keyword in title

            for keyword in (

                "report",
                "outlook",
                "research",
                "preview",
                "전망",
                "보고서",

            )

        ):

            report = {
                **item,
                "kind": "research"
            }

            break

    if report is None and reports:

        report = {

            **reports[0],

            "kind": "research"

        }

    # --------------------------------------------------------
    # Korean News
    # --------------------------------------------------------

    print("\n[2] Collecting Korean major-media news...")

    korean_candidates = collect(
        KOREAN_NEWS_QUERIES,
        locales_ko
    )

    korean_candidates = [

        item

        for item in korean_candidates

        if is_major_korean_publisher(
            item.get("source")
        )

    ]

    # --------------------------------------------------------
    # International News
    # --------------------------------------------------------

    print("\n[3] Collecting international news...")

    international_candidates = collect(
        NEWS_QUERIES,
        locales_en
    )

    international_candidates = [

        item

        for item in international_candidates

        if not is_major_korean_publisher(
            item.get("source")
        )

    ]

    # --------------------------------------------------------
    # Remove Report Duplicates
    # --------------------------------------------------------

    report_url = (
        report.get("url")
        if report
        else None
    )

    korean_candidates = [

        item

        for item in korean_candidates

        if item.get("url") != report_url

    ]

    international_candidates = [

        item

        for item in international_candidates

        if item.get("url") != report_url

    ]

    # --------------------------------------------------------
    # Select News
    # --------------------------------------------------------

    selected_korean = korean_candidates[
        :MAX_KOREAN_NEWS
    ]

    selected = []

    seen = set()

    for item in (
        selected_korean
        + international_candidates
    ):

        url = item.get("url")

        if not url or url in seen:
            continue

        selected.append({

            **item,

            "kind": "news"

        })

        seen.add(url)

        if len(selected) == MAX_NEWS:
            break

    # --------------------------------------------------------
    # Final Dataset
    # --------------------------------------------------------

    items = (
        [report]
        if report
        else []
    ) + selected

    output = {

        "updated_at":
            datetime.now(
                timezone.utc
            ).isoformat(),

        "items": items

    }

    Path("data").mkdir(
        exist_ok=True
    )

    output_path = Path(
        "data/news.json"
    )

    output_path.write_text(

        json.dumps(

            output,

            ensure_ascii=False,

            indent=2

        ),

        encoding="utf-8"

    )

    # --------------------------------------------------------
    # Summary
    # --------------------------------------------------------

    korean_count = sum(

        1

        for item in selected

        if is_major_korean_publisher(
            item.get("source")
        )

    )

    international_count = (
        len(selected) - korean_count
    )

    print("\n" + "=" * 60)

    print("NEWS UPDATE COMPLETED")

    print("=" * 60)

    print(
        f"Research Reports: "
        f"{1 if report else 0}"
    )

    print(
        f"Total News: {len(selected)}"
    )

    print(
        f"Korean Major Media: {korean_count}"
    )

    print(
        f"International News: "
        f"{international_count}"
    )

    print(
        f"Total Items: {len(items)}"
    )

    print(
        f"Updated At: {output['updated_at']}"
    )

    print(
        f"Output: {output_path}"
    )

    print("=" * 60)


# ============================================================
# 15. EXECUTION
# ============================================================

if __name__ == "__main__":

    main()
