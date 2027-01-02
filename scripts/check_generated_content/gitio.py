# Git index plumbing helpers.

import subprocess

from .errors import ScanError

# ---------------------------------------------------------------------------
# Git plumbing


def git_output(args):
    proc = subprocess.run(["git", *args], capture_output=True)
    if proc.returncode != 0:
        raise ScanError(
            f"git {' '.join(args)} failed: {proc.stderr.decode('utf-8', 'replace').strip()}"
        )
    return proc.stdout


def list_index_entries():
    """Return [(mode, sha, path)] from `git ls-files -s -z`."""
    out = git_output(["ls-files", "-s", "-z"])
    entries = []
    for record in out.split(b"\0"):
        if not record:
            continue
        meta, _, path = record.partition(b"\t")
        mode, sha, _stage = meta.decode("utf-8").split(" ")
        entries.append((mode, sha, path.decode("utf-8")))
    return entries


def index_has_unmerged():
    return bool(git_output(["ls-files", "-u"]).strip())


def read_blobs(shas):
    """Read many blobs with a single `git cat-file --batch` call."""
    shas = sorted(set(shas))
    if not shas:
        return {}
    input_bytes = ("\n".join(shas) + "\n").encode("utf-8")
    proc = subprocess.run(
        ["git", "cat-file", "--batch"],
        input=input_bytes,
        capture_output=True,
    )
    if proc.returncode != 0:
        raise ScanError(
            f"git cat-file --batch failed: {proc.stderr.decode('utf-8', 'replace').strip()}"
        )
    out = proc.stdout
    blobs = {}
    pos = 0
    while pos < len(out):
        nl = out.index(b"\n", pos)
        header = out[pos:nl].decode("utf-8")
        parts = header.split(" ")
        if len(parts) < 3 or parts[1] != "blob":
            raise ScanError(f"unexpected cat-file --batch header: {header!r}")
        sha, size = parts[0], int(parts[2])
        start = nl + 1
        blobs[sha] = out[start : start + size]
        pos = start + size + 1
    return blobs


def staged_paths():
    out = git_output(["diff", "--cached", "--name-only", "--diff-filter=ACMRT", "-z"])
    return [p.decode("utf-8") for p in out.split(b"\0") if p]
