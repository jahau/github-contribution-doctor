# GitHub Contribution Doctor

[![CI](https://github.com/jahau/github-contribution-doctor/actions/workflows/ci.yml/badge.svg)](https://github.com/jahau/github-contribution-doctor/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/jahau/github-contribution-doctor)](https://github.com/jahau/github-contribution-doctor/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Find out why your commits are not showing up on your GitHub contribution graph, without
changing anything in your repository.**

You pushed work, but the green squares never appeared. The usual causes are invisible from
the command line: commits made with an email address that isn't linked to your account, work
that only lives on a feature branch, a fork, a private repository, unpushed commits, or simply
GitHub's processing delay. `contribution-doctor` inspects your repository (and, if you allow
it, GitHub's metadata) and explains which of these apply. Each finding comes with evidence
and a fix.

- **Read-only.** It never commits, rewrites, pushes, fetches, or changes Git configuration.
- **Honest.** Every finding is labelled *verified* (confirmed by GitHub data or deterministic
  local facts) or *possible* (a likely explanation that could not be confirmed). Things it
  cannot know are reported as `UNKNOWN`, not guessed.
- **Privacy-friendly.** Email addresses are masked in output by default. Local commit emails
  are never sent to GitHub. Tokens are never read or printed.
- **No dependencies.** Pure Python 3.10+, plus `git`. The GitHub CLI (`gh`) is optional.

## Quick start

```bash
pipx install git+https://github.com/jahau/github-contribution-doctor
cd path/to/your/repo
contribution-doctor scan .
```

Or run it from a source checkout without installing:

```bash
python doctor.py --repo path/to/your/repo
```

For verified, GitHub-backed checks, log in to the GitHub CLI once with `gh auth login`.
Without it, all local checks still run.

## Usage

```bash
contribution-doctor scan .                  # diagnose the repo for the gh-authenticated account
contribution-doctor scan . --user octocat   # diagnose for a specific GitHub profile
contribution-doctor scan . --format json    # machine-readable output
contribution-doctor scan . --format markdown  # GitHub-flavoured Markdown (job summaries)
contribution-doctor scan . --offline        # never contact GitHub
contribution-doctor scan . --history 100    # scan at most 100 commits (default 500)
contribution-doctor scan . --explain        # background + documentation for every finding
contribution-doctor rules                   # list all rule IDs
contribution-doctor readiness .             # what the repo documents for new contributors
contribution-doctor share .                 # preview a report without names, emails or paths
contribution-doctor compare OLD.json NEW.json  # what changed between two saved scans
```

| Option | Purpose |
| --- | --- |
| `--user LOGIN` | Profile to diagnose. Defaults to the account `gh` is logged in as. |
| `--email ADDRESS` | Treat this author email as yours (repeatable). Used locally only; it is never sent anywhere. |
| `--show-emails` | Print full email addresses instead of masked ones (e.g. `a***@c***.fi #bb70`). |
| `--strict` | Exit with `1` on warnings too, not only failures. |
| `--color auto\|always\|never` | Terminal colors. Honours `NO_COLOR`. |
| `--timeout SECONDS` | Timeout for each `git`/`gh` call (default 30). |

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Scan completed and no `FAIL` findings (with `--strict`: no `WARN` findings either). |
| `1` | Scan completed and at least one `FAIL` finding (or `WARN` with `--strict`). |
| `2` | Invalid command-line usage. |
| `3` | Environment error: Git missing, path is not a repository, Git failed or timed out. |

The exit codes are the same for every `--format`.

### Markdown and GitHub Actions job summaries

`--format markdown` prints the same findings, statuses, and *verified*/*possible* and
confidence labels as the other formats, as GitHub-flavoured Markdown. You can append it to
`$GITHUB_STEP_SUMMARY` or paste it into an issue.

- **Safe to publish.** Emails are masked unless you pass `--show-emails`, and the summary
  table says when they are not. Token-like strings and URL credentials are scrubbed. Every
  value taken from the repository (author names, branch names, evidence) is escaped, so it
  cannot inject links, images, HTML, mentions, or table cells. Control and bidirectional
  override characters are removed. Unicode text is kept.
- **Deterministic.** The output has no timestamp, and it is always UTF-8 with LF line
  endings, so the same repository state renders to identical bytes on every OS.
- **Collapsible details.** `FAIL`, `WARN`, and `UNKNOWN` findings come with evidence and
  remediation in `<details>` blocks. `--explain` adds background for every finding.

A workflow that runs the scan without changing anything: it has a read-only token, does
not persist credentials, runs offline (it never calls GitHub or needs a token), and only
writes to the job summary.

```yaml
name: Contribution diagnostics
on:
  workflow_dispatch:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  doctor:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0             # full history; a shallow clone is reported as REPO-SHALLOW
          persist-credentials: false # do not leave the token in .git/config
      - uses: actions/setup-python@v5
        with:
          python-version: "3.13"
      - run: python -m pip install "git+https://github.com/jahau/github-contribution-doctor@v0.6.0"
      - name: Diagnose (read-only, offline)
        # Treat findings as advisory. Remove this line to fail the job on FAIL findings.
        continue-on-error: true
        run: |
          contribution-doctor scan . --offline --user "$GITHUB_ACTOR" \
            --format markdown >> "$GITHUB_STEP_SUMMARY"
```

CI runners have no `user.email` configured, so offline identity matching relies on
`--user` and on `--email ADDRESS` (repeatable). Pin the install to a tag or commit SHA, not
a branch.

## Sample output

This is a repository where the developer committed from a laptop without configuring Git,
used a work email for some commits, and has a feature branch and two unpushed commits.
Excerpt from `contribution-doctor scan . --offline --user alexdev`:

```text
GitHub Contribution Doctor 0.6.0  (read-only)
Repository: widgets  ->  github.com/alexdev/widgets
Profile:    @alexdev
Mode:       offline  |  commits scanned: 7

[PASS]     REMOTE-GITHUB  GitHub remote
           Primary remote 'origin' is github.com/alexdev/widgets.
[WARN]     BRANCH-UNPUSHED  Unpushed commits
           2 local commits (2 by you) are not on any remote-tracking branch, so GitHub most
           likely has not received them.
           (possible, high confidence)
           Evidence:
             - ae192b7  2026-11-02  a***@des*** #bd65
             - a0d8a7f  2026-11-01  a***@des*** #bd65
           What to do:
             - Push the branch: `git push -u origin <branch>`.
             - If you pushed from another machine, run `git fetch` and re-check.

[FAIL]     COMMIT-EMAIL-UNLINKABLE  Author emails that cannot belong to any account
           2 commits that appear to be yours use an author email that GitHub can never link
           to an account, so they cannot count.
           (verified, high confidence)
           Evidence:
             - a***@des*** #bd65 (Alex Morgan): 2 commits, last 2026-11-02 - domain has no
               dot; looks like a machine hostname guessed by Git
           What to do:
             - Configure a real address for future commits: `git config --global
               user.email <email-on-your-GitHub-account>`.
             - Existing commits keep their author email. Re-attributing them requires
               rewriting history (e.g. git filter-repo), which changes commit SHAs and
               disrupts anyone else using the branch. This tool never does that for you.
           Docs: https://docs.github.com/en/.../setting-your-commit-email-address

[WARN]     COMMIT-IDENTITIES  Commit author identities
           Your commits use 3 different author emails in 7 scanned commits. Each one must be
           added to and verified on the same account.
           (possible, medium confidence)
           Evidence:
             - a***@c***.fi #bb70 (Alex Morgan): 3 commits, 2026-09-10..2026-10-01 [probably
               yours - author name matches configured user.name]
             - a***@des*** #bd65 (Alex Morgan): 2 commits, 2026-11-01..2026-11-02 [probably
               yours - matches configured user.email; author name matches configured
               user.name]
             - a***@a***.dev #9ae1 (Alice Smith): 1 commit, 2026-09-02 [unknown owner]
             - a***@a***.dev #eec1 (Alex Morgan): 1 commit, 2026-09-01 [probably yours -
               author name matches configured user.name]
...

Summary
  PASS 7  WARN 3  FAIL 2  UNKNOWN 5  SKIPPED 2

  Potential contribution visibility issues (most important first):
   1. CONFIG-EMAIL [FAIL, verified]: user.email a***@des*** #bd65 can never be verified on
      GitHub: domain has no dot; looks like a machine hostname guessed by Git.
   2. COMMIT-EMAIL-UNLINKABLE [FAIL, verified]: 2 commits that appear to be yours use an
      author email that GitHub can never link to an account, so they cannot count.
   3. BRANCH-UNPUSHED [WARN, possible]: 2 local commits (2 by you) are not on any
      remote-tracking branch, so GitHub most likely has not received them.
   4. BRANCH-NON-DEFAULT [WARN, possible]: 1 commit authored by you (in the scanned history)
      is not on 'main' in this clone. They count only after they reach the default branch.
   5. COMMIT-IDENTITIES [WARN, possible]: Your commits use 3 different author emails in 7
      scanned commits. Each one must be added to and verified on the same account.
  Not verifiable here (UNKNOWN): ACCOUNT-TARGET, REPO-FORK, REPO-VISIBILITY,
    COMMIT-ATTRIBUTION, ACCOUNT-PRIVATE-CONTRIB
```

Online (`gh auth login`), the `UNKNOWN` rows turn into verified answers. For example,
`COMMIT-ATTRIBUTION` reports which account GitHub actually credits for each of your email
addresses.

With `--format json`, every finding has the same fields:

```json
{
  "id": "COMMIT-EMAIL-UNLINKABLE",
  "title": "Author emails that cannot belong to any account",
  "category": "identity",
  "status": "FAIL",
  "confidence": "high",
  "verified": true,
  "description": "2 commits that appear to be yours use an author email that GitHub can never link to an account, so they cannot count.",
  "evidence": ["a***@des*** #bd65 (Alex Morgan): 2 commits, last 2026-11-02 - domain has no dot; looks like a machine hostname guessed by Git"],
  "remediation": ["Configure a real address for future commits: ...", "..."],
  "docs": ["https://docs.github.com/en/.../setting-your-commit-email-address", "..."],
  "explanation": "Addresses without a real mail domain ... cannot be verified on GitHub ..."
}
```

The JSON also includes `summary.verified_issues`, `summary.possible_issues`, and
`summary.counts`, and a `schema_version` so scripts can rely on the format.

## Sharing a report

Use `contribution-doctor share` when you want to post a diagnosis in a public issue or chat.
`scan` masks emails, but its report still names the repository, branches, accounts and commit
IDs. The `share` report leaves all of those out.

```bash
contribution-doctor share .                                # preview only, nothing is written
contribution-doctor share . --output report.md             # preview, then asks before writing
contribution-doctor share . --format json --output report.json --yes   # for scripts
```

- **Allowlisted.** The report is built only from rule IDs, statuses, confidence levels, the
  scan mode, whether the clone is shallow or the history limit was reached, and the number of
  scanned commits. All text comes from the tool's own rule descriptions. Descriptions and
  evidence from the scan are never copied, so there is nothing to redact.
- **Left out:** repository names (public ones too, because an offline scan cannot tell whether
  a repository is private), branch, account, author and organization names, email addresses,
  commit IDs, dates, remote URLs, file paths and tokens.
- **Preview first.** `--output` writes exactly the text that was previewed, to a new file. It
  never overwrites a file or writes into `.git`. Without a terminal it needs `--yes`.
- **Less detail.** The advice is general because specifics would reveal names. Keep the `scan`
  output for yourself.

Options: `--user`, `--email`, `--offline`, `--history` and `--timeout` work as in `scan`. Exit
codes: `0` = shown or written, whatever the findings are; `1` = not written because it was not
confirmed; `2` = usage error or the output file exists; `3` = the scan or the write failed.

The report still shows how many commits were scanned and which problems were found. Read the
preview before you post it, and check anything you add around it, such as the file name or a
screenshot. See a [fictional example](docs/examples/share-report.md).

## Comparing two snapshots

`contribution-doctor compare` answers "what changed since my last scan?". Save a scan before you
fix something, save another one afterwards, and compare the two files:

```bash
contribution-doctor scan . --format json > ../before.json
# ... change your settings, push or merge ...
contribution-doctor scan . --format json > ../after.json
contribution-doctor compare ../before.json ../after.json
contribution-doctor compare ../before.json ../after.json --format markdown   # or json
```

Use the same options for both scans, and give the older file first. `compare` reads only these
two files. It does not run Git, contact GitHub or write anything.

```text
[CHANGED]      COMMIT-EMAIL-UNLINKABLE  Author emails that cannot belong to any account
               FAIL -> FAIL
               The problem is still there, but its description or evidence changed (use
               --details to see it).
...
[RESOLVED]     CONFIG-EMAIL  Configured commit email
               FAIL -> PASS
               The first scan found this problem. The second one does not find it any more.

Summary
  new 2  changed 1  resolved 2  incomparable 7  unchanged 7
```

Findings are matched by rule ID, and each one gets one of these labels:

| Label | Meaning |
| --- | --- |
| `new` | The first scan passed this check. The second one reports `WARN` or `FAIL`. |
| `changed` | The status, certainty or details of the finding are different. |
| `resolved` | The first scan reported `WARN` or `FAIL`. The second one passed the check. |
| `unchanged` | Both scans gave the same result. |
| `incomparable` | The snapshots cannot show whether anything changed. The report says why. |

**A resolved finding does not guarantee that your contribution graph changes.** It means that
this tool no longer sees the problem. GitHub decides what it counts, and it can take up to 24
hours.

A finding is `incomparable`, never `resolved` or `new`, when:

- one of the scans has no result for it (`UNKNOWN`, `SKIPPED` or a missing rule);
- the scans looked at different things: another repository, profile or default branch, or only
  one of them could ask GitHub;
- different commits counted as yours. If you change `user.email`, for example, commits made with
  the old address may no longer be recognised as yours. They are still broken;
- a problem is missing from one side, but that scan did not read the whole history (`--history`
  limit or shallow clone).

If the second scan reports a problem for an incomparable finding, the report says so.

**Sharing.** All formats use the same allowlist as `share`: rule IDs, statuses, scan mode, commit
counts and general advice, but no names, email addresses, commit IDs, dates or paths. See a
[fictional example](docs/examples/comparison-report.md). The snapshots themselves do contain
names, so do not post those. `--details` adds the descriptions and evidence from both snapshots to
the text output; it is for your own use only.

**Exit codes:** `0` = compared, and no problem is new or more severe; `1` = at least one problem is
new or more severe; `2` = usage error; `3` = a file cannot be read or is not a supported scan
report. Incomparable findings do not change the exit code. Files over 5 MiB are refused.

Supported files are `scan --format json` reports with `schema_version: 1` (v0.2.0 and later).
Limitations:

- A snapshot does not record `--email` or `user.name`. A difference is noticed only when it changes
  which of the listed author identities count as yours. A scan lists at most 10 identities.
- A repository that was renamed or transferred between the scans is treated as a different one.
- Commits on a branch that you deleted are no longer scanned, so their problems can show as
  `resolved`.

## Contribution readiness

`contribution-doctor readiness` answers a different question for one repository: is what a
new contributor needs to know written down, and where? It is a separate, optional command;
`scan` is unchanged.

```bash
contribution-doctor readiness .                                  # a local checkout, never contacts GitHub
contribution-doctor readiness --github-repo OWNER/NAME           # a GitHub repository through gh
contribution-doctor readiness . --format markdown                # checklist for an issue or job summary
contribution-doctor readiness --github-repo OWNER/NAME --format json
```

| Item | Looks for |
| --- | --- |
| `CONTRIBUTING` | A contributing guide in `.github/`, the root or `docs/` (GitHub's order) |
| `LICENSE` | A `LICENSE`/`COPYING` file; online also GitHub's license detection; else a `license` field in `package.json` |
| `TEST-COMMANDS` | Test commands (`pytest`, `npm test`, `go test`, `cargo test`, `make test`, ...) in code blocks or inline code in the contributing guide or README |
| `PR-TEMPLATE` | A pull request template, including `PULL_REQUEST_TEMPLATE/` directories |
| `CODE-OF-CONDUCT` | A code of conduct in `.github/`, the root or `docs/` |
| `SECURITY` | A security policy in `.github/`, the root or `docs/` |
| `PREREQUISITES` | Machine-readable prerequisites: `.nvmrc`, `.node-version`, `.python-version`, `.tool-versions`, `rust-toolchain(.toml)`, `go.mod`, `package.json` `engines`/`packageManager`, `pyproject.toml` `requires-python`, a dev container, `.github/dco.yml` |

Each item has one of four states, so missing information is never confused with a broken
requirement:

| State | Meaning |
| --- | --- |
| `available` | Found and usable. The report links to it. |
| `missing` | Not found. Ask the maintainers; the tool does not guess a policy. The report links to GitHub's documentation on adding it. |
| `failed` | Present but not usable: an empty file, or a documented command such as `npm run test:unit` or `make test` that names a script or target the repository does not define. |
| `unknown` | Could not be checked, for example a file that is not UTF-8 text. |

Example (`--format markdown` on a synthetic checkout):

> ## Contribution readiness: `widgets`
>
> Read-only check (local checkout; GitHub was not contacted). Each item is *available*, *missing* (not found; ask the maintainers), *failed* (present but not usable) or *unknown* (could not be checked).
>
> - [x] **Contributing guide** (available): Found.
>   - `.github/CONTRIBUTING.md`
> - [x] **License information** (available): Found.
>   - `LICENSE`
> - [x] **Documented test commands** (available): `npm test`
>   - `.github/CONTRIBUTING.md:6`
>   - Commands are listed as documented; they were not run.
> - [x] **Pull request template** (available): Found.
>   - `.github/pull_request_template.md`
> - [ ] **Code of conduct** (**missing**): No code of conduct was found in the repository root, docs/ or .github/.
>   - An organization\-wide default file may still apply on GitHub; check with `--github-repo OWNER/NAME`.
>   - How to add it: <https://docs.github.com/en/communities/setting-up-your-project-for-healthy-contributions/adding-a-code-of-conduct-to-your-project>
> - [ ] **Security policy** (**failed**): SECURITY.md exists but is empty.
>   - `SECURITY.md`
>   - How to add it: <https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/add-security-policy>
> - [x] **Machine\-readable prerequisites** (available): 3 declared value\(s\).
>   - `.nvmrc`
>   - `package.json`
>   - Node.js `20` \(.nvmrc\)
>   - engines.node `>=20` \(package.json\)
>   - packageManager `pnpm@9.0.0` \(package.json\)
>
> **Summary:** 5 available, 1 missing, 1 failed, 0 unknown.
>
> > This report lists what the repository documents and where. It does not describe or interpret the project's contribution policy: read the linked files. Documented commands were not run.

The report only says whether information exists and where. It does not summarise or
interpret the contribution policy, and documented commands are listed, never run.

- **Local checkouts** are read from disk only: no Git commands, no network. Links and
  junctions are not followed, and files over 1 MiB are not read. Organization-wide default
  files live on GitHub, so a local `missing` notes that a default may still apply.
- **GitHub repositories** are read with one GraphQL query through `gh` (read-only; no
  mutations). The query sends only the owner and repository name. The token is never read or
  printed; error messages are scrubbed. Nothing is retried after a rate limit, and the JSON
  output reports the request count and the remaining rate limit. Organization defaults are
  resolved by GitHub.
- No issues or pull requests are ever opened.

**Exit codes for `readiness`:** `0` = report written and no `failed` item; `1` = at least
one `failed` item (with `--strict`, also any `missing` item); `2` = usage error; `3` = the
directory does not exist, `gh` is missing or not logged in, the rate limit is exhausted, or
the repository is not accessible.

Limitations: test commands are recognised from a fixed list of common runners, in code only;
commands described in prose are not found. Only `npm`/`pnpm`/`yarn` scripts (outside
workspaces) and `make` targets (in a Makefile without includes) are checked against the
repository. Online, the README and prerequisite files are read from fixed root paths on the
default branch.

## What is checked

Statuses: `PASS`, `WARN`, `FAIL`, `UNKNOWN` (cannot be determined here), `SKIPPED` (not
applicable or not requested).

| Rule ID | What it looks at | Offline | Needs GitHub |
| --- | --- | :-: | :-: |
| `GH-AUTH` | Whether `gh` is installed and logged in (the token is never read) | | ✔ |
| `ACCOUNT-TARGET` | Whether the selected profile exists | partial | ✔ |
| `REPO-STATE` | No commits yet, detached HEAD | ✔ | |
| `REPO-SHALLOW` | Shallow clone (incomplete local history) | ✔ | |
| `REMOTE-GITHUB` | Missing remotes, non-github.com remotes (GitLab, GHES) | ✔ | |
| `REPO-DEFAULT-BRANCH` | Default branch from GitHub, else `refs/remotes/<r>/HEAD`, else a labelled guess; flags a stale local pointer | partial | for certainty |
| `BRANCH-NON-DEFAULT` | Your commits that exist only on non-default branches (`gh-pages` excluded); online it asks GitHub whether the branch tip is already merged | ✔ | to confirm |
| `BRANCH-UNPUSHED` | Local commits not on any remote-tracking branch | ✔ | |
| `REPO-FORK` | Fork status and parent repository | hint only | ✔ |
| `REPO-OWNERSHIP` | Owner vs. profile; collaborator access and stars where visible | partial | ✔ |
| `REPO-VISIBILITY` | Public / private / internal | | ✔ |
| `CONFIG-EMAIL` | `git config user.email`: missing, unlinkable, wrong noreply, linked or not | partial | to confirm |
| `COMMIT-IDENTITIES` | All author emails in the scanned history, and which look like yours | ✔ | to confirm |
| `COMMIT-EMAIL-UNLINKABLE` | Addresses GitHub can never verify (`user@DESKTOP-ABC`, `.local`, `(none)`) | ✔ | |
| `COMMIT-ATTRIBUTION` | Which account GitHub credits each identity to (looked up by commit SHA) | | ✔ |
| `ACCOUNT-EMAILS` | Your own account's email list vs. your commit emails (needs the `user` scope) | | ✔ |
| `COMMIT-AUTHORSHIP` | Commits you committed but others authored; `Co-authored-by` trailers | ✔ | |
| `COMMIT-TIMING` | The 24-hour processing delay; future-dated commits | ✔ | |
| `ACCOUNT-PRIVATE-CONTRIB` | The "Private contributions" profile setting, always `UNKNOWN` because no API exposes it | | |

## How identities are matched

The tool never assumes that every commit is yours, or that the authenticated account
authored everything. Each author email is labelled:

- **yours**: GitHub attributes its commits to the profile, it is the profile's noreply
  address, it is a verified email on your own authenticated account, or you passed it with
  `--email`.
- **probably yours**: it matches your configured `user.email` or `user.name`. This is a
  guess, and it is labelled as one.
- **other account**: GitHub attributes it to someone else, or it is another account's
  noreply address or a bot.
- **unknown owner**: no signal either way, typically other contributors.

Only identities that are yours or probably yours can produce failures.

## Privacy and safety

- **No writes.** Only an allowlist of read-only Git subcommands can run (`rev-parse`, `log`,
  `rev-list`, `for-each-ref`, `symbolic-ref`, `remote get-url`, `config --get`). The test
  suite hashes `.git` before and after a scan to prove nothing changes.
- **No repository-controlled code execution.** Git runs with pagers, terminal prompts,
  signature verification (`gpg.program`), and fsmonitor hooks disabled. `GIT_DIR`-style
  overrides are removed. Every call has a timeout.
- **No network from Git.** The tool never fetches. Remote-tracking refs are used as they
  are, which is why branch findings say "as of the last fetch".
- **What GitHub sees.** Only repository names, your login, and commit SHAs. Local commit
  email addresses are never sent. If you scan your own account and your token has the
  `user` scope, your account's email list is downloaded and compared locally.
- **Other people's data.** With `--user someone-else`, their private emails and settings
  are not accessible and are not assumed.
- **Secrets.** Tokens are never requested from `gh`. Credentials embedded in remote URLs
  (`https://TOKEN@github.com/...`) are removed, and token-like strings are scrubbed from all
  output.
- **Shareable reports.** Emails are masked by default (`a***@c***.fi #bb70`). The short
  hash keeps different addresses distinguishable. Noreply addresses are public by design and
  are shown as-is. Absolute paths are not included in reports.

## Limitations and false positives

- **Local view only for branches.** "Not on the default branch" and "unpushed" reflect your
  clone as of the last `git fetch`. Squash and rebase merges create new commits, so feature
  branch commits may never be "merged" even though the work was counted. Online, the tool
  asks GitHub about branch tips to reduce this.
- **Identity matching is heuristic offline.** A colleague with the same name as your
  `user.name` will be labelled *probably yours*. Use `--email`, or go online, for certainty.
- **Attribution samples one commit per identity** (up to 25 identities), and only for
  commits that GitHub has. `.mailmap` does not affect GitHub attribution, so it is ignored
  on purpose.
- **Not checked:** whether you opened an issue or PR in the repository (one of GitHub's
  qualifying conditions), organization membership, repository transfers, and contributions
  that were removed because you lost access to a private repository.
- **Counts are not GitHub's counts.** All numbers describe the scanned local history window
  (`--history`), not your contribution graph.
- **github.com only.** GitHub Enterprise Server remotes are reported as non-github.com
  remotes.
- **Private contributions setting.** It is always `UNKNOWN`, because no API exposes it.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md). Release history is in [CHANGELOG.md](CHANGELOG.md).

MIT License.
