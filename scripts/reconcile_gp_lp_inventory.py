#!/usr/bin/env python3
"""Compare the live source collector with the historical 152-URL baseline."""
import json
from pathlib import Path
try:
    from .weekly_gp_lp_review import collect_sources, load_dashboard_data
except ImportError:
    from weekly_gp_lp_review import collect_sources, load_dashboard_data
ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = ROOT / "data" / "gp_lp_source_inventory_baseline.json"
REPORT_PATH = ROOT / "data" / "gp_lp_source_inventory_reconciliation.json"

def build_report():
    baseline_doc = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    baseline = baseline_doc["sources"]
    current = collect_sources(load_dashboard_data())
    baseline_by_url = {item["url"]: item for item in baseline}
    current_by_url = {item["url"]: item for item in current}
    common = sorted(set(baseline_by_url) & set(current_by_url))
    baseline_only = [baseline_by_url[u] for u in sorted(set(baseline_by_url) - set(current_by_url))]
    current_only = [{
        "category": current_by_url[u].get("category"),
        "institution": current_by_url[u].get("institution"),
        "source_field": current_by_url[u].get("source_field"),
        "source_role": current_by_url[u].get("source_role"),
        "url": u,
    } for u in sorted(set(current_by_url) - set(baseline_by_url))]
    return {
        "baseline_commit": baseline_doc["baseline_commit"],
        "baseline_count": len(baseline_by_url),
        "current_count": len(current_by_url),
        "unchanged_url_count": len(common),
        "baseline_only_count": len(baseline_only),
        "current_only_count": len(current_only),
        "net_change": len(current_by_url) - len(baseline_by_url),
        "status": "aligned" if not baseline_only and not current_only else "scope_review_required",
        "policy": "No source is deleted, merged, or omitted to force the historical count. Every URL difference remains explicit for review.",
        "baseline_only": baseline_only,
        "current_only": current_only,
    }

def main():
    report = build_report()
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("SOURCE INVENTORY RECONCILIATION: "
          f"baseline={report['baseline_count']}; current={report['current_count']}; "
          f"unchanged={report['unchanged_url_count']}; "
          f"baseline_only={report['baseline_only_count']}; "
          f"current_only={report['current_only_count']}; status={report['status']}")

if __name__ == "__main__":
    main()
