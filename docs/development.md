# Development

[Back to README](../README.md)

Run these commands from the repository root. The check scripts use the repository-local `.venv` managed by `scripts/python`; install tools there before running checks. The `gui` extra is needed for the TUI tests.

Run the main verification script:

```sh
scripts/check
```

Run CLI smoke checks:

```sh
scripts/smoke
```

The invalid-token GitHub probe is skipped by default. Set `GITHUB_USAGE_LIVE_TESTS=1` only to opt into that live authentication check.

Install optional development tools:

```sh
python3.11 -m venv .venv
scripts/python -m pip install -e '.[dev,gui]'
scripts/python -m pre_commit install
scripts/python -m pre_commit install --hook-type pre-push
```

Run `./start.sh setup` and choose **8** (Developer security hooks) to install commit and push hooks (including Gitleaks).

Run local security checks:

```sh
scripts/security
```

The public GitHub repository also uses GitHub code scanning with CodeQL default setup. The `Security` workflow's `Repository security checks` job runs `scripts/security` (also runnable locally) for repository-level checks without uploading SARIF: Gitleaks, the content-aware generated-report/path guard (`scripts/check-generated-content`), the Pillow image-usage guard, `pip-audit`, and Bandit. Its separate `Known-vulnerable actions (zizmor)` job fails on GitHub Actions references with known security advisories (including SHA-pinned actions, which Dependabot alerts do not cover).

`scripts/security` audits the full locked dependency set from `uv.lock` (all extras) when `uv` is installed; without `uv` it audits the current Python environment instead.

The pre-commit `check-generated-content` hook runs the same scanner in `--pre-commit` mode: staged-only filename lists use staged mode, while empty lists (deletion-only commits) or non-staged filename sets (`--all-files`, explicit `--files`) use full-index mode. Raw MIME/`.eml` attachments with base64-encoded bodies are outside the detector contract: the scanner does not decode MIME, so decode such bodies (or commit the decoded report text) before the guard can see them.

Run documentation checks:

```sh
scripts/docs-check
```

## Repository Layout

- `src/github_usage/`: active package source
- `tests/`: tests and existing fixtures
- `scripts/`: canonical local automation commands
- `docs/`: user guides and maintainer guidance
- `backups/`: transient pre-modification backups (`*.bak`), pruned by `scripts/prune-backups`; not active code

## Maintainer reference

See [Repository harness guidance](repo-harness-guidance.md) for conventions and [AGENTS.md](../AGENTS.md) for repository instructions.

## Roadmap

See [TO_DO.md](../TO_DO.md) for planned work on deeper Actions analysis and platform-specific setup improvements. Historical email reports are blocked/indefinitely deferred until the billing API supports the required period queries. Export formats (CSV, XLSX, PDF, JSON, text) are implemented.
