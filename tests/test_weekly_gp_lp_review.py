"""Unit tests for source-monitor error classification and PDF discovery."""

import unittest

from scripts.weekly_gp_lp_review import (
    classify_error,
    clear_stale_error_metadata,
    discover_pdf_links,
)


class SourceMonitorTests(unittest.TestCase):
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
        self.assertLessEqual(len(links), 3)
        self.assertTrue(all(url.startswith("https://example.com/") for url in links))
        self.assertNotIn("https://cdn.example.net/quarterly.pdf", links)
        self.assertIn("https://example.com/reports/annual-report.pdf", links)


if __name__ == "__main__":
    unittest.main()
