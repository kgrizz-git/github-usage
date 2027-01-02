# Embedded plain-text and HTML report block detectors.


import re

from .errors import ScanError
from .paths import normalize_newlines, sha256_text
from .rules import HTML_H1_RE, REPORT_TEXT_FENCE_RE, TEXT_TITLE_RE

MAX_REPORT_SPAN_BYTES = 32 * 1024 * 1024

# ---------------------------------------------------------------------------
# Plain-text (report-text) and HTML (report-html) block detection


def is_template_value(value):
    """True if a report title value is a Python format template."""
    return not value or "{" in value or "}" in value or value.startswith('f"')


def detect_report_text_findings(text):
    """Return findings for embedded plain-text report blocks."""
    lines = normalize_newlines(text).split("\n")
    results = []
    budget = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        match = TEXT_TITLE_RE.fullmatch(stripped)
        if not match:
            continue
        value = match.group(1)
        if is_template_value(value):
            continue
        window = lines[i + 1 : i + 4]
        ok = any(
            w.strip().startswith("Generated:") or w.strip() == "Period: current month"
            for w in window
        )
        if not ok:
            continue
        end = len(lines)
        for j in range(i + 1, len(lines)):
            if REPORT_TEXT_FENCE_RE.match(lines[j]):
                end = j
                break
        span_lines = [line.rstrip() for line in lines[i:end]]
        span = "\n".join(span_lines).rstrip()
        budget += len(span.encode("utf-8"))
        if budget > MAX_REPORT_SPAN_BYTES:
            raise ScanError("report-text spans exceed processing budget; inspect manually")
        digest = sha256_text(span)
        results.append(
            {
                "hash": digest,
                "line": i + 1,
                "message": f"report-text: embedded plain-text report block at line {i + 1}",
            }
        )
    return results


OPEN_HTML_RE = re.compile(r"<html[^>]*>", re.IGNORECASE)
CLOSE_HTML_RE = re.compile(r"</html>", re.IGNORECASE)


def detect_report_html_findings(text):
    """Return findings for embedded HTML report blocks."""
    results = []
    pos = 0
    while True:
        match = OPEN_HTML_RE.search(text, pos)
        if match is None:
            break
        close = CLOSE_HTML_RE.search(text, match.end())
        if close is None:
            break  # forward-only: no closing tag remains for this or later tags
        block = text[match.start() : close.end()]
        pos = close.end()
        if "<title>github usage report</title>" not in block.lower():
            continue
        h1 = HTML_H1_RE.search(block)
        if not h1:
            continue
        value = h1.group(1)
        if is_template_value(value):
            continue
        span = normalize_newlines(block).rstrip()
        digest = sha256_text(span)
        results.append(
            {
                "hash": digest,
                "message": "report-html: embedded HTML report block",
            }
        )
    return results
