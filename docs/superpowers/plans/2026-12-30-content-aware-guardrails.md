> **Status:** IN PROGRESS

> Line numbers / anchors may drift; prefer function names and file paths.
>
> **Depends on:** `scripts/security` (Gitleaks, `pip-audit`, Bandit, Pillow guard) and `.github/workflows/security.yml` (`Repository security checks` job).
>
> **Implementation log:** (none yet)

# Content-Aware Generated-Report Guardrails

## Problem

Generated reports can contain account names, repository names, billing amounts, email addresses, and local filesystem paths. The current prevention has three gaps:

1. **Filename-only hook.** `.pre-commit-config.yaml`'s `forbid-generated-reports` hook only rejects staged files matching `^github-usage-.*\.json$`. A report saved under another name, in another format (text, PDF, XLSX, CSV), or pasted into a document/email body is not detected.
2. **Security script does not inspect content.** `scripts/security` runs Gitleaks, `pip-audit`, Bandit, and the temporary Pillow guard, but never checks tracked files for report data or absolute local paths.
3. **Redaction coverage is narrow.** `redact.py` is applied to file exports, not email bodies (intentional: the owner receives the full report), and PDF redaction has not been explicitly verified end-to-end. A committed email body or PDF export bypasses the filename hook entirely.

The repository already has intentional path examples/fixtures in scripts, tests, and docs, plus a few machine-specific `file://` links in older docs. A naive whole-repo grep would fail immediately, so the check needs explicit, narrowly scoped baseline handling.

## Goals

- Fail `scripts/security` (locally and in the `Security` workflow) when tracked or staged content contains:
  - absolute local paths (home directories, Windows drive paths, temp/var paths);
  - a generated report artifact or full report output in JSON, CSV, XLSX, PDF, plain text/email, or HTML email form, independent of filename and extension.
- Keep false positives manageable through an explicit, reviewed allowlist for intentional examples and test fixtures; do not exclude whole directories.
- Keep the check fast, deterministic, offline, and usable both locally and in CI.
- Add regression tests for every detector plus redaction coverage for PDF and committed email bodies.
- Preserve report generation/redaction behavior; fix redaction defects only if the new tests expose them.

## Non-goals

- Rewriting git history or removing already-published branches/reports.
- Runtime blocking of terminal output or email delivery.
- Replacing Gitleaks (secrets), CodeQL/SonarCloud (static analysis), or `pip-audit`.
- A local SonarQube helper or a standalone `pip-audit` job (both recorded as iceboxed in `TO_DO.md`).

## Detection design

### Local absolute paths

Flag paths that identify a machine or local checkout, requiring at least one path segment after the root so prose mentioning a root name is not automatically flagged:

- POSIX home paths: `/Users/<name>/...`, `/home/<name>/...`
- Windows drive-letter paths: `X:\...` (including `file:///X:/...` forms)
- Temp/var paths: `/tmp/...`, `/var/...`, `/private/var/...`

Existing intentional occurrences (inventory as of 2026-12-30) to handle in Phase 1:

- Intentional `/tmp` usage in `scripts/check`, `scripts/coverage-check`, `scripts/smoke`, `tests/test_gui_reports.py`, `tests/test_export_pdf.py`, `tests/test_export_xlsx.py`, and the archived export-reports plan example.
- Intentional Windows path fixture in `tests/test_windows_install_commands.py`.
- Real machine-specific `file://` links in `CHANGELOG.md` and `docs/start-sh-interactive-research.md` to replace with repo-relative links or generic examples.

### Generated report content

Detect report shapes from content, not just filenames:

| Format | Signals |
|---|---|
| JSON | Valid JSON object with report metadata (`username`, `period`, `generated_at`) and at least one report section (`actions`, `copilot`, `monthly_costs`, `repo_consumers`, `api_estimate`, etc.). |
| CSV | UTF-8 BOM and `### Report Metadata ###` plus another `### ... ###` report section header. |
| XLSX | ZIP workbook whose sheet names match the export set (`Metadata`, `Actions`, `Monthly Costs`, `Repos Minutes`, etc.); inspect `xl/workbook.xml` with stdlib `zipfile`/XML, no `openpyxl` needed. |
| PDF | `%PDF-` file whose extracted text contains `GitHub Usage Report` plus at least one report section heading (e.g. `Actions`, `Monthly Costs`, `Sources`). Use `pypdf` for text extraction. |
| Plain-text email/text export | `GitHub Usage Report for ` plus `Generated:` and at least one report section heading (`Actions Usage`, `Copilot`, `Monthly Costs`, `Sources`, etc.). |
| HTML email | `GitHub Usage Report` in `<title>` plus `GitHub Usage Report for ` in `<h1>`. |

Report artifacts are rejected whether redacted or unredacted: generated reports should not be committed in any form. Email bodies are rejected as full report output even though the product intentionally sends them unredacted to the owner. Legitimate fixtures in `tests/fixtures/` get explicit allowlist entries with reasons.

### Allowlist policy

- Allowlist entries are path-based and rule-based (for example: specific file + path-pattern class), never directory-wide exclusions.
- Every entry carries a short reason; unknown/unused entries should fail or warn so stale exceptions cannot accumulate silently.
- Only three categories qualify: intentional test fixtures, intentional platform/path examples in tests/docs, and the guard's own documentation/fixtures if needed.

## Resolved decisions

1. **New script:** `scripts/check-generated-content` (executable Python, stdlib plus `pypdf`), with default tracked-file mode and `--staged` mode for pre-commit. Optional path arguments support tests.
2. **Invocation:** `scripts/security` runs it on every check; the `Security` workflow already invokes `scripts/security`, so no separate workflow job is needed. Replace the filename-only `forbid-generated-reports` hook with a local pre-commit hook calling the script in `--staged` mode (keep the filename rule in the script so coverage does not shrink).
3. **Dependency:** add `pypdf>=6.21.4` to the `dev` extra (`test-pdf` already pins a compatible range) so local dev and `Security` CI can extract PDF text; regenerate `uv.lock` if required. Fail loudly with install guidance if `pypdf` is unavailable.
4. **Baseline cleanup:** replace real machine-specific links in tracked docs instead of allowlisting them; allowlist only intentional examples/fixtures.
5. **Output/exit behavior:** findings print `path:line: rule: message` to stderr and exit non-zero; unreadable report containers and scan errors fail closed, while ordinary non-report binaries are skipped.
6. **Workflow naming:** the existing `local-security` / `Local security checks` workflow job is renamed to `repository-security` / `Repository security checks` on this branch because the job runs in CI; `scripts/security` remains the same command usable locally and in CI.

## Phase 1 — Baseline cleanup and allowlist

- [ ] Replace machine-specific `file://` links in `CHANGELOG.md` and `docs/start-sh-interactive-research.md` with repo-relative links or generic examples.
- [ ] Add the explicit allowlist (e.g. `scripts/generated_content_allowlist.toml` or a clearly documented constant) for intentional `/tmp`/Windows fixtures and `tests/fixtures/*` report samples, each with a reason.
- [ ] Record the baseline inventory in tests so new unexplained paths or report artifacts fail while existing intentional cases remain documented.

## Phase 2 — Content scanner

- [ ] Implement `scripts/check-generated-content` with:
  - git-aware file discovery (`git ls-files -z` by default; `git diff --cached`/index blobs for `--staged`; explicit paths for tests);
  - UTF-8/text handling with safe binary skipping, except report containers (`.pdf`, `.xlsx`) which are inspected or flagged if unreadable;
  - absolute-path rules, report-shape detectors, allowlist matching, and deterministic error output.
- [ ] Keep helper functions focused and typed; add docstrings where functions are non-trivial.
- [ ] Make failures fail closed (including missing `pypdf`, unreadable report containers, and malformed config/allowlist).

## Phase 3 — Wiring and dependencies

- [ ] Call the content scanner from `scripts/security` (after Gitleaks, before dependency/lint audits) and include its failure in the script exit status.
- [ ] Update `.pre-commit-config.yaml`: replace the filename-only `forbid-generated-reports` fail hook with a local `scripts/check-generated-content --staged` hook that covers the old filename behavior plus content checks.
- [ ] Add `pypdf>=6.21.4` to `pyproject.toml` `[project.optional-dependencies].dev`, regenerate `uv.lock`, and confirm `scripts/security` finds it in CI's `python -m pip install -e '.[dev]'` environment.
- [ ] Update `docs/development.md` (and `docs/repo-harness-guidance.md` if needed) to describe the content check and clarify that `scripts/security` runs both locally and in the `Security` workflow's `Repository security checks` job.
- [ ] Verify the `Security` workflow needs no extra checkout depth/network step for the scanner beyond the existing `scripts/security` invocation.

## Phase 4 — Tests and redaction coverage

- [ ] Add `tests/test_check_generated_content.py` covering:
  - every absolute-path pattern, clean prose/comments, allowlisted intentional examples, and stale/unknown allowlist entries;
  - generated JSON, CSV, XLSX, PDF, plain-text/email, and HTML email outputs (from test data in `tests/fixtures/`) detected regardless of filename;
  - clean unrelated documents and non-report binaries passing;
  - `--staged` mode in a temporary git repo (including staged-only detection and ignoring unstaged changes);
  - unreadable report containers and missing scanner dependencies failing closed.
- [ ] Add redaction tests:
  - PDF export round-trip through `export_report.export(..., redact_data=True, output_path=...)`: assert redacted output contains markers and no fixture username/repo/dollar values or raw local paths;
  - verify existing CSV/JSON/XLSX/text export redaction still holds and email bodies remain intentionally unredacted;
  - assert the scanner detects committed plain-text and HTML email bodies containing raw report content.
- [ ] If PDF/structured redaction exposes a defect, fix it narrowly in `redact.py`/export orchestration with regression tests.

## Phase 5 — Documentation lifecycle and verification

- [ ] Add `CHANGELOG.md` `[Unreleased]` entries for the new content guard and hook/rename changes.
- [ ] Remove the completed content-guardrails bullet from `TO_DO.md`; retain the remaining gate-test item with a note if still open.
- [ ] Mark this plan `> **Status:** COMPLETE`, prepend dated `**Done:**` notes, and move it to `docs/superpowers/plans/archived/` in the same change set.
- [ ] Run `scripts/security`, `scripts/check`, `scripts/docs-check`, `pre-commit run --all-files` (or equivalent hooks), and `git diff --check`.
- [ ] Negative/manual checks: stage a synthetic report/email/absolute-path file in a scratch checkout and confirm the guard blocks it; confirm a clean tree passes.

## Implementation order

1. Phase 1 (baseline cleanup + allowlist), then Phase 2 (scanner) and Phase 4 (tests) together.
2. Phase 3 wiring + dependency lock update.
3. Phase 5 docs/TO_DO/changelog/plan archival and full verification.

## Verification

- [ ] `scripts/security` fails on synthetic absolute paths and generated report outputs in every supported format, and passes on the clean repository.
- [ ] Existing intentional fixtures/examples pass only through explicit allowlist entries with reasons.
- [ ] `scripts/check`, `scripts/docs-check`, pre-commit hooks, and `git diff --check` pass.
- [ ] No tokens, generated reports, or machine-specific paths added; report export/email behavior otherwise unchanged.
