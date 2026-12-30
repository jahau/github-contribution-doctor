# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [0.6.0] - 2026-12-30

### Added

- `contribution-doctor compare BEFORE AFTER`: compares two files saved with
  `scan --format json` and labels each finding `new`, `changed`, `resolved`, `unchanged` or
  `incomparable`. Text, Markdown and JSON output (`kind: contribution-comparison-report`,
  `schema_version: 1`).
  - Reports differences in scan scope: repository, profile, default branch, access to GitHub,
    history limit, tool version, and which author identities counted as yours. Findings that
    such a difference affects are `incomparable`, with the reason.
  - `UNKNOWN` and `SKIPPED` results are never shown as resolved, new or unchanged.
  - The output leaves out names, email addresses, commit IDs, dates and paths, like `share`.
    `--details` adds text from the snapshots to the text output, for local use only.
  - Reads only the two files. It never runs Git or contacts GitHub. Files are limited to 5 MiB
    and validated before use.
  - Exits with `1` when a problem is new or more severe, and with `3` when a file cannot be used.

### Changed

- `compare` is now a command name. To scan a directory called `compare` with the v0.1 interface,
  use `contribution-doctor scan compare`.

### Unchanged

- `scan`, `rules`, `readiness` and `share`, their output formats and their exit codes.

## [0.5.0] - 2026-12-25

### Added

- `contribution-doctor share`: a report for posting in public. It contains only rule IDs,
  statuses, counts and the tool's own general advice, as Markdown or JSON
  (`kind: contribution-share-report`, `schema_version: 1`). Repository, branch, account and
  author names, email addresses, commit IDs, dates, URLs, paths and tokens are never copied.
  - Without `--output` it is a preview. With `--output` the preview is shown first and a new
    file is written after confirmation, or with `--yes`. Existing files are never replaced.

### Changed

- `share` is now a command name. To scan a directory called `share` with the v0.1 interface,
  use `contribution-doctor scan share`.

## [0.4.0] - 2026-12-04

### Added

- `contribution-doctor readiness`: a contribution-readiness report for one repository. It
  checks for a contributing guide, license information, documented test commands, a pull
  request template, a code of conduct, a security policy and machine-readable prerequisites.
  - Each item is `available`, `missing` (not found), `failed` (present but not usable: an
    empty file, or a documented `npm`/`pnpm`/`yarn` script or `make` target that is not
    defined) or `unknown`. The report links to the files and, for gaps, to GitHub's
    documentation.
  - Local checkouts are read from disk only, without Git or network access.
    `--github-repo OWNER/NAME` reads a GitHub repository through `gh` with one read-only
    GraphQL query and no retries.
  - Text, JSON (`kind: contribution-readiness`, `schema_version: 1`) and a Markdown
    checklist. `--strict` also fails on missing items.
- Tests with local repository fixtures and a mocked `gh` covering missing and empty files,
  rate limits, inaccessible repositories, a missing or logged-out `gh`, token scrubbing,
  escaping and read-only behaviour.

### Unchanged

- `scan` and `rules`, their output formats, and their exit codes. The v0.1 `doctor.py --repo`
  interface still maps to `scan`.

## [0.3.0] - 2026-11-20

### Added

- `scan --format markdown`: deterministic GitHub-flavoured Markdown for GitHub Actions job
  summaries and issues. It uses the same findings, statuses, verified/possible labels, and
  confidence levels as text and JSON. Emails are masked by default. All repository-derived
  text is escaped, control and bidi characters are removed, and secrets are scrubbed before
  escaping. The output is always UTF-8 with LF line endings and has no timestamp.
- README example of a GitHub Actions workflow that runs the scan without changing anything
  (offline, read-only token, no persisted credentials).
- Snapshot tests for the Markdown output (Unicode and hostile markup, redaction, `UNKNOWN`
  states, empty findings).

### Unchanged

- Text and JSON output, JSON `schema_version: 1`, and exit codes.

## [0.2.0] - 2026-11-14

A rewrite of the prototype into an installable, tested diagnostic tool.

### Added

- `contribution-doctor` command, installable with pip/pipx, with `scan` and `rules`
  subcommands.
- `scan` options: `--user`, `--format text|json`, `--offline`, `--history N`, `--explain`,
  `--email`, `--show-emails`, `--strict`, `--color`, `--timeout`.
- 19 diagnostic rules with stable IDs. Each finding has a status
  (PASS/WARN/FAIL/UNKNOWN/SKIPPED), a confidence level, a *verified* vs *possible* label,
  evidence, remediation, and GitHub documentation links.
- History-wide author identity analysis (not only the latest commit), including committers
  and `Co-authored-by` trailers.
- Detection of unlinkable author emails (hostname fallbacks like `user@DESKTOP-ABC`,
  `.local`, `(none)`).
- Default-branch resolution from GitHub, then `refs/remotes/<remote>/HEAD`, then a labelled
  guess. Detects a stale local pointer.
- Commits only on non-default branches (`gh-pages` excluded), with online confirmation of
  whether branch tips are already merged on GitHub.
- Unpushed commit detection.
- Support for repositories with no commits, detached HEAD, shallow clones, missing or
  non-GitHub remotes, and bare repositories.
- Optional GitHub CLI integration: fork/parent, visibility, default branch, ownership and
  permission, commit attribution by SHA, and your own account's email list (with the `user`
  scope).
- Structured JSON output (`schema_version: 1`) with a summary of verified and possible
  issues.
- Exit codes: 0 (no failures), 1 (failures, or warnings with `--strict`), 2 (usage),
  3 (environment).
- Test suite with real Git repository fixtures, plus CI on Linux/Windows/macOS for Python
  3.10–3.14, Ruff, and mypy (strict).

### Changed

- The prototype script became the `contribution_doctor` package. `python doctor.py --repo .`
  still works as a compatibility shim.

### Security

- Git runs with an allowlist of read-only subcommands, timeouts, no pager or prompts, and
  signature verification and fsmonitor disabled. Repository-redirecting environment
  variables are ignored.
- Tokens are never read. Credentials in remote URLs and token-like strings are scrubbed
  from all output.
- Local commit email addresses are never sent to GitHub. Emails are masked in output by
  default.

## [0.1.0]

- Initial prototype: latest-commit author email, current branch, and `gh repo view` fork
  check.

[0.6.0]: https://github.com/jahau/github-contribution-doctor/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/jahau/github-contribution-doctor/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/jahau/github-contribution-doctor/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/jahau/github-contribution-doctor/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/jahau/github-contribution-doctor/compare/772c13a...v0.2.0
