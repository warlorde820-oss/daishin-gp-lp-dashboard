"""Unit tests for source-monitor error classification and PDF discovery."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from email.message import Message
from urllib.error import HTTPError
from unittest.mock import patch

from scripts.validate_dashboard import (
    dashboard_fact_fields,
    validate_metric_unit_currency,
)

from scripts.weekly_gp_lp_review import (
    classify_error,
    clear_stale_error_metadata,
    collect_sources,
    apply_registered_fallbacks,
    discover_pdf_links,
    fallback_identity_matches,
    fetch_response,
    ExtractionTimeoutError,
    run_with_total_timeout,
    select_fallback_alternatives,
    select_manual_fallback_alternatives,
    manual_verified_facts_match,
    manual_source_status,
    source_context_for_alternative,
    source_role,
    load_dashboard_data,
    get_retry_after_seconds,
    redirect_error_details,
)

class SourceMonitorTests(unittest.TestCase):
    def test_verified_fact_dashboard_fields_are_category_aware(self):
        gp = dashboard_fact_fields("GP")
        lp = dashboard_fact_fields("LP")
        self.assertEqual(gp["report_url"], "Latest GP Report URL")
        self.assertEqual(gp["report_date"], "Latest GP Report Date")
        self.assertEqual(gp["aum_value"], "Firm AUM (USD bn)")
        self.assertEqual(lp["group"], "lps")
        self.assertEqual(lp["report_url"], "Latest LP Report URL")
        self.assertEqual(lp["report_date"], "Latest LP Report Date")
        self.assertEqual(lp["aum_value"], "Institutional AUM")
        with self.assertRaises(ValueError):
            dashboard_fact_fields("OTHER")

    def test_verified_metric_currency_and_units_are_checked_for_all_mapped_metrics(self):
        row = {"AUM Currency": "KRW tn"}
        validate_metric_unit_currency(
            row,
            {"name": "Investment assets", "currency": "KRW", "unit": "tn"},
            "Investment Assets (KRW tn)",
            "Example LP",
        )
        validate_metric_unit_currency(
            {},
            {"name": "Alternative asset share", "unit": "%"},
            "Alternative Assets (% of Total Assets)",
            "Example LP",
        )
        with self.assertRaisesRegex(ValueError, "currency mismatch"):
            validate_metric_unit_currency(
                {"AUM Currency": "USD bn"},
                {"name": "Investment assets", "currency": "KRW", "unit": "tn"},
                "Investment Assets (KRW tn)",
                "Example LP",
            )
        with self.assertRaisesRegex(ValueError, "percentage metric"):
            validate_metric_unit_currency(
                {},
                {"name": "Alternative asset share", "unit": "%"},
                "Alternative Assets (KRW tn)",
                "Example LP",
            )

    def test_latest_report_field_does_not_turn_contact_page_into_primary_report(self):
        self.assertEqual(
            source_role(
                "Latest GP Report URL",
                "https://www.example-capital.com/contact",
                "Example Capital",
            ),
            ("contact_ir", "low"),
        )

    def test_direct_report_pdf_is_primary_and_library_page_is_official_source(self):
        self.assertEqual(
            source_role(
                "Latest GP Report URL",
                "https://issuer.example.com/reports/q3-2026.pdf",
                "Example Capital",
            ),
            ("primary_report", "high"),
        )
        self.assertEqual(
            source_role(
                "Latest GP Report URL",
                "https://issuer.example.com/financial-information/quarterly-results",
                "Example Capital",
            ),
            ("official_source", "medium"),
        )

    def test_collector_prioritizes_verified_report_over_contact_url(self):
        sources = collect_sources(
            {
                "gps": [{
                    "GP Name": "Example Capital",
                    "Latest GP Report URL": "https://issuer.example.com/contact",
                    "Source": "https://issuer.example.com/reports/q3-2026.pdf",
                    "Homepage": "https://issuer.example.com",
                }],
                "lps": [],
            },
            registry={},
        )
        self.assertEqual(
            [item["url"] for item in sources],
            [
                "https://issuer.example.com/reports/q3-2026.pdf",
                "https://issuer.example.com/contact",
            ],
        )
        self.assertEqual(sources[0]["source_role"], "primary_report")
        self.assertEqual(sources[1]["source_role"], "contact_ir")

    def test_same_host_without_brand_or_legal_identity_is_not_enough(self):
        source = {"institution": "Example Mutual Association"}
        alternative = {"url": "https://sharedportal.example.com/disclosures"}
        self.assertFalse(fallback_identity_matches(
            source,
            "https://sharedportal.example.com/primary",
            alternative,
            {"_content_sample": "Investor relations contact and quarterly results"},
        ))

    def test_identity_match_rejects_single_generic_word(self):
        source = {
            "institution": "Korea Investment Corporation",
            "identity_terms": ["KIC"],
        }
        alternative = {"url": "https://reports.example.com/q3"}
        self.assertFalse(fallback_identity_matches(
            source,
            "https://primary.example.com/report",
            alternative,
            {"_content_sample": "Korea investment performance and capital markets"},
        ))

    def test_manual_source_status_distinguishes_content_from_fact_verification(self):
        self.assertEqual(
            manual_source_status("manual_browser_verified"),
            "manual_source_content_verified_fact_review_pending",
        )
        self.assertEqual(
            manual_source_status("manual_official_url"),
            "manual_content_not_verified",
        )
        self.assertEqual(
            manual_source_status("manual_browser_verified", facts_verified=True),
            "manual_verified_dashboard_data",
        )

    def test_manual_browser_sources_are_not_automatically_fetched(self):
        source = {
            "source_role": "primary_report",
            "alternative_sources": [
                {
                    "url": "https://issuer.example.com/q3-2026.pdf",
                    "source_role": "official_source",
                    "source_type": "issuer_quarterly_results_pdf",
                    "access_mode": "manual_browser_verified",
                },
                {
                    "url": "https://issuer.example.com/contact",
                    "source_role": "contact_ir",
                    "source_type": "issuer_investor_relations",
                },
            ],
        }
        self.assertEqual(
            [item["url"] for item in select_fallback_alternatives(source)],
            [],
        )
        self.assertEqual(
            [item["url"] for item in select_manual_fallback_alternatives(source)],
            ["https://issuer.example.com/q3-2026.pdf"],
        )

    def test_manual_verified_fact_match_requires_same_entity_period_and_official_pdf(self):
        source = {
            "category": "GP",
            "institution": "Example Capital",
            "url": "https://ir.example.com/q3-results",
            "source_type": "issuer_press_release",
            "published_at": "2026-10-29",
            "access_mode": "manual_official_url",
        }
        alternative = {
            "url": "https://ir.example.com/q3-results.pdf",
            "source_type": "issuer_quarterly_results_pdf",
            "published_at": "2026-10-29",
            "access_mode": "manual_browser_verified",
        }
        registry = {
            "Example Capital": {
                "sources": [
                    {
                        "url": source["url"],
                        "source_role": "official_source",
                        "source_type": "issuer_press_release",
                        "published_at": "2026-10-29",
                    },
                    {
                        **alternative,
                        "source_role": "official_source",
                    },
                ],
                "verified_facts": {
                    "category": "GP",
                    "reporting_period": "Q3 2026",
                    "period_end": "2026-09-30",
                    "published_at": "2026-10-29",
                    "latest_status": "latest_verified_q3_2026",
                    "dashboard_source_url": source["url"],
                    "dashboard_source_type": "issuer_press_release",
                    "authoritative_source_url": alternative["url"],
                    "authoritative_source_type": "issuer_quarterly_results_pdf",
                    "metrics": [{"name": "AUM", "value": 12.3, "currency": "USD", "unit": "bn"}],
                },
            }
        }
        self.assertTrue(manual_verified_facts_match(source, registry=registry))
        self.assertTrue(manual_verified_facts_match(source, alternative, registry))
        wrong_period = {
            "Example Capital": {
                **registry["Example Capital"],
                "verified_facts": {
                    **registry["Example Capital"]["verified_facts"],
                    "period_end": None,
                },
            }
        }
        self.assertFalse(manual_verified_facts_match(source, registry=wrong_period))

    def test_generic_disclosure_index_is_not_misclassified_as_primary_report(self):
        self.assertEqual(
            source_role(
                "Latest LP Report URL",
                "https://alio.go.kr/organ/organDisclosureDtl.do?apbaId=C0089",
                "Korea Workers Compensation Service",
            ),
            ("official_source", "medium"),
        )
        self.assertEqual(
            source_role(
                "Latest LP Report URL",
                "https://alio.go.kr/item/itemReportTerm.do?apbaId=C0089&reportFormRootNo=2020",
                "Korea Workers Compensation Service",
            ),
            ("primary_report", "high"),
        )

    def test_nested_deadline_preserves_outer_source_exception(self):
        import time

        started = time.monotonic()
        with self.assertRaises(ExtractionTimeoutError):
            run_with_total_timeout(
                lambda: run_with_total_timeout(
                    lambda: time.sleep(0.2),
                    0.5,
                    timeout_exception=TimeoutError,
                    timeout_label="Inner request",
                ),
                0.02,
                timeout_exception=ExtractionTimeoutError,
                timeout_label="Source fingerprint",
            )
        self.assertLess(time.monotonic() - started, 0.15)

    def test_manual_browser_sources_are_not_automatically_fetched(self):
        source = {
            "source_role": "primary_report",
            "alternative_sources": [
                {
                    "url": "https://issuer.example.com/q3-2026.pdf",
                    "source_role": "official_source",
                    "source_type": "issuer_quarterly_results_pdf",
                    "access_mode": "manual_browser_verified",
                },
                {
                    "url": "https://issuer.example.com/contact",
                    "source_role": "contact_ir",
                    "source_type": "issuer_investor_relations",
                },
            ],
        }
        self.assertEqual(
            [item["url"] for item in select_fallback_alternatives(source)],
            [],
        )
        self.assertEqual(
            [item["url"] for item in select_manual_fallback_alternatives(source)],
            ["https://issuer.example.com/q3-2026.pdf"],
        )

    def test_manual_verified_fact_match_requires_same_entity_period_and_official_pdf(self):
        source = {
            "category": "GP",
            "institution": "Example Capital",
            "url": "https://ir.example.com/q3-results",
            "source_type": "issuer_press_release",
            "published_at": "2026-10-29",
            "access_mode": "manual_official_url",
        }
        alternative = {
            "url": "https://ir.example.com/q3-results.pdf",
            "source_type": "issuer_quarterly_results_pdf",
            "published_at": "2026-10-29",
            "access_mode": "manual_browser_verified",
        }
        registry = {
            "Example Capital": {
                "sources": [
                    {
                        "url": source["url"],
                        "source_role": "official_source",
                        "source_type": "issuer_press_release",
                        "published_at": "2026-10-29",
                    },
                    {**alternative, "source_role": "official_source"},
                ],
                "verified_facts": {
                    "category": "GP",
                    "reporting_period": "Q3 2026",
                    "period_end": "2026-09-30",
                    "published_at": "2026-10-29",
                    "latest_status": "latest_verified_q3_2026",
                    "dashboard_source_url": source["url"],
                    "dashboard_source_type": "issuer_press_release",
                    "authoritative_source_url": alternative["url"],
                    "authoritative_source_type": "issuer_quarterly_results_pdf",
                    "metrics": [{"name": "AUM", "value": 12.3, "currency": "USD", "unit": "bn"}],
                },
            }
        }
        self.assertTrue(manual_verified_facts_match(source, registry=registry))
        self.assertTrue(manual_verified_facts_match(source, alternative, registry))
        wrong_period = {
            "Example Capital": {
                **registry["Example Capital"],
                "verified_facts": {
                    **registry["Example Capital"]["verified_facts"],
                    "period_end": None,
                },
            }
        }
        self.assertFalse(manual_verified_facts_match(source, registry=wrong_period))

    def test_generic_disclosure_index_is_not_misclassified_as_primary_report(self):
        self.assertEqual(
            source_role(
                "Latest LP Report URL",
                "https://alio.go.kr/organ/organDisclosureDtl.do?apbaId=C0089",
                "Korea Workers Compensation Service",
            ),
            ("official_source", "medium"),
        )
        self.assertEqual(
            source_role(
                "Latest LP Report URL",
                "https://alio.go.kr/item/itemReportTerm.do?apbaId=C0089&reportFormRootNo=2020",
                "Korea Workers Compensation Service",
            ),
            ("primary_report", "high"),
        )

    def test_nested_deadline_preserves_outer_source_exception(self):
        import time

        started = time.monotonic()
        with self.assertRaises(ExtractionTimeoutError):
            run_with_total_timeout(
                lambda: run_with_total_timeout(
                    lambda: time.sleep(0.2),
                    0.5,
                    timeout_exception=TimeoutError,
                    timeout_label="Inner request",
                ),
                0.02,
                timeout_exception=ExtractionTimeoutError,
                timeout_label="Source fingerprint",
            )
        self.assertLess(time.monotonic() - started, 0.15)

    def test_registry_metadata_enriches_existing_dashboard_alternatives(self):
        url = "https://issuer.example.com/q3-2026.pdf"
        source = {
            "category": "GP",
            "institution": "Example Capital",
            "url": "https://issuer.example.com/q3-results",
            "source_role": "primary_report",
            "alternative_sources": [{
                "url": url,
                "source_role": "official_source",
                "source_field": "Source",
            }],
        }
        registry = {
            "Example Capital": {
                "identity_terms": ["Example Capital"],
                "sources": [{
                    "url": url,
                    "source_role": "official_source",
                    "source_type": "issuer_quarterly_results_pdf",
                    "access_mode": "manual_browser_verified",
                    "published_at": "2026-10-29",
                    "verified_at": "2026-12-28",
                }],
            }
        }
        attached = apply_registered_fallbacks([source], registry)[0]
        alternative = attached["alternative_sources"][0]
        self.assertEqual(alternative["access_mode"], "manual_browser_verified")
        self.assertEqual(alternative["source_type"], "issuer_quarterly_results_pdf")
        self.assertNotIn(url, {
            item["url"] for item in select_fallback_alternatives(attached)
        })
        self.assertIn(url, {
            item["url"] for item in select_manual_fallback_alternatives(attached)
        })

    def test_nonfinancial_pdf_is_not_primary_without_verified_report_type(self):
        self.assertEqual(
            source_role(
                "Latest GP Report URL",
                "https://adamantem.com.au/wp-content/uploads/2026/10/Sustainability-Report-2026.pdf",
                "Adamantem",
            ),
            ("official_source", "medium"),
        )
        self.assertEqual(
            source_role(
                "Latest GP Report URL",
                "https://issuer.example.com/download?id=abc",
                "Example Capital",
                registry={
                    "Example Capital": {
                        "sources": [{
                            "url": "https://issuer.example.com/download?id=abc",
                            "source_type": "issuer_quarterly_results_pdf",
                        }]
                    }
                },
            ),
            ("primary_report", "high"),
        )

    def test_shared_official_portal_retains_all_institution_associations(self):
        shared = "https://pub.insure.or.kr/mngtDis/mngtDis/list.do"
        sources = collect_sources(
            {
                "gps": [],
                "lps": [
                    {"LP Name (EN)": "Insurer A", "Latest LP Report URL": shared},
                    {"LP Name (EN)": "Insurer B", "Latest LP Report URL": shared},
                ],
            },
            registry={},
        )
        self.assertEqual(len(sources), 1)
        self.assertEqual(
            {item["institution"] for item in sources[0]["associations"]},
            {"Insurer A", "Insurer B"},
        )
        self.assertEqual(sources[0]["association_count"], 2)

    def test_shared_portal_keeps_registry_alternatives_per_institution(self):
        shared = "https://pub.insure.or.kr/mngtDis/mngtDis/list.do"
        registry = {
            "Insurer A": {
                "identity_terms": ["보험사A"],
                "sources": [{
                    "url": "https://insurer-a.example.com/disclosure",
                    "source_role": "official_source",
                    "source_type": "official_management_disclosure",
                }],
            },
            "Insurer B": {
                "identity_terms": ["보험사B"],
                "sources": [{
                    "url": "https://insurer-b.example.com/disclosure",
                    "source_role": "official_source",
                    "source_type": "official_management_disclosure",
                }],
            },
        }
        sources = collect_sources(
            {
                "gps": [],
                "lps": [
                    {"LP Name (EN)": "Insurer A", "Latest LP Report URL": shared},
                    {"LP Name (EN)": "Insurer B", "Latest LP Report URL": shared},
                ],
            },
            registry=registry,
        )
        attached = apply_registered_fallbacks(sources, registry)[0]
        pairs = {
            (item["for_institution"], item["url"])
            for item in attached["alternative_sources"]
        }
        self.assertIn(("Insurer A", "https://insurer-a.example.com/disclosure"), pairs)
        self.assertIn(("Insurer B", "https://insurer-b.example.com/disclosure"), pairs)
        b_alt = next(
            item for item in attached["alternative_sources"]
            if item.get("for_institution") == "Insurer B"
        )
        self.assertEqual(
            source_context_for_alternative(attached, b_alt)["institution"],
            "Insurer B",
        )

    def test_primary_report_never_uses_secondary_news_as_fallback(self):
        source = {
            "source_role": "primary_report",
            "alternative_sources": [{
                "url": "https://www.einfomax.co.kr/news/example",
                "source_role": "secondary_news",
                "source_type": "reputable_news_article",
            }],
        }

        self.assertEqual(select_fallback_alternatives(source), [])

    def test_primary_report_uses_registered_official_source(self):
        source = {
            "source_role": "primary_report",
            "alternative_sources": [{
                "url": "https://issuer.example.com/investors/results",
                "source_role": "official_source",
                "source_type": "issuer_press_release",
            }],
        }

        selected = select_fallback_alternatives(source)

        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["source_role"], "official_source")

    def test_secondary_news_is_never_an_automatic_fallback_for_homepage(self):
        source = {
            "source_role": "homepage",
            "alternative_sources": [{
                "url": "https://news.example.com/institution-results",
                "source_role": "secondary_news",
                "source_type": "reputable_financial_news_article",
            }],
        }

        self.assertEqual(select_fallback_alternatives(source), [])

    def test_registered_official_fallbacks_are_attached_without_overwriting_master_data(self):
        sources = [{
            "institution": "Blackstone",
            "url": "https://www.sec.gov/blocked",
            "identity_terms": [],
            "alternative_sources": [],
        }]
        registry = {
            "Blackstone": {
                "identity_terms": ["Blackstone"],
                "sources": [{
                    "url": "https://www.blackstone.com/news/press/q3-2026/",
                    "source_role": "official_source",
                    "source_type": "issuer_press_release",
                    "published_at": "2026-10-22",
                }],
            }
        }

        result = apply_registered_fallbacks(sources, registry)

        self.assertEqual(result[0]["url"], "https://www.sec.gov/blocked")
        self.assertIn("Blackstone", result[0]["identity_terms"])
        self.assertEqual(
            result[0]["alternative_sources"][0]["source_type"],
            "issuer_press_release",
        )

    def test_registered_official_fallbacks_skip_duplicate_and_invalid_urls(self):
        sources = [{
            "institution": "TPG",
            "url": "https://example.com/report",
            "identity_terms": [],
            "alternative_sources": [{
                "url": "https://tpg.example/ir",
                "source_role": "official_source",
            }],
        }]
        registry = {
            "TPG": {
                "sources": [
                    {"url": "https://tpg.example/ir"},
                    {"url": "javascript:alert(1)"},
                ]
            }
        }

        result = apply_registered_fallbacks(sources, registry)

        self.assertEqual(len(result[0]["alternative_sources"]), 1)

    def test_total_request_deadline_bounds_stalled_request(self):
        import threading
        import time

        def stalled_open(*args, **kwargs):
            threading.Event().wait(0.2)
            return None

        with patch("scripts.weekly_gp_lp_review.urlopen", side_effect=stalled_open), \
             patch("scripts.weekly_gp_lp_review.MAX_TOTAL_REQUEST_SECONDS", 0.02), \
             patch("scripts.weekly_gp_lp_review.MAX_RETRIES", 0):
            started = time.monotonic()
            with self.assertRaises(TimeoutError):
                fetch_response("https://slow.example.com/report")
            self.assertLess(time.monotonic() - started, 0.15)

    def test_retry_after_seconds_are_not_shortened(self):
        headers = Message()
        headers["Retry-After"] = "60"
        error = HTTPError(
            "https://example.com", 429, "Too Many Requests", headers, None
        )
        self.assertEqual(get_retry_after_seconds(error), 60.0)

    def test_long_retry_after_defers_request_instead_of_retrying_early(self):
        headers = Message()
        headers["Retry-After"] = "120"
        error = HTTPError(
            "https://example.com", 429, "Too Many Requests", headers, None
        )
        with patch("scripts.weekly_gp_lp_review.urlopen", side_effect=error) as mocked:
            with self.assertRaises(HTTPError):
                fetch_response("https://example.com")
        self.assertEqual(mocked.call_count, 1)

    def test_307_redirect_diagnostics_preserve_location_header(self):
        headers = Message()
        headers["Location"] = "https://www.example.com/canonical"
        error = HTTPError(
            "https://example.com/old", 307, "Temporary Redirect", headers, None
        )

        details = redirect_error_details(error)

        self.assertEqual(details["redirect_from_url"], "https://example.com/old")
        self.assertEqual(
            details["redirect_location"], "https://www.example.com/canonical"
        )

    def test_non_redirect_errors_have_no_redirect_diagnostics(self):
        error = HTTPError("https://example.com", 403, "Forbidden", Message(), None)
        self.assertEqual(redirect_error_details(error), {})

    def test_successful_check_clears_stale_error_metadata(self):
        record = {
            "institution": "Example GP",
            "sha256": "abc123",
            "last_error": "HTTP Error 403: Forbidden",
            "last_error_type": "http_403_forbidden",
            "error_group": "http",
            "fallback_attempted": True,
            "fallback_status": "all_alternatives_failed",
            "fallback_errors": [{"error": "timeout"}],
            "fallback_success_url": None,
            "fallback_for_url": "https://example.com/old",
        }

        cleaned = clear_stale_error_metadata(record)

        self.assertEqual(cleaned["institution"], "Example GP")
        self.assertEqual(cleaned["sha256"], "abc123")
        for key in (
            "last_error",
            "last_error_type",
            "error_group",
            "fallback_attempted",
            "fallback_status",
            "fallback_errors",
            "fallback_success_url",
            "fallback_for_url",
        ):
            self.assertNotIn(key, cleaned)

    def test_textless_html_is_counted_as_extraction_error(self):
        exc = RuntimeError(
            "HTML page had no extractable text and no usable linked PDF; "
            "direct document URL or browser rendering is required"
        )
        self.assertEqual(classify_error(exc), "html_extraction_empty")

    def test_pdf_without_text_is_classified_separately(self):
        exc = RuntimeError(
            "PDF contains no extractable text; OCR is required"
        )
        self.assertEqual(classify_error(exc), "pdf_extraction_error")

    def test_encrypted_pdf_has_its_own_classification(self):
        exc = RuntimeError("PDF is encrypted and cannot be read")
        self.assertEqual(classify_error(exc), "pdf_encrypted")

    def test_certificate_verification_failure_is_not_retried(self):
        from urllib.error import URLError
        import ssl
        from scripts.weekly_gp_lp_review import is_retryable_network_error

        error = URLError(ssl.SSLCertVerificationError(
            "CERTIFICATE_VERIFY_FAILED: certificate verify failed"
        ))
        self.assertFalse(is_retryable_network_error(error))

    def test_hostname_mismatch_is_not_retried(self):
        import ssl
        from scripts.weekly_gp_lp_review import is_retryable_network_error

        error = ssl.SSLError(
            "certificate verify failed: Hostname mismatch"
        )
        self.assertFalse(is_retryable_network_error(error))

    def test_transient_tls_eof_remains_retryable(self):
        import ssl
        from scripts.weekly_gp_lp_review import is_retryable_network_error

        self.assertTrue(is_retryable_network_error(
            ssl.SSLError("TLS/SSL connection has been closed (EOF)")
        ))

    def test_registered_alternative_is_eligible_even_if_monitored_separately(self):
        source = {
            "url": "https://example.com/annual-report",
            "source_role": "primary_report",
            "alternative_sources": [
                {
                    "source_field": "Source",
                    "source_role": "official_source",
                    "url": "https://example.com/investor-relations",
                },
                {
                    "source_field": "Homepage",
                    "source_role": "homepage",
                    "url": "https://example.com",
                },
            ],
        }

        alternatives = select_fallback_alternatives(source)

        self.assertEqual(
            [item["url"] for item in alternatives],
            ["https://example.com/investor-relations"],
        )

    def test_primary_report_does_not_downgrade_to_homepage(self):
        source = {
            "url": "https://example.com/report",
            "source_role": "primary_report",
            "alternative_sources": [
                {
                    "source_field": "Homepage",
                    "source_role": "homepage",
                    "url": "https://example.com",
                }
            ],
        }
        self.assertEqual(select_fallback_alternatives(source), [])

    def test_cross_host_fallback_requires_institution_identity(self):
        source = {"institution": "Ares Management"}
        alternative = {"url": "https://ir.example.net/reports"}
        self.assertTrue(fallback_identity_matches(
            source,
            "https://www.aresmgmt.com/investors",
            alternative,
            {"_content_sample": "Ares Management quarterly results"},
        ))
        self.assertFalse(fallback_identity_matches(
            source,
            "https://www.aresmgmt.com/investors",
            alternative,
            {"_content_sample": "Example Holdings quarterly results"},
        ))

    def test_same_host_fallback_does_not_require_repeated_brand_text(self):
        source = {"institution": "Ares Management"}
        alternative = {"url": "https://www.aresmgmt.com/contact"}
        self.assertTrue(fallback_identity_matches(
            source,
            "https://www.aresmgmt.com/investors",
            alternative,
            {"_content_sample": "Investor relations contact"},
        ))

    def test_pdf_response_limit_is_larger_than_html_limit(self):
        class FakeResponse:
            def __init__(self, body, content_type, url):
                self.status = 200
                self.headers = {"Content-Type": content_type}
                self.body = body
                self.url = url
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def geturl(self):
                return self.url
            def read(self, limit):
                return self.body[:limit]

        pdf_url = "https://example.com/quarterly-report.pdf"
        pdf_body = b"%PDF-123456"
        with patch("scripts.weekly_gp_lp_review.urlopen",
                   side_effect=lambda request, timeout: FakeResponse(pdf_body, "application/pdf", pdf_url)), \
             patch("scripts.weekly_gp_lp_review.MAX_BYTES", 4), \
             patch("scripts.weekly_gp_lp_review.MAX_PDF_BYTES", 32):
            response = fetch_response(pdf_url)
        self.assertEqual(response["body"], pdf_body)
        self.assertEqual(response["content_type"], "application/pdf")

        html_url = "https://example.com/large-page"
        html_body = b"<html>large</html>"
        with patch("scripts.weekly_gp_lp_review.urlopen",
                   side_effect=lambda request, timeout: FakeResponse(html_body, "text/html", html_url)), \
             patch("scripts.weekly_gp_lp_review.MAX_BYTES", 4), \
             patch("scripts.weekly_gp_lp_review.MAX_PDF_BYTES", 32):
            with self.assertRaisesRegex(RuntimeError, "size limit") as caught:
                fetch_response(html_url)
        self.assertEqual(classify_error(caught.exception), "response_too_large")

    def test_manual_official_access_metadata_is_propagated_to_scan_records(self):
        registry = json.loads(
            (Path(__file__).resolve().parents[1] / "data" /
             "gp_lp_official_fallbacks.json").read_text(encoding="utf-8")
        )
        sources = collect_sources(load_dashboard_data(), registry=registry)
        by_url = {source["url"]: source for source in sources}
        expected = {
            "https://www.blackstone.com/news/press/blackstone-reports-third-quarter-2026-earnings/": "manual_browser_verified",
            "https://tpginc.gcs-web.com/news-releases/news-release-details/tpg-reports-third-quarter-2026-results": "manual_official_url",
            "https://www.sec.gov/Archives/edgar/data/1527166/000152716626000049/cg202609308-kexx991.htm": "manual_official_url",
            "https://warburgpincus.com/2026/12/17/warburg-pincus-iconiq-and-justin-kalifowitz-announce-strategic-partnership-volume-i/": "manual_browser_verified",
            "https://clearlake.com/news/clearlake-capital-to-make-strategic-growth-investment-in-troon-the-global-leader-in-golf-and-club-hospitality/": "manual_browser_verified",
            "https://www.gtcr.com/gtcr-announces-15-7-billion-fund-xv/": "manual_browser_verified",
            "https://news.kyobo.com/%EA%B5%90%EB%B3%B4%EC%83%9D%EB%AA%85-2026-3%EB%B6%84%EA%B8%B0-%EC%8B%A4%EC%A0%81-%EC%84%A4%EB%AA%85%EC%9E%90%EB%A3%8C/": "manual_browser_verified",
            "https://adamantem.com.au/wp-content/uploads/2026/10/Sustainability-Report-2026.pdf": "manual_official_url",
        }
        for url, access_mode in expected.items():
            self.assertEqual(by_url[url]["access_mode"], access_mode, url)

    def test_tpg_and_carlyle_use_official_same_period_ir_alternatives(self):
        registry = json.loads(
            (Path(__file__).resolve().parents[1] / "data" /
             "gp_lp_official_fallbacks.json").read_text(encoding="utf-8")
        )
        expected = {
            "TPG": (
                "https://shareholders.tpg.com/static-files/01537002-29ae-4ca7-8a76-9bbbb4d8ec7f",
                "2026-10-29",
            ),
            "The Carlyle Group": (
                "https://ir.carlyle.com/static-files/7e5b2780-13de-454a-a2bb-63609082d828",
                "2026-11-05",
            ),
            "Blackstone": (
                "https://www.blackstone.com/wp-content/uploads/sites/2/2026/10/Blackstone3Q26EarningsPressRelease.pdf",
                "2026-10-22",
            ),
        }
        primary_urls = {
            "TPG": "https://tpginc.gcs-web.com/news-releases/news-release-details/tpg-reports-third-quarter-2026-results",
            "The Carlyle Group": "https://www.sec.gov/Archives/edgar/data/1527166/000152716626000049/cg202609308-kexx991.htm",
            "Blackstone": "https://www.blackstone.com/news/press/blackstone-reports-third-quarter-2026-earnings/",
        }
        for institution, (url, published_at) in expected.items():
            entry = registry[institution]
            alternative = next(item for item in entry["sources"] if item["url"] == url)
            self.assertEqual(alternative["source_role"], "official_source")
            self.assertEqual(alternative["published_at"], published_at)
            primary = next(item for item in entry["sources"] if item["url"] == primary_urls[institution])
            attached = apply_registered_fallbacks(
                [{
                    "category": "GP",
                    "institution": institution,
                    "url": primary_urls[institution],
                    "source_role": "primary_report",
                    "source_type": primary["source_type"],
                    "published_at": primary["published_at"],
                    "access_mode": primary["access_mode"],
                    "alternative_sources": [],
                }],
                registry=registry,
            )
            automatic_urls = {
                item["url"] for item in select_fallback_alternatives(attached[0])
            }
            manual_alternatives = select_manual_fallback_alternatives(attached[0])
            manual_urls = {item["url"] for item in manual_alternatives}
            self.assertNotIn(url, automatic_urls)
            self.assertIn(url, manual_urls)
            selected = next(item for item in manual_alternatives if item["url"] == url)
            self.assertTrue(manual_verified_facts_match(attached[0], selected, registry))

    def test_news_media_hosts_are_secondary_even_if_registry_says_official(self):
        news_url = "https://www.prnewswire.com/news-releases/example-issuer-release-302000001.html"
        official_url = "https://www.gtcr.com/gtcr-announces-15-7-billion-fund-xv/"
        registry = {
            "GTCR": {
                "sources": [{
                    "url": news_url,
                    "source_role": "official_source",
                    "source_type": "issuer_distributed_press_release",
                }]
            }
        }
        sources = collect_sources(
            {"gps": [{
                "GP Name": "GTCR",
                "Latest GP Report URL": news_url,
                "Source": official_url,
            }], "lps": []},
            registry=registry,
        )
        self.assertEqual([item["url"] for item in sources], [official_url])
        self.assertEqual(
            source_role("Latest GP Report URL", news_url, "GTCR", registry),
            ("secondary_news", "low"),
        )
        attached = apply_registered_fallbacks(
            [{
                "institution": "GTCR",
                "url": official_url,
                "source_role": "primary_report",
                "alternative_sources": [],
            }],
            registry=registry,
        )
        self.assertEqual(
            attached[0]["alternative_sources"][0]["source_role"],
            "secondary_news",
        )
        self.assertEqual(select_fallback_alternatives(attached[0]), [])

    def test_total_timeout_interrupts_cpu_bound_extraction(self):
        import time

        def busy_parse():
            while True:
                pass

        started = time.monotonic()
        with self.assertRaises(ExtractionTimeoutError):
            run_with_total_timeout(
                busy_parse,
                0.05,
                timeout_exception=ExtractionTimeoutError,
                timeout_label="Source fingerprint",
            )
        self.assertLess(time.monotonic() - started, 0.5)

    def test_source_fingerprint_deadline_bounds_slow_pdf_or_html_extraction(self):
        import threading
        import time

        started = time.monotonic()
        with self.assertRaises(ExtractionTimeoutError) as caught:
            run_with_total_timeout(
                lambda: threading.Event().wait(0.2),
                0.02,
                timeout_exception=ExtractionTimeoutError,
                timeout_label="Source fingerprint",
            )
        self.assertEqual(classify_error(caught.exception), "source_fingerprint_deadline")
        self.assertLess(time.monotonic() - started, 0.15)

    def test_socket_timeout_is_not_retried_before_using_official_alternative(self):
        with patch(
            "scripts.weekly_gp_lp_review.urlopen",
            side_effect=TimeoutError("The read operation timed out"),
        ) as mocked, patch("scripts.weekly_gp_lp_review.MAX_RETRIES", 2):
            with self.assertRaises(TimeoutError):
                fetch_response("https://slow.example.com/report")
        self.assertEqual(mocked.call_count, 1)

    def test_shared_disclosure_host_requires_exact_institution_identity(self):
        source = {"institution": "Ares Management"}
        alternative = {
            "url": "https://www.sec.gov/Archives/edgar/data/1176948/report.htm"
        }
        self.assertFalse(fallback_identity_matches(
            source,
            "https://www.sec.gov/Archives/edgar/data/1176948/primary.htm",
            alternative,
            {"_content_sample": "Quarterly financial results and disclosures"},
        ))
        self.assertTrue(fallback_identity_matches(
            source,
            "https://www.sec.gov/Archives/edgar/data/1176948/primary.htm",
            alternative,
            {"_content_sample": "Ares Management Corporation quarterly results"},
        ))

    def test_cross_host_fallback_accepts_local_language_identity_alias(self):
        source = {
            "institution": "Korea Hydro & Nuclear Power",
            "identity_terms": ["한국수력원자력"],
        }
        alternative = {"url": "https://disclosure.example.kr/khnp"}
        self.assertTrue(fallback_identity_matches(
            source,
            "https://www.khnp.co.kr/investors",
            alternative,
            {"_content_sample": "한국수력원자력 경영공시 안내"},
        ))

    def test_registered_secondary_news_in_latest_report_field_is_not_primary(self):
        news_url = "https://news.example.kr/manager-q3-results"
        sources = collect_sources(
            {
                "gps": [],
                "lps": [{
                    "LP Name (EN)": "Example Mutual Association",
                    "Latest LP Report URL": news_url,
                }],
            },
            registry={
                "Example Mutual Association": {
                    "sources": [{
                        "url": news_url,
                        "source_role": "secondary_news",
                    }]
                }
            },
        )
        # A news-only report field must not enter the official source scan.
        self.assertEqual(sources, [])

    def test_secondary_news_does_not_consume_two_source_limit(self):
        news_url = "https://news.example.kr/manager-q3-results"
        official_url = "https://issuer.example.kr/disclosures/q3-2026"
        homepage_url = "https://issuer.example.kr"
        sources = collect_sources(
            {
                "gps": [],
                "lps": [{
                    "LP Name (EN)": "Example Mutual Association",
                    "Latest LP Report URL": news_url,
                    "Source": official_url,
                    "Homepage": homepage_url,
                }],
            },
            registry={
                "Example Mutual Association": {
                    "sources": [{
                        "url": news_url,
                        "source_role": "secondary_news",
                    }]
                }
            },
        )
        self.assertEqual(
            [item["url"] for item in sources],
            [official_url, homepage_url],
        )
        self.assertTrue(all(
            item["source_role"] != "secondary_news" for item in sources
        ))
        self.assertTrue(all(
            any(alt["url"] == news_url and
                alt["source_role"] == "secondary_news"
                for alt in item["alternative_sources"])
            for item in sources
        ))

    def test_registered_official_url_in_latest_report_field_remains_primary(self):
        official_url = "https://disclosure.example.kr/reports/q3-2026.pdf"
        sources = collect_sources(
            {
                "gps": [{
                    "GP Name": "Example Capital",
                    "Latest GP Report URL": official_url,
                }],
                "lps": [],
            },
            registry={
                "Example Capital": {
                    "sources": [{
                        "url": official_url,
                        "source_role": "official_source",
                    }]
                }
            },
        )
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["source_role"], "primary_report")
        self.assertEqual(sources[0]["review_priority"], "high")

    def test_collect_sources_preserves_korean_institution_name_for_identity(self):
        sources = collect_sources({
            "gps": [],
            "lps": [{
                "LP Name (EN)": "Korea Hydro & Nuclear Power",
                "LP Name (KR)": "한국수력원자력",
                "Latest LP Report URL": "https://www.khnp.co.kr/report",
            }],
        })
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["identity_terms"], ["한국수력원자력"])

    def test_pdf_discovery_keeps_same_host_only_and_limits_results(self):
        html = """
        <html><body>
          <a href="/reports/annual-report.pdf">Annual report</a>
          <a href="https://cdn.example.net/quarterly.pdf">Quarterly report</a>
          <a href="/files/other.pdf">Other attachment</a>
          <a href="/files/financial-results.pdf">Financial results</a>
          <a href="/files/disclosure.pdf">Disclosure</a>
          <a href="/files/extra.pdf">Extra report</a>
        </body></html>
        """
        links = discover_pdf_links(
            html.encode("utf-8"),
            "text/html; charset=utf-8",
            "https://example.com/investors/"
        )
        self.assertLessEqual(len(links), 1)
        self.assertTrue(all(url.startswith("https://example.com/") for url in links))
        self.assertNotIn("https://cdn.example.net/quarterly.pdf", links)
        # With a one-document budget, current financial results outrank an
        # annual report and generic disclosure attachments.
        self.assertEqual(
            links,
            ["https://example.com/files/financial-results.pdf"],
        )

    def test_dashboard_separates_gp_news_syndication_from_official_release(self):
        data = load_dashboard_data()
        expected = {
            "Warburg Pincus": (
                "https://www.prnewswire.com/news-releases/warburg-pincus-iconiq-and-justin-kalifowitz-announce-strategic-partnership-volume-i-302969638.html",
                "https://warburgpincus.com/2026/12/17/warburg-pincus-iconiq-and-justin-kalifowitz-announce-strategic-partnership-volume-i/",
            ),
            "Clearlake Capital": (
                "https://www.businesswire.com/news/home/20261209694327/en/Clearlake-Capital-to-Make-Strategic-Growth-Investment-in-Troon-the-Global-Leader-in-Golf-and-Club-Hospitality",
                "https://clearlake.com/news/clearlake-capital-to-make-strategic-growth-investment-in-troon-the-global-leader-in-golf-and-club-hospitality/",
            ),
            "GTCR": (
                "https://www.prnewswire.com/news-releases/gtcr-announces-15-7-billion-fund-xv-302952170.html",
                "https://www.gtcr.com/gtcr-announces-15-7-billion-fund-xv/",
            ),
        }
        rows = {row.get("GP Name"): row for row in data.get("gps", [])}
        for institution, (news_url, official_url) in expected.items():
            row = rows[institution]
            self.assertEqual(row.get("Secondary News / Corroboration URL"), news_url)
            self.assertEqual(row.get("Latest GP Report URL"), official_url)
            self.assertEqual(row.get("Source"), official_url)
            self.assertNotEqual(row.get("Latest GP Report URL"), news_url)

    def test_dashboard_separates_secondary_news_from_official_sources(self):
        data = load_dashboard_data()
        expected = {
            "The-K Teachers' Credit Union (KTCU)": (
                "https://news.einfomax.co.kr/news/articleView.html?idxno=4445572",
                "https://www.ktcu.or.kr/IN/IPW-IND-100301", "",
            ),
            "Military Mutual Aid Association (MMAA)": (
                "https://www.hankyung.com/article/202608275822r",
                "https://www.mmaa.or.kr", "",
            ),
            "Korea Police Mutual Aid Association": (
                "https://www.ibtomato.com/ExternalView.aspx?no=20390&type=1",
                "https://www.pmaa.or.kr/www/1461131080634/content.do", "https://www.pmaa.or.kr/www/1461131080634/content.do",
            ),
            "Firefighters Mutual Aid Association": (
                "https://www.newstomato.com/ReadNews.aspx?no=1324511",
                "https://www.focu.or.kr/about/asset/committee.do", "",
            ),
            "Kyobo Life Insurance": (
                "https://www.yna.co.kr/view/AKR20261116164900002",
                "https://news.kyobo.com/%EA%B5%90%EB%B3%B4%EC%83%9D%EB%AA%85-2026-3%EB%B6%84%EA%B8%B0-%EC%8B%A4%EC%A0%81-%EC%84%A4%EB%AA%85%EC%9E%90%EB%A3%8C/",
                "https://news.kyobo.com/%EA%B5%90%EB%B3%B4%EC%83%9D%EB%AA%85-2026-3%EB%B6%84%EA%B8%B0-%EC%8B%A4%EC%A0%81-%EC%84%A4%EB%AA%85%EC%9E%90%EB%A3%8C/",
            ),
            "NH NongHyup Life Insurance": (
                "https://www.news1.kr/finance/insurance-card/6335066",
                "https://pub.insure.or.kr/mngtDis/mngtDis/list.do", "",
            ),
            "Export-Import Bank of Korea": (
                "https://www.investchosun.com/m/article.html?contid=2026111180077",
                "https://www.koreaexim.go.kr/HPHKBI039M01?curPage=1",
                "https://www.koreaexim.go.kr/HPHKBI039M01?curPage=1",
            ),
            "NH NongHyup Property & Casualty Insurance": (
                "https://www.fntimes.com/html/view.php?ud=2026121115460111769efc5ce4ae_18",
                "http://kpub.knia.or.kr", "",
            ),
            "AIG Korea": (
                "https://www.metroseoul.co.kr/article/20260906500005",
                "https://www.aig.co.kr/wo/dpwom014.html",
                "https://www.aig.co.kr/wo/dpwom014.html",
            ),
        }
        rows = {
            row.get("LP Name (EN)") or row.get("LP Name"): row
            for row in data.get("lps", [])
        }
        for institution, (news_url, official_source, report_url) in expected.items():
            row = rows[institution]
            self.assertEqual(row.get("Secondary News / Corroboration URL"), news_url)
            self.assertEqual(row.get("Source"), official_source)
            self.assertEqual(row.get("Latest LP Report URL", ""), report_url)
            self.assertNotEqual(row.get("Source"), news_url)
            self.assertNotEqual(row.get("Latest LP Report URL"), news_url)

        html = (Path(__file__).resolve().parents[1] / "index.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("Secondary News / Corroboration URL", html)

    def test_dashboard_verified_facts_match_official_provenance(self):
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve().parents[1] / "scripts" / "validate_dashboard.py")],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("4 verified fact sets", result.stdout)

    def test_dashboard_static_validation_script(self):
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve().parents[1] / "scripts" / "validate_dashboard.py")],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_inventory_reconciliation_reports_full_diff_without_truncation(self):
        from scripts.reconcile_gp_lp_inventory import build_report
        report = build_report()
        current = collect_sources(load_dashboard_data())
        self.assertEqual(report["baseline_count"], 152)
        self.assertEqual(report["current_count"], len(current))
        self.assertEqual(report["unchanged_url_count"] + report["baseline_only_count"], 152)
        self.assertEqual(report["unchanged_url_count"] + report["current_only_count"], len(current))
        self.assertIn(report["status"], {"aligned", "scope_review_required"})
        self.assertIn("metadata_changes", report)
        self.assertIn("changes_by_institution", report)
        self.assertIn("baseline_association_count", report)
        self.assertIn("current_association_count", report)
        self.assertGreaterEqual(report["current_association_count"], report["current_count"])
        self.assertEqual(report["metadata_change_count"], len(report["metadata_changes"]))
        self.assertIn("No source is deleted", report["policy"])

    def test_historical_source_inventory_baseline_is_exactly_152(self):
        baseline = json.loads(
            (Path(__file__).resolve().parents[1] / "data" /
             "gp_lp_source_inventory_baseline.json").read_text(encoding="utf-8")
        )
        urls = [item["url"] for item in baseline["sources"]]
        self.assertEqual(baseline["source_count"], 152)
        self.assertEqual(len(urls), 152)
        self.assertEqual(len(set(urls)), 152)

    def test_workflow_uses_latest_monitoring_state_and_guards_concurrent_updates(self):
        workflow = (
            Path(__file__).resolve().parents[1]
            / ".github" / "workflows" / "weekly-gp-lp-review.yml"
        ).read_text(encoding="utf-8")

        self.assertIn('git diff --name-only "${GITHUB_SHA}" "${remote_sha}"', workflow)
        self.assertIn('git reset --hard "${remote_sha}"', workflow)
        self.assertIn('echo "SCAN_BASE_SHA=${remote_sha}"', workflow)
        self.assertIn('if [ "${remote_sha}" != "${SCAN_BASE_SHA}" ]; then', workflow)
        self.assertIn("Branch advanced during this scan; skipping stale monitoring-state commit.", workflow)
        self.assertIn("cancel-in-progress: false", workflow)


if __name__ == "__main__":
    unittest.main()
