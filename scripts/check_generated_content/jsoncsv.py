# Whole-file JSON and CSV report detectors.

import contextlib
import json
import re

from .paths import decode_text_bytes
from .rules import CSV_KNOWN_SECTIONS, MAX_FILE_BYTES, REPORT_KEYS

# ---------------------------------------------------------------------------
# Report detectors (whole-file rules)


def is_nonempty_payload(value):
    if value is None:
        return False
    if isinstance(value, str | list | dict):
        return len(value) > 0
    if isinstance(value, bool):
        return False
    if isinstance(value, int | float):
        return value != 0
    return False


def _json_object_report(obj):
    if not isinstance(obj, dict):
        return False
    keys = set(obj)
    if "forecast" in keys:
        return True
    if "username" in keys and ("period" in keys or "generated_at" in keys):
        return True
    if len(keys & REPORT_KEYS) >= 2:
        return True
    return any(key in REPORT_KEYS and is_nonempty_payload(obj[key]) for key in keys)


def _json_fallback_report(text):
    stripped = text.lstrip()
    if not stripped.startswith("{"):
        return False
    keys = {key for key in REPORT_KEYS if re.search(rf'"{re.escape(key)}"\s*:', text)}
    if "forecast" in keys:
        return True
    if "username" in keys and ("period" in keys or "generated_at" in keys):
        return True
    if len(keys) >= 2:
        return True
    # Truncated single-key exports still count when the value is nonempty.
    empty_values = {"", "null", "false", "{}", "[]", "{", "["}
    for key in keys:
        value = re.search(rf'"{re.escape(key)}"\s*:\s*([^,}}\]]*)', text)
        if value is None:
            continue
        val = value.group(1).strip().strip('"').strip()
        if val and val.lower() not in empty_values:
            return True
    return False


def detect_json(data):
    """Detect report-json: whole-file JSON object matching the report shape."""
    text = decode_text_bytes(data)
    if text.startswith("\ufeff"):
        text = text[1:]
    try:
        obj = json.loads(text)
    except Exception:
        return _json_fallback_report(text)
    return _json_object_report(obj)


def _csv_metadata_row(rows):
    for row in rows[1:]:
        if len(row) >= 2 and row[0] in {"username", "period", "generated_at"}:
            return True
    return False


def _csv_known_sections(rows):
    section_names = set()
    for row in rows[1:]:
        if len(row) == 1:
            cell = row[0]
            if cell.startswith("### ") and cell.endswith(" ###"):
                name = cell[4:-4]
                if name in CSV_KNOWN_SECTIONS:
                    section_names.add(name)
    return section_names


def detect_csv(data):
    """Detect report-csv: whole-file CSV with the report metadata header."""
    import csv as csv_module
    import io as io_module

    text = decode_text_bytes(data)
    if text.startswith("\ufeff"):
        text = text[1:]
    with contextlib.suppress(OverflowError, ValueError):
        csv_module.field_size_limit(max(csv_module.field_size_limit(), MAX_FILE_BYTES))
    try:
        rows = list(csv_module.reader(io_module.StringIO(text)))
    except Exception:
        first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
        return first_line == "### Report Metadata ###"
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    if not rows or rows[0] != ["### Report Metadata ###"]:
        return False
    if _csv_metadata_row(rows):
        return True
    section_names = _csv_known_sections(rows)
    known_sections = len(section_names)
    has_data_row = any(len(row) >= 2 for row in rows[1:])
    return known_sections >= 3 and has_data_row
