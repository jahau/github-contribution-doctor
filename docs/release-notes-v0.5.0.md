# GitHub Contribution Doctor v0.5.0

v0.5.0 adds `share`, a report you can post in a public issue or chat without revealing whose repository was scanned.

```bash
pipx install git+https://github.com/jahau/github-contribution-doctor@v0.5.0
contribution-doctor share .                       # preview only, nothing is written
contribution-doctor share . --output report.md    # preview, then asks before writing
```

## Highlights

- **Built from an allowlist.** The report contains only rule IDs, statuses, confidence levels, the scan mode, the number of scanned commits, and whether the history was limited or the clone shallow. All explanations and advice are the tool's own general text.
- **Left out:** repository, branch, account, author and organization names, email addresses, commit IDs, dates, remote URLs, file paths and tokens.
- **Preview first.** Without `--output` nothing is written. With it, the preview is shown and the file is written after you confirm, or with `--yes` in scripts. Existing files are never replaced.
- **Two formats.** Markdown, and JSON (`kind: contribution-share-report`, `schema_version: 1`).

See a [fictional example](https://github.com/jahau/github-contribution-doctor/blob/v0.5.0/docs/examples/share-report.md).

## Compatibility

`scan`, `rules` and `readiness` are unchanged, and so are their output formats and exit codes.

`share` is now a command name. To scan a directory called `share` with the v0.1 interface, use `contribution-doctor scan share`.

Exit codes of `share`:

| Exit code | Meaning |
| --- | --- |
| `0` | The report was shown or written, whatever the findings are |
| `1` | Not written, because it was not confirmed |
| `2` | Usage error, or the output file already exists |
| `3` | The scan or the write failed |

## Known limitations

- The advice is general, because specific advice would reveal names. Run `scan` locally for the details.
- The report still shows how many commits were scanned and which problems were found. Read the preview before you post it.

See the [CHANGELOG](https://github.com/jahau/github-contribution-doctor/blob/v0.5.0/CHANGELOG.md) for the full list of changes.
