"""Redaction format tests for report exports.

Covers redaction applied through ``export_report.export`` with
``redact_data=True`` for JSON, CSV, text, XLSX, and PDF, redaction of
string input via ``redact_text``, and confirms email bodies stay
unredacted (``format_report_email`` / ``format_html_report``) while
the scanner still flags them.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from github_usage import export_report
from github_usage.email_report_html import format_html_report
from github_usage.email_report_text import format_report_email
from github_usage.redact import REDACT_AMOUNT, REDACT_EMAIL, REDACT_REPO, REDACT_USERNAME
from tests.conftest import load_export_report_data

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check-generated-content"


def _openpyxl_available():
    try:
        import openpyxl  # noqa: F401

        return True
    except ImportError:
        return False


def _fpdf_available():
    try:
        import fpdf  # noqa: F401

        return True
    except ImportError:
        return False


def _pypdf_available():
    try:
        import pypdf  # noqa: F401

        return True
    except ImportError:
        return False


class RedactionFormatsTests(unittest.TestCase):
    """Redaction behavior across export formats."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_json_redaction(self):
        data = load_export_report_data()
        path = export_report.export(
            data, "json", output_path=str(self.dir / "report.json"), redact_data=True
        )
        payload = json.loads(Path(path).read_text())
        self.assertEqual(payload["username"], REDACT_USERNAME)
        self.assertEqual(payload["repo_consumers"]["by_minutes"][0]["repo"], REDACT_REPO)
        self.assertIn(REDACT_AMOUNT, payload["warnings"][0])
        self.assertEqual(payload["actions"]["minutes"], 1250.0)
        # Embedded names are outside the partial redaction scope and must remain.
        self.assertIn("octocat/api", json.dumps(payload))
        self.assertEqual(data["username"], "octocat")

    def test_csv_redaction(self):
        data = load_export_report_data()
        path = export_report.export(
            data, "csv", output_path=str(self.dir / "report.csv"), redact_data=True
        )
        text = Path(path).read_text(encoding="utf-8-sig")
        self.assertIn(REDACT_USERNAME, text)
        self.assertIn(REDACT_REPO, text)
        self.assertIn(REDACT_AMOUNT, text)
        self.assertIn("1250.0", text)
        # Embedded names are outside the partial redaction scope and must remain.
        self.assertIn("octocat/api", text)

    def test_text_redaction(self):
        data = load_export_report_data()
        path = export_report.export(
            data, "text", output_path=str(self.dir / "report.txt"), redact_data=True
        )
        text = Path(path).read_text()
        self.assertIn(f"GitHub Usage Report for {REDACT_USERNAME}", text)
        self.assertIn(REDACT_REPO, text)
        self.assertIn(REDACT_AMOUNT, text)
        # Embedded names are outside the partial redaction scope and must remain.
        self.assertIn("octocat/api", text)

    @unittest.skipUnless(_openpyxl_available(), "openpyxl is required")
    def test_xlsx_redaction(self):
        import openpyxl

        data = load_export_report_data()
        path = export_report.export(
            data, "xlsx", output_path=str(self.dir / "report.xlsx"), redact_data=True
        )
        wb = openpyxl.load_workbook(path)
        meta_rows = [
            row
            for row in wb["Metadata"].iter_rows(values_only=True)
            if row and row[0] == "Username"
        ]
        self.assertEqual(meta_rows[0][1], REDACT_USERNAME)
        ws = wb["Repos Minutes"]
        values = [
            cell for row in ws.iter_rows(values_only=True) for cell in row if cell is not None
        ]
        self.assertIn(REDACT_REPO, values)
        self.assertIn(900, values)
        insights_values = [
            cell
            for row in wb["Insights"].iter_rows(values_only=True)
            for cell in row
            if cell is not None
        ]
        # Embedded names are outside the partial redaction scope and must remain.
        self.assertIn("octocat/api accounts for 72% of Actions minutes.", insights_values)
        self.assertEqual(data["username"], "octocat")

    @unittest.skipUnless(_fpdf_available() and _pypdf_available(), "fpdf2 and pypdf are required")
    def test_pdf_redaction(self):
        from pypdf import PdfReader

        data = load_export_report_data()
        path = export_report.export(
            data, "pdf", output_path=str(self.dir / "report.pdf"), redact_data=True
        )
        reader = PdfReader(path)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        self.assertIn(REDACT_USERNAME, text)
        self.assertIn(REDACT_REPO, text)
        self.assertIn("1250", text)
        # Embedded names are outside the partial redaction scope and must remain.
        self.assertIn("octocat/api", text)

    def test_string_input_redaction(self):
        body = "Report for octocat. Contact octocat@example.com. Net cost is $31.42.\n"
        path = export_report.export(
            body, "text", output_path=str(self.dir / "notes.txt"), redact_data=True
        )
        text = Path(path).read_text()
        self.assertIn(REDACT_EMAIL, text)
        self.assertIn(REDACT_AMOUNT, text)
        self.assertNotIn("octocat@example.com", text)
        self.assertIn("octocat", text)

    def test_email_text_unredacted(self):
        data = load_export_report_data()
        body = format_report_email(data)
        self.assertIn("octocat", body)
        self.assertIn("$31.42", body)
        path = self.dir / "email.txt"
        # codeql[py/clear-text-storage-sensitive-data]
        path.write_text(body)
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(path)],
            capture_output=True,
            text=True,
            cwd=ROOT,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-text", result.stderr)

    def test_email_html_unredacted(self):
        data = load_export_report_data()
        body = format_html_report(data)
        self.assertIn("octocat", body)
        self.assertIn("$31.42", body)
        path = self.dir / "email.html"
        path.write_text(body)
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(path)],
            capture_output=True,
            text=True,
            cwd=ROOT,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-html", result.stderr)
