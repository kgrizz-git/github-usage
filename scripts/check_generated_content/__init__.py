"""Content-aware generated-report guardrail scanner package."""

# ruff: noqa: F401  (re-exports for the scripts/check-generated-content shim)

from .allowlist import (
    entry_key,
    load_allowlist_disk,
    load_allowlist_index,
    parse_allowlist,
)
from .cli import parse_cli
from .containers import extract_pdf_text, extract_xlsx, is_pdf_report
from .errors import PdfHardError, ScanError, UsageError
from .gitio import (
    git_output,
    index_has_unmerged,
    list_index_entries,
    read_blobs,
    staged_paths,
)
from .gitmode import (
    apply_allowlist,
    emit_finding,
    finish,
    git_blob_sizes,
    handle_oversized,
    load_index_blobs,
    main,
    run,
    run_file_paths,
    run_git_mode,
    validate_allowlist,
)
from .jsoncsv import detect_csv, detect_json, is_nonempty_payload
from .paths import (
    decode_text_bytes,
    find_abs_path_roots,
    iter_abs_path_matches,
    normalize_newlines,
    sha256_text,
    strip_url_tokens,
    try_decode_text,
)
from .reportstext import detect_report_html_findings, detect_report_text_findings
from .rules import (
    ALLOWED_RULES,
    ALLOWLIST_PATH,
    CSV_KNOWN_SECTIONS,
    FILENAME_RE,
    HEX64_RE,
    MAX_FILE_BYTES,
    MAX_PDF_PAGES,
    MAX_PDF_TEXT_BYTES,
    MAX_ZIP_MEMBERS,
    MAX_ZIP_UNCOMPRESSED,
    PDF_COVER_TOKENS,
    PDF_MAGIC_WINDOW,
    PDF_REPORT_HEADINGS,
    POSIX_ROOTS,
    REPORT_KEYS,
    TEXT_TITLE_RE,
    WINDOWS_DRIVE_RE,
    XLSX_METADATA_LABELS,
    XLSX_REPORT_DISTINCTIVE_SHEETS,
    XLSX_SHEET_RE,
    XML_NS,
)
from .scan import abs_path_match, make_match, scan_blob, scan_text_blob, whole_file_match

__all__ = [
    "ScanError",
    "PdfHardError",
    "UsageError",
    "parse_cli",
    "parse_allowlist",
    "entry_key",
    "load_allowlist_index",
    "load_allowlist_disk",
    "extract_xlsx",
    "extract_pdf_text",
    "is_pdf_report",
    "detect_json",
    "detect_csv",
    "is_nonempty_payload",
    "detect_report_text_findings",
    "detect_report_html_findings",
    "make_match",
    "whole_file_match",
    "abs_path_match",
    "scan_text_blob",
    "scan_blob",
    "apply_allowlist",
    "validate_allowlist",
    "emit_finding",
    "finish",
    "run_file_paths",
    "run_git_mode",
    "run",
    "main",
    "REPORT_KEYS",
]
