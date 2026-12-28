
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Weekly GP/LP source monitor. Master GP/LP records are never edited here."""

import gzip
import io
import queue
import signal
import threading
import hashlib
import json
import re
import socket
import ssl
import sys
import time
from datetime import datetime, timezone
from email.message import Message
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None

ROOT = Path(__file__).resolve().parents[1]
INDEX_FILE = ROOT / "index.html"
CHECKSUM_FILE = ROOT / "data" / "gp_lp_source_checksums.json"
QUEUE_FILE = ROOT / "data" / "gp_lp_review_queue.json"
FALLBACK_REGISTRY_FILE = ROOT / "data" / "gp_lp_official_fallbacks.json"

MAX_BYTES = 16 * 1024 * 1024
MAX_PDF_BYTES = 64 * 1024 * 1024
MAX_PDF_PAGES = 80
MAX_LINKED_PDFS = 1
REQUEST_TIMEOUT = 8
MAX_TOTAL_REQUEST_SECONDS = 10
MAX_TOTAL_SOURCE_SECONDS = 40
REQUEST_DELAY = 0.25
MAX_RETRIES = 2
RETRY_BASE_SECONDS = 2
MAX_INLINE_RETRY_AFTER_SECONDS = 60  # longer server delays defer to the next scan
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
RETRYABLE_HTTP_CODES = {408, 425, 429, 500, 502, 503, 504}

USER_AGENT = (
    "Mozilla/5.0 (compatible; Daishin-GP-LP-SourceMonitor/2.2; "
    "+https://github.com/warlorde820-oss/daishin-gp-lp-dashboard)"
)

GP_URL_FIELDS = [
    "Latest GP Report URL",
    "Source",
    "Public Contact / IR Page",
    "Homepage",
    "Website",
]
LP_URL_FIELDS = [
    "Latest LP Report URL",
    "Source",
    "Source / Contact Page",
    "Homepage",
    "Website",
]
GP_NAME_FIELDS = ["GP Name"]
LP_NAME_FIELDS = ["LP Name (EN)", "LP Name"]


class DocumentLinkExtractor(HTMLParser):
    """Collect PDF links from official HTML disclosure and IR pages."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self._href = None
        self._text = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            attrs = dict(attrs)
            self._href = (attrs.get("href") or "").strip()
            self._text = []

    def handle_data(self, data):
        if self._href:
            clean = " ".join(data.split())
            if clean:
                self._text.append(clean)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._href:
            self.links.append((self._href, " ".join(self._text)))
            self._href = None
            self._text = []


class TextExtractor(HTMLParser):
    SKIP_TAGS = {
        "script", "style", "noscript", "svg", "template", "head"
    }
    BLOCK_TAGS = {
        "address", "article", "aside", "blockquote", "br", "dd",
        "div", "dl", "dt", "fieldset", "figcaption", "figure",
        "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6",
        "header", "hr", "li", "main", "nav", "ol", "p", "section",
        "table", "td", "th", "tr", "ul"
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip_stack = []
        self.meta = []
        self.title_parts = []
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attrs = dict(attrs)

        if tag == "meta":
            name = (
                attrs.get("name")
                or attrs.get("property")
                or ""
            ).strip().lower()
            content = (attrs.get("content") or "").strip()
            if name and content:
                self.meta.append((name, content))

        if tag == "title":
            self.in_title = True

        if tag in self.SKIP_TAGS:
            self.skip_stack.append(tag)
            return

        if self.skip_stack:
            return

        if tag in self.BLOCK_TAGS:
            self.parts.append(" ")

    def handle_startendtag(self, tag, attrs):
        if not self.skip_stack and tag.lower() in self.BLOCK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        tag = tag.lower()

        if tag == "title":
            self.in_title = False

        if tag in self.SKIP_TAGS:
            for i in range(len(self.skip_stack) - 1, -1, -1):
                if self.skip_stack[i] == tag:
                    del self.skip_stack[i:]
                    break
            return

        if not self.skip_stack and tag in self.BLOCK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data):
        clean = " ".join(data.split())
        if not clean:
            return

        if self.in_title:
            self.title_parts.append(clean)

        if not self.skip_stack:
            self.parts.append(clean)

    def text(self):
        return " ".join(" ".join(self.parts).split())


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def read_json(path, default):
    if not path.exists():
        return default

    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError(f"Cannot read {path}: {exc}") from exc


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8"
    )
    tmp.replace(path)


def empty_checksums():
    return {
        "schema_version": 2,
        "updated_at": None,
        "sources": {}
    }


def empty_queue():
    return {
        "schema_version": 1,
        "updated_at": None,
        "items": []
    }


def is_valid_digest(value):
    return (
        isinstance(value, str)
        and bool(re.fullmatch(r"[0-9a-f]{64}", value))
        and value != EMPTY_SHA256
    )


def extract_data_object(html):
    """Read const DATA with balanced braces instead of a fragile regex."""
    match = re.search(r"\bconst\s+DATA\s*=\s*", html)
    if not match:
        raise RuntimeError("Could not locate const DATA in index.html")

    start = html.find("{", match.end())
    if start < 0:
        raise RuntimeError("const DATA does not contain an object")

    depth = 0
    in_string = False
    escaped = False
    quote = ""

    for pos in range(start, len(html)):
        ch = html[pos]

        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                in_string = False
            continue

        if ch in ("'", '"', "`"):
            in_string = True
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                raw = html[start:pos + 1]
                try:
                    return json.loads(raw)
                except json.JSONDecodeError as exc:
                    raise RuntimeError(
                        f"Dashboard DATA JSON error: {exc}"
                    ) from exc

    raise RuntimeError("const DATA object has unbalanced braces")


def load_dashboard_data():
    if not INDEX_FILE.exists():
        raise RuntimeError("index.html was not found")

    html = INDEX_FILE.read_text(encoding="utf-8")
    data = extract_data_object(html)

    if not isinstance(data, dict):
        raise RuntimeError("Dashboard DATA must be a JSON object")
    if not isinstance(data.get("gps", []), list):
        raise RuntimeError("Dashboard DATA gps must be a list")
    if not isinstance(data.get("lps", []), list):
        raise RuntimeError("Dashboard DATA lps must be a list")

    return data


def valid_http_url(value):
    if not isinstance(value, str):
        return False

    try:
        parsed = urlparse(value.strip())
        return (
            parsed.scheme.lower() in ("http", "https")
            and bool(parsed.netloc)
        )
    except Exception:
        return False


def clear_stale_error_metadata(record):
    """Remove diagnostics from an earlier failed check after a successful fetch."""
    for key in (
        "error_group",
        "last_error_type",
        "last_error",
        "fallback_attempted",
        "fallback_status",
        "fallback_errors",
        "fallback_success_url",
        "fallback_for_url",
        "redirect_location",
        "redirect_from_url",
    ):
        record.pop(key, None)
    return record


PRIMARY_REPORT_SOURCE_TYPES = {
    "issuer_press_release",
    "issuer_quarterly_results_pdf",
    "issuer_quarterly_results_presentation_pdf",
    "issuer_earnings_presentation",
    "issuer_annual_report_pdf",
    "issuer_annual_report",
    "annual_report_pdf",
    "official_regulatory_filing",
    "official_disclosure_document",
    "issuer_distributed_press_release",
    "issuer_earnings_release",
    "issuer_financial_results",
    "official_quarterly_disclosure",
    "issuer_quarterly_disclosure_pdf",
}
GENERIC_LIBRARY_PATHS = {
    "quarterly-results", "annual-reports", "reports-sec-filings",
    "financials", "investor-relations", "quarterly-results-and-reports",
    "organdisclosuredtl.do", "corporatedisclosurelist.do",
    "list.do", "listpublicann.do", "pubannounce",
}
MANUAL_ACCESS_MODES = {
    "manual_browser_verified", "manual_official_url", "browser_rendered_html",
}
REPORT_PATH_MARKERS = (
    "earnings", "quarterly", "annual-report", "financial-results",
    "financial-report", "results", "disclosure", "reportformrootno",
    "10-k", "10-q", "8-k", "ex991", "exhibit-99",
)


def is_primary_report_url(url, source_type=None):
    if source_type in PRIMARY_REPORT_SOURCE_TYPES:
        return True
    if not url:
        return False
    parsed = urlparse(url)
    path = parsed.path.lower().rstrip("/")
    final_segment = path.rsplit("/", 1)[-1]
    query = parsed.query.lower()
    # Receipt-number and report-form query parameters identify a specific
    # regulatory disclosure, unlike the generic institution disclosure index.
    if any(marker in query for marker in ("rcpno=", "reportformrootno=", "reportno=")):
        return True
    if final_segment in GENERIC_LIBRARY_PATHS:
        return False
    if final_segment in {"contact", "contact-us", "about", "team", "people", "home", "index.html"}:
        return False
    if "/archives/edgar/data/" in path:
        return True
    if (
        path.endswith(".pdf")
        and re.search(r"/reports?/[^/]+$", path)
        and re.search(r"(?:q[1-4]|20\\d{2}|earnings|results|annual)", final_segment)
    ):
        return True
    if final_segment.endswith("list.do") or final_segment.endswith("disclosuredtl.do"):
        return False
    search_text = f"{path}?{query}".lower()
    return any(marker in search_text for marker in REPORT_PATH_MARKERS)


def source_role(field, url=None, institution=None, registry=None):
    """Classify the actual URL/document, not just its dashboard column label."""
    if url and is_secondary_news_url(url):
        return "secondary_news", "low"

    registered = {}
    if url and institution and isinstance(registry, dict):
        entry = registry.get(institution, {})
        if isinstance(entry, dict):
            registered = next(
                (
                    item for item in entry.get("sources", [])
                    if isinstance(item, dict) and item.get("url") == url
                ),
                {},
            )
    if registered.get("source_role") == "secondary_news":
        return "secondary_news", "low"

    source_type = registered.get("source_type")
    if is_primary_report_url(url, source_type):
        return "primary_report", "high"

    if field in ("Homepage", "Website"):
        return "homepage", "low"
    if field in ("Public Contact / IR Page", "Source / Contact Page"):
        return "contact_ir", "low"

    if url:
        path = urlparse(url).path.lower().rstrip("/")
        final_segment = path.rsplit("/", 1)[-1]
        if final_segment in {"contact", "contact-us", "about", "team", "people"}:
            return "contact_ir", "low"
        if not path or path == "/":
            return "homepage", "low"

    if field in ("Latest GP Report URL", "Latest LP Report URL", "Source"):
        return "official_source", "medium"
    return "other", "medium"


FALLBACK_ROLE_RANK = {
    "primary_report": 3,
    "official_source": 2,
    "contact_ir": 1,
    "homepage": 0,
    "secondary_news": 1,
    "other": 0,
}
IDENTITY_STOPWORDS = {
    "the", "and", "for", "from", "with", "inc", "llc", "ltd",
    "limited", "corporation", "corp", "company", "co", "group",
    "holdings", "partners", "capital", "asset", "assets",
    "management", "financial", "finance", "insurance", "life",
    "fire", "marine", "bank", "mutual", "fund", "funds",
    "korea", "of", "a", "an"
}
SECONDARY_NEWS_HOSTS = (
    "prnewswire.com", "businesswire.com", "globenewswire.com",
    "accesswire.com", "newswire.ca", "publicnow.com",
    "streetinsider.com", "financialreports.eu", "reuters.com",
    "investchosun.com", "metroseoul.co.kr", "fntimes.com",
    "news1.kr", "yna.co.kr", "einfomax.co.kr", "hankyung.com",
    "ibtomato.com", "newstomato.com", "thebell.co.kr",
    "abfjournal.com", "popcornnews.net", "edaily.co.kr",
)
SHARED_DISCLOSURE_HOSTS = (
    "sec.gov",
    "alio.go.kr",
    "dart.fss.or.kr",
    "fss.or.kr",
    "insure.or.kr",
    "knia.or.kr",
)


def is_secondary_news_url(url):
    host = (urlparse(url).hostname or "").lower().rstrip(".") if url else ""
    return any(
        host == domain or host.endswith("." + domain)
        for domain in SECONDARY_NEWS_HOSTS
    )


def is_shared_disclosure_host(host):
    host = (host or "").lower().rstrip(".")
    return any(
        host == domain or host.endswith("." + domain)
        for domain in SHARED_DISCLOSURE_HOSTS
    )



def source_context_for_alternative(source, alternative):
    """Resolve a fallback URL to the institution association that registered it."""
    institution = alternative.get("for_institution") or alternative.get("institution")
    category = alternative.get("for_category") or alternative.get("category")
    associations = source.get("associations") or [source]
    for association in associations:
        if institution and association.get("institution") != institution:
            continue
        if category and association.get("category") != category:
            continue
        return {**source, **association}
    if institution:
        return {
            **source,
            "institution": institution,
            "category": category or source.get("category"),
            "identity_terms": alternative.get(
                "for_identity_terms", source.get("identity_terms", [])
            ),
            "source_role": alternative.get(
                "for_source_role", source.get("source_role", "other")
            ),
        }
    return source


def select_fallback_alternatives(source):
    """Select official fallbacks using the role of their owning institution association."""
    selected = []
    seen = set()
    for item in source.get("alternative_sources", []):
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        context = source_context_for_alternative(source, item)
        if not valid_http_url(url) or url == source.get("url"):
            continue
        alternative_role = item.get("source_role", "other")
        alternative_rank = FALLBACK_ROLE_RANK.get(alternative_role, 0)
        source_role_name = context.get("source_role", "other")
        source_rank = FALLBACK_ROLE_RANK.get(source_role_name, 0)
        if (
            alternative_role == "secondary_news"
            or is_secondary_news_url(url)
            or item.get("access_mode") in MANUAL_ACCESS_MODES
        ):
            continue
        if alternative_rank < source_rank and not (
            source_role_name == "primary_report"
            and alternative_role == "official_source"
        ):
            continue
        key = (url, context.get("institution"))
        if key in seen:
            continue
        seen.add(key)
        selected.append(item)
    selected.sort(
        key=lambda item: (
            -FALLBACK_ROLE_RANK.get(item.get("source_role", "other"), 0),
            item.get("url", ""),
            item.get("for_institution", ""),
        )
    )
    return selected


def manual_source_status(access_mode, facts_verified=False):
    if facts_verified:
        return "manual_verified_dashboard_data"
    if access_mode == "manual_browser_verified":
        return "manual_source_content_verified_fact_review_pending"
    if access_mode == "browser_rendered_html":
        return "browser_rendered_content_review_required"
    return "manual_content_not_verified"


def select_manual_fallback_alternatives(source):
    """Return official browser/manual alternatives with their owning association."""
    selected = []
    seen = set()
    for item in source.get("alternative_sources", []):
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        context = source_context_for_alternative(source, item)
        if (
            not valid_http_url(url)
            or url == source.get("url")
            or item.get("access_mode") not in MANUAL_ACCESS_MODES
            or item.get("source_role") == "secondary_news"
            or is_secondary_news_url(url)
        ):
            continue
        alternative_role = item.get("source_role", "other")
        alternative_rank = FALLBACK_ROLE_RANK.get(alternative_role, 0)
        source_role_name = context.get("source_role", "other")
        source_rank = FALLBACK_ROLE_RANK.get(source_role_name, 0)
        if alternative_rank < source_rank and not (
            source_role_name == "primary_report"
            and alternative_role == "official_source"
        ):
            continue
        key = (url, context.get("institution"))
        if key in seen:
            continue
        seen.add(key)
        selected.append(item)
    selected.sort(
        key=lambda item: (
            -FALLBACK_ROLE_RANK.get(item.get("source_role", "other"), 0),
            item.get("url", ""),
            item.get("for_institution", ""),
        )
    )
    return selected


def manual_verified_facts_match(source, alternative=None, registry=None):
    """Require structured same-entity, same-period facts and a browser-verified PDF."""
    if not isinstance(registry, dict):
        return False
    institution = source.get("institution")
    entry = registry.get(institution, {})
    facts = entry.get("verified_facts") if isinstance(entry, dict) else None
    if not isinstance(facts, dict):
        return False
    required = (
        "category", "reporting_period", "period_end", "published_at",
        "latest_status", "dashboard_source_url", "dashboard_source_type",
        "authoritative_source_url", "authoritative_source_type", "metrics",
    )
    if any(not facts.get(key) for key in required):
        return False
    if facts.get("category") != source.get("category") or not facts.get("metrics"):
        return False

    records = entry.get("sources", [])
    dashboard_record = next(
        (item for item in records
         if isinstance(item, dict) and item.get("url") == facts["dashboard_source_url"]),
        None,
    )
    authoritative_record = next(
        (item for item in records
         if isinstance(item, dict) and item.get("url") == facts["authoritative_source_url"]),
        None,
    )
    if (
        not dashboard_record
        or dashboard_record.get("source_type") != facts["dashboard_source_type"]
        or dashboard_record.get("published_at") != facts["published_at"]
        or not authoritative_record
        or authoritative_record.get("source_type") != facts["authoritative_source_type"]
        or authoritative_record.get("published_at") != facts["published_at"]
        or authoritative_record.get("access_mode") != "manual_browser_verified"
    ):
        return False

    if alternative is not None:
        return (
            alternative.get("url") == facts["authoritative_source_url"]
            and alternative.get("source_type") == facts["authoritative_source_type"]
            and alternative.get("published_at") == facts["published_at"]
            and alternative.get("access_mode") == "manual_browser_verified"
        )
    return (
        source.get("url") == facts["dashboard_source_url"]
        and source.get("source_type") == facts["dashboard_source_type"]
        and source.get("published_at") == facts["published_at"]
        and source.get("access_mode") in MANUAL_ACCESS_MODES
    )


def normalize_identity_text(value):
    return " ".join(re.findall(r"[a-z0-9가-힣]+", str(value or "").casefold()))


def fallback_identity_matches(source, primary_url, alternative, result):
    """Require an institution-specific identity signal in host or extracted text."""
    alternative_url = alternative.get("url", "")
    alternative_host = (urlparse(alternative_url).hostname or "").casefold()
    sample = normalize_identity_text(result.get("_content_sample", ""))
    sample_tokens = set(sample.split())
    identity_values = [
        source.get("institution", ""),
        *source.get("identity_terms", []),
    ]

    # A brand-bearing issuer host can identify a same-entity page without
    # repeating the brand in every navigation fragment. Generic shared hosts
    # (SEC, ALIO, DART, industry portals) never receive this shortcut.
    if alternative_host and not is_shared_disclosure_host(alternative_host):
        host_parts = re.split(r"[.\\-]", alternative_host)
        legal_suffixes = {
            "inc", "corp", "co", "ltd", "limited", "mgmt",
            "management", "capital", "group", "partners", "holdings",
        }
        for value in identity_values:
            alias_tokens = [
                token for token in re.findall(r"[a-z0-9]+", str(value).casefold())
                if len(token) >= 3 and token not in IDENTITY_STOPWORDS
            ]
            if len(alias_tokens) == 1:
                alias = alias_tokens[0]
                for part in host_parts:
                    if part == alias:
                        return True
                    if part.startswith(alias) and part[len(alias):] in legal_suffixes:
                        return True
            elif alias_tokens and all(token in host_parts for token in alias_tokens):
                return True

    # Prefer a complete legal/brand alias. For longer names, require at least
    # two distinctive tokens; a single generic word such as "investment" or
    # "management" is never sufficient identity evidence.
    for value in identity_values:
        phrase = normalize_identity_text(value)
        if phrase and f" {phrase} " in f" {sample} ":
            return True
        tokens = {
            token for token in re.findall(r"[a-z0-9가-힣]+", str(value).casefold())
            if len(token) >= 3 and token not in IDENTITY_STOPWORDS
        }
        if len(tokens) >= 2 and len(tokens & sample_tokens) >= 2:
            return True
    return False


def apply_registered_fallbacks(sources, registry=None):
    """Attach official alternatives to every institution association for a URL."""
    if registry is None:
        registry = read_json(FALLBACK_REGISTRY_FILE, {})
    if not isinstance(registry, dict):
        raise RuntimeError("Official fallback registry must be a JSON object")

    metadata_fields = (
        "source_role", "source_type", "access_mode", "published_at",
        "verified_at", "verification_note", "manual_verification_note",
        "identity_terms",
    )
    for source in sources:
        associations = source.get("associations") or [source]
        alternatives = source.setdefault("alternative_sources", [])

        for alternative in alternatives:
            if not isinstance(alternative, dict):
                continue
            institution = alternative.get("for_institution") or source.get("institution")
            entry = registry.get(institution, {})
            registered = next(
                (
                    item for item in entry.get("sources", [])
                    if isinstance(item, dict)
                    and item.get("url") == alternative.get("url")
                ),
                {},
            ) if isinstance(entry, dict) else {}
            for key in metadata_fields:
                if registered.get(key) is not None:
                    alternative[key] = registered[key]

        seen = {
            (
                item.get("url"),
                item.get("for_institution") or source.get("institution"),
            )
            for item in alternatives
            if isinstance(item, dict) and item.get("url")
        }
        for association in associations:
            institution = association.get("institution", source.get("institution"))
            category = association.get("category", source.get("category"))
            entry = registry.get(institution, {})
            if not isinstance(entry, dict):
                continue
            identity_terms = list(association.get("identity_terms", []))
            for term in entry.get("identity_terms", []):
                if isinstance(term, str) and term.strip() and term not in identity_terms:
                    identity_terms.append(term.strip())
            association["identity_terms"] = identity_terms

            for item in entry.get("sources", []):
                if not isinstance(item, dict):
                    continue
                alternative = dict(item)
                url = alternative.get("url")
                if not valid_http_url(url) or url == source.get("url"):
                    continue
                alternative.setdefault("source_field", "Registered official alternative")
                alternative["for_institution"] = institution
                alternative["for_category"] = category
                alternative["for_identity_terms"] = identity_terms
                alternative["for_source_role"] = association.get("source_role", "other")
                alternative["for_source_field"] = association.get("source_field")
                if is_secondary_news_url(url):
                    alternative["source_role"] = "secondary_news"
                    alternative.setdefault("source_type", "secondary_news_syndication")
                else:
                    alternative.setdefault("source_role", "official_source")
                key = (url, institution)
                if key in seen:
                    continue
                alternatives.append(alternative)
                seen.add(key)

        if associations:
            source["identity_terms"] = list(associations[0].get("identity_terms", []))
            source["association_count"] = len(associations)
    return sources


def collect_sources(data, registry=None):
    if registry is None:
        registry = read_json(FALLBACK_REGISTRY_FILE, {})
    sources = []
    source_by_url = {}
    groups = [
        ("GP", data.get("gps", []), GP_NAME_FIELDS, GP_URL_FIELDS),
        ("LP", data.get("lps", []), LP_NAME_FIELDS, LP_URL_FIELDS),
    ]
    metadata_fields = (
        "source_type", "access_mode", "verified_at", "published_at",
        "verification_note", "manual_verification_note",
    )
    for category, records, name_fields, url_fields in groups:
        for record in records:
            if not isinstance(record, dict):
                continue
            name = next(
                (str(record.get(field)).strip() for field in name_fields
                 if record.get(field)),
                "Unnamed institution"
            )
            identity_terms = [
                str(value).strip()
                for field, value in record.items()
                if field.upper().endswith("(KR)")
                and "NAME" in field.upper()
                and isinstance(value, str)
                and value.strip()
            ]
            available = []
            for field in url_fields:
                url = record.get(field)
                if valid_http_url(url):
                    url = url.strip()
                    if not any(item["url"] == url for item in available):
                        role, priority = source_role(
                            field, url=url, institution=name, registry=registry
                        )
                        available.append({
                            "field": field,
                            "url": url,
                            "source_role": role,
                            "review_priority": priority,
                        })

            primary_available = [
                item for item in available
                if item["source_role"] != "secondary_news"
            ]
            field_order = {field: position for position, field in enumerate(url_fields)}
            primary_available.sort(
                key=lambda item: (
                    -FALLBACK_ROLE_RANK.get(item["source_role"], 0),
                    field_order.get(item["field"], len(url_fields)),
                )
            )
            registry_entry = registry.get(name, {})
            registry_sources = (
                registry_entry.get("sources", [])
                if isinstance(registry_entry, dict) else []
            )

            for item in primary_available[:2]:
                registered = next(
                    (
                        entry for entry in registry_sources
                        if isinstance(entry, dict) and entry.get("url") == item["url"]
                    ),
                    {},
                )
                association = {
                    "category": category,
                    "institution": name,
                    "identity_terms": list(identity_terms),
                    "source_field": item["field"],
                    "url": item["url"],
                    "source_role": item["source_role"],
                    "review_priority": item["review_priority"],
                }
                for key in metadata_fields:
                    if registered.get(key) is not None:
                        association[key] = registered[key]

                association_alternatives = []
                for other in available:
                    if other["url"] == item["url"]:
                        continue
                    alternative = {
                        "source_field": other["field"],
                        "url": other["url"],
                        "source_role": other["source_role"],
                        "review_priority": other["review_priority"],
                        "for_institution": name,
                        "for_category": category,
                        "for_identity_terms": list(identity_terms),
                        "for_source_role": item["source_role"],
                        "for_source_field": item["field"],
                    }
                    registered_alternative = next(
                        (
                            entry for entry in registry_sources
                            if isinstance(entry, dict)
                            and entry.get("url") == other["url"]
                        ),
                        {},
                    )
                    for key in metadata_fields:
                        if registered_alternative.get(key) is not None:
                            alternative[key] = registered_alternative[key]
                    association_alternatives.append(alternative)

                existing = source_by_url.get(item["url"])
                if existing is not None:
                    associations = existing.setdefault("associations", [])
                    if not any(
                        current.get("category") == category
                        and current.get("institution") == name
                        for current in associations
                    ):
                        associations.append(association)
                    alt_keys = {
                        (
                            alt.get("url"),
                            alt.get("for_institution") or existing.get("institution"),
                        )
                        for alt in existing.get("alternative_sources", [])
                        if isinstance(alt, dict)
                    }
                    for alternative in association_alternatives:
                        key = (alternative["url"], name)
                        if key not in alt_keys:
                            existing.setdefault("alternative_sources", []).append(alternative)
                            alt_keys.add(key)
                    existing["association_count"] = len(associations)
                    continue

                source_record = dict(association)
                source_record["associations"] = [association]
                source_record["association_count"] = 1
                source_record["alternative_sources"] = association_alternatives
                source_by_url[item["url"]] = source_record
                sources.append(source_record)
    return sources


def is_html_response(content_type, body):
    ctype = (content_type or "").lower()
    sample = body[:2048].lstrip().lower()

    return (
        "text/html" in ctype
        or "application/xhtml+xml" in ctype
        or sample.startswith((b"<!doctype html", b"<html"))
        or b"<html" in sample
    )


def detect_charset(content_type, body):
    message = Message()
    message["content-type"] = content_type or ""

    charset = message.get_param("charset", header="content-type")
    if charset:
        return charset.strip().strip("\"'")

    sample = body[:8192].decode("ascii", errors="ignore")
    patterns = [
        r'<meta[^>]+charset\s*=\s*["\']?\s*([a-zA-Z0-9._-]+)',
        r'<meta[^>]+content\s*=\s*["\'][^"\']*charset=([a-zA-Z0-9._-]+)'
    ]

    for pattern in patterns:
        found = re.search(pattern, sample, flags=re.IGNORECASE)
        if found:
            return found.group(1)

    return "utf-8"


def decode_html(body, content_type):
    charset = detect_charset(content_type, body)

    try:
        return body.decode(charset, errors="replace"), charset
    except LookupError:
        return body.decode("utf-8", errors="replace"), "utf-8-fallback"


def discover_pdf_links(body, content_type, base_url):
    """Return a small, same-host list of likely official report PDFs."""
    decoded, _ = decode_html(body, content_type)
    parser = DocumentLinkExtractor()
    try:
        parser.feed(decoded)
        parser.close()
    except Exception:
        return []

    base = urlparse(base_url)
    keywords = (
        "annual", "quarter", "financial", "earnings", "result",
        "report", "disclosure", "공시", "경영", "분기", "사업보고서",
        "실적", "재무", "정기", "연차"
    )
    ranked = []
    seen = set()
    for href, label in parser.links:
        absolute = urljoin(base_url, href)
        parsed = urlparse(absolute)
        if parsed.scheme not in ("http", "https"):
            continue
        if (parsed.hostname or "").lower() != (base.hostname or "").lower():
            continue
        path = parsed.path.lower()
        if not path.endswith(".pdf"):
            continue
        if absolute in seen:
            continue
        seen.add(absolute)
        text = (label + " " + path).lower()
        # Reward each relevant term so specific annual/financial reports
        # outrank generic attachments when only a few PDFs can be fetched.
        score = 2
        score += sum(1 for word in keywords if word in text)
        ranked.append((score, absolute))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [url for _, url in ranked[:MAX_LINKED_PDFS]]


def extract_html_text(body, content_type):
    decoded, charset = decode_html(body, content_type)
    parser = TextExtractor()

    try:
        parser.feed(decoded)
        parser.close()
    except Exception as exc:
        raise RuntimeError(f"HTML parsing failed: {exc}") from exc

    text = parser.text()

    if not text:
        metadata = [
            value
            for key, value in parser.meta
            if key in {
                "description",
                "og:description",
                "og:title",
                "twitter:description",
                "twitter:title"
            }
        ]
        title = " ".join(parser.title_parts)
        fallback = " ".join(([title] if title else []) + metadata)
        text = " ".join(fallback.split())

    if not text:
        raise RuntimeError(
            "HTML extraction returned no visible text or useful metadata. "
            "Page may require browser rendering."
        )

    return text.encode("utf-8"), charset


def get_retry_after_seconds(http_error):
    value = (
        http_error.headers.get("Retry-After")
        if http_error.headers else None
    )
    if not value:
        return None

    try:
        return max(
            0,
            float(value)
        )
    except (TypeError, ValueError):
        pass

    try:
        dt = parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)

        seconds = (dt - datetime.now(timezone.utc)).total_seconds()
        return max(0, seconds)
    except Exception:
        return None


def is_retryable_network_error(exc):
    # A total-deadline timeout is already the bounded retry decision. Do not
    # start another worker against an endpoint that exceeded its hard limit.
    reason = getattr(exc, "reason", None)
    if isinstance(exc, TimeoutError) or isinstance(reason, TimeoutError):
        return False

    # Certificate validation and hostname errors are deterministic for an
    # endpoint. Retrying cannot repair the remote certificate or configured
    # hostname, and only delays the full source scan.
    if isinstance(exc, ssl.SSLError):
        message = str(exc).lower()
        if any(marker in message for marker in (
            "certificate verify failed",
            "hostname mismatch",
            "certificate is not valid",
            "doesn't match",
            "does not match",
        )):
            return False
        return True

    if isinstance(exc, URLError):
        return is_retryable_network_error(exc.reason)

    if isinstance(exc, (TimeoutError, socket.timeout, ConnectionError)):
        return True

    return False


def retry_delay(attempt):
    return min(
        RETRY_BASE_SECONDS * (2 ** attempt),
        MAX_INLINE_RETRY_AFTER_SECONDS
    )


class ExtractionTimeoutError(RuntimeError):
    """Raised when the complete source fetch and fingerprint exceeds its budget."""


_TOTAL_DEADLINE_STACK = []


def _total_deadline_signal_handler(signum, frame):
    if not _TOTAL_DEADLINE_STACK:
        raise TimeoutError("Source operation exceeded its wall-clock deadline")
    exception_type, label, deadline, budget = _TOTAL_DEADLINE_STACK[-1]
    raise exception_type(
        f"{label} exceeded {budget:.1f}s total deadline"
    )


def run_with_total_timeout(
    callback,
    timeout_seconds,
    timeout_exception=TimeoutError,
    timeout_label="Source request",
):
    """Enforce a wall-clock deadline, interrupting CPU-bound parsing as well.

    On the scanner's main thread, SIGALRM interrupts DNS/socket waits and
    Python HTML/PDF parsing. Nested request deadlines preserve the outer
    per-source deadline. A daemon-thread fallback is retained for platforms
    without setitimer or callers outside the main thread.
    """
    if (
        threading.current_thread() is threading.main_thread()
        and hasattr(signal, "setitimer")
        and hasattr(signal, "ITIMER_REAL")
    ):
        started = time.monotonic()
        deadline = started + timeout_seconds
        effective_exception = timeout_exception
        effective_label = timeout_label
        effective_budget = timeout_seconds
        if _TOTAL_DEADLINE_STACK:
            parent = _TOTAL_DEADLINE_STACK[-1]
            if parent[2] <= deadline:
                deadline = parent[2]
                effective_exception = parent[0]
                effective_label = parent[1]
                effective_budget = parent[3]
        previous_handler = signal.getsignal(signal.SIGALRM)
        previous_timer = signal.getitimer(signal.ITIMER_REAL)
        _TOTAL_DEADLINE_STACK.append(
            (effective_exception, effective_label, deadline, effective_budget)
        )
        signal.signal(signal.SIGALRM, _total_deadline_signal_handler)
        signal.setitimer(
            signal.ITIMER_REAL,
            max(0.000001, deadline - time.monotonic()),
        )
        try:
            return callback()
        finally:
            _TOTAL_DEADLINE_STACK.pop()
            if _TOTAL_DEADLINE_STACK:
                signal.signal(signal.SIGALRM, _total_deadline_signal_handler)
                signal.setitimer(
                    signal.ITIMER_REAL,
                    max(0.000001, _TOTAL_DEADLINE_STACK[-1][2] - time.monotonic()),
                )
            else:
                elapsed = time.monotonic() - started
                remaining = max(0.0, previous_timer[0] - elapsed)
                signal.setitimer(
                    signal.ITIMER_REAL, remaining, previous_timer[1]
                )
                signal.signal(signal.SIGALRM, previous_handler)

    result_queue = queue.Queue(maxsize=1)

    def invoke():
        try:
            result_queue.put((True, callback()))
        except BaseException as exc:
            result_queue.put((False, exc))

    worker = threading.Thread(target=invoke, daemon=True)
    worker.start()
    worker.join(timeout_seconds)
    if worker.is_alive():
        raise timeout_exception(
            f"{timeout_label} exceeded {timeout_seconds:.1f}s total deadline"
        )
    succeeded, value = result_queue.get_nowait()
    if succeeded:
        return value
    raise value


def fetch_response(url):
    last_error = None

    for attempt in range(MAX_RETRIES + 1):
        request = Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": (
                    "text/html,application/xhtml+xml,"
                    "application/pdf,*/*;q=0.8"
                ),
                "Accept-Language": "en-US,en;q=0.9,ko;q=0.8",
                "Accept-Encoding": "gzip",
                "Connection": "close"
            },
            method="GET"
        )

        def request_once():
            with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
                status = response.status
                content_type = response.headers.get("Content-Type", "")
                final_url = response.geturl()
                headers = dict(response.headers.items())
                is_pdf = (
                    "pdf" in (content_type or "").lower()
                    or urlparse(final_url).path.lower().endswith(".pdf")
                    or urlparse(url).path.lower().endswith(".pdf")
                )
                body_limit = MAX_PDF_BYTES if is_pdf else MAX_BYTES
                body = response.read(body_limit + 1)

            if len(body) > body_limit:
                raise RuntimeError("Source response exceeds size limit")

            if headers.get("Content-Encoding", "").lower() == "gzip":
                body = gzip.decompress(body)
                if len(body) > body_limit:
                    raise RuntimeError(
                        "Decompressed source response exceeds size limit"
                    )

            if not body:
                raise RuntimeError("Source response body is empty")

            return {
                "status": status,
                "content_type": content_type,
                "final_url": final_url,
                "body": body,
                "headers": headers,
                "attempts": attempt + 1
            }

        try:
            return run_with_total_timeout(
                request_once, MAX_TOTAL_REQUEST_SECONDS
            )

        except HTTPError as exc:
            last_error = exc
            if 300 <= exc.code < 400:
                details = redirect_error_details(exc)
                print(
                    "  REDIRECT DIAGNOSTIC: "
                    f"from={details.get('redirect_from_url')}; "
                    f"location={details.get('redirect_location') or '<missing>'}"
                )

            # 403/404 and other non-transient responses are never retried.
            # 429 gets one server-directed retry; other transient 5xx/408 responses
            # get at most two retries with bounded backoff.
            retry_limit = 1 if exc.code == 429 else MAX_RETRIES
            if exc.code not in RETRYABLE_HTTP_CODES or attempt >= retry_limit:
                raise

            wait = get_retry_after_seconds(exc)
            if wait is not None and wait > MAX_INLINE_RETRY_AFTER_SECONDS:
                print(
                    f"  DEFER: HTTP {exc.code}, server requested "
                    f"{wait:.0f}s via Retry-After; retry on a later scan"
                )
                raise
            if wait is None:
                wait = min(retry_delay(attempt), 15)

            print(
                f"  RETRY: HTTP {exc.code}, "
                f"attempt {attempt + 1}/{retry_limit + 1}, "
                f"waiting {wait:.1f}s"
            )

            try:
                exc.close()
            except Exception:
                pass

            time.sleep(wait)

        except (URLError, TimeoutError, OSError) as exc:
            last_error = exc

            # Network failures/timeouts are expensive across 151+ URLs.
            # Retry transient failures once, but a hard deadline moves directly
            # to the registered alternative instead of spawning another worker.
            if (
                not is_retryable_network_error(exc)
                or attempt >= 1
            ):
                raise

            wait = min(retry_delay(attempt), 3)
            print(
                f"  RETRY: Network error, "
                f"attempt {attempt + 1}/2, "
                f"waiting {wait:.1f}s"
            )
            time.sleep(wait)

    raise last_error or RuntimeError(
        "Source request failed without a response"
    )


def extract_pdf_text(body):
    """Extract searchable text from official PDF reports when possible."""
    if PdfReader is None:
        raise RuntimeError("PDF text extraction unavailable: install pypdf")
    try:
        reader = PdfReader(io.BytesIO(body), strict=False)
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:
                raise RuntimeError("PDF is encrypted and cannot be read") from exc
        pages = []
        for page in reader.pages[:MAX_PDF_PAGES]:
            pages.append(page.extract_text() or "")
        text = " ".join(" ".join(pages).split())
        if not text:
            raise RuntimeError("PDF contains no extractable text; OCR is required")
        return text.encode("utf-8")
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"PDF parsing failed: {exc}") from exc


def fetch_fingerprint(url):
    response = fetch_response(url)
    body = response["body"]
    content_type = response["content_type"]
    charset = None

    is_pdf = (
        "application/pdf" in (content_type or "").lower()
        or body[:5] == b"%PDF-"
        or urlparse(response["final_url"]).path.lower().endswith(".pdf")
    )
    if is_pdf:
        normalized = extract_pdf_text(body)
        extraction_status = "pdf_text_extracted"
        fingerprint_basis = "normalized_pdf_text"
    elif is_html_response(content_type, body):
        linked_documents = []
        document_parts = []
        try:
            normalized, charset = extract_html_text(body, content_type)
        except RuntimeError:
            normalized, charset = b"", None
        for document_url in discover_pdf_links(
            body, content_type, response["final_url"]
        ):
            try:
                document_response = fetch_response(document_url)
                document_body = document_response["body"]
                document_is_pdf = (
                    "application/pdf" in
                    (document_response["content_type"] or "").lower()
                    or document_body[:5] == b"%PDF-"
                    or urlparse(document_response["final_url"]).path.lower().endswith(".pdf")
                )
                if not document_is_pdf:
                    continue
                document_text = extract_pdf_text(document_body)
                document_parts.append(
                    (document_url + " " + document_text.decode("utf-8"))
                )
                linked_documents.append({
                    "url": document_url,
                    "final_url": document_response["final_url"],
                    "status": "pdf_text_extracted",
                    "bytes": len(document_body)
                })
            except Exception as document_exc:
                linked_documents.append({
                    "url": document_url,
                    "status": "failed",
                    "error_type": classify_error(document_exc),
                    "error": str(document_exc)[:300]
                })
        if document_parts:
            normalized += b" " + " ".join(document_parts).encode("utf-8")
        elif not normalized:
            raise RuntimeError(
                "HTML page had no extractable text and no usable linked PDF; "
                "direct document URL or browser rendering is required"
            )
        extraction_status = (
            "html_and_linked_pdf_text_extracted"
            if document_parts else "success"
        )
        fingerprint_basis = (
            "normalized_html_plus_linked_pdf_text"
            if document_parts else "normalized_html_text_or_metadata"
        )
    else:
        linked_documents = [];
        normalized = body
        extraction_status = "raw_binary"
        fingerprint_basis = "raw_response_body"

    if not normalized:
        raise RuntimeError(
            "HTML page had no extractable text and no usable linked PDF "
            "was found; browser rendering or a direct document URL is required"
        )

    if "linked_documents" in locals():
        found_docs = [
            item for item in linked_documents
            if item.get("status") == "pdf_text_extracted"
        ]
        failed_docs = [
            item for item in linked_documents
            if item.get("status") != "pdf_text_extracted"
        ]
        if found_docs:
            print(
                f"  LINKED PDF TEXT EXTRACTED: {len(found_docs)} "
                f"(failed: {len(failed_docs)})"
            )
        elif linked_documents:
            print(
                f"  LINKED PDF DISCOVERY: {len(linked_documents)} found, "
                "but none yielded extractable text"
            )
        else:
            print("  LINKED PDF DISCOVERY: no same-host PDF links found")

    digest = hashlib.sha256(normalized).hexdigest()

    if digest == EMPTY_SHA256:
        raise RuntimeError(
            "Empty-content SHA-256 is not a valid baseline"
        )

    return {
        "sha256": digest,
        "status": response["status"],
        "content_type": content_type,
        "final_url": response["final_url"],
        "bytes": len(body),
        "document_type": "pdf" if is_pdf else "html" if is_html_response(content_type, body) else "binary",
        "attempts": response["attempts"],
        "extraction_status": extraction_status,
        "fingerprint_basis": fingerprint_basis,
        "charset": charset,
        "linked_documents": linked_documents if "linked_documents" in locals() else [],
        # Kept only in memory for fallback identity checks; callers remove it
        # before persisting monitoring JSON.
        "_content_sample": normalized[:10000].decode("utf-8", errors="ignore"),
        "last_checked_at": utc_now(),
        "last_error": None
    }


def make_candidate_id(category, institution, url, digest):
    raw = "|".join([category, institution, url, digest])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def validate_manifest(value):
    if not isinstance(value, dict) or not isinstance(
        value.get("sources"), dict
    ):
        raise RuntimeError(
            "Checksum manifest must contain a sources object"
        )

    value.setdefault("schema_version", 1)
    value.setdefault("updated_at", None)
    return value


def validate_queue(value):
    if not isinstance(value, dict) or not isinstance(
        value.get("items"), list
    ):
        raise RuntimeError(
            "Review queue must contain an items list"
        )

    value.setdefault("schema_version", 1)
    value.setdefault("updated_at", None)
    return value


def classify_error(exc):
    if isinstance(exc, ExtractionTimeoutError):
        return "source_fingerprint_deadline"

    if isinstance(exc, HTTPError):
        code = exc.code

        if code == 403:
            return "http_403_forbidden"
        if code == 404:
            return "http_404_not_found"
        if code == 429:
            return "http_429_rate_limited"
        if code in RETRYABLE_HTTP_CODES:
            return f"http_{code}_temporary"
        if 300 <= code < 400:
            return f"http_{code}_redirect"
        if 400 <= code < 500:
            return f"http_{code}_client_error"
        if 500 <= code < 600:
            return f"http_{code}_server_error"

        return f"http_{code}"

    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "network_timeout"

    if isinstance(exc, ssl.SSLError):
        return "ssl_error"

    if isinstance(exc, URLError):
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            return "network_timeout"
        if isinstance(exc.reason, ssl.SSLError):
            return "ssl_error"
        return "network_url_error"

    message = str(exc).lower()

    # Separate content extraction failures from network/access failures.
    if (
        "html page had no extractable text" in message
        or "extraction returned no visible text" in message
        or "no visible text or useful metadata" in message
        or "browser rendering is required" in message
    ):
        return "html_extraction_empty"
    if "html parsing failed" in message:
        return "html_parsing_error"
    if "pdf contains no extractable text" in message or "pdf parsing failed" in message:
        return "pdf_extraction_error"
    if "pdf is encrypted" in message:
        return "pdf_encrypted"
    if "pdf text extraction unavailable" in message:
        return "pdf_dependency_missing"
    if "exceeds size limit" in message:
        return "response_too_large"
    if "body is empty" in message:
        return "empty_response"

    return "other_error"


def redirect_error_details(exc):
    """Capture the server's redirect target when urllib cannot follow it."""
    if not isinstance(exc, HTTPError) or not 300 <= exc.code < 400:
        return {}
    headers = getattr(exc, "headers", None)
    location = headers.get("Location") if headers else None
    return {
        "redirect_from_url": exc.geturl(),
        "redirect_location": location,
    }


def update_error_record(checksum_map, url, previous, source, exc):
    error_type = classify_error(exc)

    error_group = (
        "page_extraction" if error_type.startswith("html_")
        else "access" if error_type.startswith(("http_", "network_", "ssl_"))
        else "other"
    )
    record = {
        **previous,
        "category": source["category"],
        "institution": source["institution"],
        "source_field": source["source_field"],
        "source_role": source.get("source_role", "other"),
        "review_priority": source.get("review_priority", "medium"),
        "associations": [
            {
                "category": association.get("category"),
                "institution": association.get("institution"),
                "source_field": association.get("source_field"),
                "source_role": association.get("source_role"),
            }
            for association in (source.get("associations") or [source])
        ],
        "alternative_sources": source.get("alternative_sources", []),
        "error_group": error_group,
        "last_checked_at": utc_now(),
        "last_error": str(exc),
        "last_error_type": error_type,
        **redirect_error_details(exc),
    }

    if previous.get("sha256") == EMPTY_SHA256:
        record["sha256"] = None
        record["extraction_status"] = "invalid_empty_hash"

    checksum_map[url] = record
    return error_type


def main():
    now = utc_now()

    print("Loading GP/LP dashboard records...")
    data = load_dashboard_data()
    fallback_registry = read_json(FALLBACK_REGISTRY_FILE, {})
    sources = apply_registered_fallbacks(
        collect_sources(data, fallback_registry),
        fallback_registry,
    )

    print(
        f"GP: {len(data.get('gps', []))}, "
        f"LP: {len(data.get('lps', []))}, "
        f"source URLs: {len(sources)}"
    )

    checksums = validate_manifest(
        read_json(CHECKSUM_FILE, empty_checksums())
    )
    queue = validate_queue(
        read_json(QUEUE_FILE, empty_queue())
    )

    checksum_map = checksums["sources"]
    queue_items = queue["items"]

    known_ids = {
        item.get("candidate_id")
        for item in queue_items
        if isinstance(item, dict)
    }

    queue_changed = False
    source_lookup = {(x["category"], x["institution"], x["url"]): x for x in sources}
    for item in queue_items:
        if not isinstance(item, dict) or item.get("status") != "pending_review":
            continue
        before = json.dumps(item, sort_keys=True, ensure_ascii=False)
        item["review_bucket"] = (
            "recheck_confirmed"
            if item.get("review_confidence") == "stable_across_two_successful_checks"
            else "awaiting_recheck"
        )
        role, priority = source_role(item.get("source_field", ""))
        item.setdefault("source_role", role)
        item.setdefault("review_priority", priority)
        match = source_lookup.get((item.get("category"), item.get("institution"),
                                   item.get("source_url")))
        if match:
            item.setdefault("alternative_sources", match.get("alternative_sources", []))
        if json.dumps(item, sort_keys=True, ensure_ascii=False) != before:
            queue_changed = True

    manifest_changed = False

    success = 0
    errors = 0
    baselines = 0
    unchanged = 0
    candidates = 0
    retry_success = 0
    fallback_attempts = 0
    fallback_reachable = 0
    fallback_failures = 0
    manual_access_sources_skipped = 0
    manual_source_content_verified = 0
    manual_fact_validation_pending = 0
    manual_content_pending = 0
    manual_verified_dashboard_institutions = set()

    http_errors = 0
    network_errors = 0
    extraction_errors = 0
    error_counts = {}
    # Shared fallback URLs must be requested only once per run. Several
    # monitored rows for one institution can point to the same homepage/IR
    # fallback; repeating a blocked or rate-limited URL only amplifies errors.
    source_results = {}
    monitored_source_urls = {item["url"] for item in sources}

    for index, source in enumerate(sources, 1):
        url = source["url"]

        print(
            f"[{index}/{len(sources)}] "
            f"{source['category']}: {source['institution']}"
        )

        previous = checksum_map.get(url, {})
        if not isinstance(previous, dict):
            previous = {}

        associations = source.get("associations") or [source]
        manual_associations = [
            association for association in associations
            if association.get("access_mode") in MANUAL_ACCESS_MODES
        ]
        if manual_associations and len(manual_associations) == len(associations):
            manual_access_sources_skipped += 1
            association_statuses = []
            for association in manual_associations:
                context = {**source, **association}
                manual_verified = manual_verified_facts_match(
                    context, registry=fallback_registry
                )
                manual_status = manual_source_status(
                    association.get("access_mode"), manual_verified
                )
                association_statuses.append({
                    "category": association.get("category"),
                    "institution": association.get("institution"),
                    "source_field": association.get("source_field"),
                    "access_mode": association.get("access_mode"),
                    "status": manual_status,
                    "verified_at": association.get("verified_at"),
                })
                if manual_verified:
                    manual_verified_dashboard_institutions.add(
                        association["institution"]
                    )
                elif association.get("access_mode") == "manual_browser_verified":
                    manual_source_content_verified += 1
                    manual_fact_validation_pending += 1
                else:
                    manual_content_pending += 1
            checksum_map[url] = {
                **previous,
                "category": source["category"],
                "institution": source["institution"],
                "associations": association_statuses,
                "source_field": source["source_field"],
                "source_role": source.get("source_role", "other"),
                "manual_access_status": (
                    association_statuses[0]["status"]
                    if len(association_statuses) == 1
                    else "multiple_manual_association_statuses"
                ),
                "last_checked_at": now,
            }
            manifest_changed = True
            print(
                f"  MANUAL ACCESS SKIPPED: {url}; "
                f"associations={len(association_statuses)}"
            )
            time.sleep(REQUEST_DELAY)
            continue

        try:
            cached_source = source_results.get(url)
            if cached_source and cached_source.get("ok"):
                result = cached_source["result"]
                print("  REUSED: source response already fetched as a fallback")
            elif cached_source:
                raise cached_source["error"]
            else:
                result = run_with_total_timeout(
                    lambda: fetch_fingerprint(url),
                    MAX_TOTAL_SOURCE_SECONDS,
                    timeout_exception=ExtractionTimeoutError,
                    timeout_label="Source fingerprint",
                )
                source_results[url] = {"ok": True, "result": result}
            success += 1

            if result["attempts"] > 1:
                retry_success += 1

            old_hash = previous.get("sha256")
            new_hash = result["sha256"]
            valid_old = is_valid_digest(old_hash)

            current = {
                **result,
                "category": source["category"],
                "institution": source["institution"],
                "associations": [
                    {
                        "category": association.get("category"),
                        "institution": association.get("institution"),
                        "source_field": association.get("source_field"),
                        "source_role": association.get("source_role"),
                    }
                    for association in (source.get("associations") or [source])
                ],
                "source_field": source["source_field"]
            }
            current.pop("_content_sample", None)

            if not valid_old:
                checksum_map[url] = current
                manifest_changed = True
                baselines += 1

                if not old_hash:
                    print("  Initial valid baseline recorded")
                else:
                    print("  Invalid prior hash replaced by valid baseline")

            elif old_hash != new_hash:
                checksum_map[url] = current
                manifest_changed = True

                candidate_id = make_candidate_id(
                    source["category"],
                    source["institution"],
                    url,
                    new_hash
                )

                if candidate_id not in known_ids:
                    queue_items.append({
                        "candidate_id": candidate_id,
                        "status": "pending_review",
                        "detected_at": now,
                        "stability_check_count": 1,
                        "stability_confirmed_at": None,
                        "review_confidence": "awaiting_second_successful_check",
                        "category": source["category"],
                        "institution": source["institution"],
                        "source_field": source["source_field"],
                        "source_role": source.get("source_role", "other"),
                        "review_priority": source.get("review_priority", "medium"),
                        "review_bucket": "awaiting_recheck",
                        "alternative_sources": source.get("alternative_sources", []),
                        "source_url": url,
                        "final_url": result["final_url"],
                        "previous_sha256": old_hash,
                        "current_sha256": new_hash,
                        "content_type": result["content_type"],
                        "http_status": result["status"],
                        "extraction_status": result["extraction_status"],
                        "review_instructions": [
                            "Open the official source URL.",
                            "Confirm the publication date.",
                            "Identify the actual changed facts.",
                            "Verify the new value and its unit.",
                            "Update the master record only after approval."
                        ],
                        "approved_changes": [],
                        "reviewed_by": None,
                        "reviewed_at": None
                    })

                    known_ids.add(candidate_id)
                    candidates += 1
                    queue_changed = True
                    print(
                        "  VERIFIED CONTENT CHANGE: "
                        "review candidate added"
                    )
                else:
                    print("  Change already exists in review queue")

            else:
                unchanged += 1

                # 동일한 해시가 다음 실행에서도 확인된 후보만 안정 상태로 표시
                for candidate in queue_items:
                    if not isinstance(candidate, dict):
                        continue
                    if candidate.get("status") != "pending_review":
                        continue
                    if candidate.get("source_url") != url:
                        continue
                    if candidate.get("current_sha256") != new_hash:
                        continue
                    if candidate.get("stability_confirmed_at"):
                        continue

                    candidate["stability_check_count"] = max(
                        2, int(candidate.get("stability_check_count") or 1) + 1
                    )
                    candidate["stability_confirmed_at"] = now
                    candidate["review_confidence"] = (
                        "stable_across_two_successful_checks"
                    )
                    candidate["review_bucket"] = "recheck_confirmed"
                    queue_changed = True
                    print(
                        "  REVIEW CANDIDATE CONFIRMED: same content "
                        "observed in a later successful check"
                    )

                updated = clear_stale_error_metadata({
                    **previous,
                    **result,
                    "category": source["category"],
                    "institution": source["institution"],
                    "source_field": source["source_field"]
                })

                if updated != previous:
                    checksum_map[url] = updated
                    manifest_changed = True

                print("  No content change")

        except Exception as exc:
            source_results[url] = {"ok": False, "error": exc}
            error_type = classify_error(exc)
            update_error_record(checksum_map, url, previous, source, exc)
            manifest_changed = True
            fallback_ok = False
            fallback_errors = []
            fallback_success_url = None
            manual_alternatives = select_manual_fallback_alternatives(source)
            manual_verified_alternative = next(
                (
                    item for item in manual_alternatives
                    if manual_verified_facts_match(
                        source_context_for_alternative(source, item),
                        item,
                        fallback_registry,
                    )
                ),
                None,
            )
            manual_verified_context = next(
                (
                    {**source, **association}
                    for association in (source.get("associations") or [source])
                    if manual_verified_facts_match(
                        {**source, **association},
                        registry=fallback_registry,
                    )
                ),
                None,
            )
            manual_verified = bool(
                manual_verified_alternative or manual_verified_context
            )
            if manual_verified:
                verified_context = (
                    source_context_for_alternative(source, manual_verified_alternative)
                    if manual_verified_alternative else manual_verified_context
                )
                manual_verified_dashboard_institutions.add(
                    verified_context["institution"]
                )
            manual_content_verified_alternative = next(
                (
                    item for item in manual_alternatives
                    if item.get("access_mode") == "manual_browser_verified"
                ),
                None,
            )
            if manual_verified:
                pass
            elif manual_content_verified_alternative:
                manual_source_content_verified += 1
                manual_fact_validation_pending += 1
            elif manual_alternatives:
                manual_content_pending += 1

            # Automated alternatives are fetched once per run. Browser/manual
            # alternatives are recorded separately and never retried by urllib.
            alternatives = select_fallback_alternatives(source)
            for alternative in alternatives:
                alt_url = alternative.get("url")
                if alternative.get("access_mode"):
                    print(
                        "  ALTERNATIVE ACCESS PROVENANCE: "
                        f"{alternative.get('access_mode')}; "
                        f"verified_at={alternative.get('verified_at', 'not recorded')}; "
                        f"{alternative.get('manual_verification_note', alternative.get('verification_note', ''))}"
                    )
                alt_previous = checksum_map.get(alt_url, {})
                if not isinstance(alt_previous, dict):
                    alt_previous = {}
                try:
                    cached_alternative = source_results.get(alt_url)
                    if cached_alternative:
                        if not cached_alternative.get("ok"):
                            raise cached_alternative["error"]
                        alt_result = cached_alternative["result"]
                    else:
                        fallback_attempts += 1
                        alt_result = run_with_total_timeout(
                            lambda: fetch_fingerprint(alt_url),
                            MAX_TOTAL_SOURCE_SECONDS,
                            timeout_exception=ExtractionTimeoutError,
                            timeout_label="Alternative source fingerprint",
                        )
                        source_results[alt_url] = {
                            "ok": True, "result": alt_result
                        }

                    alternative_context = source_context_for_alternative(
                        source, alternative
                    )
                    if not fallback_identity_matches(
                        alternative_context, url, alternative, alt_result
                    ):
                        raise RuntimeError(
                            "fallback_identity_mismatch: extracted content "
                            "does not identify the monitored institution"
                        )

                    alt_current = clear_stale_error_metadata({
                        **alt_previous,
                        **alt_result,
                        "category": alternative_context["category"],
                        "institution": alternative_context["institution"],
                        "source_field": alternative.get("source_field", "alternative"),
                        "last_error": None,
                        "last_error_type": None
                    })
                    alt_current.update({
                        "fallback_for_url": url,
                        "fallback_status": "success"
                    })
                    alt_current.pop("_content_sample", None)
                    checksum_map[alt_url] = alt_current
                    manifest_changed = True

                    # Compare fallback content only with the prior fingerprint
                    # of that same alternative URL; never compare it with the
                    # failed primary page's hash.
                    alt_old_hash = alt_previous.get("sha256")
                    alt_new_hash = alt_result["sha256"]
                    if is_valid_digest(alt_old_hash) and alt_old_hash != alt_new_hash:
                        alt_candidate_id = make_candidate_id(
                            source["category"], source["institution"],
                            alt_url, alt_new_hash
                        )
                        if alt_candidate_id not in known_ids:
                            queue_items.append({
                                "candidate_id": alt_candidate_id,
                                "status": "pending_review",
                                "detected_at": now,
                                "stability_check_count": 1,
                                "stability_confirmed_at": None,
                                "review_confidence": "awaiting_second_successful_check",
                                "category": source["category"],
                                "institution": source["institution"],
                                "source_field": alternative.get("source_field", "alternative"),
                                "source_role": alternative.get("source_role", "other"),
                                "review_priority": "medium",
                                "review_bucket": "awaiting_recheck",
                                "source_url": alt_url,
                                "fallback_for_url": url,
                                "final_url": alt_result["final_url"],
                                "previous_sha256": alt_old_hash,
                                "current_sha256": alt_new_hash,
                                "content_type": alt_result["content_type"],
                                "http_status": alt_result["status"],
                                "extraction_status": alt_result["extraction_status"],
                                "alternative_sources": source.get("alternative_sources", []),
                                "review_instructions": [
                                    "Open the successful official alternative source URL.",
                                    "Confirm the publication date and source identity.",
                                    "Identify the actual changed facts.",
                                    "Verify the new value and its unit.",
                                    "Update the master record only after approval."
                                ],
                                "approved_changes": [],
                                "reviewed_by": None,
                                "reviewed_at": None
                            })
                            known_ids.add(alt_candidate_id)
                            candidates += 1
                            queue_changed = True
                            print("  FALLBACK CONTENT CHANGE: review candidate added")

                    fallback_ok = True
                    fallback_reachable += 1
                    fallback_success_url = alt_url
                    if alt_url not in monitored_source_urls:
                        success += 1
                    if alt_result["attempts"] > 1:
                        retry_success += 1
                    print(
                        f"  ALTERNATIVE SOURCE OK: {alt_url} "
                        f"(HTTP {alt_result['status']})"
                    )
                    break
                except Exception as alt_exc:
                    if alt_url not in source_results:
                        source_results[alt_url] = {
                            "ok": False, "error": alt_exc
                        }
                    alt_type = classify_error(alt_exc)
                    fallback_errors.append({
                        "url": alt_url,
                        "error_type": alt_type,
                        "error": str(alt_exc)
                    })
                    print(
                        f"  ALTERNATIVE SOURCE FAILED [{alt_type}]: "
                        f"{alt_url} - {alt_exc}"
                    )

            current_error = checksum_map.get(url, {})
            if isinstance(current_error, dict):
                current_error["fallback_attempted"] = bool(alternatives)
                current_error["manual_alternative_available"] = bool(manual_alternatives)
                current_error["manual_verified_data_available"] = manual_verified
                current_error["manual_content_verified"] = bool(
                    manual_content_verified_alternative
                )
                current_error["fallback_status"] = (
                    "reachable_pending_manual_verification" if fallback_ok
                    else "manual_verified_dashboard_data" if manual_verified
                    else "manual_source_content_verified_fact_review_pending"
                    if manual_content_verified_alternative
                    else "manual_content_not_verified" if manual_alternatives
                    else "all_alternatives_failed" if alternatives
                    else "no_alternatives_registered"
                )
                current_error["fallback_errors"] = fallback_errors
                current_error["fallback_success_url"] = (
                    fallback_success_url
                    or (
                        manual_verified_alternative.get("url")
                        if manual_verified_alternative
                        else source["url"] if manual_verified else None
                    )
                )
                checksum_map[url] = current_error
                manifest_changed = True

            if not fallback_ok:
                if not manual_verified and (alternatives or manual_alternatives):
                    fallback_failures += 1
                errors += 1
                error_counts[error_type] = error_counts.get(error_type, 0) + 1
                if error_type.startswith("http_"):
                    http_errors += 1
                elif error_type.startswith(("network_", "ssl_")):
                    network_errors += 1
                elif error_type.startswith("html_"):
                    extraction_errors += 1
                print(f"  SOURCE ERROR [{error_type}]: {exc}")
                access_mode = source.get("access_mode")
                if access_mode:
                    manual_note = (
                        source.get("manual_verification_note")
                        or source.get("verification_note")
                        or "No additional manual verification note recorded."
                    )
                    print(
                        "  SOURCE ACCESS PROVENANCE: "
                        f"{access_mode}; verified_at={source.get('verified_at', 'not recorded')}; "
                        f"{manual_note}"
                    )
                if manual_verified:
                    manual_url = (
                        manual_verified_alternative.get("url")
                        if manual_verified_alternative else source["url"]
                    )
                    print(
                        f"  MANUAL VERIFIED DATA AVAILABLE: "
                        f"{source['institution']} Q3 facts remain reflected "
                        f"in the dashboard via {manual_url}"
                    )
                elif manual_content_verified_alternative:
                    print(
                        f"  MANUAL SOURCE CONTENT VERIFIED: "
                        f"{manual_content_verified_alternative.get('url')}; "
                        "document facts are not yet validated for dashboard use"
                    )
            else:
                print(
                    f"  PRIMARY SOURCE FAILED [{error_type}], "
                    "but a registered alternative was verified"
                )

        time.sleep(REQUEST_DELAY)

    if manifest_changed:
        checksums["schema_version"] = 2
        checksums["updated_at"] = now
        write_json(CHECKSUM_FILE, checksums)

    if queue_changed or not QUEUE_FILE.exists():
        queue["updated_at"] = now
        write_json(QUEUE_FILE, queue)

    pending = sum(
        1
        for item in queue_items
        if (
            isinstance(item, dict)
            and item.get("status") == "pending_review"
        )
    )

    stable_candidates = sum(
        1
        for item in queue_items
        if (
            isinstance(item, dict)
            and item.get("status") == "pending_review"
            and item.get("review_confidence")
                == "stable_across_two_successful_checks"
        )
    )

    print("\n" + "=" * 55)
    print("WEEKLY GP-LP SOURCE REVIEW SUMMARY")
    print("=" * 55)
    print(f"Total sources: {len(sources)}")
    print(f"Successful checks: {success}")
    print(f"Successful after retry: {retry_success}")
    print(f"Fallback attempts: {fallback_attempts}")
    print(f"Fallback reachable (identity match; data not verified): {fallback_reachable}")
    print(f"Fallback unresolved: {fallback_failures}")
    print(
        "Manual access sources skipped from automated fetch: "
        f"{manual_access_sources_skipped}; browser-verified source records: "
        f"{manual_source_content_verified}; fact validation pending: "
        f"{manual_fact_validation_pending}; unverified manual URLs: "
        f"{manual_content_pending}; verified dashboard fact institutions: "
        f"{len(manual_verified_dashboard_institutions)}"
    )
    registered_urls = {
        item.get("url"): item
        for source in sources
        for item in [source, *source.get("alternative_sources", [])]
        if item.get("url")
    }
    print(
        "Manual official URL records: "
        f"{sum(1 for item in registered_urls.values() if item.get('access_mode') == 'manual_browser_verified')} browser-verified; "
        f"{sum(1 for item in registered_urls.values() if item.get('access_mode') == 'manual_official_url')} selected but content not verified; "
        f"{sum(1 for item in registered_urls.values() if item.get('access_mode') == 'browser_rendered_html')} browser-rendered HTML."
    )
    print("Fallback metrics applied to dashboard: 0 (monitor does not edit master DATA)")
    print(f"Unchanged sources: {unchanged}")
    print(f"New baselines: {baselines}")
    print(f"Errors: {errors}")
    print(f"HTTP errors: {http_errors}")
    print(f"Network errors: {network_errors}")
    print(f"HTML extraction errors: {extraction_errors}")
    print(f"New review candidates: {candidates}")
    awaiting = sum(1 for item in queue_items if isinstance(item, dict)
                   and item.get("status") == "pending_review"
                   and item.get("review_bucket") == "awaiting_recheck")
    confirmed = sum(1 for item in queue_items if isinstance(item, dict)
                    and item.get("status") == "pending_review"
                    and item.get("review_bucket") == "recheck_confirmed")
    priorities = {level: sum(1 for item in queue_items if isinstance(item, dict)
        and item.get("status") == "pending_review"
        and item.get("review_priority") == level) for level in ("high", "medium", "low")}
    failed_alternatives = sum(1 for item in checksum_map.values()
        if isinstance(item, dict) and item.get("last_error_type")
        and item.get("alternative_sources"))
    print(f"Pending candidates: {pending}")
    print(f"Awaiting second successful check: {awaiting}")
    print(f"Recheck confirmed (still needs human review): {confirmed}")
    print(f"Review priority high/medium/low: {priorities['high']}/{priorities['medium']}/{priorities['low']}")
    print(f"Failed sources with registered alternatives: {failed_alternatives}")
    print(
        "Candidates stable across two successful checks: "
        f"{stable_candidates}"
    )

    if error_counts:
        print("\nERROR BREAKDOWN")
        for error_type, count in sorted(error_counts.items()):
            print(f"{error_type}: {count}")

    print("=" * 55)

    if sources and success == 0:
        raise RuntimeError("All source checks failed")

    if errors:
        print(
            "WARNING: Some sources could not be checked. "
            "Previous valid checksums were preserved."
        )

    if extraction_errors:
        print(
            "WARNING: Some pages need browser rendering "
            "or a manually selected alternative source."
        )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        sys.exit(1)
