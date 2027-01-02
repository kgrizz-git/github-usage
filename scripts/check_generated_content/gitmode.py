# Git-mode orchestration: allowlist enforcement, modes, CLI entry.

import os
import subprocess
import sys

from .allowlist import load_allowlist_disk, load_allowlist_index
from .cli import parse_cli
from .errors import ScanError, UsageError
from .gitio import index_has_unmerged, list_index_entries, read_blobs, staged_paths
from .paths import sha256_text
from .rules import FILENAME_RE, MAX_FILE_BYTES
from .scan import make_match, scan_blob

# ---------------------------------------------------------------------------
# Orchestration


def ordered_index_paths(entries):
    """Return unique index paths in index order."""
    seen = set()
    out = []
    for _mode, _sha, path in entries:
        if path not in seen:
            seen.add(path)
            out.append(path)
    return out


def index_map(entries):
    """Return {path: (mode, sha)} for index entries."""
    return {path: (mode, sha) for mode, sha, path in entries}


def load_index_blobs(entries):
    """Return (blobs, oversized) for non-gitlink index blobs.

    Size caps are applied BEFORE reading: blobs larger than MAX_FILE_BYTES are
    never loaded into memory. `oversized` maps their sha to size so callers can
    fail closed on any oversized file instead of scanning it unseen.
    """
    shas = [sha for mode, sha, _path in entries if mode != "160000"]
    sizes = git_blob_sizes(shas)
    oversized = {
        sha: size for sha, size in sizes.items() if size is not None and size > MAX_FILE_BYTES
    }
    kept = [sha for sha in shas if sha not in oversized]
    return read_blobs(kept), oversized


def handle_oversized(path, sha, oversized_sizes):
    """Fail closed on oversized files instead of skipping them unseen."""
    raise ScanError(
        f"{path}: oversized file ({oversized_sizes[sha]} bytes > {MAX_FILE_BYTES}); inspect manually"
    )


def git_blob_sizes(shas):
    """Return {sha: size} via a single cat-file --batch-check pass."""
    if not shas:
        return {}
    proc = subprocess.run(
        ["git", "cat-file", "--batch-check"],
        input=("\n".join(shas) + "\n").encode("utf-8"),
        capture_output=True,
    )
    if proc.returncode != 0:
        raise ScanError(
            "git cat-file --batch-check failed: " + proc.stderr.decode("utf-8", "replace").strip()
        )
    sizes = {}
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1] == "blob":
            try:
                sizes[parts[0]] = int(parts[2])
            except ValueError:
                sizes[parts[0]] = None
    return sizes


def apply_allowlist(matches, allowlist):
    """Split matches into (unsuppressed, suppressed bookkeeping)."""
    by_key = {}
    for entry in allowlist:
        key = (entry["path"], entry["rule"], entry["hash"])
        by_key.setdefault(key, []).append(entry)
    used = {}
    unsuppressed = []
    for match in matches:
        key = (match["path"], match["rule"], match["hash"])
        candidates = by_key.get(key)
        if candidates:
            count = candidates[0]["count"]
            seen = used.get(key, 0)
            if seen < count:
                used[key] = seen + 1
                continue
        unsuppressed.append(match)
    return unsuppressed


def _validate_filename_entry(entry, path):
    expected = sha256_text(path)
    found = 1 if (FILENAME_RE.search(path) and expected == entry["hash"]) else 0
    if found != entry["count"]:
        raise ScanError(
            f"stale allowlist entry for {path}: rule generated-filename "
            f"expected count {entry['count']}, found {found}"
        )


def _validate_blob_entry(entry, path, path_modes, blob_map, oversized):
    mode = path_modes.get(path, ("", ""))[0]
    if mode == "160000":
        raise ScanError(f"stale allowlist entry: gitlink has no blob: {path}")
    sha = path_modes.get(path, ("", ""))[1]
    if sha in oversized:
        raise ScanError(f"allowlist entry exceeds size cap and cannot be validated: {path}")
    data = blob_map.get(sha)
    if data is None:
        raise ScanError(f"stale allowlist entry: index blob missing for {path}")
    path_matches = scan_blob(path, data, allow_containers=(mode != "120000"))
    count = sum(
        1
        for match in path_matches
        if match["rule"] == entry["rule"] and match["hash"] == entry["hash"]
    )
    if count != entry["count"]:
        raise ScanError(
            f"stale allowlist entry for {path}: rule {entry['rule']} "
            f"hash {entry['hash']} expected count {entry['count']}, found {count}"
        )


def validate_allowlist(entries, index_paths, blob_map, path_modes, oversized=None):
    """Re-evaluate every allowlist entry against the full index."""
    index_path_set = set(index_paths)
    oversized = oversized or {}
    for entry in entries:
        path = entry["path"]
        if path not in index_path_set:
            raise ScanError(f"stale allowlist entry: path not in git index: {path}")
        if entry["rule"] == "generated-filename":
            # Filename matches are emitted against the path, not the blob, so
            # validate them from the path directly (no blob required).
            _validate_filename_entry(entry, path)
            continue
        _validate_blob_entry(entry, path, path_modes, blob_map, oversized)


def emit_finding(match):
    prefix = match["path"]
    if match["line"] is not None:
        prefix = f"{prefix}:{match['line']}"
    print(f"{prefix}: {match['rule']}: {match['message']}", file=sys.stderr)


def finish(unsuppressed, allowlist_count):
    """Emit unsuppressed findings and the success summary."""
    for match in unsuppressed:
        emit_finding(match)
    if unsuppressed:
        return 1
    print(f"{len(unsuppressed)} finding(s), {allowlist_count} allowlist entr(ies) validated")
    return 0


def _filename_match(path):
    if not FILENAME_RE.search(path):
        return None
    return make_match(
        path,
        "generated-filename",
        sha256_text(path),
        None,
        f"generated filename: {path}",
    )


def run_file_paths(paths):
    """file-paths mode: scan the given files from disk."""
    allowlist = load_allowlist_disk()
    matches = []
    for path in paths:
        try:
            size = os.path.getsize(path)
        except OSError as exc:
            raise ScanError(f"cannot read {path}: {exc}") from exc
        if size > MAX_FILE_BYTES:
            raise ScanError(
                f"{path}: oversized file ({size} bytes > {MAX_FILE_BYTES}); inspect manually"
            )
        try:
            # Paths come from the operator's explicit CLI arguments; the
            # guardrail scanner is meant to read exactly those files.
            with open(path, "rb") as handle:  # NOSONAR
                data = handle.read()
        except OSError as exc:
            raise ScanError(f"cannot read {path}: {exc}") from exc
        matches.extend(scan_blob(path, data))
        filename_match = _filename_match(path)
        if filename_match is not None:
            matches.append(filename_match)
    unsuppressed = apply_allowlist(matches, allowlist)
    return finish(unsuppressed, len(allowlist))


def _index_blob_matches(path, mode_, sha, oversized, blob_map):
    if mode_ == "160000":
        return []  # gitlink: recorded, not followed
    if sha in oversized:
        handle_oversized(path, sha, oversized)
        return []
    data = blob_map.get(sha)
    if data is None:
        raise ScanError(f"index blob missing for {path}")
    return scan_blob(path, data, allow_containers=(mode_ != "120000"))


def run_git_mode(mode):
    """Default (full index) and --staged modes."""
    entries = list_index_entries()
    if index_has_unmerged():
        raise ScanError("resolve merge conflicts before scanning")
    index_paths = ordered_index_paths(entries)
    allowlist = load_allowlist_index()
    blob_map, oversized = load_index_blobs(entries)
    path_modes = index_map(entries)
    scan_paths = index_paths if mode == "full" else staged_paths()
    matches = []
    # Full-index filename backstop in every mode.
    for path in index_paths:
        filename_match = _filename_match(path)
        if filename_match is not None:
            matches.append(filename_match)
    seen_paths = set()
    for path in scan_paths:
        if path in seen_paths:
            continue
        seen_paths.add(path)
        mode_, sha = path_modes.get(path, ("", ""))
        if not mode_:
            raise ScanError(f"staged path {path} has no index entry; refusing to scan working tree")
        matches.extend(_index_blob_matches(path, mode_, sha, oversized, blob_map))
    unsuppressed = apply_allowlist(matches, allowlist)
    for match in unsuppressed:
        emit_finding(match)
    validate_allowlist(allowlist, index_paths, blob_map, path_modes, oversized=oversized)
    print(f"{len(unsuppressed)} finding(s), {len(allowlist)} allowlist entr(ies) validated")
    return 1 if unsuppressed else 0


def run(argv):
    mode, paths = parse_cli(argv)
    if mode == "file-paths":
        return run_file_paths(paths)
    return run_git_mode(mode)


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    try:
        return run(argv)
    except (ScanError, UsageError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
