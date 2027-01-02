# XLSX (zip+XML) and PDF container extraction.

import contextlib
import io
import posixpath
import xml.etree.ElementTree as ET
import zipfile

from .errors import PdfHardError, ScanError
from .rules import (
    MAX_PDF_PAGES,
    MAX_PDF_TEXT_BYTES,
    MAX_ZIP_MEMBERS,
    MAX_ZIP_UNCOMPRESSED,
    PDF_COVER_TOKENS,
    PDF_REPORT_HEADINGS,
    XLSX_METADATA_LABELS,
    XLSX_REPORT_DISTINCTIVE_SHEETS,
    XLSX_SHEET_RE,
    XML_NS,
)

# ---------------------------------------------------------------------------
# XLSX (stdlib zip + XML) and PDF (lazy pypdf) extraction


def _xlsx_fail(message):
    raise ScanError(f"invalid xlsx container: {message}")


def _xlsx_sheet_names(wb_root, ns):
    names_out = []
    for sheet in wb_root.iter(f"{ns}sheet"):
        name = sheet.get("name")
        if name:
            names_out.append(name)
    return names_out


def _xlsx_shared_strings(zf, names, ns):
    shared = []
    if "xl/sharedStrings.xml" not in names:
        return shared
    try:
        ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))  # nosec B314 untrusted container, fail-closed wrapper
    except Exception as exc:
        _xlsx_fail(f"malformed xl/sharedStrings.xml: {exc}")
    for si in ss_root.iter(f"{ns}si"):
        shared.append("".join(node.text or "" for node in si.iter(f"{ns}t")))
    return shared


def _xlsx_resolve_rel_target(target):
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join("xl", target))


def _xlsx_part_by_id(zf):
    """Map relationship ids to resolved part paths from workbook.xml.rels."""
    try:
        rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))  # nosec B314 untrusted container, fail-closed wrapper
    except KeyError:
        rels_root = None
    except Exception as exc:
        _xlsx_fail(f"malformed xl/_rels/workbook.xml.rels: {exc}")
    pkg_ns = "{http://schemas.openxmlformats.org/package/2006/relationships}"
    part_by_id = {}
    if rels_root is None:
        return part_by_id
    for rel in rels_root.iter(f"{pkg_ns}Relationship"):
        rid = rel.get("Id")
        target = rel.get("Target")
        if not rid or not target:
            continue
        part_by_id[rid] = _xlsx_resolve_rel_target(target)
    return part_by_id


def _xlsx_sheet_rid(sheet, rid_ns):
    rid = sheet.get(rid_ns) or sheet.get("r:id")
    if rid is not None:
        return rid
    for key, value in sheet.attrib.items():
        if key.endswith("}id") or key == "id":
            return value
    return None


def _xlsx_sheet_part_map(wb_root, ns, part_by_id):
    rels_ns = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    rid_ns = rels_ns + "id"
    sheet_part_by_name = {}
    for sheet in wb_root.iter(f"{ns}sheet"):
        name = sheet.get("name")
        rid = _xlsx_sheet_rid(sheet, rid_ns)
        target = part_by_id.get(rid) if rid else None
        if name and target:
            sheet_part_by_name[name] = target
    return sheet_part_by_name


def _inline_str_cell_text(cell, ns):
    is_el = cell.find(f"{ns}is")
    if is_el is None:
        return None
    return "".join(node.text or "" for node in is_el.iter(f"{ns}t"))


def _shared_cell_text(cell, ns, shared):
    v = cell.find(f"{ns}v")
    if v is None or v.text is None:
        return None
    with contextlib.suppress(ValueError, IndexError):
        return shared[int(v.text)]
    return None


def _plain_cell_text(cell, ns):
    v = cell.find(f"{ns}v")
    if v is None or v.text is None:
        return None
    return v.text


def _xlsx_sheet_cell_lines(root, ns, shared):
    lines = []
    for cell in root.iter(f"{ns}c"):
        ctype = cell.get("t")
        if ctype == "inlineStr":
            text = _inline_str_cell_text(cell, ns)
        elif ctype == "s":
            text = _shared_cell_text(cell, ns, shared)
        else:
            text = _plain_cell_text(cell, ns)
        if text is not None:
            lines.append(text)
    return lines


def _xlsx_is_report(sheet_names, cell_lines_by_sheet):
    metadata_ok = False
    for name, lines in cell_lines_by_sheet.items():
        if name == "Metadata" and all(label in lines for label in XLSX_METADATA_LABELS):
            metadata_ok = True
            break
    report_sheets = [name for name in sheet_names if name in XLSX_REPORT_DISTINCTIVE_SHEETS]
    report_has_data = any(
        any(line.strip() for line in cell_lines_by_sheet[name])
        for name in report_sheets
        if name in cell_lines_by_sheet
    )
    return bool((metadata_ok and report_sheets) or (len(report_sheets) >= 3 and report_has_data))


def _xlsx_resolve_part(sheet_name, sheet_part_by_name, sheet_names, names):
    part = sheet_part_by_name.get(sheet_name)
    if part is None:
        # Fall back to name-order alignment (rarely needed).
        idx = sheet_names.index(sheet_name)
        candidates = sorted(name for name in names if XLSX_SHEET_RE.match(name))
        part = candidates[idx] if idx < len(candidates) else None
    if part is None or part not in names:
        _xlsx_fail(
            f"sheet {sheet_name!r} declares missing worksheet part "
            f"{part if part is not None else '(unresolved)'}"
        )
    return part


def extract_xlsx(data):
    """Return (sheet_names, cell_lines, is_report) for a valid xlsx zip.

    Returns None when the data is a zip without xl/workbook.xml (an
    ordinary zip is skipped). Raises ScanError for malformed or
    oversized containers.
    """
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except Exception as exc:
        if b"xl/workbook.xml" in data:
            _xlsx_fail(f"cannot open zip: {exc}")
        return None
    names = set(zf.namelist())
    if "xl/workbook.xml" not in names:
        return None
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_MEMBERS:
        _xlsx_fail(f"too many zip members ({len(infos)} > {MAX_ZIP_MEMBERS})")
    total = sum(info.file_size for info in infos)
    if total > MAX_ZIP_UNCOMPRESSED:
        _xlsx_fail(f"zip uncompressed size exceeds cap ({total} > {MAX_ZIP_UNCOMPRESSED})")
    try:
        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))  # nosec B314 untrusted container, fail-closed wrapper
    except Exception as exc:
        _xlsx_fail(f"malformed xl/workbook.xml: {exc}")
    ns = f"{{{XML_NS}}}"
    sheet_names = _xlsx_sheet_names(wb_root, ns)
    shared = _xlsx_shared_strings(zf, names, ns)
    # Map workbook sheet names to their worksheet parts via xl/_rels/workbook.xml.rels
    # so cells are attributed to the correct sheet regardless of file naming order.
    part_by_id = _xlsx_part_by_id(zf)
    sheet_part_by_name = _xlsx_sheet_part_map(wb_root, ns, part_by_id)
    cell_lines_by_sheet = {}
    all_cell_lines = []
    for sheet_name in sheet_names:
        part = _xlsx_resolve_part(sheet_name, sheet_part_by_name, sheet_names, names)
        try:
            root = ET.fromstring(zf.read(part))  # nosec B314 untrusted container, fail-closed wrapper
        except Exception as exc:
            _xlsx_fail(f"malformed {part}: {exc}")
        lines = _xlsx_sheet_cell_lines(root, ns, shared)
        cell_lines_by_sheet[sheet_name] = lines
        all_cell_lines.extend(lines)
    is_report = _xlsx_is_report(sheet_names, cell_lines_by_sheet)
    return sheet_names, all_cell_lines, is_report


def extract_pdf_text(data):
    """Extract text from a PDF with pypdf; fail closed on problems."""
    import logging

    logging.getLogger("pypdf").setLevel(logging.CRITICAL)
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise PdfHardError(
            "pypdf is required to scan PDF content; install it (e.g. pip install pypdf)"
        ) from exc
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise ScanError(f"malformed PDF: {exc}") from exc
    try:
        pages = reader.pages
        page_count = len(pages)
    except Exception as exc:
        raise ScanError(f"malformed PDF: {exc}") from exc
    if page_count > MAX_PDF_PAGES:
        raise PdfHardError(f"PDF has too many pages ({page_count} > {MAX_PDF_PAGES})")
    parts = []
    cumulative = 0
    try:
        for index, page in enumerate(pages):
            page_text = page.extract_text() or ""
            parts.append(page_text)
            cumulative += len(page_text.encode("utf-8"))
            if index > 0:
                cumulative += 1  # the "\n" separator join inserts
            if cumulative > MAX_PDF_TEXT_BYTES:
                raise PdfHardError("PDF extracted text exceeds size cap")
    except PdfHardError:
        raise
    except Exception as exc:
        raise PdfHardError(f"PDF text extraction failed: {exc}") from exc
    text = "\n".join(parts)
    return text


def is_pdf_report(text):
    if "GitHub Usage Report" not in text:
        return False
    has_cover = any(token in text for token in PDF_COVER_TOKENS)
    has_heading = any(heading in text for heading in PDF_REPORT_HEADINGS)
    return has_cover or has_heading
