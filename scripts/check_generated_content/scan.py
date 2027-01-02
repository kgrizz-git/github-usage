# Match model and per-blob scanning orchestration.

import hashlib

from .containers import extract_pdf_text, extract_xlsx, is_pdf_report
from .errors import PdfHardError, ScanError
from .jsoncsv import detect_csv, detect_json
from .paths import decode_text_bytes, iter_abs_path_matches, try_decode_text
from .reportstext import detect_report_html_findings, detect_report_text_findings
from .rules import GENUINE_PDF_HEADER_RE, MAX_FILE_BYTES, PDF_MAGIC_WINDOW

# ---------------------------------------------------------------------------
# Match model and scanning


def make_match(path, rule, digest, line, message):
    return {"path": path, "rule": rule, "hash": digest, "line": line, "message": message}


def whole_file_match(path, rule, data):
    return make_match(
        path, rule, hashlib.sha256(data).hexdigest(), None, f"{rule}: whole-file match"
    )


def abs_path_match(path, line_no, digest, roots):
    return make_match(
        path,
        "abs-path",
        digest,
        line_no,
        f"abs-path match at line {line_no}: {', '.join(sorted(roots))}",
    )


def scan_text_blob(path, data):
    """Scan a text blob (BOM-aware UTF-8/16/32) for abs paths and report shapes."""
    matches = []
    text = decode_text_bytes(data)
    if text.startswith("\ufeff"):
        text = text[1:]
    for n, _trimmed, digest, roots in iter_abs_path_matches(text):
        matches.append(abs_path_match(path, n, digest, roots))
    if detect_json(data):
        matches.append(whole_file_match(path, "report-json", data))
    if detect_csv(data):
        matches.append(whole_file_match(path, "report-csv", data))
    for finding in detect_report_text_findings(text):
        matches.append(
            make_match(path, "report-text", finding["hash"], finding["line"], finding["message"])
        )
    for finding in detect_report_html_findings(text):
        matches.append(make_match(path, "report-html", finding["hash"], None, finding["message"]))
    return matches


def _scan_zip_blob(path, data):
    info = extract_xlsx(data)
    if info is None:
        return []  # ordinary zip: skipped
    sheet_names, cell_lines, is_report = info
    matches = []
    if is_report:
        matches.append(whole_file_match(path, "report-xlsx", data))
    text = "\n".join([*sheet_names, *cell_lines])
    for n, _trimmed, digest, roots in iter_abs_path_matches(text):
        matches.append(abs_path_match(path, n, digest, roots))
    return matches


def _scan_pdf_blob(path, data):
    genuine_header = GENUINE_PDF_HEADER_RE.search(data[:PDF_MAGIC_WINDOW]) is not None
    try:
        text = extract_pdf_text(data)
    except PdfHardError:
        raise
    except ScanError:
        if genuine_header:
            # A real PDF version header means this must scan as a PDF;
            # a broken one fails closed instead of downgrading to text.
            raise
        text_decoded = try_decode_text(data)
        if text_decoded is None:
            raise
        return scan_text_blob(path, data)
    matches = []
    if is_pdf_report(text):
        matches.append(whole_file_match(path, "report-pdf", data))
    for n, _trimmed, digest, roots in iter_abs_path_matches(text):
        matches.append(abs_path_match(path, n, digest, roots))
    return matches


def scan_blob(path, data, allow_containers=True):
    """Scan one indexed blob and return a list of match dicts."""
    if data is None:
        return []
    is_zip = data[:4] == b"PK\x03\x04"
    is_pdf = b"%PDF-" in data[:PDF_MAGIC_WINDOW]
    if len(data) > MAX_FILE_BYTES:
        # Oversized files fail closed for manual review instead of silently
        # approving content the detectors never saw; the cap itself remains.
        raise ScanError(
            f"{path}: oversized file ({len(data)} bytes > {MAX_FILE_BYTES}); inspect manually"
        )
    if is_zip:
        if not allow_containers:
            return scan_text_blob(path, data)  # symlink blobs are text-only
        return _scan_zip_blob(path, data)
    if is_pdf:
        if not allow_containers:
            return scan_text_blob(path, data)  # symlink blobs are text-only
        return _scan_pdf_blob(path, data)
    return scan_text_blob(path, data)
