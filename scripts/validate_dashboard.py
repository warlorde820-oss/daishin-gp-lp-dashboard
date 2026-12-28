#!/usr/bin/env python3
"""Static validation of dashboard data, HTML structure and inline JavaScript."""
import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "index.html"

class ScriptCollector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = []
        self.active = False
        self.external = False
        self.parts = []
    def handle_starttag(self, tag, attrs):
        if tag.lower() == "script":
            attrs = dict(attrs)
            self.active = True
            self.external = bool(attrs.get("src"))
            self.parts = []
    def handle_data(self, data):
        if self.active and not self.external:
            self.parts.append(data)
    def handle_endtag(self, tag):
        if tag.lower() == "script" and self.active:
            if not self.external and "".join(self.parts).strip():
                self.scripts.append("".join(self.parts))
            self.active = False
            self.external = False
            self.parts = []

def extract_data(html):
    match = re.search(r"\bconst\s+DATA\s*=\s*", html)
    if not match:
        raise ValueError("const DATA block not found")
    start = html.index("{", match.end())
    depth, quote, escaped = 0, None, False
    for index in range(start, len(html)):
        char = html[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in ('"', "'", chr(96)):
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return json.loads(html[start:index + 1])
    raise ValueError("Unterminated DATA block")


def dashboard_fact_fields(category):
    """Return category-specific dashboard columns for a verified fact set."""
    if category == "GP":
        return {
            "group": "gps",
            "name_fields": ("GP Name",),
            "report_url": "Latest GP Report URL",
            "report_date": "Latest GP Report Date",
            "aum_value": "Firm AUM (USD bn)",
            "period": "AUM As Of",
            "note_fields": ("Source / Verification Note", "Latest GP Report Note"),
        }
    if category == "LP":
        return {
            "group": "lps",
            "name_fields": ("LP Name (EN)", "LP Name"),
            "report_url": "Latest LP Report URL",
            "report_date": "Latest LP Report Date",
            "aum_value": "Institutional AUM",
            "period": "AUM As Of / Basis",
            "note_fields": ("Source / Verification Note", "Latest LP Report Note"),
        }
    raise ValueError(f"unsupported verified-fact category: {category!r}")


def _numeric_dashboard_value(value, institution, metric_name):
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        raise ValueError(
            f"dashboard metric is not numeric: {institution}/{metric_name}"
        )


def validate_metric_unit_currency(row, metric, dashboard_field, institution):
    """Validate declared currency/unit for every mapped metric, not only headline AUM."""
    currency = str(metric.get("currency") or "").strip()
    unit = str(metric.get("unit") or "").strip()
    if not currency and not unit:
        return
    if unit == "%":
        if "%" not in dashboard_field and "percent" not in dashboard_field.casefold():
            raise ValueError(
                f"percentage metric is mapped to a non-percentage field: {institution}/{metric.get('name')}"
            )
        return
    displayed_unit = str(row.get("AUM Currency") or "").strip().casefold()
    if currency and currency.casefold() not in displayed_unit:
        raise ValueError(
            f"dashboard metric currency mismatch: {institution}/{metric.get('name')}"
        )
    if unit and unit.casefold() not in displayed_unit:
        raise ValueError(
            f"dashboard metric unit mismatch: {institution}/{metric.get('name')}"
        )


def validate_verified_facts(data):
    registry = json.loads(
        (ROOT / "data" / "gp_lp_official_fallbacks.json").read_text(encoding="utf-8")
    )
    verified = 0
    for institution, entry in registry.items():
        facts = entry.get("verified_facts") if isinstance(entry, dict) else None
        if not facts:
            continue
        fields = dashboard_fact_fields(facts.get("category"))
        row = next(
            (
                item for item in data.get(fields["group"], [])
                if any(item.get(field) == institution for field in fields["name_fields"])
            ),
            None,
        )
        if row is None:
            raise ValueError(f"verified facts have no dashboard row: {institution}")

        if row.get(fields["report_url"]) != facts.get("dashboard_source_url"):
            raise ValueError(f"dashboard source URL differs from verified facts: {institution}")

        published_at = facts.get("published_at")
        publication_status = facts.get("publication_date_status", "disclosed")
        row_date = row.get(fields["report_date"])
        if published_at == "not_disclosed":
            if publication_status != "not_disclosed_by_source" or row_date not in (
                "Not disclosed by source", "not_disclosed", "Not disclosed"
            ):
                raise ValueError(f"undisclosed publication date is not explicitly represented: {institution}")
        elif not published_at or row_date != published_at:
            raise ValueError(f"dashboard publication date differs from verified facts: {institution}")

        currency = facts.get("currency")
        unit = facts.get("unit")
        expected_currency_unit = " ".join(str(part) for part in (currency, unit) if part)
        if expected_currency_unit and row.get("AUM Currency") != expected_currency_unit:
            raise ValueError(f"dashboard AUM currency/unit mismatch: {institution}")

        period_display = facts.get("period_end_display")
        row_period = str(row.get(fields["period"], ""))
        if not period_display or period_display not in row_period:
            raise ValueError(f"dashboard AUM period mismatch: {institution}")

        note = " ".join(str(row.get(key, "")) for key in fields["note_fields"])
        if facts.get("reporting_period") not in note or period_display not in note:
            raise ValueError(f"dashboard note omits reporting period/date: {institution}")

        primary_aum = None
        for metric in facts.get("metrics", []):
            dashboard_field = metric.get("dashboard_field")
            if not dashboard_field and metric.get("name") in (
                "Firmwide AUM", "Total AUM", "Institutional AUM", "AUM"
            ):
                dashboard_field = fields["aum_value"]
            if dashboard_field:
                metric_value = _numeric_dashboard_value(
                    row.get(dashboard_field), institution, metric["name"]
                )
                expected_value = float(metric["value"])
                if abs(metric_value - expected_value) > 1e-6:
                    raise ValueError(
                        f"dashboard metric differs from verified fact: {institution}/{metric['name']}"
                    )
                validate_metric_unit_currency(
                    row, metric, dashboard_field, institution
                )
                if dashboard_field == fields["aum_value"]:
                    primary_aum = metric_value
            if metric.get("note_contains") and metric["note_contains"] not in note:
                raise ValueError(
                    f"dashboard provenance note omits verified metric: {institution}/{metric['name']}"
                )
        if primary_aum is None:
            raise ValueError(f"verified facts omit a dashboard-mapped AUM metric: {institution}")

        sources = entry.get("sources", [])
        for source_key, type_key in (
            ("dashboard_source_url", "dashboard_source_type"),
            ("authoritative_source_url", "authoritative_source_type"),
        ):
            source_url = facts.get(source_key)
            source_type = facts.get(type_key)
            source_record = next(
                (item for item in sources if item.get("url") == source_url),
                None,
            )
            if (
                source_record is None
                or source_record.get("source_role") == "secondary_news"
                or source_record.get("source_type") != source_type
                or source_record.get("published_at") != published_at
            ):
                raise ValueError(
                    f"verified official provenance missing or mismatched: {institution}/{source_key}"
                )
        verified += 1
    return verified

def validate():
    html = INDEX.read_text(encoding="utf-8")
    parser = ScriptCollector()
    parser.feed(html)
    parser.close()
    data = extract_data(html)
    verified_facts = validate_verified_facts(data)
    for declaration in ("const GP_COLS", "const LP_COLS"):
        start = html.find(declaration)
        if start < 0:
            raise ValueError(f"{declaration} is missing")
        end = html.find("];", start)
        block = html[start:end if end >= 0 else start + 5000]
        if "Secondary News / Corroboration URL" not in block:
            raise ValueError(f"secondary-news provenance column missing from {declaration}")
    for group in ("gps", "lps"):
        for row in data.get(group, []):
            secondary = row.get("Secondary News / Corroboration URL")
            if secondary and secondary in {row.get("Source"), row.get("Latest GP Report URL"), row.get("Latest LP Report URL")}:
                raise ValueError(f"secondary news still occupies an official source field: {row.get('GP Name') or row.get('LP Name (EN)') or row.get('LP Name')}")
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node.js is required for inline JavaScript syntax validation")
    for index, script in enumerate(parser.scripts, 1):
        result = subprocess.run([node, "--check", "--input-type=module", "-"], input=script, text=True, capture_output=True)
        if result.returncode:
            raise RuntimeError(f"inline JavaScript block {index} failed syntax check: {result.stderr.strip()}")
    return len(parser.scripts), len(data.get("gps", [])), len(data.get("lps", [])), verified_facts

def main():
    scripts, gps, lps, verified_facts = validate()
    print(f"DASHBOARD STATIC VALIDATION PASSED: {gps} GP rows; {lps} LP rows; {scripts} inline JS blocks; {verified_facts} verified fact sets match the rendered dashboard and official provenance.")

if __name__ == "__main__":
    main()
