"""Git-mode tests for ``scripts/check-generated-content``.

Each test runs the real scanner subprocess with ``cwd`` set to an
isolated temporary git repo (created with ``git init``) whose index
contains ``scripts/generated_content_allowlist.toml`` (``entries = []``
by default).
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check-generated-content"
TMP = "/" + "tmp"


def git(repo: Path, *args: str) -> None:
    env = os.environ.copy()
    env.update(
        {
            "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        }
    )
    subprocess.run(["git", *args], cwd=repo, check=True, env=env, capture_output=True, text=True)


def scanner(repo: Path, *args: str):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=repo,
        check=False,
        text=True,
        capture_output=True,
    )


def abs_path_hash(line: str) -> str:
    return hashlib.sha256(line.strip().encode("utf-8")).hexdigest()


@contextmanager
def temporary_git_repo():
    """Create an isolated git repo with the allowlist tracked."""
    with patch.dict(os.environ):
        local_vars = subprocess.check_output(
            ["git", "rev-parse", "--local-env-vars"], text=True
        ).splitlines()
        for name in local_vars:
            os.environ.pop(name, None)
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git(repo, "init")
            git(repo, "config", "user.email", "test@example.com")
            git(repo, "config", "user.name", "Test User")
            allow = repo / "scripts" / "generated_content_allowlist.toml"
            allow.parent.mkdir(parents=True, exist_ok=True)
            allow.write_text("entries = []\n", encoding="utf-8")
            git(repo, "add", "-A")
            git(repo, "commit", "-m", "init")
            yield repo


class GitModeScannerTests(unittest.TestCase):
    """Full-index and --staged mode behavior in temp repos."""

    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.repo = stack.enter_context(temporary_git_repo())

    def test_missing_allowlist_fails_closed(self):
        allow = self.repo / "scripts" / "generated_content_allowlist.toml"
        allow.unlink()
        git(self.repo, "add", "-A")
        result = scanner(self.repo)
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing from the git index", result.stderr)

    def test_allowlist_count_suppresses_only_approved_occurrences(self):
        sensitive = self.repo / "dup.txt"
        sensitive.write_text(
            TMP + "/scratch/dup.txt\n" + TMP + "/scratch/dup.txt\n", encoding="utf-8"
        )
        git(self.repo, "add", "dup.txt")
        digest = abs_path_hash(TMP + "/scratch/dup.txt")
        allow = self.repo / "scripts" / "generated_content_allowlist.toml"
        allow.write_text(
            "[[entries]]\n"
            'path = "dup.txt"\nrule = "abs-path"\n'
            f'hash = "{digest}"\ncount = 1\nreason = "test"\n',
            encoding="utf-8",
        )
        git(self.repo, "add", "scripts/generated_content_allowlist.toml")
        result = scanner(self.repo, "--staged")
        self.assertEqual(result.returncode, 1)
        self.assertIn("dup.txt:2: abs-path", result.stderr)
        self.assertNotIn("dup.txt:1:", result.stderr)
        self.assertIn("stale allowlist entry", result.stderr)

    # staged-only detection: index blob is scanned, working tree ignored

    def test_staged_only_detection(self):
        sensitive = self.repo / "abs.txt"
        sensitive.write_text(TMP + "/scratch/file.txt\n", encoding="utf-8")
        git(self.repo, "add", "abs.txt")
        sensitive.write_text("clean\n", encoding="utf-8")
        result = scanner(self.repo, "--staged")
        self.assertEqual(result.returncode, 1)
        self.assertIn("abs-path", result.stderr)

    # unstaged edits ignored

    def test_unstaged_edits_ignored(self):
        tracked = self.repo / "clean.txt"
        tracked.write_text("hello\n", encoding="utf-8")
        git(self.repo, "add", "clean.txt")
        git(self.repo, "commit", "-m", "add clean")
        tracked.write_text(TMP + "/scratch/file.txt\n", encoding="utf-8")
        for args in ([], ["--staged"]):
            with self.subTest(args=args):
                result = scanner(self.repo, *args)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stderr, "")

    # allowlist index-source safety: unstaged allowlist edit cannot suppress

    def test_unstaged_allowlist_edit_cannot_suppress(self):
        sensitive = self.repo / "abs.txt"
        sensitive.write_text(TMP + "/scratch/file.txt\n", encoding="utf-8")
        git(self.repo, "add", "abs.txt")
        allow = self.repo / "scripts" / "generated_content_allowlist.toml"
        digest = abs_path_hash(TMP + "/scratch/file.txt")
        allow.write_text(
            "[[entries]]\n"
            'path = "abs.txt"\nrule = "abs-path"\n'
            f'hash = "{digest}"\ncount = 1\nreason = "test"\n',
            encoding="utf-8",
        )
        result = scanner(self.repo, "--staged")
        self.assertEqual(result.returncode, 1)
        self.assertIn("abs-path", result.stderr)

    # staged allowlist change applies atomically

    def test_staged_allowlist_change_applies_atomically(self):
        sensitive = self.repo / "abs.txt"
        sensitive.write_text(TMP + "/scratch/file.txt\n", encoding="utf-8")
        git(self.repo, "add", "abs.txt")
        allow = self.repo / "scripts" / "generated_content_allowlist.toml"
        digest = abs_path_hash(TMP + "/scratch/file.txt")
        allow.write_text(
            "[[entries]]\n"
            'path = "abs.txt"\nrule = "abs-path"\n'
            f'hash = "{digest}"\ncount = 1\nreason = "test"\n',
            encoding="utf-8",
        )
        git(self.repo, "add", "scripts/generated_content_allowlist.toml")
        result = scanner(self.repo, "--staged")
        self.assertEqual(result.returncode, 0)
        self.assertIn("0 finding(s)", result.stdout)

    # full-index filename backstop

    def test_filename_backstop_root_and_nested(self):
        root_file = self.repo / "github-usage-x.json"
        root_file.write_text("clean\n", encoding="utf-8")
        nested = self.repo / "reports" / "github-usage-x.json"
        nested.parent.mkdir(parents=True, exist_ok=True)
        nested.write_text("clean\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        result = scanner(self.repo)
        self.assertEqual(result.returncode, 1)
        self.assertIn("generated-filename", result.stderr)
        self.assertIn("github-usage-x.json", result.stderr)
        self.assertIn("reports/github-usage-x.json", result.stderr)

    def test_filename_backstop_in_staged_mode(self):
        root_file = self.repo / "github-usage-x.json"
        root_file.write_text("clean\n", encoding="utf-8")
        nested = self.repo / "reports" / "github-usage-x.json"
        nested.parent.mkdir(parents=True, exist_ok=True)
        nested.write_text("clean\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-m", "add generated names")
        other = self.repo / "other.txt"
        other.write_text("clean\n", encoding="utf-8")
        git(self.repo, "add", "other.txt")
        result = scanner(self.repo, "--staged")
        self.assertEqual(result.returncode, 1)
        self.assertIn("generated-filename", result.stderr)

    def test_filename_directory_collision_negative(self):
        collision1 = self.repo / "github-usage-config" / "settings.json"
        collision1.parent.mkdir(parents=True, exist_ok=True)
        collision1.write_text("clean\n", encoding="utf-8")
        collision2 = self.repo / "reports" / "github-usage-old" / "data.json"
        collision2.parent.mkdir(parents=True, exist_ok=True)
        collision2.write_text("clean\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        result = scanner(self.repo)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    # stale allowlist validation against the full index

    def _write_allowlist_with_entry(self, digest):
        allow = self.repo / "scripts" / "generated_content_allowlist.toml"
        allow.write_text(
            "[[entries]]\n"
            'path = "abs.txt"\n'
            'rule = "abs-path"\n'
            f'hash = "{digest}"\n'
            "count = 1\n"
            'reason = "test"\n',
            encoding="utf-8",
        )

    def test_stale_allowlist_valid_then_changed(self):
        sensitive = self.repo / "abs.txt"
        sensitive.write_text(TMP + "/scratch/file.txt\n", encoding="utf-8")
        self._write_allowlist_with_entry(abs_path_hash(TMP + "/scratch/file.txt"))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-m", "entry")
        result = scanner(self.repo)
        self.assertEqual(result.returncode, 0)
        sensitive.write_text(TMP + "/other/file.txt\n", encoding="utf-8")
        git(self.repo, "add", "abs.txt")
        result = scanner(self.repo)
        self.assertEqual(result.returncode, 1)
        self.assertIn("stale allowlist entry", result.stderr)

    def test_stale_allowlist_after_deletion(self):
        sensitive = self.repo / "abs.txt"
        sensitive.write_text(TMP + "/scratch/file.txt\n", encoding="utf-8")
        self._write_allowlist_with_entry(abs_path_hash(TMP + "/scratch/file.txt"))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-m", "entry")
        sensitive.unlink()
        git(self.repo, "add", "-A")
        result = scanner(self.repo)
        self.assertEqual(result.returncode, 1)
        self.assertIn("stale allowlist entry", result.stderr)

    # --pre-commit mode selection

    def test_pre_commit_mode_selection(self):
        bad = self.repo / "bad.txt"
        bad.write_text(TMP + "/committed\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-m", "bad")
        other = self.repo / "other.txt"
        other.write_text("clean\n", encoding="utf-8")
        git(self.repo, "add", "other.txt")
        result = scanner(self.repo, "--pre-commit")
        self.assertEqual(result.returncode, 1)
        self.assertIn("abs-path", result.stderr)
        result = scanner(self.repo, "--pre-commit", "other.txt")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")
        result = scanner(self.repo, "--pre-commit", "missing.txt")
        self.assertEqual(result.returncode, 1)
        self.assertIn("abs-path", result.stderr)

    def test_pre_commit_double_dash_filename(self):
        clean = self.repo / "--clean.txt"
        clean.write_text("clean\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        result = scanner(self.repo, "--pre-commit", "--clean.txt")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    # staged deletions are skipped

    def test_staged_deletion_skipped(self):
        p = self.repo / "del.txt"
        p.write_text("hello\n", encoding="utf-8")
        git(self.repo, "add", "del.txt")
        git(self.repo, "commit", "-m", "add")
        p.unlink()
        git(self.repo, "add", "-A")
        result = scanner(self.repo, "--staged")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    # rename to a generated filename is flagged

    def test_rename_to_generated_filename_flagged(self):
        old = self.repo / "old.txt"
        old.write_text("hello\n", encoding="utf-8")
        git(self.repo, "add", "old.txt")
        git(self.repo, "commit", "-m", "add")
        git(self.repo, "mv", "old.txt", "github-usage-x.json")
        result = scanner(self.repo, "--staged")
        self.assertEqual(result.returncode, 1)
        self.assertIn("generated-filename", result.stderr)

    # symlinks: target text is scanned, never followed

    def test_symlink_with_tmp_target_flagged(self):
        link = self.repo / "link.md"
        link.symlink_to(TMP + "/target")
        git(self.repo, "add", "link.md")
        result = scanner(self.repo, "--staged")
        self.assertEqual(result.returncode, 1)
        self.assertIn("abs-path", result.stderr)

    def test_symlink_with_clean_target_not_flagged(self):
        link = self.repo / "link.md"
        link.symlink_to("clean.txt")
        git(self.repo, "add", "link.md")
        result = scanner(self.repo, "--staged")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    # regular -> symlink type change (T) via --staged

    def test_symlink_type_change_detected(self):
        p = self.repo / "typechange.txt"
        p.write_text("clean\n", encoding="utf-8")
        git(self.repo, "add", "typechange.txt")
        git(self.repo, "commit", "-m", "add")
        p.unlink()
        p.symlink_to(TMP + "/x")
        git(self.repo, "add", "typechange.txt")
        result = scanner(self.repo, "--staged")
        self.assertEqual(result.returncode, 1)
        self.assertIn("abs-path", result.stderr)

    # gitlink (mode 160000) is recorded and skipped

    def test_gitlink_recorded_and_skipped(self):
        git(
            self.repo,
            "update-index",
            "--add",
            "--cacheinfo",
            "160000,0123456789012345678901234567890123456789,submod",
        )
        result = scanner(self.repo)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    # unmerged index fails closed

    def _create_conflict(self):
        base_branch = subprocess.run(
            ["git", "symbolic-ref", "--short", "HEAD"],
            cwd=self.repo,
            capture_output=True,
            text=True,
        ).stdout.strip()
        c = self.repo / "c.txt"
        c.write_text("one\n", encoding="utf-8")
        git(self.repo, "add", "c.txt")
        git(self.repo, "commit", "-m", "base")
        git(self.repo, "checkout", "-b", "s1")
        c.write_text("two\n", encoding="utf-8")
        git(self.repo, "commit", "-am", "s1")
        git(self.repo, "checkout", base_branch)
        git(self.repo, "checkout", "-b", "s2")
        c.write_text("three\n", encoding="utf-8")
        git(self.repo, "commit", "-am", "s2")
        subprocess.run(
            ["git", "merge", "s1"],
            cwd=self.repo,
            capture_output=True,
            text=True,
        )

    def test_unmerged_index_fails_closed(self):
        self._create_conflict()
        result = scanner(self.repo)
        self.assertEqual(result.returncode, 1)
        self.assertIn("resolve merge conflicts before scanning", result.stderr)
