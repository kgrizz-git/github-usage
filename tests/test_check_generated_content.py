"""Detector-level tests for ``scripts/check-generated-content``.

End-to-end tests run the scanner in file-paths mode (explicit path
arguments) against temporary files. All sample content is built at
runtime so this test source stays self-scan clean.
"""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest import mock

from github_usage import export_csv, export_json, export_pdf, export_xlsx
from github_usage.email_report_html import format_html_report
from github_usage.email_report_text import format_report_email
from tests.conftest import load_export_report_data

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check-generated-content"
FIXTURE_DIR = ROOT / "tests" / "fixtures"

LEGACY_REPORT_KEYS = {
    "account",
    "actions_os_breakdown",
    "billing_history",
    "rate_limits",
    "repo_actions",
    "storage_analysis",
    "workflow_breakdown",
}


def load_report_data():
    return load_export_report_data()


def load_scanner_module():
    """Import the extensionless scanner script as a module for unit tests."""
    loader = SourceFileLoader("check_generated_content_module", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


# Root markers are kept without trailing slashes so this source does not
# contain concrete absolute-path literals.
USERS = "/Users"
HOME = "/home"
ROOTSEG = "/root"
TMP = "/" + "tmp"
VAR = "/var"
PRIVTMP = "/private/" + "tmp"
PRIVVAR = "/private/var"


def run_scanner(*paths):
    """Run the scanner with the given path arguments (file-paths mode)."""
    args = [sys.executable, str(SCRIPT)]
    args.extend(str(path) for path in paths)
    return subprocess.run(args, cwd=ROOT, check=False, text=True, capture_output=True)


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


class ContentAwareScannerTests(unittest.TestCase):
    """File-paths mode: scan explicit temp files."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, name, content):
        """Write content (str or bytes) to a temp file and return its path."""
        path = self.dir / name
        if isinstance(content, str):
            content = content.encode("utf-8")
        path.write_bytes(content)  # codeql[py/clear-text-storage-sensitive-data]
        return path

    # abs-path positives

    def test_abs_path_positives(self):
        lines = [
            USERS + "/alice/file.txt",
            HOME + "/alice/file.txt",
            ROOTSEG + "/project",
            TMP + "/file.txt",
            VAR + "/log",
            PRIVTMP + "/file.txt",
            PRIVVAR + "/data",
            "C:" + "\\" + "Program Files" + "\\" + "python.exe",
            "C:" + "/" + "Program Files" + "/" + "python.exe",
            "C:" + "//" + "Users" + "//" + "alice" + "//" + "file.txt",
            "C:" + "\\\\" + "Users" + "\\\\" + "alice" + "\\\\" + "file.txt",
            "C:" + "\\" + "<user>" + "\\" + "real",
            USERS + "/<user>/real/file.txt",
            TMP + "/.../real",
            TMP + "/<user>secret",
            TMP + "/...secret",
            "file:///" + "tmp" + "/file.txt",
        ]
        for index, line in enumerate(lines):
            with self.subTest(line=line):
                path = self.write(f"abs{index}.txt", line + "\n")
                result = run_scanner(path)
                self.assertEqual(result.returncode, 1)
                self.assertIn("abs-path", result.stderr)

    # abs-path negatives

    def test_abs_path_after_url_in_compact_json(self):
        content = '{"url":"https://a.example","path":"' + USERS + '/alice/secret"}'
        path = self.write("compact.json", content)
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("abs-path", result.stderr)

    def test_abs_path_negatives(self):
        lines = [
            "https://host/tmp/x",
            "ssh://git@host/x",
            USERS + "/<user>/<path>",
            TMP + "/...",
            "file:///Users/<user>/<path>",
            "schedule:",
            'x = "PowerShell:\\n"',
            "C:" + "\\" + "<user>" + "\\" + "<path>",
            "docs" + TMP + "/foo",
            "src" + HOME + "/bar",
            "scripts" + VAR + "/log",
            "." + TMP + "/foo",
            "`" + TMP + "/` directory",
            '{"a":"' + TMP + '/","b":"hello"}',
            '{"path":"' + TMP + '/"}',
            "a," + TMP + "/,b",
        ]
        path = self.write("clean.txt", "\n".join(lines) + "\n")
        result = run_scanner(path)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    def test_abs_path_concrete_in_compact_json(self):
        content = '{"a":"' + TMP + '/foo","b":1}'
        path = self.write("compact.json", content)
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("abs-path", result.stderr)

    # report-json: fixture copies with renamed extensions

    def test_report_json_fixture_copies_renamed(self):
        for fixture in (
            FIXTURE_DIR / "export_report_data.json",
            FIXTURE_DIR / "email_report_data.json",
        ):
            target = self.write(fixture.name.replace(".json", ".txt"), fixture.read_bytes())
            result = run_scanner(target)
            self.assertEqual(result.returncode, 1)
            self.assertIn("report-json", result.stderr)

    def _json_payload(self, payload, include_forecast=False):
        buf = io.StringIO()
        export_json.write(payload, buf, include_forecast=include_forecast)
        return buf.getvalue().encode("utf-8")

    def test_report_json_minimal_single_key_exports(self):
        cases = [
            {"username": "octocat"},
            {"warnings": ["Current monthly net cost is $31.42"]},
            {"errors": {"actions": "octocat/api unavailable"}},
            {"actions": {"minutes": 1250.0}},
            {"copilot": {"total_requests": 42.0}},
            {"repo_consumers": {"by_minutes": [{"repo": "octocat/api"}]}},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                path = self.write("minimal.json", self._json_payload(payload))
                result = run_scanner(path)
                self.assertEqual(result.returncode, 1)
                self.assertIn("report-json", result.stderr)

    def test_report_json_forecast_wrapper_empty(self):
        buf = io.StringIO()
        export_json.write({}, buf)
        path = self.write("forecast.json", buf.getvalue().encode("utf-8"))
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-json", result.stderr)

    def test_report_json_truncated_detected(self):
        path = self.write(
            "truncated.json",
            '{"username": "octocat", "period": "current_month"',
        )
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-json", result.stderr)

    def test_report_json_invalid_trailing_byte_detected(self):
        buf = io.StringIO()
        export_json.write(
            {"username": "octocat", "period": "current_month"}, buf, include_forecast=False
        )
        path = self.write("invalid-utf8.json", buf.getvalue().encode() + b"\xff")
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-json", result.stderr)

    def test_report_json_truncated_single_key_detected(self):
        cases = [
            b'{"username": "octocat"',
            b'{"username":"octocat"',
            b'{"warnings": ["x"',
            b'{"actions": {"minutes": 1250.0"',
        ]
        for index, content in enumerate(cases):
            with self.subTest(content=content):
                path = self.write(f"truncated{index}.json", content)
                result = run_scanner(path)
                self.assertEqual(result.returncode, 1)
                self.assertIn("report-json", result.stderr)

    def test_report_json_truncated_empty_values_negative(self):
        cases = [
            b'{"username": ""',
            b'{"username": null',
            b'{"warnings": false',
            b'{"warnings": []',
            b'{"warnings": {}',
        ]
        for index, content in enumerate(cases):
            with self.subTest(content=content):
                path = self.write(f"empty{index}.json", content)
                result = run_scanner(path)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stderr, "")

    def test_report_json_negatives(self):
        negatives = [
            {},
            {"warnings": []},
            {"errors": {}},
            {"username": ""},
            {"name": "pkg", "version": "1.0"},
            {"username": False},
            {"username": True},
            {"copilot": 0},
            {"actions": 0.0},
        ]
        for payload in negatives:
            with self.subTest(payload=payload):
                path = self.write("neg.json", self._json_payload(payload))
                result = run_scanner(path)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stderr, "")

    # report-csv

    def test_report_csv_write_empty(self):
        buf = io.StringIO()
        export_csv.write({}, buf)
        path = self.write("empty.csv", buf.getvalue().encode("utf-8"))
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-csv", result.stderr)

    def test_report_csv_full_fixture(self):
        buf = io.StringIO()
        export_csv.write(load_report_data(), buf)
        path = self.write("full.csv", buf.getvalue().encode("utf-8"))
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-csv", result.stderr)

    def test_report_csv_metadata_row(self):
        path = self.write("meta.csv", "### Report Metadata ###\nusername,octocat\n")
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-csv", result.stderr)

    def test_report_csv_markdown_negative(self):
        path = self.write("md.txt", "### Report Metadata ###\n### Actions Usage ###\n")
        result = run_scanner(path)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    def test_report_csv_invalid_trailing_byte_detected(self):
        buf = io.StringIO()
        export_csv.write({}, buf)
        path = self.write("invalid-utf8.csv", buf.getvalue().encode() + b"\xff")
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-csv", result.stderr)

    def test_report_csv_bomless_standalone(self):
        buf = io.StringIO()
        export_csv.write({}, buf)
        bomless = buf.getvalue().lstrip("\ufeff")
        path = self.write("bomless.csv", bomless)
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-csv", result.stderr)

    # report-xlsx

    @unittest.skipUnless(_openpyxl_available(), "openpyxl required")
    def test_report_xlsx_full_fixture(self):
        buf = io.BytesIO()
        export_xlsx.write(load_report_data(), buf)
        path = self.write("report.xlsx", buf.getvalue())
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-xlsx", result.stderr)

    @unittest.skipUnless(_openpyxl_available(), "openpyxl required")
    def test_report_xlsx_renamed_extension(self):
        buf = io.BytesIO()
        export_xlsx.write(load_report_data(), buf)
        path = self.write("report.txt", buf.getvalue())
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-xlsx", result.stderr)

    @unittest.skipUnless(_openpyxl_available(), "openpyxl required")
    def test_report_xlsx_relative_relationship_targets(self):
        import zipfile

        buf = io.BytesIO()
        export_xlsx.write(load_report_data(), buf)
        src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as dst:
            for item in src.infolist():
                data = src.read(item.filename)
                if item.filename == "xl/_rels/workbook.xml.rels":
                    data = data.replace(b'Target="/xl/', b'Target="')
                dst.writestr(item, data)
        path = self.write("relative.xlsx", out.getvalue())
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-xlsx", result.stderr)

    @unittest.skipUnless(_openpyxl_available(), "openpyxl required")
    def test_report_xlsx_common_sheet_names_negative(self):
        import openpyxl

        wb = openpyxl.Workbook()
        active = wb.active
        assert active is not None
        active.title = "Metadata"
        wb.create_sheet("Actions")
        buf = io.BytesIO()
        wb.save(buf)
        path = self.write("plain.xlsx", buf.getvalue())
        result = run_scanner(path)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    def test_plain_zip_negative(self):
        import zipfile

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("hello.txt", "hi\n")
        path = self.write("plain.zip", buf.getvalue())
        result = run_scanner(path)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    def test_large_non_workbook_zip_skipped(self):
        import zipfile

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            for index in range(250):
                archive.writestr(f"file{index}.txt", "hi\n")
        path = self.write("large.zip", buf.getvalue())
        result = run_scanner(path)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    # report-pdf

    @unittest.skipUnless(_fpdf_available() and _pypdf_available(), "fpdf and pypdf required")
    def test_report_pdf_full_fixture(self):
        buf = io.BytesIO()
        export_pdf.write(load_report_data(), buf)
        path = self.write("report.pdf", buf.getvalue())
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-pdf", result.stderr)

    @unittest.skipUnless(_fpdf_available() and _pypdf_available(), "fpdf and pypdf required")
    def test_report_pdf_prefixed_header_detected(self):
        buf = io.BytesIO()
        export_pdf.write(load_report_data(), buf)
        path = self.write("prefixed.pdf", b"junk prefix\n" + buf.getvalue())
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-pdf", result.stderr)

    @unittest.skipUnless(_pypdf_available(), "pypdf required")
    def test_report_pdf_garbage_fail_closed(self):
        path = self.write("garbage.pdf", b"%PDF-1.4\n" + b"\x00\xff\xfe" * 8)
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("error: malformed PDF", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_escape_sequence_and_ansi_separators_flag_paths(self):
        USERS_LINE = "failed\\n" + USERS + "/alice/private"
        cases = [
            USERS_LINE,
            "tab\\t" + TMP + "/x",
            "cr\\r" + TMP + "/x",
            "hex\\x0a" + USERS + "/x",
            "uni\\u0041" + USERS + "/x",
            "octal\\012" + USERS + "/x",
            "esc-e\\e[31m" + TMP + "/x",
            "esc-033\\033[31m" + TMP + "/x",
            "color\\x1B[31m" + TMP + "/x",
            "\\u001B[31m" + TMP + "/x",
            "\\E[31m" + TMP + "/x",
            "boot\\n" + "C:" + "\\" + "Users" + "\\" + "x" + "\\" + "y",
            "double" + "\\" + "\\n" + USERS + "/alice/private",
        ]
        for index, line in enumerate(cases):
            with self.subTest(line=line):
                path = self.write(f"esc{index}.txt", line + "\n")
                result = run_scanner(path)
                self.assertEqual(result.returncode, 1)
                self.assertIn("abs-path", result.stderr)

    def test_ansi_raw_escape_flags_path(self):
        content = b"\x1b[31m" + (TMP + "/x\n").encode()
        path = self.write("ansi-raw.bin", content)
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("abs-path", result.stderr)

    def test_escape_separators_negatives(self):
        lines = [
            "docs" + TMP + "/foo",
            "src" + USERS + "/bar",
            "${var}" + TMP + "/x",
            "." + TMP + "/foo",
            "`" + TMP + "/` directory",
        ]
        path = self.write("escneg.txt", "\n".join(lines) + "\n")
        result = run_scanner(path)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    @unittest.skipUnless(_pypdf_available(), "pypdf required")
    def test_text_mentioning_pdf_marker_is_text_scanned(self):
        content = b"%PDF- is a file signature\n" + (TMP + "/scratch/foo\n").encode()
        path = self.write("mentions-pdf.txt", content)
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("abs-path", result.stderr)
        self.assertNotIn("malformed PDF", result.stderr)

    @unittest.skipUnless(_pypdf_available(), "pypdf required")
    def test_midline_pdf_version_mention_is_text_scanned(self):
        content = b"see %PDF-1.4 spec\n" + (TMP + "/scratch/foo\n").encode()
        path = self.write("midline.pdf.txt", content)
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("abs-path", result.stderr)
        self.assertNotIn("malformed PDF", result.stderr)

    @unittest.skipUnless(_pypdf_available(), "pypdf required")
    def test_malformed_ascii_pdf_genuine_header_fails_closed(self):
        content = b"%PDF-1.4\nGitHub Usage Report\nUsername: octocat\nPeriod: current month\n"
        path = self.write("broken.pdf", content)
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("malformed PDF", result.stderr)
        self.assertNotIn("report-text", result.stderr)
        self.assertNotIn("report-pdf", result.stderr)

    def test_utf16_bom_reports_detected(self):
        report = '{"username": "octocat", "period": "current_month"}'
        text_block = "GitHub Usage Report for octocat\nGenerated: 2026-01-01\n"
        path_line = TMP + "/scratch/foo\n"
        bom_variants = [
            (b"\xff\xfe", "utf-16-le"),
            (b"\xfe\xff", "utf-16-be"),
            (b"\xff\xfe\x00\x00", "utf-32-le"),
            (b"\x00\x00\xfe\xff", "utf-32-be"),
        ]
        for bom, encoding in bom_variants:
            with self.subTest(encoding=encoding):
                for name, text in (("json.json", report), ("text.txt", text_block)):
                    data = bom + text.encode(encoding)
                    path = self.write("bom-" + encoding + "-" + name, data)
                    result = run_scanner(path)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("report-", result.stderr)
                path = self.write("bom-" + encoding + "-path.txt", bom + path_line.encode(encoding))
                result = run_scanner(path)
                self.assertEqual(result.returncode, 1)
                self.assertIn("abs-path", result.stderr)

    def test_report_pdf_oversized_fail_closed(self):
        path = self.write("big.pdf", b"%PDF-" + b"%" * (11 * 1024 * 1024))
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("oversized file", result.stderr)
        self.assertIn("inspect manually", result.stderr)

    def test_oversized_plain_text_fail_closed(self):
        path = self.write(
            "big.txt", b"x" * (10 * 1024 * 1024 + 1) + (TMP + "/scratch/foo\n").encode()
        )
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("oversized file", result.stderr)
        self.assertIn("inspect manually", result.stderr)
        self.assertNotIn("abs-path", result.stderr)

    # report-text

    def test_report_text_full_email(self):
        body = format_report_email(load_report_data())
        path = self.write("email.txt", body)
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-text", result.stderr)

    def test_report_text_embedded_in_markdown(self):
        body = format_report_email(load_report_data())
        content = "Intro\n```\n" + body + "\n```\n"
        path = self.write("email.md", content)
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-text", result.stderr)

    def test_report_text_source_templates_clean(self):
        result = run_scanner(
            ROOT / "src/github_usage/email_report_text.py",
            ROOT / "src/github_usage/email_report_html.py",
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    def test_report_text_template_value_rejected(self):
        path = self.write("template.txt", "GitHub Usage Report for {username}\nGenerated: now\n")
        result = run_scanner(path)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    def test_report_text_hash_covers_full_block(self):
        scanner = load_scanner_module()
        body = format_report_email(load_report_data())
        baseline = scanner.detect_report_text_findings(body)
        mutated = scanner.detect_report_text_findings(body + "\nExtra private tail line\n")
        self.assertEqual(len(baseline), 1)
        self.assertEqual(len(mutated), 1)
        self.assertNotEqual(baseline[0]["hash"], mutated[0]["hash"])

    # report-html

    def test_report_html_full_email(self):
        body = format_html_report(load_report_data())
        path = self.write("email.html", body)
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-html", result.stderr)

    def test_report_html_title_without_h1(self):
        content = "<html><head><title>GitHub Usage Report</title></head><body></body></html>"
        path = self.write("title.html", content)
        result = run_scanner(path)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    def test_report_html_template_value_rejected(self):
        content = "<html><head><title>GitHub Usage Report</title></head><body><h1>GitHub Usage Report for {username}</h1></body></html>"
        path = self.write("tpl.html", content)
        result = run_scanner(path)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    def test_report_html_uppercase_tags_detected(self):
        content = (
            "<HT" + "ML><HEAD><TITLE>GitHub Usage Report</TITLE></HEAD>"
            "<BODY><H1>GitHub Usage Report for octocat</H1></BODY></" + "HTML>"
        )
        path = self.write("upper.html", content)
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("report-html", result.stderr)

    # generated-filename

    def test_generated_filename_root(self):
        path = self.dir / "github-usage-x.json"
        path.write_text("hello\n", encoding="utf-8")
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("generated-filename", result.stderr)

    def test_generated_filename_nested(self):
        path = self.dir / "reports" / "github-usage-x.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("hello\n", encoding="utf-8")
        result = run_scanner(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("generated-filename", result.stderr)

    def test_generated_filename_directory_collision_negative(self):
        path = self.dir / "github-usage-config" / "settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("hello\n", encoding="utf-8")
        result = run_scanner(path)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    # unit-level detector checks

    def test_json_key_set_covers_current_and_legacy_builder_keys(self):
        scanner = load_scanner_module()
        fixture_keys = set(json.loads((FIXTURE_DIR / "export_report_data.json").read_text()))
        self.assertTrue(fixture_keys.issubset(scanner.REPORT_KEYS))
        self.assertTrue(LEGACY_REPORT_KEYS.issubset(scanner.REPORT_KEYS))

    def test_missing_pypdf_fails_closed(self):
        scanner = load_scanner_module()
        with (
            mock.patch.dict(sys.modules, {"pypdf": None}),
            self.assertRaises(scanner.ScanError) as ctx,
        ):
            scanner.extract_pdf_text(b"%PDF-1.4\n")
        self.assertIn("pypdf", str(ctx.exception))

    def test_missing_pypdf_not_downgraded_to_text_scan(self):
        scanner = load_scanner_module()
        with (
            mock.patch.dict(sys.modules, {"pypdf": None}),
            self.assertRaises(scanner.ScanError),
        ):
            scanner.scan_blob("report.pdf", b"%PDF-1.4\n% ASCII report bytes\n")

    def test_malformed_zip_container_fails_closed(self):
        scanner = load_scanner_module()
        with self.assertRaises(scanner.ScanError):
            scanner.extract_xlsx(b"PK\x03\x04not-a-zip xl/workbook.xml")

    def test_corrupt_non_workbook_zip_skipped(self):
        scanner = load_scanner_module()
        self.assertIsNone(scanner.extract_xlsx(b"PK\x03\x04not-a-zip"))

    def test_xlsx_missing_declared_sheet_fails_closed(self):
        import io as io_module
        import zipfile

        scanner = load_scanner_module()
        buf = io_module.BytesIO()
        ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        wb = (
            f'<workbook xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships"><sheets><sheet name="Data" '
            'sheetId="1" r:id="rId1"/></sheets></workbook>'
        ).encode()
        rels = (
            b'<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/'
            b'package/2006/relationships"><Relationship Id="rId1" Type="'
            b'http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            b'Target="worksheets/sheet1.xml"/></Relationships>'
        )
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("xl/workbook.xml", wb)
            archive.writestr("xl/_rels/workbook.xml.rels", rels)
        data = buf.getvalue()
        with self.assertRaises(scanner.ScanError):
            scanner.extract_xlsx(data)

    def test_parse_allowlist_rejects_unknown_rule_and_duplicates(self):
        scanner = load_scanner_module()
        digest = "a" * 64
        unknown = (
            'entries = [{ path = "x", rule = "bogus", hash = "' + digest + '", reason = "r" }]'
        ).encode()
        with self.assertRaises(scanner.ScanError):
            scanner.parse_allowlist(unknown)
        duplicate = (
            "entries = [\n"
            f'{{ path = "x", rule = "abs-path", hash = "{digest}", reason = "r" }},\n'
            f'{{ path = "x", rule = "abs-path", hash = "{digest}", reason = "r" }}\n'
            "]"
        ).encode()
        with self.assertRaises(scanner.ScanError):
            scanner.parse_allowlist(duplicate)

    # self-scan

    def test_clean_index_self_scan(self):
        result = run_scanner()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")
