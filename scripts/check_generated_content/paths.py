# Absolute-path detection and text decoding.

import hashlib
import re

from .rules import PATH_TOKEN_RE, POSIX_ROOTS, WINDOWS_DRIVE_RE

# ---------------------------------------------------------------------------
# Absolute-path detection


def is_placeholder_segment(segment):
    """True if a path segment is a complete template placeholder."""
    cleaned = segment.rstrip("\"'`),;:")
    return cleaned == "..." or (cleaned.startswith("<") and cleaned.endswith(">"))


URL_STOP_CHARS = set("\"'<>),;")


def _url_class(ch):
    return ch.isascii() and (ch.isalnum() or ch in "+.-")


def strip_url_tokens(text):
    """Remove web/scheme URL tokens except file: URLs (linear scan).

    A regex sub here is quadratic on long class-char runs because every start
    position backtracks through the run; the manual scan keeps pre-commit fast
    on minified/long-line files.
    """
    out = []
    last = 0
    search = 0
    while True:
        idx = text.find("://", search)
        if idx < 0:
            break
        j = idx - 1
        while j >= 0 and _url_class(text[j]):
            j -= 1
        run_start = j + 1
        scheme_start = run_start
        # Leftmost match: first alpha scheme char with at least one class char
        # after it before the "://" (scheme length >= 2).
        p = run_start
        while p < idx - 1 and not (text[p].isascii() and text[p].isalpha()):
            p += 1
        if p < idx - 1 and text[p].isascii() and text[p].isalpha():
            scheme_start = p
            scheme = text[scheme_start:idx]
            k = idx + 3
            while k < len(text) and not (text[k].isspace() or text[k] in URL_STOP_CHARS):
                k += 1
            if k == idx + 3:
                search = idx + 3
                continue
            if scheme.lower() == "file":
                search = k
                continue
            out.append(text[last:scheme_start])
            last = k
            search = k
        else:
            search = idx + 3
    out.append(text[last:])
    return "".join(out)


def _has_concrete_segment(token, split_re):
    """True if token contains any non-empty, non-placeholder path segment."""
    for segment in split_re.split(token):
        if not segment or is_placeholder_segment(segment):
            continue
        if any(ch.isalnum() for ch in segment):
            return True
    return False


def _is_relative_prefix(line, idx):
    """True if a root at idx is part of a longer relative path token."""
    if idx <= 0:
        return False
    prev = line[idx - 1]
    return prev.isalnum() or prev in "._-~$}"


ESCAPE_TAIL_RE = re.compile(
    r"(\\[nrtbfv0a'\"\\]|\\x[0-9a-fA-F]{1,2}|\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}"
    r"|\\[0-7]{1,3}|\\N\{[^}]*\}|\\e)$"
)
CSI_TAIL_RE = re.compile(r"(?:\x1b|\\[eE]|\\033|\\0?33|\\x1[bB]|\\u001[bB])\[[0-9;]*[A-Za-z]?$")


def _escape_boundary(line, idx):
    """True if an escape sequence or terminal color code ends right before idx.

    Saved logs quote newlines/tabs as \\n/\\t and wrap text in ANSI color
    codes; a path after such a separator is machine-local even when the
    preceding character looks like a relative-path prefix.
    """
    if idx <= 0:
        return False
    prefix = line[:idx]
    return bool(ESCAPE_TAIL_RE.search(prefix) or CSI_TAIL_RE.search(prefix))


def find_abs_path_roots(line):
    """Return the set of abs-path roots matched in a single line."""
    roots = set()
    slash_re = re.compile(r"/+")
    for root in POSIX_ROOTS:
        start = 0
        while True:
            idx = line.find(root, start)
            if idx < 0:
                break
            if _is_relative_prefix(line, idx) and not _escape_boundary(line, idx):
                start = idx + 1
                continue
            rest = line[idx + len(root) :]
            token_match = PATH_TOKEN_RE.match(rest)
            token = token_match.group(0) if token_match else ""
            if _has_concrete_segment(token, slash_re):
                roots.add(root.rstrip("/"))
            start = idx + 1
    slash_or_backslash_re = re.compile(r"[\\/]+")
    for match in WINDOWS_DRIVE_RE.finditer(line):
        start = match.start()
        if start > 0:
            prev = line[start - 1]
            prev_blocking = (prev.isascii() and prev.isalnum()) or prev == "_"
            if prev_blocking and not _escape_boundary(line, start):
                continue
        rest = line[match.end() :]
        token_match = PATH_TOKEN_RE.match(rest)
        token = token_match.group(0) if token_match else ""
        if _has_concrete_segment(token, slash_or_backslash_re):
            roots.add("<windows-drive>")
    return roots


def normalize_newlines(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def decode_text_bytes(data):
    """Decode BOM-marked UTF-8/16/32 text; otherwise UTF-8 with replacement.

    UTF-32 BOMs are tested before UTF-16 because their byte prefixes overlap
    (UTF-32LE starts with the UTF-16LE BOM). Windows-generated text files
    commonly carry these BOMs and must not bypass the detectors.
    """
    if data[:4] == b"\xff\xfe\x00\x00":
        return data[4:].decode("utf-32-le", errors="replace")
    if data[:4] == b"\x00\x00\xfe\xff":
        return data[4:].decode("utf-32-be", errors="replace")
    if data[:2] == b"\xff\xfe":
        return data[2:].decode("utf-16-le", errors="replace")
    if data[:2] == b"\xfe\xff":
        return data[2:].decode("utf-16-be", errors="replace")
    return data.decode("utf-8", errors="replace")


def try_decode_text(data):
    """Return strictly decoded text, or None when not decodable text."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        if data[:4] == b"\xff\xfe\x00\x00":
            return data[4:].decode("utf-32-le")
        if data[:4] == b"\x00\x00\xfe\xff":
            return data[4:].decode("utf-32-be")
        if data[:2] == b"\xff\xfe":
            return data[2:].decode("utf-16-le")
        if data[:2] == b"\xfe\xff":
            return data[2:].decode("utf-16-be")
    except UnicodeDecodeError:
        return None
    return None


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def iter_abs_path_matches(text):
    """Yield (line_no, trimmed_line, digest, roots) for matching lines."""
    lines = normalize_newlines(text).split("\n")
    for n, raw in enumerate(lines, 1):
        probe = strip_url_tokens(raw)
        roots = find_abs_path_roots(probe)
        if roots:
            trimmed = raw.strip()
            yield n, trimmed, sha256_text(trimmed), roots
