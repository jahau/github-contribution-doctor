# GitHub Contribution Doctor v0.6.0

v0.6.0 adds `compare`, which shows what changed between two saved scans.

```bash
pipx install git+https://github.com/jahau/github-contribution-doctor@v0.6.0
contribution-doctor scan . --format json > ../before.json
# ... change your settings, push or merge ...
contribution-doctor scan . --format json > ../after.json
contribution-doctor compare ../before.json ../after.json
```

## Highlights

- **One label for each finding:** `new`, `changed`, `resolved`, `unchanged` or `incomparable`.
- **No false good news.** When the scans looked at different things, or one of them has no result for a check, the finding is `incomparable` and the report says why. It is never shown as resolved.
- **Names stay out.** Like `share`, the output leaves out names, email addresses, commit IDs, dates and paths. `--details` adds text from the snapshots to the text output, for your own use.
- **Reads only the two files.** `compare` never runs Git or contacts GitHub.
- **Three formats:** text, Markdown and JSON (`kind: contribution-comparison-report`, `schema_version: 1`).

See a [fictional example](https://github.com/jahau/github-contribution-doctor/blob/v0.6.0/docs/examples/comparison-report.md).

## Compatibility

`scan`, `rules`, `readiness` and `share` are unchanged, and so are their output formats and exit codes. `compare` reads scan reports from v0.2.0 and later.

`compare` is now a command name. To scan a directory called `compare` with the v0.1 interface, use `contribution-doctor scan compare`.

Exit codes of `compare`:

| Exit code | Meaning |
| --- | --- |
| `0` | Compared, and no problem is new or more severe |
| `1` | At least one problem is new or more severe |
| `2` | Usage error |
| `3` | A file cannot be read or is not a supported scan report |

## Known limitations

- A resolved finding means that this tool no longer sees the problem. It does not guarantee that your contribution graph changes.
- The snapshots themselves contain names and masked email addresses, so do not post them.
- Commits on a branch that you deleted are no longer scanned, so their problems can show as resolved.
- This version was tested on Linux and Windows, but not on macOS.

See the [CHANGELOG](https://github.com/jahau/github-contribution-doctor/blob/v0.6.0/CHANGELOG.md) for the full list of changes.
