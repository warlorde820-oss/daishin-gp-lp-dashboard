#!/usr/bin/env python3
"""Compare the live source collector with the historical 152-URL baseline."""
import json
from collections import defaultdict
from pathlib import Path
try:
    from .weekly_gp_lp_review import collect_sources, load_dashboard_data
except ImportError:
    from weekly_gp_lp_review import collect_sources, load_dashboard_data
ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = ROOT / "data" / "gp_lp_source_inventory_baseline.json"
REPORT_PATH = ROOT / "data" / "gp_lp_source_inventory_reconciliation.json"


def source_associations(item):
    associations = item.get("associations")
    if isinstance(associations, list) and associations:
        return [
            {
                "category": association.get("category"),
                "institution": association.get("institution"),
                "source_field": association.get("source_field"),
                "source_role": association.get("source_role"),
            }
            for association in associations
        ]
    return [{
        "category": item.get("category"),
        "institution": item.get("institution"),
        "source_field": item.get("source_field"),
        "source_role": item.get("source_role"),
    }]


def association_signature(items):
    return sorted(
        (
            item.get("category"),
            item.get("institution"),
            item.get("source_field"),
            item.get("source_role"),
        )
        for item in items
    )


def build_report():
    baseline_doc = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    baseline = baseline_doc["sources"]
    current = collect_sources(load_dashboard_data())
    baseline_by_url = {item["url"]: item for item in baseline}
    current_by_url = {item["url"]: item for item in current}
    common = sorted(set(baseline_by_url) & set(current_by_url))
    baseline_only = [
        baseline_by_url[u]
        for u in sorted(set(baseline_by_url) - set(current_by_url))
    ]
    current_only = [{
        "category": current_by_url[u].get("category"),
        "institution": current_by_url[u].get("institution"),
        "source_field": current_by_url[u].get("source_field"),
        "source_role": current_by_url[u].get("source_role"),
        "associations": source_associations(current_by_url[u]),
        "url": u,
    } for u in sorted(set(current_by_url) - set(baseline_by_url))]
    metadata_changes = []
    for url in common:
        baseline_associations = source_associations(baseline_by_url[url])
        current_associations = source_associations(current_by_url[url])
        if association_signature(baseline_associations) != association_signature(current_associations):
            metadata_changes.append({
                "url": url,
                "baseline_associations": baseline_associations,
                "current_associations": current_associations,
            })

    grouped = defaultdict(lambda: {"baseline_urls": [], "current_urls": []})
    for item in baseline:
        for association in source_associations(item):
            key = (association.get("category"), association.get("institution"))
            grouped[key]["baseline_urls"].append(item["url"])
    for item in current:
        for association in source_associations(item):
            key = (association.get("category"), association.get("institution"))
            grouped[key]["current_urls"].append(item["url"])
    changes_by_institution = []
    for (category, institution), values in sorted(grouped.items()):
        removed = sorted(set(values["baseline_urls"]) - set(values["current_urls"]))
        added = sorted(set(values["current_urls"]) - set(values["baseline_urls"]))
        if removed or added:
            changes_by_institution.append({
                "category": category,
                "institution": institution,
                "baseline_only_urls": removed,
                "current_only_urls": added,
            })

    baseline_association_count = sum(len(source_associations(item)) for item in baseline)
    current_association_count = sum(len(source_associations(item)) for item in current)
    return {
        "baseline_commit": baseline_doc["baseline_commit"],
        "baseline_count": len(baseline_by_url),
        "current_count": len(current_by_url),
        "baseline_association_count": baseline_association_count,
        "current_association_count": current_association_count,
        "unchanged_url_count": len(common),
        "baseline_only_count": len(baseline_only),
        "current_only_count": len(current_only),
        "metadata_change_count": len(metadata_changes),
        "institution_change_count": len(changes_by_institution),
        "net_change": len(current_by_url) - len(baseline_by_url),
        "status": "aligned" if not baseline_only and not current_only and not metadata_changes else "scope_review_required",
        "policy": "No source is deleted, merged, or omitted to force the historical count. Shared URLs remain one monitored URL with all institution associations preserved; every URL and association difference remains explicit for review.",
        "baseline_only": baseline_only,
        "current_only": current_only,
        "metadata_changes": metadata_changes,
        "changes_by_institution": changes_by_institution,
    }

def main():
    report = build_report()
    REPORT_PATH.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        "SOURCE INVENTORY RECONCILIATION: "
        f"baseline={report['baseline_count']}; current={report['current_count']}; "
        f"unchanged={report['unchanged_url_count']}; "
        f"baseline_only={report['baseline_only_count']}; "
        f"current_only={report['current_only_count']}; "
        f"metadata_changes={report['metadata_change_count']}; "
        f"institutions_changed={report['institution_change_count']}; "
        f"status={report['status']}"
    )


if __name__ == "__main__":
    main()
