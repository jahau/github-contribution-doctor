## Contribution diagnostics: comparison

GitHub Contribution Doctor 0.0.0-test

- First snapshot: offline scan, 2 commits scanned, tool version 0.0.0-test
- Second snapshot: offline scan, 4 commits scanned, tool version 0.0.0-test

**Summary:** new 2 · changed 1 · resolved 2 · incomparable 7 · unchanged 7

### The scans differ in scope

- **Different configured email.** Git's user.email was not the same. This alone does not change older commits.
- **Different current branch.** Another branch was checked out. All branches are scanned, so this alone does not change the results.

| Change | Rule | Check | First | Second |
| --- | --- | --- | --- | --- |
| **new** | `BRANCH-NON-DEFAULT` | Commits outside the default branch | PASS | WARN |
| **new** | `COMMIT-IDENTITIES` | Commit author identities | PASS | WARN |
| **changed** | `COMMIT-EMAIL-UNLINKABLE` | Author emails that cannot belong to any account | FAIL | FAIL |
| **resolved** | `BRANCH-UNPUSHED` | Unpushed commits | WARN | PASS |
| **resolved** | `CONFIG-EMAIL` | Configured commit email | FAIL | PASS |
| **incomparable** | `REPO-FORK` | Fork status | UNKNOWN | UNKNOWN |
| **incomparable** | `REPO-VISIBILITY` | Repository visibility | UNKNOWN | UNKNOWN |
| **incomparable** | `COMMIT-ATTRIBUTION` | GitHub commit attribution | UNKNOWN | UNKNOWN |
| **incomparable** | `ACCOUNT-EMAILS` | Emails on your GitHub account | SKIPPED | SKIPPED |
| **incomparable** | `GH-AUTH` | GitHub CLI access | SKIPPED | SKIPPED |
| **incomparable** | `ACCOUNT-TARGET` | Inspected GitHub profile | UNKNOWN | UNKNOWN |
| **incomparable** | `ACCOUNT-PRIVATE-CONTRIB` | Private contributions setting | UNKNOWN | UNKNOWN |
| **unchanged** | `REPO-STATE` | Repository state | PASS | PASS |
| **unchanged** | `REPO-SHALLOW` | Shallow clone | PASS | PASS |
| **unchanged** | `REMOTE-GITHUB` | GitHub remote | PASS | PASS |
| **unchanged** | `REPO-DEFAULT-BRANCH` | Default branch | PASS | PASS |
| **unchanged** | `REPO-OWNERSHIP` | Repository ownership and relationship | PASS | PASS |
| **unchanged** | `COMMIT-AUTHORSHIP` | Authors, committers and co-authors | PASS | PASS |
| **unchanged** | `COMMIT-TIMING` | Commit dates and processing delay | PASS | PASS |

### New: Commits outside the default branch (`BRANCH-NON-DEFAULT`)

PASS → WARN. The first scan did not find this problem. The second one does.

- Run `git fetch`, then merge the branch into the default branch through a pull request.

Docs: <https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-github-profile/managing-contribution-settings-on-your-profile/why-are-my-contributions-not-showing-up-on-my-profile>

### New: Commit author identities (`COMMIT-IDENTITIES`)

PASS → WARN. The first scan did not find this problem. The second one does.

- Add every address you commit with under GitHub Settings -> Emails.
- If identities were not recognised as yours, pass them with `--email` or select the profile with `--user`.

Docs: <https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-github-profile/managing-contribution-settings-on-your-profile/why-are-my-contributions-not-showing-up-on-my-profile>

### Changed: Author emails that cannot belong to any account (`COMMIT-EMAIL-UNLINKABLE`)

FAIL → FAIL. The problem is still there, but its description or evidence changed (use --details to see it).

- Set a real email address for future commits. Existing commits keep the old address unless the history is rewritten.

Docs: <https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-personal-account-on-github/managing-email-preferences/setting-your-commit-email-address>

### Resolved: Unpushed commits (`BRANCH-UNPUSHED`)

WARN → PASS. The first scan found this problem. The second one does not find it any more.

### Resolved: Configured commit email (`CONFIG-EMAIL`)

FAIL → PASS. The first scan found this problem. The second one does not find it any more.

### How to read this

- A resolved finding means that this tool no longer sees the problem. It does not guarantee that GitHub has updated, or will update, the contribution graph.
- An incomparable finding is neither resolved nor new. Repeat both scans with the same options to compare it.
- Snapshots do not record every option, and branches deleted between the scans are no longer read. Only the two files were compared; Git and GitHub were not contacted.
- This report leaves out repository, branch, account and author names, email addresses, commit IDs, dates, URLs from the repository, file paths and tokens. The snapshots themselves contain some of these.
