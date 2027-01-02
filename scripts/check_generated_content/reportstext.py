# Embedded plain-text and HTML report block detectors.


from .paths import normalize_newlines, sha256_text
from .rules import HTML_BLOCK_RE, HTML_H1_RE, REPORT_TEXT_FENCE_RE, TEXT_TITLE_RE

# ---------------------------------------------------------------------------
# Plain-text (report-text) and HTML (report-html) block detection


def is_template_value(value):
    """True if a report title value is a Python format template."""
    return not value or "{" in value or "}" in value or value.startswith('f"')


def detect_report_text_findings(text):
    """Return findings for embedded plain-text report blocks."""
    lines = normalize_newlines(text).split("\n")
    results = []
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
        digest = sha256_text(span)
        results.append(
            {
                "hash": digest,
                "line": i + 1,
                "message": f"report-text: embedded plain-text report block at line {i + 1}",
            }
        )
    return results


def detect_report_html_findings(text):
    """Return findings for embedded HTML report blocks."""
    results = []
    for match in HTML_BLOCK_RE.finditer(text):
        block = match.group(0)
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
