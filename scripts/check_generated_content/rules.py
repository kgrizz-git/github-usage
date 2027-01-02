"""Constants and compiled patterns for the content guardrail scanner."""

import re

ALLOWLIST_PATH = "scripts/generated_content_allowlist.toml"
ALLOWED_RULES = {
    "abs-path",
    "generated-filename",
    "report-json",
    "report-csv",
    "report-xlsx",
    "report-pdf",
    "report-text",
    "report-html",
}
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_ZIP_MEMBERS = 200
MAX_ZIP_UNCOMPRESSED = 50 * 1024 * 1024
MAX_PDF_PAGES = 200
MAX_PDF_TEXT_BYTES = 2 * 1024 * 1024

FILENAME_RE = re.compile(r"(^|/)github-usage-[^/]*\.json$")
# < and > stay allowed inside tokens: placeholder segments like <user> must not
# truncate the token, or later concrete segments after them go undetected.
PATH_TOKEN_RE = re.compile(r"[^\s\"'`{}[\]()=;,|&]*")
WINDOWS_DRIVE_RE = re.compile(r"[A-Za-z]:[\\/]")
GENUINE_PDF_HEADER_RE = re.compile(rb"(?:^|\n)%PDF-\d", re.M)
TEXT_TITLE_RE = re.compile(r"^GitHub Usage Report for (.+)$")
REPORT_TEXT_FENCE_RE = re.compile(r"^\s*(?:```|~~~)\s*$")
HTML_BLOCK_RE = re.compile(r"<html[^>]*>.*?</html>", re.DOTALL | re.IGNORECASE)
HTML_H1_RE = re.compile(r"<h1[^>]*>GitHub Usage Report for (.+?)</h1>", re.DOTALL | re.IGNORECASE)
PDF_MAGIC_WINDOW = 1024

# POSIX root markers are assembled from bare segment names so this source
# does not contain concrete absolute-path literals.
POSIX_ROOTS = tuple(
    "/" + "/".join(parts) + "/"
    for parts in (
        ("Users",),
        ("home",),
        ("root",),
        ("tmp",),
        ("var",),
        ("private", "tmp"),
        ("private", "var"),
    )
)
XML_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"

REPORT_KEYS = frozenset(
    {
        "username",
        "period",
        "generated_at",
        "warnings",
        "errors",
        "actions",
        "copilot",
        "git_lfs",
        "monthly_costs",
        "repo_consumers",
        "workflow_breakdown",
        "artifact_storage",
        "release_assets",
        "api_estimate",
        "insights",
        "copilot_premium",
        "copilot_billing",
        "lfs_billing",
        "storage_summary",
        "sources",
        "forecast",
        "account",
        "rate_limits",
        "repo_actions",
        "actions_os_breakdown",
        "billing_history",
        "storage_analysis",
    }
)
REPORT_MONTHLY_COSTS = "Monthly Costs"

CSV_KNOWN_SECTIONS = frozenset(
    {
        "Report Metadata",
        "Forecast",
        "Warnings",
        "REST API Usage",
        "Actions Usage",
        "Actions Usage by Visibility",
        "Storage Summary",
        "Copilot Usage",
        "Git LFS",
        REPORT_MONTHLY_COSTS,
        "Top Repos by Minutes",
        "Top Repos by Cost",
        "Artifact Storage",
        "Storage Analysis",
        "Release Assets",
        "Key Insights",
        "Unavailable Data",
        "Sources",
    }
)
XLSX_METADATA_LABELS = frozenset({"Username", "Period", "Generated At"})
XLSX_REPORT_DISTINCTIVE_SHEETS = frozenset(
    {
        REPORT_MONTHLY_COSTS,
        "Repos Minutes",
        "Repos Cost",
        "SKU Breakdown",
        "By Model",
        "Copilot By Model",
        "Forecast",
        "Usage Forecast",
    }
)
PDF_REPORT_HEADINGS = (
    "Actions",
    "Copilot",
    "Git LFS",
    REPORT_MONTHLY_COSTS,
    "Top Repos",
    "Key Insights",
    "Sources",
)
PDF_COVER_TOKENS = ("Username:", "Period:", "Generated:")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

XLSX_SHEET_RE = re.compile(r"xl/worksheets/sheet\d+\.xml$")
