
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Weekly GP-LP source monitor.

Purpose:
- Read GP and LP records from index.html.
- Check existing source URLs.
- Detect source-page changes using SHA-256.
- Create human-review candidates.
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

CHECKSUM_FILE = (
    ROOT / "data" / "gp_lp_source_checksums.json"
)

QUEUE_FILE = (
    ROOT / "data" / "gp_lp_review_queue.json"
)

MAX_BYTES = 8 * 1024 * 1024
REQUEST_TIMEOUT = 25
REQUEST_DELAY = 0.5

USER_AGENT = "Daishin-GP-LP-SourceMonitor/1.0"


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

    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):

        if tag in (
            "script",
            "style",
            "noscript",
            "svg"
        ):
            self.skip_depth += 1

    def handle_endtag(self, tag):

        if tag in (
            "script",
            "style",
            "noscript",
            "svg"
        ):
            self.skip_depth = max(
                0,
                self.skip_depth - 1
            )

    def handle_data(self, data):

        if not self.skip_depth:

            value = " ".join(data.split())

            if value:
                self.parts.append(value)

    def text(self):

        return " ".join(self.parts)


# --------------------------------------------------
# 4. BASIC UTILITIES
# --------------------------------------------------

def utc_now():

    return datetime.now(
        timezone.utc
    ).isoformat()


def read_json(path, default):

    if not path.exists():
        return default

    try:

        return json.loads(
            path.read_text(
                encoding="utf-8"
            )
        )

    except Exception as exc:

        raise RuntimeError(
            f"Cannot read {path}: {exc}"
        )


def write_json(path, payload):

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    path.write_text(
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=2
        ) + "\n",
        encoding="utf-8"
    )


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

        return json.loads(
            match.group(1)
        )

    except json.JSONDecodeError as exc:

        raise RuntimeError(
            f"Dashboard DATA JSON error: {exc}"
        )


# --------------------------------------------------
# 6. VALIDATE SOURCE URL
# --------------------------------------------------

def valid_http_url(value):

    if not isinstance(value, str):
        return False

    try:

        parsed = urlparse(
            value.strip()
        )

        return (
            parsed.scheme in ("http", "https")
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

    for (
        category,
        records,
        name_fields,
        url_fields
    ) in groups:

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
            seen = set()

            for field in url_fields:

                url = record.get(field)

                if not valid_http_url(url):
                    continue

                url = url.strip()

                if url in seen:
                    continue

                seen.add(url)

                selected.append({

                    "field": field,

                    "url": url

                })

                # Primary source + one report/source URL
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
# 8. FETCH SOURCE AND GENERATE FINGERPRINT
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

    if "html" in content_type.lower():

        decoded = body.decode(
            "utf-8",
            errors="replace"
        )

        parser = TextExtractor()

        parser.feed(decoded)

        normalized = parser.text().encode(
            "utf-8"
        )

    else:

        normalized = body

    digest = hashlib.sha256(
        normalized
    ).hexdigest()

    return {

        "sha256": digest,

        "status": status,

        "content_type": content_type,

        "final_url": final_url,

        "bytes": len(body),

    }


# --------------------------------------------------
# 9. GENERATE UNIQUE REVIEW CANDIDATE ID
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
# 10. MAIN MONITORING PROCESS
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

    checksums = read_json(

        CHECKSUM_FILE,

        {

            "schema_version": 1,

            "updated_at": None,

            "sources": {}

        }

    )

    queue = read_json(

        QUEUE_FILE,

        {

            "schema_version": 1,

            "updated_at": None,

            "items": []

        }

    )

    checksum_map = checksums.setdefault(
        "sources",
        {}
    )

    queue_items = queue.setdefault(
        "items",
        []
    )

    known_ids = {

        item.get("candidate_id")

        for item in queue_items

        if isinstance(item, dict)

    }

    changed_state = False

    new_candidates = 0

    success_count = 0

    error_count = 0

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

        try:

            result = fetch_fingerprint(url)

            success_count += 1

            previous = checksum_map.get(
                url,
                {}
            )

            old_hash = previous.get(
                "sha256"
            )

            new_hash = result["sha256"]

            # Only update when content actually changes.
            if old_hash != new_hash:

                changed_state = True

                checksum_map[url] = {

                    **result,

                    "category": source["category"],

                    "institution": source["institution"],

                    "source_field": source["source_field"],

                }

                # First observation establishes baseline.
                if old_hash:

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

                        print(
                            "  CHANGE DETECTED: review candidate added"
                        )

                    else:

                        print(
                            "  Change already exists in review queue"
                        )

                else:

                    print(
                        "  Initial baseline recorded"
                    )

            else:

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

        except Exception as exc:

            error_count += 1

            print(
                f"  CHECK ERROR: {exc}"
            )

        time.sleep(
            REQUEST_DELAY
        )

    # ----------------------------------------------
    # SAVE ONLY WHEN DATA CHANGES
    # ----------------------------------------------

    if changed_state:

        checksums["updated_at"] = now

        write_json(
            CHECKSUM_FILE,
            checksums
        )

    # Always write the review queue, including when it is empty.
    # The workflow tracks this file on every run.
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

        if item.get("status") == "pending_review"

    )

    print("")
    print(
        "Weekly source review completed."
    )

    print(
        f"Successful checks: {success_count}"
    )

    print(
        f"Errors: {error_count}"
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


# --------------------------------------------------
# 11. ENTRY POINT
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
