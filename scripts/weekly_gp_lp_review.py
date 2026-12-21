
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Weekly GP-LP source monitor.

Purpose:
- Read GP and LP records from index.html.
- Check existing source URLs.
- Extract and fingerprint source content safely.
- Distinguish valid content from extraction failures.
- Create human-review candidates only for verified content changes.
- Never overwrite the dashboard's master GP/LP data.

Schedule:
- Every Monday at 07:00 KST via GitHub Actions.
"""

import hashlib
import json
import re
import sys
import time

from datetime import datetime, timezone
from email.message import Message
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


# --------------------------------------------------
# 1. FILE PATHS AND SETTINGS
# --------------------------------------------------

ROOT = Path(__file__).resolve().parents[1]

INDEX_FILE = ROOT / "index.html"

CHECKSUM_FILE = ROOT / "data" / "gp_lp_source_checksums.json"

QUEUE_FILE = ROOT / "data" / "gp_lp_review_queue.json"

MAX_BYTES = 8 * 1024 * 1024
REQUEST_TIMEOUT = 25
REQUEST_DELAY = 0.5

USER_AGENT = "Daishin-GP-LP-SourceMonitor/2.0"

# SHA-256 of an empty byte string.
# This value must never be treated as a valid source baseline.
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()


# --------------------------------------------------
# 2. SOURCE FIELD DEFINITIONS
# --------------------------------------------------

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


# --------------------------------------------------
# 3. HTML TEXT EXTRACTOR
# --------------------------------------------------

class TextExtractor(HTMLParser):
    """
    Extract visible text from HTML.

    Script, style, noscript and SVG contents are excluded.
    A stack is used so nested tags do not incorrectly
    change the skip state.
    """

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

    VOID_TAGS = {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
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
            # Close the most recent matching skipped tag.
            for index in range(len(self.skip_stack) - 1, -1, -1):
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
        return " ".join(" ".join(self.parts).split())


# --------------------------------------------------
# 4. BASIC UTILITIES
# --------------------------------------------------

def utc_now():
    return datetime.now(timezone.utc).isoformat()


def read_json(path, default):
    if not path.exists():
        return default

    try:
        return json.loads(path.read_text(encoding="utf-8"))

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

    if not re.fullmatch(r"[0-9a-f]{64}", value):
        return False

    if value == EMPTY_SHA256:
        return False

    return True


# --------------------------------------------------
# 5. LOAD DASHBOARD DATA
# --------------------------------------------------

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


# --------------------------------------------------
# 6. VALIDATE SOURCE URL
# --------------------------------------------------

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


# --------------------------------------------------
# 7. COLLECT GP AND LP SOURCE URLS
# --------------------------------------------------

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

                # Keep the existing limit:
                # primary source plus one additional source.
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


# --------------------------------------------------
# 8. DETECT CONTENT TYPE AND CHARACTER ENCODING
# --------------------------------------------------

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
    """
    Determine the best available character encoding.

    Priority:
    1. HTTP Content-Type charset
    2. HTML meta charset
    3. UTF-8 fallback
    """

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

    meta_patterns = [
        r'<meta[^>]+charset\s*=\s*["\']?\s*([a-zA-Z0-9._-]+)',
        r'<meta[^>]+content\s*=\s*["\'][^"\']*charset=([a-zA-Z0-9._-]+)',
    ]

    for pattern in meta_patterns:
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
        return body.decode(
            charset,
            errors="replace"
        ), charset

    except LookupError:
        # Unknown charset name: use UTF-8 safely.
        return body.decode(
            "utf-8",
            errors="replace"
        ), "utf-8-fallback"


# --------------------------------------------------
# 9. EXTRACT AND NORMALIZE HTML TEXT
# --------------------------------------------------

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

    return normalized_text.encode("utf-8"), charset


# --------------------------------------------------
# 10. FETCH SOURCE AND GENERATE FINGERPRINT
# --------------------------------------------------

def fetch_fingerprint(url):
    request = Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": (
                "text/html,application/xhtml+xml,"
                "application/pdf,*/*;q=0.8"
            ),
        },
        method="GET",
    )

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

    if len(body) > MAX_BYTES:
        raise RuntimeError(
            "Source response exceeds size limit"
        )

    if not body:
        raise RuntimeError(
            "Source response body is empty"
        )

    charset = None

    if is_html_response(content_type, body):
        normalized, charset = extract_html_text(
            body,
            content_type
        )

        extraction_status = "success"
        fingerprint_basis = "normalized_html_text"

    else:
        # Non-HTML files, including PDFs, are fingerprinted
        # using their raw response bytes.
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
        "status": status,
        "content_type": content_type,
        "final_url": final_url,
        "bytes": len(body),
        "extraction_status": extraction_status,
        "fingerprint_basis": fingerprint_basis,
        "charset": charset,
        "last_checked_at": utc_now(),
        "last_error": None,
    }


# --------------------------------------------------
# 11. GENERATE UNIQUE REVIEW CANDIDATE ID
# --------------------------------------------------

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


# --------------------------------------------------
# 12. VALIDATE STORED JSON STRUCTURES
# --------------------------------------------------

def validate_manifest(checksums):
    if not isinstance(checksums, dict):
        raise RuntimeError(
            "Checksum manifest must be a JSON object"
        )

    if not isinstance(checksums.get("sources"), dict):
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

    if not isinstance(queue.get("items"), list):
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


# --------------------------------------------------
# 13. MAIN MONITORING PROCESS
# --------------------------------------------------

def main():
    now = utc_now()

    print(
        "Loading GP/LP dashboard records..."
    )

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

    new_candidates = 0
    success_count = 0
    error_count = 0
    extraction_error_count = 0
    baseline_count = 0
    unchanged_count = 0

    # ----------------------------------------------
    # CHECK EVERY SOURCE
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

            old_hash = previous.get(
                "sha256"
            )

            new_hash = result["sha256"]

            old_hash_is_valid = is_valid_digest(
                old_hash
            )

            # --------------------------------------
            # FIRST BASELINE OR INVALID OLD BASELINE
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
            # CONTENT CHANGE
            # --------------------------------------

            elif old_hash != new_hash:
                checksum_map[url] = {
                    **result,
                    "category": source["category"],
                    "institution": source["institution"],
                    "source_field": source["source_field"],
                }

                manifest_changed = True

                cid = make_candidate_id(
                    source["category"],
                    source["institution"],
                    url,
                    new_hash
                )

                if cid not in known_ids:
                    queue_items.append({
                        "candidate_id": cid,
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

                    known_ids.add(cid)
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
            # NO CONTENT CHANGE
            # --------------------------------------

            else:
                unchanged_count += 1

                # Refresh metadata without changing the hash.
                # This also removes any stale extraction error.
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

        except (
            HTTPError,
            URLError,
            TimeoutError
        ) as exc:

            error_count += 1

            print(
                f"  SOURCE ERROR: {exc}"
            )

            # Preserve the last valid SHA-256.
            # Only record the latest check failure.
            updated_record = {
                **previous,
                "category": source["category"],
                "institution": source["institution"],
                "source_field": source["source_field"],
                "last_checked_at": utc_now(),
                "last_error": str(exc),
            }

            if updated_record != previous:
                checksum_map[url] = updated_record
                manifest_changed = True

        except Exception as exc:

            error_count += 1

            if (
                "extraction returned no visible text" in str(exc)
                or "HTML parsing failed" in str(exc)
            ):
                extraction_error_count += 1

            print(
                f"  CHECK / EXTRACTION ERROR: {exc}"
            )

            # Do not overwrite a valid previous hash.
            # If the previous hash was the SHA of empty
            # content, mark it as invalid.
            updated_record = {
                **previous,
                "category": source["category"],
                "institution": source["institution"],
                "source_field": source["source_field"],
                "last_checked_at": utc_now(),
                "last_error": str(exc),
            }

            if previous.get("sha256") == EMPTY_SHA256:
                updated_record["sha256"] = None
                updated_record["extraction_status"] = (
                    "invalid_empty_hash"
                )

            if updated_record != previous:
                checksum_map[url] = updated_record
                manifest_changed = True

        time.sleep(
            REQUEST_DELAY
        )

    # ----------------------------------------------
    # SAVE CHECKSUM MANIFEST
    # ----------------------------------------------

    if manifest_changed:
        checksums["schema_version"] = 2
        checksums["updated_at"] = now

        write_json(
            CHECKSUM_FILE,
            checksums
        )

    # ----------------------------------------------
    # SAVE REVIEW QUEUE
    # ----------------------------------------------

    if queue_changed or not QUEUE_FILE.exists():
        queue["updated_at"] = now

        write_json(
            QUEUE_FILE,
            queue
        )

    # ----------------------------------------------
    # SUMMARY
    # ----------------------------------------------

    pending = sum(
        1
        for item in queue_items
        if (
            isinstance(item, dict)
            and item.get("status") == "pending_review"
        )
    )

    print("")
    print(
        "Weekly source review completed."
    )

    print(
        f"Total sources: {len(sources)}"
    )

    print(
        f"Successful checks: {success_count}"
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
        f"HTML extraction errors: {extraction_error_count}"
    )

    print(
        f"New review candidates: {new_candidates}"
    )

    print(
        f"Pending candidates: {pending}"
    )

    if sources and success_count == 0:
        raise RuntimeError(
            "All source checks failed"
        )

    if extraction_error_count:
        print(
            "WARNING: Some HTML pages could not be "
            "extracted. Their previous valid hashes "
            "were preserved."
        )


# --------------------------------------------------
# 14. ENTRY POINT
# --------------------------------------------------

if __name__ == "__main__":
    try:
        main()

    except Exception as exc:
        print(
            f"FATAL: {exc}",
            file=sys.stderr
        )

        sys.exit(1)
