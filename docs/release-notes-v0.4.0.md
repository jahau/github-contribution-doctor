# GitHub Contribution Doctor v0.4.0

v0.4.0 adds `readiness`, a read-only report of what a repository documents for new contributors, as a concise checklist with links.

```bash
pipx install git+https://github.com/jahau/github-contribution-doctor@v0.4.0
contribution-doctor readiness .                          # a local checkout, never contacts GitHub
contribution-doctor readiness --github-repo OWNER/NAME --format markdown
```

## Highlights

- **Seven items:** a contributing guide, license information, documented test commands, a pull request template, a code of conduct, a security policy, and machine-readable prerequisites (runtime versions, a dev container, `.github/dco.yml`).
- **Missing is not the same as failed.** Each item is `available`, `missing` (not found; ask the maintainers), `failed` (present but not usable, for example an empty file or a documented `npm run`/`make` command whose script or target is not defined) or `unknown`.
- **Actionable links.** Available items link to the file. Gaps link to GitHub's documentation for adding it.
- **No invented policy.** The report says what exists and where. It does not summarise or interpret a contribution policy, and documented commands are listed, never run.
- **Read-only and economical.**
  - A local checkout is read from disk only, with no Git commands and no network.
  - `--github-repo` makes one read-only GraphQL query through `gh` and does not retry after a rate limit.
  - The token is never read, and error messages are scrubbed.
- **Three formats.** Text, JSON (`kind: contribution-readiness`, `schema_version: 1`) and a Markdown checklist for issues or job summaries.

## Compatibility

`scan`, `rules` and the v0.1 `doctor.py --repo` interface are unchanged, and so are their output formats and exit codes. For `readiness`:

| Exit code | Meaning |
| --- | --- |
| `0` | No failed item |
| `1` | At least one failed item. With `--strict`, a missing item also gives `1`. |
| `2` | Usage error |
| `3` | `gh` is missing or not logged in, the rate limit is exhausted, or the repository is not accessible |

## Known limitations

- Test commands are recognised from a fixed list of common runners, and only in code blocks and inline code.
- Only `npm`/`pnpm`/`yarn` scripts outside workspaces and `make` targets in Makefiles without includes are checked against the repository.
- Organization-wide default files are only visible with `--github-repo`.

See the [CHANGELOG](../CHANGELOG.md) for the full list of changes.
