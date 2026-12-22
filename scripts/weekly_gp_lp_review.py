
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Weekly GP-LP Source Monitor
Version: 2.1

Features:
- GP/LP source URL collection
- HTML text extraction and SHA-256 fingerprinting
- Retry for temporary HTTP and network failures
- Exponential backoff and Retry-After support
- Preserve previous valid checksums on failure
- Create human-review candidates only for verified changes
- Never modify master GP/LP records automatically
"""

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
from urllib.parse import urlparse
from urllib.request import Request, urlopen


# ==================================================
# 1. SETTINGS
# ==================================================

ROOT = Path(__file__).resolve().parents[1]

INDEX_FILE = ROOT / "index.html"

CHECKSUM_FILE = (
    ROOT / "data" / "gp_lp_source_checksums.json"
)

QUEUE_FILE = (
    ROOT / "data" / "gp_lp_review_queue.json"
)

MAX_BYTES = 8 * 1024 * 1024

REQUEST_TIMEOUT = 30

# Delay between different source URLs.
REQUEST_DELAY = 0.8

# Maximum number of retries after the first attempt.
MAX_RETRIES = 3

# Exponential backoff:
# retry 1: 2 seconds
# retry 2: 4 seconds
# retry 3: 8 seconds
RETRY_BASE_SECONDS = 2

# Never wait longer than this for Retry-After.
MAX_RETRY_AFTER_SECONDS = 120

USER_AGENT = (
    "Mozilla/5.0 "
    "(compatible; Daishin-GP-LP-SourceMonitor/2.1; "
    "+https://github.com/warlorde820-oss/"
    "daishin-gp-lp-dashboard)"
)

EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()

RETRYABLE_HTTP_CODES = {
    408,
    425,
    429,
    500,
    502,
    503,
    504,
}


# ==================================================
# 2. SOURCE FIELD DEFINITIONS
# ==================================================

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

GP_NAME_FIELDS = [
    "GP Name",
]

LP_NAME_FIELDS = [
    "LP Name (EN)",
    "LP Name",
]


# ==================================================
# 3. HTML TEXT EXTRACTOR
# ==================================================

class TextExtractor(HTMLParser):

    SKIP_TAGS = {
        "script",
        "style",
        "noscript",
        "svg",
        "template",
    }

    BLOCK_TAGS = {
        "address",
        "article",
        "aside",
        "blockquote",
        "br",
        "dd",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "section",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip_stack = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()

        if tag in self.SKIP_TAGS:
            self.skip_stack.append(tag)
            return

        if self.skip_stack:
            return

        if tag in self.BLOCK_TAGS:
            self.parts.append(" ")

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()

        if not self.skip_stack and tag in self.BLOCK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        tag = tag.lower()

        if tag in self.SKIP_TAGS:
            for index in range(
                len(self.skip_stack) - 1,
                -1,
                -1
            ):
                if self.skip_stack[index] == tag:
                    del self.skip_stack[index:]
                    break

            return

        if not self.skip_stack and tag in self.BLOCK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data):
        if self.skip_stack:
            return

        value = " ".join(data.split())

        if value:
            self.parts.append(value)

    def text(self):
        return " ".join(
            " ".join(self.parts).split()
        )


# ==================================================
# 4. GENERAL UTILITIES
# ==================================================

def utc_now():
    return datetime.now(timezone.utc).isoformat()


def read_json(path, default):
    if not path.exists():
        return default

    try:
        return json.loads(
            path.read_text(encoding="utf-8")
        )

    except Exception as exc:
        raise RuntimeError(
            f"Cannot read {path}: {exc}"
        ) from exc


def write_json(path, payload):
    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temporary_path = path.with_suffix(
        path.suffix + ".tmp"
    )

    temporary_path.write_text(
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=2
        ) + "\n",
        encoding="utf-8"
    )

    temporary_path.replace(path)


def empty_checksums():
    return {
        "schema_version": 2,
        "updated_at": None,
        "sources": {},
    }


def empty_queue():
    return {
        "schema_version": 1,
        "updated_at": None,
        "items": [],
    }


def is_valid_digest(value):
    if not isinstance(value, str):
        return False

    if not re.fullmatch(
        r"[0-9a-f]{64}",
        value
    ):
        return False

    if value == EMPTY_SHA256:
        return False

    return True


# ==================================================
# 5. LOAD DASHBOARD DATA
# ==================================================

def load_dashboard_data():

    if not INDEX_FILE.exists():
        raise RuntimeError(
            "index.html was not found"
        )

    html = INDEX_FILE.read_text(
        encoding="utf-8"
    )

    match = re.search(
        r"const\s+DATA\s*=\s*(\{.*?\})\s*;",
        html,
        flags=re.DOTALL
    )

    if not match:
        raise RuntimeError(
            "Could not locate const DATA in index.html"
        )

    try:
        data = json.loads(match.group(1))

    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"Dashboard DATA JSON error: {exc}"
        ) from exc

    if not isinstance(data, dict):
        raise RuntimeError(
            "Dashboard DATA must be a JSON object"
        )

    if not isinstance(data.get("gps", []), list):
        raise RuntimeError(
            "Dashboard DATA gps must be a list"
        )

    if not isinstance(data.get("lps", []), list):
        raise RuntimeError(
            "Dashboard DATA lps must be a list"
        )

    return data


# ==================================================
# 6. VALIDATE URL
# ==================================================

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


# ==================================================
# 7. COLLECT GP AND LP SOURCES
# ==================================================

def collect_sources(data):

    sources = []

    groups = [
        (
            "GP",
            data.get("gps", []),
            GP_NAME_FIELDS,
            GP_URL_FIELDS
        ),
        (
            "LP",
            data.get("lps", []),
            LP_NAME_FIELDS,
            LP_URL_FIELDS
        ),
    ]

    seen_global_urls = set()

    for category, records, name_fields, url_fields in groups:

        for record in records:

            if not isinstance(record, dict):
                continue

            name = next(
                (
                    str(record.get(field)).strip()
                    for field in name_fields
                    if record.get(field)
                ),
                "Unnamed institution"
            )

            selected = []

            for field in url_fields:

                url = record.get(field)

                if not valid_http_url(url):
                    continue

                url = url.strip()

                if url in seen_global_urls:
                    continue

                seen_global_urls.add(url)

                selected.append({
                    "field": field,
                    "url": url,
                })

                # Preserve the existing limit:
                # maximum two URLs per institution.
                if len(selected) >= 2:
                    break

            for source in selected:

                sources.append({
                    "category": category,
                    "institution": name,
                    "source_field": source["field"],
                    "url": source["url"],
                })

    return sources


# ==================================================
# 8. DETECT HTML AND CHARACTER ENCODING
# ==================================================

def is_html_response(content_type, body):

    value = (content_type or "").lower()

    if "text/html" in value:
        return True

    if "application/xhtml+xml" in value:
        return True

    sample = body[:2048].lstrip().lower()

    return (
        sample.startswith(b"<!doctype html")
        or sample.startswith(b"<html")
        or b"<html" in sample
    )


def detect_charset(content_type, body):

    message = Message()

    message["content-type"] = content_type or ""

    header_charset = message.get_param(
        "charset",
        header="content-type"
    )

    if header_charset:
        return header_charset.strip().strip("\"'")

    sample = body[:8192].decode(
        "ascii",
        errors="ignore"
    )

    patterns = [
        r'<meta[^>]+charset\s*=\s*["\']?\s*'
        r'([a-zA-Z0-9._-]+)',

        r'<meta[^>]+content\s*=\s*["\'][^"\']*'
        r'charset=([a-zA-Z0-9._-]+)',
    ]

    for pattern in patterns:

        match = re.search(
            pattern,
            sample,
            flags=re.IGNORECASE
        )

        if match:
            return match.group(1)

    return "utf-8"


def decode_html(body, content_type):

    charset = detect_charset(
        content_type,
        body
    )

    try:
        decoded = body.decode(
            charset,
            errors="replace"
        )

        return decoded, charset

    except LookupError:

        return (
            body.decode(
                "utf-8",
                errors="replace"
            ),
            "utf-8-fallback"
        )


# ==================================================
# 9. EXTRACT HTML TEXT
# ==================================================

def extract_html_text(body, content_type):

    decoded, charset = decode_html(
        body,
        content_type
    )

    parser = TextExtractor()

    try:
        parser.feed(decoded)
        parser.close()

    except Exception as exc:
        raise RuntimeError(
            f"HTML parsing failed: {exc}"
        ) from exc

    normalized_text = parser.text()

    if not normalized_text.strip():
        raise RuntimeError(
            "HTML extraction returned no visible text. "
            "The page may be JavaScript-rendered, blocked, "
            "or structurally unsupported."
        )

    return (
        normalized_text.encode("utf-8"),
        charset
    )


# ==================================================
# 10. RETRY UTILITIES
# ==================================================

def get_retry_after_seconds(http_error):

    value = http_error.headers.get(
        "Retry-After"
    )

    if not value:
        return None

    # Retry-After can be a number of seconds.
    try:
        seconds = float(value)

        return max(
            0,
            min(
                seconds,
                MAX_RETRY_AFTER_SECONDS
            )
        )

    except (TypeError, ValueError):
        pass

    # Retry-After can also be an HTTP date.
    try:
        retry_date = parsedate_to_datetime(value)

        if retry_date.tzinfo is None:
            retry_date = retry_date.replace(
                tzinfo=timezone.utc
            )

        seconds = (
            retry_date - datetime.now(timezone.utc)
        ).total_seconds()

        return max(
            0,
            min(
                seconds,
                MAX_RETRY_AFTER_SECONDS
            )
        )

    except Exception:
        return None


def is_retryable_network_error(exc):

    if isinstance(
        exc,
        (
            TimeoutError,
            socket.timeout,
            ConnectionError,
            ssl.SSLError,
        )
    ):
        return True

    if isinstance(exc, URLError):

        reason = exc.reason

        if isinstance(
            reason,
            (
                TimeoutError,
                socket.timeout,
                ConnectionError,
                ssl.SSLError,
            )
        ):
            return True

        if isinstance(reason, OSError):
            return True

    return False


def retry_delay(attempt):

    return min(
        RETRY_BASE_SECONDS * (2 ** attempt),
        MAX_RETRY_AFTER_SECONDS
    )


# ==================================================
# 11. FETCH WITH RETRIES
# ==================================================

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
                "Accept-Language": (
                    "en-US,en;q=0.9,ko;q=0.8"
                ),
                "Connection": "close",
            },
            method="GET",
        )

        try:

            with urlopen(
                request,
                timeout=REQUEST_TIMEOUT
            ) as response:

                status = response.status

                content_type = response.headers.get(
                    "Content-Type",
                    ""
                )

                final_url = response.geturl()

                body = response.read(
                    MAX_BYTES + 1
                )

                response_headers = response.headers

            if len(body) > MAX_BYTES:
                raise RuntimeError(
                    "Source response exceeds size limit"
                )

            if not body:
                raise RuntimeError(
                    "Source response body is empty"
                )

            return {
                "status": status,
                "content_type": content_type,
                "final_url": final_url,
                "body": body,
                "headers": response_headers,
                "attempts": attempt + 1,
            }

        except HTTPError as exc:

            last_error = exc

            status_code = exc.code

            retryable = (
                status_code in RETRYABLE_HTTP_CODES
            )

            if not retryable:
                raise

            if attempt >= MAX_RETRIES:
                raise

            server_delay = get_retry_after_seconds(
                exc
            )

            wait_seconds = (
                server_delay
                if server_delay is not None
                else retry_delay(attempt)
            )

            print(
                f"  RETRY: HTTP {status_code}, "
                f"attempt {attempt + 1}/"
                f"{MAX_RETRIES + 1}, "
                f"waiting {wait_seconds:.1f}s"
            )

            try:
                exc.close()
            except Exception:
                pass

            time.sleep(wait_seconds)

        except (URLError, TimeoutError, OSError) as exc:

            last_error = exc

            if not is_retryable_network_error(exc):
                raise

            if attempt >= MAX_RETRIES:
                raise

            wait_seconds = retry_delay(attempt)

            print(
                f"  RETRY: Network error, "
                f"attempt {attempt + 1}/"
                f"{MAX_RETRIES + 1}, "
                f"waiting {wait_seconds:.1f}s"
            )

            time.sleep(wait_seconds)

    if last_error:
        raise last_error

    raise RuntimeError(
        "Source request failed without a response"
    )


# ==================================================
# 12. GENERATE FINGERPRINT
# ==================================================

def fetch_fingerprint(url):

    response = fetch_response(url)

    body = response["body"]

    content_type = response["content_type"]

    charset = None

    if is_html_response(content_type, body):

        normalized, charset = extract_html_text(
            body,
            content_type
        )

        extraction_status = "success"

        fingerprint_basis = "normalized_html_text"

    else:

        # Non-HTML resources such as PDF files:
        # use the raw response body as the fingerprint.
        normalized = body

        extraction_status = "raw_binary"

        fingerprint_basis = "raw_response_body"

    if not normalized:
        raise RuntimeError(
            "Fingerprint input is empty"
        )

    digest = hashlib.sha256(
        normalized
    ).hexdigest()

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
        "attempts": response["attempts"],
        "extraction_status": extraction_status,
        "fingerprint_basis": fingerprint_basis,
        "charset": charset,
        "last_checked_at": utc_now(),
        "last_error": None,
    }


# ==================================================
# 13. REVIEW CANDIDATE ID
# ==================================================

def make_candidate_id(
    category,
    institution,
    url,
    digest
):

    raw = "|".join([
        category,
        institution,
        url,
        digest
    ])

    return hashlib.sha256(
        raw.encode("utf-8")
    ).hexdigest()[:20]


# ==================================================
# 14. VALIDATE MANIFEST AND QUEUE
# ==================================================

def validate_manifest(checksums):

    if not isinstance(checksums, dict):
        raise RuntimeError(
            "Checksum manifest must be a JSON object"
        )

    if not isinstance(
        checksums.get("sources"),
        dict
    ):
        raise RuntimeError(
            "Checksum manifest 'sources' must be an object"
        )

    checksums.setdefault(
        "schema_version",
        1
    )

    checksums.setdefault(
        "updated_at",
        None
    )

    return checksums


def validate_queue(queue):

    if not isinstance(queue, dict):
        raise RuntimeError(
            "Review queue must be a JSON object"
        )

    if not isinstance(
        queue.get("items"),
        list
    ):
        raise RuntimeError(
            "Review queue 'items' must be a list"
        )

    queue.setdefault(
        "schema_version",
        1
    )

    queue.setdefault(
        "updated_at",
        None
    )

    return queue


# ==================================================
# 15. ERROR CLASSIFICATION
# ==================================================

def classify_error(exc):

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
        reason = exc.reason

        if isinstance(reason, socket.timeout):
            return "network_timeout"

        if isinstance(reason, ssl.SSLError):
            return "ssl_error"

        return "network_url_error"

    message = str(exc).lower()

    if "extraction returned no visible text" in message:
        return "html_extraction_empty"

    if "html parsing failed" in message:
        return "html_parsing_error"

    if "response exceeds size limit" in message:
        return "response_too_large"

    if "response body is empty" in message:
        return "empty_response"

    return "other_error"


# ==================================================
# 16. MAIN MONITORING PROCESS
# ==================================================

def main():

    now = utc_now()

    print("Loading GP/LP dashboard records...")

    data = load_dashboard_data()

    sources = collect_sources(data)

    print(
        f"GP: {len(data.get('gps', []))}, "
        f"LP: {len(data.get('lps', []))}, "
        f"source URLs: {len(sources)}"
    )

    checksums = validate_manifest(
        read_json(
            CHECKSUM_FILE,
            empty_checksums()
        )
    )

    queue = validate_queue(
        read_json(
            QUEUE_FILE,
            empty_queue()
        )
    )

    checksum_map = checksums["sources"]

    queue_items = queue["items"]

    known_ids = {
        item.get("candidate_id")
        for item in queue_items
        if isinstance(item, dict)
    }

    manifest_changed = False

    queue_changed = False

    success_count = 0

    error_count = 0

    baseline_count = 0

    unchanged_count = 0

    new_candidates = 0

    retry_success_count = 0

    error_counts = {}

    extraction_error_count = 0

    http_error_count = 0

    network_error_count = 0

    # ----------------------------------------------
    # PROCESS SOURCES
    # ----------------------------------------------

    for index, source in enumerate(
        sources,
        start=1
    ):

        url = source["url"]

        print(
            f"[{index}/{len(sources)}] "
            f"{source['category']}: "
            f"{source['institution']}"
        )

        previous = checksum_map.get(
            url,
            {}
        )

        if not isinstance(previous, dict):
            previous = {}

        try:

            result = fetch_fingerprint(url)

            success_count += 1

            if result["attempts"] > 1:
                retry_success_count += 1

            old_hash = previous.get("sha256")

            new_hash = result["sha256"]

            old_hash_is_valid = is_valid_digest(
                old_hash
            )

            # --------------------------------------
            # INITIAL BASELINE
            # --------------------------------------

            if not old_hash_is_valid:

                checksum_map[url] = {
                    **result,
                    "category": source["category"],
                    "institution": source["institution"],
                    "source_field": source["source_field"],
                }

                manifest_changed = True

                baseline_count += 1

                if old_hash == EMPTY_SHA256:

                    print(
                        "  INVALID EMPTY HASH REPLACED "
                        "WITH A VALID BASELINE"
                    )

                elif old_hash:

                    print(
                        "  INVALID PREVIOUS HASH REPLACED "
                        "WITH A VALID BASELINE"
                    )

                else:

                    print(
                        "  Initial baseline recorded"
                    )

            # --------------------------------------
            # VERIFIED CONTENT CHANGE
            # --------------------------------------

            elif old_hash != new_hash:

                checksum_map[url] = {
                    **result,
                    "category": source["category"],
                    "institution": source["institution"],
                    "source_field": source["source_field"],
                }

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
                        "category": source["category"],
                        "institution": source["institution"],
                        "source_field": source["source_field"],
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

                    new_candidates += 1

                    queue_changed = True

                    print(
                        "  VERIFIED CONTENT CHANGE: "
                        "review candidate added"
                    )

                else:

                    print(
                        "  Change already exists in review queue"
                    )

            # --------------------------------------
            # NO CHANGE
            # --------------------------------------

            else:

                unchanged_count += 1

                updated_record = {
                    **previous,
                    **result,
                    "category": source["category"],
                    "institution": source["institution"],
                    "source_field": source["source_field"],
                }

                if updated_record != previous:

                    checksum_map[url] = updated_record

                    manifest_changed = True

                print(
                    "  No content change"
                )

        # ------------------------------------------
        # HTTP ERRORS
        # ------------------------------------------

        except HTTPError as exc:

            error_count += 1

            http_error_count += 1

            error_type = classify_error(exc)

            error_counts[error_type] = (
                error_counts.get(error_type, 0) + 1
            )

            print(
                f"  SOURCE ERROR: HTTP "
                f"{exc.code}: {exc.reason}"
            )

            updated_record = {
                **previous,
                "category": source["category"],
                "institution": source["institution"],
                "source_field": source["source_field"],
                "last_checked_at": utc_now(),
                "last_error": str(exc),
                "last_error_type": error_type,
            }

            if previous.get("sha256") == EMPTY_SHA256:

                updated_record["sha256"] = None

                updated_record["extraction_status"] = (
                    "invalid_empty_hash"
                )

            if updated_record != previous:

                checksum_map[url] = updated_record

                manifest_changed = True

        # ------------------------------------------
        # NETWORK ERRORS
        # ------------------------------------------

        except (
            URLError,
            TimeoutError,
            socket.timeout,
            ConnectionError,
            ssl.SSLError,
            OSError,
        ) as exc:

            error_count += 1

            network_error_count += 1

            error_type = classify_error(exc)

            error_counts[error_type] = (
                error_counts.get(error_type, 0) + 1
            )

            print(
                f"  SOURCE ERROR: {exc}"
            )

            updated_record = {
                **previous,
                "category": source["category"],
                "institution": source["institution"],
                "source_field": source["source_field"],
                "last_checked_at": utc_now(),
                "last_error": str(exc),
                "last_error_type": error_type,
            }

            if previous.get("sha256") == EMPTY_SHA256:

                updated_record["sha256"] = None

                updated_record["extraction_status"] = (
                    "invalid_empty_hash"
                )

            if updated_record != previous:

                checksum_map[url] = updated_record

                manifest_changed = True

        # ------------------------------------------
        # EXTRACTION AND OTHER ERRORS
        # ------------------------------------------

        except Exception as exc:

            error_count += 1

            error_type = classify_error(exc)

            error_counts[error_type] = (
                error_counts.get(error_type, 0) + 1
            )

            if error_type in {
                "html_extraction_empty",
                "html_parsing_error",
            }:

                extraction_error_count += 1

            print(
                f"  CHECK / EXTRACTION ERROR: {exc}"
            )

            updated_record = {
                **previous,
                "category": source["category"],
                "institution": source["institution"],
                "source_field": source["source_field"],
                "last_checked_at": utc_now(),
                "last_error": str(exc),
                "last_error_type": error_type,
            }

            if previous.get("sha256") == EMPTY_SHA256:

                updated_record["sha256"] = None

                updated_record["extraction_status"] = (
                    "invalid_empty_hash"
                )

            if updated_record != previous:

                checksum_map[url] = updated_record

                manifest_changed = True

        # ------------------------------------------
        # POLITE REQUEST INTERVAL
        # ------------------------------------------

        time.sleep(REQUEST_DELAY)

    # ==================================================
    # 17. SAVE CHECKSUM MANIFEST
    # ==================================================

    if manifest_changed:

        checksums["schema_version"] = 2

        checksums["updated_at"] = now

        write_json(
            CHECKSUM_FILE,
            checksums
        )

    # ==================================================
    # 18. SAVE REVIEW QUEUE
    # ==================================================

    if queue_changed or not QUEUE_FILE.exists():

        queue["updated_at"] = now

        write_json(
            QUEUE_FILE,
            queue
        )

    # ==================================================
    # 19. SUMMARY
    # ==================================================

    pending_count = sum(
        1
        for item in queue_items
        if (
            isinstance(item, dict)
            and item.get("status") == "pending_review"
        )
    )

    print("")
    print("=" * 55)
    print("WEEKLY GP-LP SOURCE REVIEW SUMMARY")
    print("=" * 55)

    print(
        f"Total sources: {len(sources)}"
    )

    print(
        f"Successful checks: {success_count}"
    )

    print(
        f"Successful after retry: {retry_success_count}"
    )

    print(
        f"Unchanged sources: {unchanged_count}"
    )

    print(
        f"New baselines: {baseline_count}"
    )

    print(
        f"Errors: {error_count}"
    )

    print(
        f"HTTP errors: {http_error_count}"
    )

    print(
        f"Network errors: {network_error_count}"
    )

    print(
        f"HTML extraction errors: {extraction_error_count}"
    )

    print(
        f"New review candidates: {new_candidates}"
    )

    print(
        f"Pending candidates: {pending_count}"
    )

    if error_counts:

        print("")
        print("ERROR BREAKDOWN")

        for error_type, count in sorted(
            error_counts.items()
        ):

            print(
                f"{error_type}: {count}"
            )

    print("=" * 55)

    if sources and success_count == 0:

        raise RuntimeError(
            "All source checks failed"
        )

    if error_count:

        print(
            "WARNING: Some sources could not be checked. "
            "Previous valid checksums were preserved."
        )

    if extraction_error_count:

        print(
            "WARNING: Some HTML pages returned no visible "
            "text. Browser rendering or an alternative "
            "source may be required."
        )


# ==================================================
# 20. ENTRY POINT
# ==================================================

if __name__ == "__main__":

    try:

        main()

    except Exception as exc:

        print(
            f"FATAL: {exc}",
            file=sys.stderr
        )

        sys.exit(1)
