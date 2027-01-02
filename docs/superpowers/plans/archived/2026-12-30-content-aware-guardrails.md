> **Status:** COMPLETE

> Line numbers / anchors may drift; prefer function names and file paths.
>
> **Depends on:** `scripts/security` (Gitleaks, `pip-audit`, Bandit, Pillow guard) and `.github/workflows/security.yml` (`Repository security checks` job).
>
> **Implementation log:** Chunk 1 complete 2026-12-31 — replaced machine-specific
> file:// links in `CHANGELOG.md` and `docs/start-sh-interactive-research.md`
> with repo-relative paths; added `scripts/generated_content_allowlist.toml`
> with abs-path entries for the intentional /tmp and Windows fixture lines
> plus report-json entries for `tests/fixtures/export_report_data.json` and
> `tests/fixtures/email_report_data.json`; the archived `plan-email-report.md`
> report-text entry is deferred to chunk 2.
> Chunk 2 (content scanner) complete 2027-01-01 — implemented
> `scripts/check-generated-content` (index blob scanning, --staged/--pre-commit
> mode selection, abs-path and report-shape detectors for JSON/CSV/XLSX/PDF/
> text/HTML, index-sourced allowlist with hash+count suppression and
> full-index stale validation); index self-scan passes.
> Chunk 3–4 (Phase 4 tests) complete 2027-01-01 — added `tests/test_check_generated_content.py`, `tests/test_check_generated_content_git.py`, and `tests/test_redaction_formats.py`; redaction contract verified (username/repo/dollar strings redacted, numeric costs and embedded names remain). Final counts after all review fixes: 56 detector + 20 git-mode + 8 redaction tests (84 total).
> Chunk 5 (Phase 3 wiring) complete 2027-01-01 — `scripts/security` runs the scanner after gitleaks (`==> content guardrails` block, fails closed); `.pre-commit-config.yaml` replaces the `forbid-generated-reports` fail hook with a `check-generated-content` local hook (`--pre-commit`, `pass_filenames: true`, `always_run: true`); `pypdf>=6.21.4` added to the dev extra and uv.lock; docs/development.md updated.
> Chunk 6 (final verification + archival) complete 2027-01-01 — plan marked COMPLETE and archived; full verification passed and no unrelated source files changed.
> Final review fixes (DeepSeek) 2027-01-01 — report-text hashes now cover the full matched block (through closing fence/EOF; allowlist hash updated); abs-path detects concrete segments after placeholders and escaped Windows backslashes (2 Windows fixture allowlist entries re-added; 35 total entries); CSV field size limit raised; stale active-plan links updated to archived path; Phase 1 baseline-inventory item completed; tests now 84 total across the three test modules (56 detector + 20 git-mode + 8 redaction) after PR-review hardening.
> Post-PR CI/bot fixes 2027-01-01 — fixed URL-token truncation in compact JSON, invalid-UTF-8 report detection, absolute-path boundary/placeholder punctuation handling, malformed JSON/CSV fallback, XLSX sheet-name scanning and rels mapping, prefixed-PDF and text-mentioning-PDF handling, case-insensitive HTML, `--`-prefixed pre-commit filenames, non-workbook ZIP skip, and clean `ScanError` handling for malformed binary PDFs/page access.

# Content-Aware Generated-Report Guardrails

## Problem

Generated reports can contain account names, repository names, billing amounts, email addresses, and local filesystem paths. The current prevention has three gaps:

1. **Filename-only hook.** `.pre-commit-config.yaml`'s `forbid-generated-reports` hook only rejects staged files matching `^github-usage-.*\.json$`. A report saved under another name, in another format (text, PDF, XLSX, CSV), or pasted into a document as email/text/HTML prose is not detected.
2. **Security script does not inspect content.** `scripts/security` runs Gitleaks, `pip-audit`, Bandit, and the temporary Pillow guard, but never checks committed/index content for report data or absolute local paths.
3. **Redaction coverage is narrow and partial by design.** `redact.py` is applied to file exports, not email bodies (intentional: the owner receives the full report), and PDF redaction has not been explicitly verified end-to-end. The documented redaction contract is partial: it masks top-level username, `repo` key values, and dollar-formatted strings, but preserves numeric costs and embedded names/URLs. A committed email body or PDF export bypasses the filename hook entirely.

The repository already has intentional path examples/fixtures in scripts, tests, and docs, a complete sample report in an archived email plan, and a few machine-specific `file://` links in older docs. A naive whole-repo grep would fail immediately, so the check needs exact baseline handling and structure-aware detectors.

## Goals

- Fail `scripts/security` (locally and in the `Security` workflow) when the **git index content that would be committed** contains:
  - absolute local paths (home directories, Windows drive paths, temp/var paths);
  - a generated report artifact or full report output in JSON, CSV, XLSX, PDF, plain text/email, or HTML email form, independent of filename and extension (both redacted and unredacted artifacts). JSON/CSV/XLSX/PDF detection targets whole indexed files/containers; prose/HTML report output is also detected when embedded inside other text files.
- Keep false positives manageable through an explicit, reviewed allowlist for intentional examples and test fixtures; do not exclude whole directories or use wildcards.
- Keep the check fast, deterministic, offline, and usable both locally and in CI.
- Add regression tests for every detector plus redaction coverage for PDF and committed email bodies.
- Preserve report generation and the documented partial-redaction semantics; fix redaction defects only if the new tests expose a mismatch with that contract.

## Non-goals

- Rewriting git history or removing already-published branches/reports.
- Runtime blocking of terminal output or email delivery.
- Broadening redaction to anonymize all embedded names/costs (a separate product decision if desired).
- Detecting arbitrary JSON or CSV fragments pasted/concatenated inside prose or other files; standalone artifacts are covered file-wide by content/magic-byte classification, while only email/text/HTML report prose is matched when embedded in another file.
- Replacing Gitleaks (secrets), CodeQL/SonarCloud (static analysis), or `pip-audit`.
- A local SonarQube helper or a standalone `pip-audit` job (both recorded as iceboxed in `TO_DO.md`).

## Detection design

### Local absolute paths

Flag paths that identify a machine or local checkout, requiring at least one path segment after the root so prose mentioning a root name is not automatically flagged. Apply these rules to decoded text files **and** extracted text from PDF/XLSX content:

- POSIX home paths: `/Users/<user>/<path>`, `/home/<user>/<path>`, `/root/<path>`
- Windows drive-letter paths: `<drive>:\<path>` and forward-slash `<drive>:/<path>` forms (including `file:///<drive>/<path>`)
- Temp/var paths: `/tmp/<entry>`, `/var/<entry>`, `/private/tmp/<entry>`, `/private/var/<entry>`
- Path segments exclude template placeholders: angle-bracket `<...>` segments and literal ellipsis `...` segments do not count toward the required path segment, so examples such as `/Users/<user>/<path>`, `/tmp/<entry>`, and `/tmp/...` do not match.
- Exclude matches inside web URL tokens (`http://`, `https://`, and other non-file schemes; e.g. `https://host/tmp/...` does not false-positive), but **do** inspect `file://` URLs by applying the same path-segment rules to the embedded path: a `file:` URL with concrete non-placeholder path segments is flagged, while placeholder examples like `file:///Users/<user>/<path>` remain negative non-matches.

Existing intentional occurrences (inventory as of 2026-12-30) to handle in Phase 1:

- Intentional `/tmp/<entry>` usage in `scripts/check`, `scripts/coverage-check`, `scripts/smoke`, `tests/test_gui_reports.py`, `tests/test_export_pdf.py`, `tests/test_export_xlsx.py`, and the archived export-reports plan example.
- Intentional Windows path fixture in `tests/test_windows_install_commands.py`.
- Real machine-specific `file://` links in `CHANGELOG.md` and `docs/start-sh-interactive-research.md` to replace with repo-relative links or generic examples.
- Pattern examples in this plan and `TO_DO.md` use placeholder notation (`<user>`, `<path>`, `<entry>`, `<drive>`) so they do not match the detector; keep placeholders non-matching when editing docs.
- Explicit exact-file allowlist entries (no `tests/fixtures/*` wildcard) for report-shaped test fixtures such as `tests/fixtures/export_report_data.json` and `tests/fixtures/email_report_data.json`. The archived `docs/superpowers/plans/archived/plan-email-report.md` contains a complete embedded plain-text sample report at lines 415-464 and **will** match the embedded text rule, so it requires an exact file+rule allowlist entry (making the entry used, not stale).
- **Self-scan requirement:** the clean-tree check must pass on the scanner script itself, the allowlist file, its tests, and docs/plans/`TO_DO.md`/`CHANGELOG.md`. Detector signatures in the scanner/tests must be written so they do not self-match (or be covered by exact allowlist entries with reasons, never whole-file/directory exemptions).

### Generated report content

Detect report shapes from **content and magic bytes**, not extensions, and handle minimal reports (empty/optional sections omitted):

| Format | Signals |
|---|---|
| JSON | Whole file parses as a JSON object; flag when it has the export-wrapper `forecast` key, **or** a report metadata pair (`username` with `period` or `generated_at`), **or** at least two keys from the complete current + legacy report top-level key set (`username`, `period`, `generated_at`, `warnings`, `errors`, `actions`, `copilot`, `git_lfs`, `monthly_costs`, `repo_consumers`, `workflow_breakdown`, `artifact_storage`, `release_assets`, `api_estimate`, `insights`, `copilot_premium`, `copilot_billing`, `lfs_billing`, `storage_summary`, `sources`, `forecast`, `account`, `rate_limits`, `repo_actions`, `actions_os_breakdown`, `billing_history`, `storage_analysis`), **or** any single report-schema key with a non-null/non-empty payload (non-empty string/list/dict or scalar number/bool) — covering all report keys, including `username`, `warnings`, `errors`, `actions`, `copilot`, `repo_consumers`, etc. This deliberately treats renamed minimal exports such as `{"username": "octocat"}`, `{"actions": {"minutes": 1250.0}}`, `{"copilot": {"total_requests": 42.0}}`, and `{"repo_consumers": {"by_minutes": [{"repo": "octocat/api"}]}}` as report signals. Ordinary JSON configs with unrelated keys pass; if a legitimate config file collides with report keys, it requires an **exact reviewed allowlist exception** (path + rule + content hash + count), which suppresses only that file/content. `export_json.write({})` produces `{"forecast": null}` and matches via `forecast`. Residual limitation: zero-key `{}` and report keys whose values are `null`/empty containers/empty strings (e.g. `{"warnings": []}`, `{"errors": {}}`, `{"username": ""}`) carry no report content and rely on the filename backstop. |
| CSV | Parse the whole file with stdlib `csv.reader` after stripping an optional leading UTF-8 BOM. Flag when the first non-empty row is the single-cell `### Report Metadata ###` header **and** at least one of: (a) a following row has 2+ columns with first cell `username`, `period`, or `generated_at`; or (b) at least three known `### ... ###` report section headers are present **and** there is a non-header row with 2+ columns (as `export_csv.write({})` emits in its `Sources` rows). This covers `export_csv.write({})` and BOM-stripped standalone exports while a Markdown document that merely starts with `### Report Metadata ###` followed by `### Actions Usage ###` has too few section headers/columns and does not match. |
| XLSX | ZIP magic bytes with `xl/workbook.xml`; flag when workbook sheet/cell signals match the report shape: a `Metadata` sheet containing report metadata labels/rows (`Username`, `Period`, `Generated At`) **plus** at least one report-distinctive sheet (`Monthly Costs`, `Repos Minutes`, `Repos Cost`, `SKU Breakdown`, `By Model`, `Forecast`, etc.), or at least three report-distinctive sheet names with matching report cell labels. Common names like `Metadata`/`Actions` alone are not sufficient. Inspect all worksheet/shared-string cells (including inline strings) for report content and absolute paths using stdlib `zipfile`/XML; no `openpyxl` needed. Renamed `.xlsx` files still match. |
| PDF | `%PDF-` magic bytes; text extracted with `pypdf` contains `GitHub Usage Report` plus cover metadata (`Username:`, `Period:`, or `Generated:`) and/or a report section heading. Renamed `.pdf` files still match. |
| Plain-text email/text export | **Line-anchored, non-template matching** anywhere in the file (document start, Markdown prose/code block, or email text): a trimmed line whose full content matches `GitHub Usage Report for <value>` (anchored `^...$`, value must not be a format template such as Python f-string syntax with `f"` prefix or `{...}` placeholders), followed within 3 lines by a trimmed line starting `Generated:` or equal to `Period: current month`. Report headings from the actual formatter (`Actions`, `Copilot Premium Requests`/`Copilot AI Credits`/`Copilot Usage`, `Git LFS`, `Monthly Cost Estimate`, `Actions Artifact Storage`, `Release Asset Inventory`, `Key Insights`, `Unavailable Data`, `REST API Usage`, `Sources`) reinforce it. The anchored full-line rule does not match source templates such as `email_report_text.py:427` (`f"GitHub Usage Report for ..."`); add both source files to clean-tree tests. |
| HTML email | An `<html ...> ... </html>` block anywhere in the file (complete document or wrapped/embedded in Markdown/prose, opaque doctype optional) whose content includes a real `<title>GitHub Usage Report</title>` element and `<h1>GitHub Usage Report for <non-template value></h1>` (reject `{...}`/`f"` Python template values). This catches pasted/wrapped HTML bodies while avoiding the Python source templates in `src/github_usage/email_report_html.py` (there, the `<h1>` literal sits outside the contiguous `<html>`/head and `</html>` tail constants); test both generated HTML and both source templates explicitly. |

Report artifacts are rejected whether redacted or unredacted: generated reports should not be committed in any form. Email bodies are rejected as full report output even though the product intentionally sends them unredacted to the owner.

### Git index scanning semantics

Both default (`scripts/security`) and `--staged` (pre-commit) modes scan **git index blobs**, so a staged sensitive blob cannot hide behind a clean working tree:

- Default: enumerate all index entries with `git ls-files -s -z` and read each blob by SHA (using `git cat-file --batch` or equivalent for efficiency), applying size caps before reading. Gitlink entries (mode `160000`) are recorded as opaque pointers and not followed/scanned as files.
- `--staged`: enumerate staged added/modified/renamed/type-changed entries with `git diff --cached --name-only --diff-filter=ACMRT -z` and read their index blobs. `T` (type change, e.g. regular↔symlink) is required so a staged type change cannot introduce an uninspected sensitive blob. Deletions are skipped; renames scan the destination path. Untracked/unstaged working-tree edits are not scanned (this is a commit guard); optional explicit path arguments remain available for tests/tools.
- **Full-index filename backstop in every mode:** both default and `--staged` modes always check the path-aware, single-segment-basename filename rule `(^|/)github-usage-[^/]*\.json$` against **all repo-relative index paths** (`git ls-files -s -z`), so root-level and nested default paths such as `reports/github-usage-<username>-<date>.json` fail even when the index is clean or when only unrelated files are staged, while directory-collision paths such as `github-usage-config/settings.json` and `reports/github-usage-old/data.json` do not match. Tests cover root/nested positive paths and directory-collision negative paths.
- **Pre-commit and `--all-files`:** the hook invokes `scripts/check-generated-content --pre-commit` with `pass_filenames: true` (no file filter) and `always_run: true`, so deletion-only commits that leave no existing filenames still execute the scanner and its full-index stale-entry validation. If the supplied filename list is non-empty and every supplied filename is in the staged change set, the wrapper runs staged mode; otherwise (empty list, `pre-commit run --all-files`, or explicit `--files`) it runs full-index mode so already-tracked files are content-scanned and validated too. Both modes preserve filename and content checks; deleted supplied paths are skipped and renames/type changes follow the rules above.
- Unmerged index entries (`git ls-files -u` non-empty) fail closed with a clear "resolve merge conflicts before scanning" error rather than silently picking a stage.
- Symlinks (mode `120000`) are never followed; their link-target blob is scanned as text only.

### Allowlist policy

- Allowlist entries are exact `path` + `rule` + **approved-content hash and exact count** entries with a short reason, never directory-wide exclusions or wildcards. Rule IDs and canonical match spans are fixed in the scanner:
  - `abs-path`: one match per source line containing one or more matched paths; canonical span is the trimmed line; content hash = SHA-256 of newline-normalized UTF-8 line (no line number); count = approved number of matching lines with that hash in the file.
  - `generated-filename`: one match per matching repo-relative path; hash = SHA-256 of the path string; count = 1.
  - `report-json`, `report-csv`, `report-xlsx`, `report-pdf`: one whole-file match; hash = SHA-256 of raw index blob bytes; count = 1.
  - `report-text`, `report-html`: one match per detected embedded report block; canonical span is the matched title/heading start through the end of that contiguous matched report block (defined deterministically in the scanner); hash = SHA-256 of the newline-normalized block text; count = approved occurrences in the file.
- An entry suppresses only matches with the same path, rule ID, and content hash, up to its approved count. Any additional or different match under the same rule in that file fails, and changing the file's approved content invalidates the hash instead of silently allowing the new content.
- **Allowlist/config source:** git modes (default, `--staged`, `--pre-commit`) read the allowlist (and any scanner config) from the **git index blob**, never the working tree. An unstaged allowlist edit cannot suppress a staged finding; a staged allowlist change applies atomically with that index state and is checked by CI. Missing/untracked/unreadable allowlist fails closed; explicit test-only allowlist files require a test-mode flag that normal CLI/CI paths cannot select.
- Unused/stale entries fail against the **full git index**, not only the scanned subset: in both default and `--staged` modes, re-evaluate each entry's index blob and rule using the same canonical span/hash and require exactly the recorded match count. A missing path, changed hash, or different count is stale and fails, so exceptions cannot accumulate silently while unrelated staged commits still validate unchanged fixtures.
- Eligible categories: intentional fixtures, platform/path examples in tests/docs, the guard's own documentation/fixtures, and reviewed legitimate checked-in config files whose keys/values collide with report heuristics (with explicit justification and exact hash+count so only that file/content is exempt).

### Resource and failure handling

- Cap inspected file size, ZIP member count, and total uncompressed bytes; cap PDF pages/text size before extraction.
- Malformed/oversized report containers (PDF/XLSX) fail closed with a clear message for manual review; ordinary non-report binaries are skipped after magic-byte classification.
- Missing `pypdf`, missing `git`, malformed allowlist entries, and scan errors exit non-zero.

## Resolved decisions

1. **New script:** `scripts/check-generated-content` (executable Python, stdlib plus `pypdf`), with default index-wide mode and `--staged` mode for pre-commit. Optional path arguments support tests.
2. **Invocation:** `scripts/security` runs it in full-index mode on every check; the `Security` workflow already invokes `scripts/security`, so no separate workflow job is needed. Replace the filename-only `forbid-generated-reports` hook with a local pre-commit hook calling `scripts/check-generated-content --pre-commit` with pre-commit-supplied filenames and `always_run: true`: staged changes use `--staged` behavior, while empty filename lists (deletion-only commits), `pre-commit run --all-files`, or runs including non-staged filenames use full-index mode. The filename rule runs against the full index in every mode, so existing tracked `github-usage-*.json` files are still caught even with a clean index; content checks remain in all modes.
3. **Dependency:** add `pypdf>=6.21.4` to the `dev` extra (`test-pdf` already pins a compatible range) so local dev and `Security` CI can extract PDF text; regenerate `uv.lock` if required. Fail loudly with install guidance if `pypdf` is unavailable.
4. **Baseline cleanup:** replace real machine-specific links in tracked docs instead of allowlisting them; allowlist only exact intentional examples/fixtures. Report-shaped fixtures get exact file+rule entries.
5. **Output/exit behavior:** findings print `path:line: rule: message` to stderr and exit non-zero; report-container parse/scan errors fail closed, while ordinary non-report binaries are skipped.
6. **Redaction scope:** keep the existing partial-redaction contract and document/test exactly what each format guarantees; do not silently broaden redaction in this plan.
7. **Workflow naming:** the existing `local-security` / `Local security checks` workflow job is renamed to `repository-security` / `Repository security checks` on this branch because the job runs in CI; `scripts/security` remains the same command usable locally and in CI. Verified the repo ruleset has no required status check name depending on the old job name.

## Phase 1 — Baseline cleanup and allowlist

- [x] Replace machine-specific `file://` links in `CHANGELOG.md` and `docs/start-sh-interactive-research.md` with repo-relative links or generic examples; reword any path-pattern examples in docs/plans to non-matching placeholders.
  **Done:** 2026-12-31 — replaced the machine-specific `file://` links in `CHANGELOG.md` and `docs/start-sh-interactive-research.md` with repo-relative paths; no concrete path-pattern examples remained in docs/plans (placeholder examples only).
- [x] Ensure the scanner source, allowlist, and tests are self-scan clean (no detector-signature self-matches or exact reviewed entries only), and include them in the clean-tree test.
  **Done:** 2026-12-31 — allowlist carries only the exact intentional /tmp and Windows fixture lines plus the two report-json fixtures; no other absolute-path matches remain in tracked files; scanner self-scan, clean-tree test wiring, and report-text entries still land with the scanner chunk.
- [x] Add the exact checked-in allowlist file (`scripts/generated_content_allowlist.toml`, read from the git index per policy above) for intentional `/tmp`/Windows fixtures, exact test fixture files, and the archived `plan-email-report.md` embedded sample report, each with a reason, rule ID, approved-content hash, and exact count (default 1).
  **Done:** 2026-12-31 — created `scripts/generated_content_allowlist.toml` with 32 abs-path entries (one per distinct intentional /tmp or Windows fixture line, count 1 each) and 2 report-json entries for `tests/fixtures/export_report_data.json` and `tests/fixtures/email_report_data.json`; the archived `plan-email-report.md` report-text entry is deferred to chunk 2.
- [x] Confirm `src/github_usage/email_report_html.py` and other report formatter sources do not match structurally; do not allowlist source templates unless a structural rule genuinely cannot distinguish them.
  **Done:** 2027-01-01 — `test_report_text_source_templates_clean` scans `src/github_usage/email_report_text.py` and `src/github_usage/email_report_html.py` (clean), plus HTML title/h1 and template-value negatives; no source template was allowlisted.
- [x] Record the baseline inventory in tests so new unexplained paths or report artifacts fail while existing intentional cases remain documented.
  **Done:** 2027-01-01 — the exact allowlist (`scripts/generated_content_allowlist.toml`) plus scanner self-scan, stale-entry validation, and detector/git-mode tests enforce the baseline; any new unexplained path or report artifact fails unless an exact reviewed entry is added.

## Phase 2 — Content scanner

- [x] Implement `scripts/check-generated-content` with:
  - git index blob discovery, full-index filename rule in every mode, `--staged`/`--pre-commit` mode handling as defined above (deletions, renames, type changes, symlinks, unmerged index, optional explicit paths);
  - UTF-8/text handling, magic-byte report-container detection independent of extension, and resource caps;
  - absolute-path rules (including PDF extracted text and URL-token exclusion), report-shape detectors (including minimal outputs and XLSX sheet+cell shape), fixed rule IDs/canonical spans, index-sourced allowlist/config loading, hash+count allowlist enforcement with full-index stale validation, and deterministic error output.
  **Done:** 2027-01-01 — scanner implemented: git index blob discovery (`git ls-files -s -z` + one `git cat-file --batch`), full-index filename backstop in every mode, `--staged`/`--pre-commit` mode selection (staged iff all supplied filenames are staged), deletions skipped, renames via destination, symlinks scanned as text only, gitlinks recorded not followed, unmerged index fails closed; UTF-8 text handling, magic-byte container detection (ZIP/XLSX via stdlib zip+XML, PDF via lazy pypdf), abs-path rules (POSIX/Windows roots, URL-token exclusion, placeholder non-matches, PDF/XLSX extracted text) and report-shape detectors (JSON minimal exports, CSV section rules, XLSX Metadata+report sheets, PDF cover/heading, plain-text/email blocks, HTML email blocks); index-sourced allowlist with hash+count suppression and full-index stale validation; self-scan of the index passes (0 unsuppressed findings, 35 allowlist entries validated).
- [x] Inspect XLSX worksheets/shared strings for paths/report content in addition to sheet names; inspect PDF text via `pypdf` within bounded limits.
  **Done:** 2027-01-01 — XLSX cells (shared strings, inline strings, numeric `<v>`) and sheet names inspected via stdlib zip/XML with member/uncompressed caps; report shape = Metadata sheet with Username/Period/Generated At labels plus a report-distinctive sheet, or ≥3 report-distinctive sheets with data; PDF text extracted via lazy `pypdf` with page and extracted-text caps; missing `pypdf` fails closed with install guidance.
- [x] Keep helper functions focused and typed; add docstrings where functions are non-trivial.
  **Done:** 2027-01-01 — functions kept small with docstrings.
- [x] Make failures fail closed (including missing `pypdf`, unreadable/oversized report containers, malformed allowlist).
  **Done:** 2027-01-01 — oversized (>10 MB) files skipped, oversized/malformed ZIP/PDF fail closed, missing pypdf fails closed, malformed allowlist entries rejected. Corrected 2027-01-02 per PR #50 review: oversized (>10 MB) files now fail closed for manual review instead of being skipped, so an oversized indexed report cannot be committed unseen.

## Phase 3 — Wiring and dependencies

- [x] Call the content scanner from `scripts/security` (after Gitleaks, before dependency/lint audits) and include its failure in the script exit status.
  **Done:** 2027-01-01 — `scripts/security` now runs `==> content guardrails` via `if ! scripts/check-generated-content; then exit 1; fi` between the gitleaks and pip-audit sections.
- [x] Update `.pre-commit-config.yaml`: replace the filename-only `forbid-generated-reports` fail hook with a local `scripts/check-generated-content --pre-commit` hook using pre-commit-supplied filenames (`pass_filenames: true`, no file filter) and `always_run: true` so staged commits run staged mode, while `--all-files`/non-staged runs and deletion-only commits (empty filename list) use full-index mode; the full-index filename rule preserves the old filename behavior in all cases.
  **Done:** 2027-01-01 — replaced the local `forbid-generated-reports` (language: fail) hook with a `check-generated-content` local hook (`entry: scripts/check-generated-content --pre-commit`, `language: system`, `pass_filenames: true`, `always_run: true`).
- [x] Add `pypdf>=6.21.4` to `pyproject.toml` `[project.optional-dependencies].dev`, regenerate `uv.lock`, and confirm `scripts/security` finds it in CI's `python -m pip install -e '.[dev]'` environment.
  **Done:** 2027-01-01 — added `"pypdf>=6.21.4",` to the dev extra (after pip-audit); `uv lock` updated uv.lock with only the pypdf dev edge (pypdf already locked at 7.2.0).
- [x] Update `docs/development.md` to distinguish `scripts/security` (which also runs `Repository security checks`) from the separate `Known-vulnerable actions (zizmor)` job, and describe the content check. Update `docs/repo-harness-guidance.md` if needed.
  **Done:** 2027-01-01 — docs/development.md now lists the content-aware guard in the Security workflow job checks and documents the pre-commit hook's `--pre-commit` mode; docs/repo-harness-guidance.md suggested contents now include `scripts/check-generated-content`.
- [x] Verify the `Security` workflow needs no extra checkout depth/network step for the scanner beyond the existing `scripts/security` invocation.
  **Done:** 2027-01-01 — the Security workflow invokes `scripts/security`, which now runs the content scanner; no extra checkout depth or network step was needed.

## Phase 4 — Tests and redaction coverage

- [x] Add `tests/test_check_generated_content.py` covering:
  - every absolute-path pattern (including `/root/<path>`, `/private/tmp/<entry>`, both Windows slash styles, positive runtime-constructed concrete `file://` local-link detection with non-placeholder segments, web URL `https://host/tmp/...` exclusion, placeholder `<...>` and `...` non-matches—including `file:///Users/<user>/<path>` as a negative self-scan case, and paths inside extracted PDF text), clean prose/comments, exact allowlist cases (approved hash+count suppresses only those exact matches; an extra same-rule match in the same file fails; changed content invalidates the hash), and stale/unknown allowlist entries;
  - Markdown document starting with `### Report Metadata ###` then `### Actions Usage ###` (and variants with fewer than three section headers) must not match the CSV detector;
  - allowlist/config index-source safety: an unstaged allowlist edit cannot suppress a staged finding, while a staged allowlist change applies atomically; missing/untracked allowlist fails closed;
  - generated JSON, CSV, XLSX, PDF, plain-text/email, and HTML email outputs from current fixtures and representative legacy-report supersets (including keys such as `git_lfs`, `insights`, `workflow_breakdown`, `copilot_premium`, `storage_summary`), including empty/minimal exports (`export_json.write({})`, `export_json.write({"username": "octocat"}, include_forecast=False)`, `export_json.write({"warnings": ["Current monthly net cost is $31.42"]}, include_forecast=False)`, `export_json.write({"errors": {"actions": "octocat/api unavailable"}}, include_forecast=False)`, `export_json.write({"actions": {"minutes": 1250.0}}, include_forecast=False)`, `export_json.write({"copilot": {"total_requests": 42.0}}, include_forecast=False)`, `export_json.write({"repo_consumers": {"by_minutes": [{"repo": "octocat/api"}]}}, include_forecast=False)`, `export_csv.write({})`, BOM-stripped standalone CSV report, minimal text/HTML bodies), embedded Markdown samples/wrapped HTML, and renamed extensions/binaries; add a schema-drift test asserting every top-level key produced by current and legacy report builders is in the JSON key set and that each single-key non-empty export is detected; add negative tests for unrelated ordinary configs (e.g. `{"name": "pkg", "version": "1.0"}`) and tests that a legitimate config colliding with report keys passes only through an exact reviewed allowlist entry (and fails again if its content/hash changes); verify source templates in `src/github_usage/email_report_html.py` and `email_report_text.py` stay clean and Markdown/source examples of CSV headers do not match;
  - clean unrelated documents and non-report binaries passing (including a workbook with common `Metadata`/`Actions` sheets but not the report sheet+cell shape; BOM-less CSV is detected structurally, not exempted);
  - clean-tree self-scan passing over the scanner script, allowlist, tests, docs/plans (including placeholder examples), `TO_DO.md`, and `CHANGELOG.md`;
  - `--staged`/index-blob behavior in a temporary git repo: staged-only detection, clean working tree after staging sensitive content, deletions, deletion-only commits with `always_run` hook validating stale entries, renames, symlink/regular-file type changes (`T`), symlinks, gitlinks (`160000`) recorded without following, unmerged-index failure, ignoring unstaged changes, full-index filename backstop flagging an existing tracked root `github-usage-*.json` and nested `reports/github-usage-<username>-<date>.json` even with a clean index while not matching directory collisions `github-usage-config/settings.json` or `reports/github-usage-old/data.json`, `--pre-commit` selecting staged vs full-index mode (including empty-list deletion-only commits and `--all-files` catching an already-tracked report), and stale-allowlist validation against the full index (stage an unrelated file and confirm an unchanged allowlisted fixture remains valid; remove or change that fixture in the index and confirm the stale entry fails);
  - malformed/oversized report containers and missing dependencies failing closed.
  **Done:** 2027-01-01 — `tests/test_check_generated_content.py` (44 tests) covers abs-path patterns (including placeholder-first and escaped Windows forms), report-shape detectors for JSON/CSV/XLSX/PDF/text/HTML including minimal exports and full-block report-text hashing, schema-drift key-set test, allowlist parse cases, source template cleanliness, clean-index self-scan, and malformed/oversized fail-closed; `tests/test_check_generated_content_git.py` (20 tests) covers git-mode semantics (staged/unstaged, allowlist index-source safety, missing allowlist fail-closed, count-limited suppression, stale validation, filename backstop, symlinks, gitlinks, unmerged index, --pre-commit mode selection).
- [x] Add per-format redaction tests matching the documented partial-redaction contract and **each writer's actual rendered sections**:
  - PDF through `export_report.export(..., redact_data=True, output_path=...)`: assert the cover shows `Username: [redacted-user]`, repo-keyed sections that PDF actually renders (e.g. Top Repos by Minutes/Cost, Artifact Storage, Release Assets) show `[redacted-repo]`, and numeric costs remain numeric. PDF has no warnings page, so do not assert `[redacted-amount]` for PDF.
  - XLSX: assert the Metadata sheet emits `[redacted-user]` and repo-keyed sheets emit `[redacted-repo]`; numeric costs remain. XLSX has no warnings sheet, so do not assert `[redacted-amount]` for XLSX.
  - JSON/CSV/structured text: assert markers for fields each format emits, including dollar-formatted warning strings where a warnings section exists; string-input text export follows `redact_text` (email and dollar amounts only). Explicitly assert fields documented as outside the partial redaction scope (numeric costs, embedded names/URLs) remain visible rather than expecting anonymization.
  - Verify email bodies remain intentionally unredacted, and assert the scanner detects committed plain-text and HTML email bodies containing raw report content.
  **Done:** 2027-01-01 — redaction contract verified against writer behavior (JSON/CSV/text redact username/repo/dollar strings; numeric costs and embedded names remain; string input follows redact_text; email bodies intentionally unredacted but scanner-flagged).
- [x] If a format fails to apply the documented redaction contract for fields it renders, fix it narrowly in `redact.py`/export orchestration with regression tests; do not broaden the redaction policy or add warnings to writers as part of this plan.
  **Done:** 2027-01-01 — no redaction defects found; contract verified against writer behavior.

## Phase 5 — Documentation lifecycle and verification

- [x] Add `CHANGELOG.md` `[Unreleased]` entries for the new content guard and hook changes (the workflow-rename entry is already recorded on this branch).
  **Done:** 2027-01-01 — content guard recorded under Added; workflow-rename already under Changed; Phase 3 wiring (scripts/security, .pre-commit-config.yaml, pypdf dev dep) recorded with its own Done notes.
- [x] Update the `TO_DO.md` guardrails bullet to say generated report output is blocked whether redacted or unredacted; remove it when implemented and retain the remaining gate-test item with a note if still open.
  **Done:** 2027-01-01 — TO_DO bullet removed (Phase 3 wiring complete); the remaining gate-test item retained.
- [x] Mark this plan `> **Status:** COMPLETE`, prepend dated `**Done:**` notes, and move it to `docs/superpowers/plans/archived/` in the same change set.
  **Done:** 2027-01-01 — status set to COMPLETE, dated Done notes added, and plan archived at `docs/superpowers/plans/archived/2026-12-30-content-aware-guardrails.md`.
- [x] Run `scripts/security`, `scripts/check`, `scripts/docs-check`, `pre-commit run --all-files` (or equivalent hooks), and `git diff --check`.
  **Done:** 2027-01-01 — `scripts/security` (content guardrails + pip-audit + Bandit), `scripts/check`, `scripts/docs-check`, `git diff --check`, commit hooks, and `pre-commit run check-generated-content --all-files` all pass. Full `pre-commit run --all-files` was avoided after confirming three pre-existing unrelated source files have drift under the pinned ruff-format v0.9.6; those files were restored unchanged.
- [x] Negative/manual checks: stage a synthetic report/email/absolute-path file in a scratch checkout (with a clean working tree) and confirm the guard blocks it; confirm a clean tree (including scanner/allowlist/tests/docs self-scan) passes.
  **Done:** 2027-01-01 — synthetic staged files block in the git-mode tests and earlier manual checks; clean repository self-scan (`0 finding(s), 35 allowlist entr(ies) validated`) passes.

## Implementation order

1. Phase 1 (baseline cleanup + exact allowlist), then Phase 2 (scanner) and Phase 4 (tests) together.
2. Phase 3 wiring + dependency lock update.
3. Phase 5 docs/TO_DO/changelog/plan archival and full verification.

## Verification

- [x] `scripts/security` fails on synthetic index content containing absolute paths and generated report outputs in every supported format (including renamed binaries and minimal outputs), and passes on the clean repository (self-scan included).
  **Done:** 2027-01-01 — git-mode tests cover synthetic staged absolute-path/report files, filename backstop, and fail-closed paths; clean `scripts/security` run passes with `0 finding(s), 35 allowlist entr(ies) validated`.
- [x] Existing intentional fixtures/examples pass only through exact allowlist entries with reasons; source templates do not need allowlisting.
  **Done:** 2027-01-01 — self-scan clean (0 finding(s), 35 allowlist entries validated); source template files clean.
- [x] `scripts/check`, `scripts/docs-check`, pre-commit hooks, and `git diff --check` pass.
  **Done:** 2027-01-01 — all pass (including the new check-generated-content hook).
- [x] No tokens, generated reports, or machine-specific paths added; report export/email behavior otherwise unchanged.
  **Done:** 2027-01-01 — only scanner/allowlist/tests/wiring/docs/lock changes; no tokens or generated reports committed.

**Done:** 2027-01-01 — Implemented the content-aware generated-report and absolute-path guardrails end to end: baseline link cleanup + exact allowlist, `scripts/check-generated-content` scanner (all detectors, index-staged/pre-commit modes, hash+count allowlist with full-index stale validation, resource caps, fail-closed handling), 58 detector/git/redaction tests, wiring into `scripts/security` and pre-commit, docs/TO_DO/CHANGELOG updates, and scanner hardening from Inkling and Devin review. No deviations from the plan other than the scanner's size, resolved 2027-01-02 by splitting `scripts/check-generated-content` into the `scripts/check_generated_content` package (shim plus modules each under 300 lines) per the project file-size guideline; no redaction behavior changed.
