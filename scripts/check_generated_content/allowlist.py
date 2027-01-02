# Allowlist parsing and loading.

import tomllib

from .errors import ScanError
from .gitio import list_index_entries, read_blobs
from .rules import ALLOWED_RULES, ALLOWLIST_PATH, HEX64_RE

# ---------------------------------------------------------------------------
# Allowlist


def _require(condition, message):
    if not condition:
        raise ScanError(message)


def _validate_entry_fields(item, entries):
    _require(isinstance(item, dict), "allowlist entry must be a table")
    for field in ("path", "rule", "hash", "reason"):
        _require(field in item, f"allowlist entry missing required field: {field}")
    path = item["path"]
    rule = item["rule"]
    digest = item["hash"]
    reason = item["reason"]
    count = item.get("count", 1)
    _require(isinstance(path, str) and bool(path), "allowlist entry has invalid path")
    _require(rule in ALLOWED_RULES, f"allowlist entry has unknown rule: {rule!r}")
    _require(
        isinstance(digest, str) and HEX64_RE.match(digest) is not None,
        f"allowlist entry has invalid sha256 hash: {digest!r}",
    )
    _require(isinstance(count, int) and count >= 1, f"allowlist entry has invalid count: {count!r}")
    _require(isinstance(reason, str) and bool(reason), "allowlist entry has invalid reason")
    _require(
        not (rule == "generated-filename" and count != 1),
        f"allowlist entry for {path}: generated-filename count must be 1",
    )
    key = (path, rule, digest)
    _require(
        not any(entry_key(entry) == key for entry in entries),
        f"duplicate allowlist entry for {path}: rule {rule} hash {digest[:12]}",
    )
    return {"path": path, "rule": rule, "hash": digest, "count": count, "reason": reason}


def _allowlist_doc(data):
    try:
        return tomllib.loads(data.decode("utf-8"))
    except Exception as exc:
        raise ScanError(f"malformed allowlist TOML: {exc}") from exc


def parse_allowlist(data):
    """Parse allowlist bytes into a list of validated entry dicts."""
    doc = _allowlist_doc(data)
    raw_entries = doc.get("entries")
    if not isinstance(raw_entries, list):
        raise ScanError("allowlist must contain an 'entries' list")
    entries = []
    for item in raw_entries:
        entries.append(_validate_entry_fields(item, entries))
    return entries


def entry_key(entry):
    return (entry["path"], entry["rule"], entry["hash"])


def load_allowlist_index():
    """Read and parse the allowlist from its index blob."""
    for _mode, sha, path in list_index_entries():
        if path == ALLOWLIST_PATH:
            blobs = read_blobs([sha])
            if sha not in blobs:
                raise ScanError(f"allowlist blob not readable for {path}")
            return parse_allowlist(blobs[sha])
    raise ScanError(f"allowlist {ALLOWLIST_PATH} is missing from the git index")


def load_allowlist_disk():
    try:
        with open(ALLOWLIST_PATH, "rb") as handle:
            return parse_allowlist(handle.read())
    except FileNotFoundError as exc:
        raise ScanError(f"allowlist {ALLOWLIST_PATH} not found on disk") from exc
