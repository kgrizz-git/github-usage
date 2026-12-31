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
2. **Security script does not inspect content.** `scripts/security` runs Gitleaks, `pip-audit`, Bandit, and the temporary Pillow guard, but never checks committed/index content for report data or absolute local paths.
3. **Redaction coverage is narrow and partial by design.** `redact.py` is applied to file exports, not email bodies (intentional: the owner receives the full report), and PDF redaction has not been explicitly verified end-to-end. The documented redaction contract is partial: it masks top-level username, `repo` key values, and dollar-formatted strings, but preserves numeric costs and embedded names/URLs. A committed email body or PDF export bypasses the filename hook entirely.

The repository already has intentional path examples/fixtures in scripts, tests, and docs, a complete sample report in an archived email plan, and a few machine-specific `file://` links in older docs. A naive whole-repo grep would fail immediately, so the check needs exact baseline handling and structure-aware detectors.

## Goals

- Fail `scripts/security` (locally and in the `Security` workflow) when the **git index content that would be committed** contains:
  - absolute local paths (home directories, Windows drive paths, temp/var paths);
  - a generated report artifact or full report output in JSON, CSV, XLSX, PDF, plain text/email, or HTML email form, independent of filename and extension (both redacted and unredacted artifacts).
- Keep false positives manageable through an explicit, reviewed allowlist for intentional examples and test fixtures; do not exclude whole directories or use wildcards.
- Keep the check fast, deterministic, offline, and usable both locally and in CI.
- Add regression tests for every detector plus redaction coverage for PDF and committed email bodies.
- Preserve report generation and the documented partial-redaction semantics; fix redaction defects only if the new tests expose a mismatch with that contract.

## Non-goals

- Rewriting git history or removing already-published branches/reports.
- Runtime blocking of terminal output or email delivery.
- Broadening redaction to anonymize all embedded names/costs (a separate product decision if desired).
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
- Explicit exact-file allowlist entries (no `tests/fixtures/*` wildcard) for report-shaped test fixtures such as `tests/fixtures/export_report_data.json` and `tests/fixtures/email_report_data.json`. The archived `docs/superpowers/plans/archived/plan-email-report.md` contains a complete embedded plain-text sample report at lines 415-464 and **will** match the embedded text rule, so it requires an exact file+rule allowlist entry (making the entry used, not stale).

### Generated report content

Detect report shapes from **content and magic bytes**, not extensions, and handle minimal reports (empty/optional sections omitted):

| Format | Signals |
|---|---|
| JSON | Whole file parses as a JSON object; flag when it has the export-wrapper `forecast` key, **or** a report metadata pair (`username` with `period` or `generated_at`), **or** at least two keys from the complete current + legacy report top-level key set (`username`, `period`, `generated_at`, `warnings`, `errors`, `actions`, `copilot`, `git_lfs`, `monthly_costs`, `repo_consumers`, `workflow_breakdown`, `artifact_storage`, `release_assets`, `api_estimate`, `insights`, `copilot_premium`, `copilot_billing`, `lfs_billing`, `storage_summary`, `sources`, `forecast`, `account`, `rate_limits`, `repo_actions`, `actions_os_breakdown`, `billing_history`, `storage_analysis`), **or** any single report-schema key with a non-null/non-empty payload (non-empty string/list/dict or scalar number/bool) — covering all report keys, including `username`, `warnings`, `errors`, `actions`, `copilot`, `repo_consumers`, etc. This deliberately treats renamed minimal exports such as `{"username": "octocat"}`, `{"actions": {"minutes": 1250.0}}`, `{"copilot": {"total_requests": 42.0}}`, and `{"repo_consumers": {"by_minutes": [{"repo": "octocat/api"}]}}` as report signals. Ordinary JSON configs with unrelated keys pass; if a legitimate config file collides with report keys, it requires an **exact reviewed allowlist exception** (path + rule + content hash + count), which suppresses only that file/content. `export_json.write({})` produces `{"forecast": null}` and matches via `forecast`. Residual limitation: zero-key `{}` and report keys whose values are `null`/empty containers/empty strings (e.g. `{"warnings": []}`, `{"errors": {}}`, `{"username": ""}`) carry no report content and rely on the filename backstop. |
| CSV | **Both alternatives require a leading UTF-8 BOM**: BOM + `### Report Metadata ###` header (even with no metadata rows, as `export_csv.write({})` produces), or BOM + at least two known `### ... ###` report section headers. The BOM requirement prevents matching Markdown/code examples of section headers. |
| XLSX | ZIP magic bytes with `xl/workbook.xml`; report sheet names (`Metadata`, `Actions`, `Monthly Costs`, `Repos Minutes`, etc.) and any worksheet/shared-string cells are inspected with stdlib `zipfile`/XML, no `openpyxl` needed. Renamed `.xlsx` files still match. |
| PDF | `%PDF-` magic bytes; text extracted with `pypdf` contains `GitHub Usage Report` plus cover metadata (`Username:`, `Period:`, or `Generated:`) and/or a report section heading. Renamed `.pdf` files still match. |
| Plain-text email/text export | **Line-anchored, non-template matching** anywhere in the file (document start, Markdown prose/code block, or email text): a trimmed line whose full content matches `GitHub Usage Report for <value>` (anchored `^...$`, value must not be a format template such as Python f-string syntax with `f"` prefix or `{...}` placeholders), followed within 3 lines by a trimmed line starting `Generated:` or equal to `Period: current month`. Report headings from the actual formatter (`Actions`, `Copilot Premium Requests`/`Copilot AI Credits`/`Copilot Usage`, `Git LFS`, `Monthly Cost Estimate`, `Actions Artifact Storage`, `Release Asset Inventory`, `Key Insights`, `Unavailable Data`, `REST API Usage`, `Sources`) reinforce it. The anchored full-line rule does not match source templates such as `email_report_text.py:427` (`f"GitHub Usage Report for ..."`); add both source files to clean-tree tests. |
| HTML email | An `<html ...> ... </html>` block anywhere in the file (complete document or wrapped/embedded in Markdown/prose, opaque doctype optional) whose content includes a real `<title>GitHub Usage Report</title>` element and `<h1>GitHub Usage Report for <non-template value></h1>` (reject `{...}`/`f"` Python template values). This catches pasted/wrapped HTML bodies while avoiding the Python source templates in `src/github_usage/email_report_html.py` (there, the `<h1>` literal sits outside the contiguous `<html>`/head and `</html>` tail constants); test both generated HTML and both source templates explicitly. |

Report artifacts are rejected whether redacted or unredacted: generated reports should not be committed in any form. Email bodies are rejected as full report output even though the product intentionally sends them unredacted to the owner.

### Git index scanning semantics

Both default (`scripts/security`) and `--staged` (pre-commit) modes scan **git index blobs**, so a staged sensitive blob cannot hide behind a clean working tree:

- Default: enumerate all index entries with `git ls-files -s -z` and read each blob by SHA (`git cat-file blob <sha>`), applying size caps before reading.
- `--staged`: enumerate staged added/modified/renamed/type-changed entries with `git diff --cached --name-only --diff-filter=ACMRT -z` and read their index blobs. `T` (type change, e.g. regular↔symlink) is required so a staged type change cannot introduce an uninspected sensitive blob. Deletions are skipped; renames scan the destination path. Untracked/unstaged working-tree edits are not scanned (this is a commit guard); optional explicit path arguments remain available for tests/tools.
- **Full-index filename backstop in every mode:** both default and `--staged` modes always check the path-aware, single-segment-basename filename rule `(^|/)github-usage-[^/]*\.json$` against **all repo-relative index paths** (`git ls-files -s -z`), so root-level and nested default paths such as `reports/github-usage-<username>-<date>.json` fail even when the index is clean or when only unrelated files are staged, while directory-collision paths such as `github-usage-config/settings.json` and `reports/github-usage-old/data.json` do not match. Tests cover root/nested positive paths and directory-collision negative paths.
- **Pre-commit and `--all-files`:** the hook invokes `scripts/check-generated-content --pre-commit` and lets pre-commit pass filenames (`pass_filenames: true`, no file filter). If every supplied filename is in the staged change set, the wrapper runs staged mode; otherwise (for example `pre-commit run --all-files` or explicit `--files`) it runs full-index mode so already-tracked files are content-scanned too. Both modes preserve filename and content checks; deleted supplied paths are skipped and renames/type changes follow the rules above.
- Unmerged index entries (`git ls-files -u` non-empty) fail closed with a clear "resolve merge conflicts before scanning" error rather than silently picking a stage.
- Symlinks (mode `120000`) are never followed; their link-target blob is scanned as text only.

### Allowlist policy

- Allowlist entries are exact `path` + `rule` + **approved-content hash and exact count** entries with a short reason, never directory-wide exclusions or wildcards. The hash covers the normalized matched line(s)/block (line-number-independent); the count records exactly how many such matches are approved (default 1).
- An entry suppresses only matches with the same path, rule ID, and content hash, up to its approved count. Any additional or different match under the same rule in that file fails, and changing the file's approved content invalidates the hash instead of silently allowing the new content.
- Unused/stale entries fail against the **full git index**, not only the scanned subset: in both default and `--staged` modes, re-evaluate each entry's index blob and rule and require exactly the recorded match count/content hash (the scanner reads only allowlisted blobs for this validation in staged mode). A missing path, changed hash, or different count is stale and fails, so exceptions cannot accumulate silently while unrelated staged commits still validate unchanged fixtures.
- Eligible categories: intentional fixtures, platform/path examples in tests/docs, the guard's own documentation/fixtures, and reviewed legitimate checked-in config files whose keys/values collide with report heuristics (with explicit justification and exact hash+count so only that file/content is exempt).

### Resource and failure handling

- Cap inspected file size, ZIP member count, and total uncompressed bytes; cap PDF pages/text size before extraction.
- Malformed/oversized report containers (PDF/XLSX) fail closed with a clear message for manual review; ordinary non-report binaries are skipped after magic-byte classification.
- Missing `pypdf`, missing `git`, malformed allowlist entries, and scan errors exit non-zero.

## Resolved decisions

1. **New script:** `scripts/check-generated-content` (executable Python, stdlib plus `pypdf`), with default index-wide mode and `--staged` mode for pre-commit. Optional path arguments support tests.
2. **Invocation:** `scripts/security` runs it in full-index mode on every check; the `Security` workflow already invokes `scripts/security`, so no separate workflow job is needed. Replace the filename-only `forbid-generated-reports` hook with a local pre-commit hook calling `scripts/check-generated-content --pre-commit` with pre-commit-supplied filenames: staged changes use `--staged` behavior, while `pre-commit run --all-files` (or any run including non-staged filenames) uses full-index mode. The filename rule runs against the full index in every mode, so existing tracked `github-usage-*.json` files are still caught even with a clean index; content checks remain in all modes.
3. **Dependency:** add `pypdf>=6.21.4` to the `dev` extra (`test-pdf` already pins a compatible range) so local dev and `Security` CI can extract PDF text; regenerate `uv.lock` if required. Fail loudly with install guidance if `pypdf` is unavailable.
4. **Baseline cleanup:** replace real machine-specific links in tracked docs instead of allowlisting them; allowlist only exact intentional examples/fixtures. Report-shaped fixtures get exact file+rule entries.
5. **Output/exit behavior:** findings print `path:line: rule: message` to stderr and exit non-zero; report-container parse/scan errors fail closed, while ordinary non-report binaries are skipped.
6. **Redaction scope:** keep the existing partial-redaction contract and document/test exactly what each format guarantees; do not silently broaden redaction in this plan.
7. **Workflow naming:** the existing `local-security` / `Local security checks` workflow job is renamed to `repository-security` / `Repository security checks` on this branch because the job runs in CI; `scripts/security` remains the same command usable locally and in CI. Verified the repo ruleset has no required status check name depending on the old job name.

## Phase 1 — Baseline cleanup and allowlist

- [ ] Replace machine-specific `file://` links in `CHANGELOG.md` and `docs/start-sh-interactive-research.md` with repo-relative links or generic examples.
- [ ] Add the exact allowlist (e.g. `scripts/generated_content_allowlist.toml` or a clearly documented constant) for intentional `/tmp`/Windows fixtures, exact test fixture files, and the archived `plan-email-report.md` embedded sample report, each with a reason, rule ID, approved-content hash, and exact count (default 1).
- [ ] Confirm `src/github_usage/email_report_html.py` and other report formatter sources do not match structurally; do not allowlist source templates unless a structural rule genuinely cannot distinguish them.
- [ ] Record the baseline inventory in tests so new unexplained paths or report artifacts fail while existing intentional cases remain documented.

## Phase 2 — Content scanner

- [ ] Implement `scripts/check-generated-content` with:
  - git index blob discovery, full-index filename rule in every mode, `--staged`/`--pre-commit` mode handling as defined above (deletions, renames, type changes, symlinks, unmerged index, optional explicit paths);
  - UTF-8/text handling, magic-byte report-container detection independent of extension, and resource caps;
  - absolute-path rules, report-shape detectors (including minimal outputs), hash+count allowlist enforcement with full-index stale validation, and deterministic error output.
- [ ] Inspect XLSX worksheets/shared strings for paths/report content in addition to sheet names; inspect PDF text via `pypdf` within bounded limits.
- [ ] Keep helper functions focused and typed; add docstrings where functions are non-trivial.
- [ ] Make failures fail closed (including missing `pypdf`, unreadable/oversized report containers, malformed allowlist).

## Phase 3 — Wiring and dependencies

- [ ] Call the content scanner from `scripts/security` (after Gitleaks, before dependency/lint audits) and include its failure in the script exit status.
- [ ] Update `.pre-commit-config.yaml`: replace the filename-only `forbid-generated-reports` fail hook with a local `scripts/check-generated-content --pre-commit` hook using pre-commit-supplied filenames (`pass_filenames: true`, no file filter) so staged commits run staged mode and `--all-files`/non-staged runs use full-index mode; the full-index filename rule preserves the old filename behavior in both cases.
- [ ] Add `pypdf>=6.21.4` to `pyproject.toml` `[project.optional-dependencies].dev`, regenerate `uv.lock`, and confirm `scripts/security` finds it in CI's `python -m pip install -e '.[dev]'` environment.
- [ ] Update `docs/development.md` to distinguish `scripts/security` (which also runs `Repository security checks`) from the separate `Known-vulnerable actions (zizmor)` job, and describe the content check. Update `docs/repo-harness-guidance.md` if needed.
- [ ] Verify the `Security` workflow needs no extra checkout depth/network step for the scanner beyond the existing `scripts/security` invocation.

## Phase 4 — Tests and redaction coverage

- [ ] Add `tests/test_check_generated_content.py` covering:
  - every absolute-path pattern, clean prose/comments, exact allowlist cases (approved hash+count suppresses only those exact matches; an extra same-rule match in the same file fails; changed content invalidates the hash), and stale/unknown allowlist entries;
  - generated JSON, CSV, XLSX, PDF, plain-text/email, and HTML email outputs from current fixtures and representative legacy-report supersets (including keys such as `git_lfs`, `insights`, `workflow_breakdown`, `copilot_premium`, `storage_summary`), including empty/minimal exports (`export_json.write({})`, `export_json.write({"username": "octocat"}, include_forecast=False)`, `export_json.write({"warnings": ["Current monthly net cost is $31.42"]}, include_forecast=False)`, `export_json.write({"errors": {"actions": "octocat/api unavailable"}}, include_forecast=False)`, `export_json.write({"actions": {"minutes": 1250.0}}, include_forecast=False)`, `export_json.write({"copilot": {"total_requests": 42.0}}, include_forecast=False)`, `export_json.write({"repo_consumers": {"by_minutes": [{"repo": "octocat/api"}]}}, include_forecast=False)`, `export_csv.write({})`, minimal text/HTML bodies), embedded Markdown samples/wrapped HTML, and renamed extensions/binaries; add a schema-drift test asserting every top-level key produced by current and legacy report builders is in the JSON key set and that each single-key non-empty export is detected; add negative tests for unrelated ordinary configs (e.g. `{"name": "pkg", "version": "1.0"}`) and tests that a legitimate config colliding with report keys passes only through an exact reviewed allowlist entry (and fails again if its content/hash changes); verify source templates in `src/github_usage/email_report_html.py` and `email_report_text.py` stay clean and non-BOM Markdown/source examples of CSV headers do not match;
  - clean unrelated documents and non-report binaries passing;
  - `--staged`/index-blob behavior in a temporary git repo: staged-only detection, clean working tree after staging sensitive content, deletions, renames, symlink/regular-file type changes (`T`), symlinks, unmerged-index failure, ignoring unstaged changes, full-index filename backstop flagging an existing tracked root `github-usage-*.json` and nested `reports/github-usage-<username>-<date>.json` even with a clean index while not matching directory collisions `github-usage-config/settings.json` or `reports/github-usage-old/data.json`, `--pre-commit` selecting staged vs full-index mode (including `--all-files` catching an already-tracked report), and stale-allowlist validation against the full index (stage an unrelated file and confirm an unchanged allowlisted fixture remains valid; remove or change that fixture in the index and confirm the stale entry fails);
  - malformed/oversized report containers and missing dependencies failing closed.
- [ ] Add per-format redaction tests matching the documented partial-redaction contract and **each writer's actual rendered sections**:
  - PDF through `export_report.export(..., redact_data=True, output_path=...)`: assert the cover shows `Username: [redacted-user]`, repo-keyed sections that PDF actually renders (e.g. Top Repos by Minutes/Cost, Artifact Storage, Release Assets) show `[redacted-repo]`, and numeric costs remain numeric. PDF has no warnings page, so do not assert `[redacted-amount]` for PDF.
  - XLSX: assert the Metadata sheet emits `[redacted-user]` and repo-keyed sheets emit `[redacted-repo]`; numeric costs remain. XLSX has no warnings sheet, so do not assert `[redacted-amount]` for XLSX.
  - JSON/CSV/structured text: assert markers for fields each format emits, including dollar-formatted warning strings where a warnings section exists; string-input text export follows `redact_text` (email and dollar amounts only). Explicitly assert fields documented as outside the partial redaction scope (numeric costs, embedded names/URLs) remain visible rather than expecting anonymization.
  - Verify email bodies remain intentionally unredacted, and assert the scanner detects committed plain-text and HTML email bodies containing raw report content.
- [ ] If a format fails to apply the documented redaction contract for fields it renders, fix it narrowly in `redact.py`/export orchestration with regression tests; do not broaden the redaction policy or add warnings to writers as part of this plan.

## Phase 5 — Documentation lifecycle and verification

- [ ] Add `CHANGELOG.md` `[Unreleased]` entries for the new content guard and hook changes (the workflow-rename entry is already recorded on this branch).
- [ ] Update the `TO_DO.md` guardrails bullet to say generated report output is blocked whether redacted or unredacted; remove it when implemented and retain the remaining gate-test item with a note if still open.
- [ ] Mark this plan `> **Status:** COMPLETE`, prepend dated `**Done:**` notes, and move it to `docs/superpowers/plans/archived/` in the same change set.
- [ ] Run `scripts/security`, `scripts/check`, `scripts/docs-check`, `pre-commit run --all-files` (or equivalent hooks), and `git diff --check`.
- [ ] Negative/manual checks: stage a synthetic report/email/absolute-path file in a scratch checkout (with a clean working tree) and confirm the guard blocks it; confirm a clean tree passes.

## Implementation order

1. Phase 1 (baseline cleanup + exact allowlist), then Phase 2 (scanner) and Phase 4 (tests) together.
2. Phase 3 wiring + dependency lock update.
3. Phase 5 docs/TO_DO/changelog/plan archival and full verification.

## Verification

- [ ] `scripts/security` fails on synthetic index content containing absolute paths and generated report outputs in every supported format (including renamed binaries and minimal outputs), and passes on the clean repository.
- [ ] Existing intentional fixtures/examples pass only through exact allowlist entries with reasons; source templates do not need allowlisting.
- [ ] `scripts/check`, `scripts/docs-check`, pre-commit hooks, and `git diff --check` pass.
- [ ] No tokens, generated reports, or machine-specific paths added; report export/email behavior otherwise unchanged.
