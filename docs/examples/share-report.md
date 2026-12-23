## Contribution diagnostics (shareable)

GitHub Contribution Doctor 0.0.0-test, offline scan, 3 commits scanned

**Summary:** FAIL 2 · WARN 2 · UNKNOWN 6 · PASS 7 · SKIPPED 2

| Status | Rule | Check | Basis |
| --- | --- | --- | --- |
| **SKIPPED** | `GH-AUTH` | GitHub CLI access | possible, high |
| **UNKNOWN** | `ACCOUNT-TARGET` | Inspected GitHub profile | possible, low |
| **PASS** | `REPO-STATE` | Repository state | verified, high |
| **PASS** | `REPO-SHALLOW` | Shallow clone | verified, high |
| **PASS** | `REMOTE-GITHUB` | GitHub remote | verified, high |
| **PASS** | `REPO-DEFAULT-BRANCH` | Default branch | possible, medium |
| **WARN** | `BRANCH-NON-DEFAULT` | Commits outside the default branch | possible, medium |
| **WARN** | `BRANCH-UNPUSHED` | Unpushed commits | possible, high |
| **UNKNOWN** | `REPO-FORK` | Fork status | possible, low |
| **UNKNOWN** | `REPO-OWNERSHIP` | Repository ownership and relationship | possible, low |
| **UNKNOWN** | `REPO-VISIBILITY` | Repository visibility | possible, low |
| **FAIL** | `CONFIG-EMAIL` | Configured commit email | verified, high |
| **PASS** | `COMMIT-IDENTITIES` | Commit author identities | possible, low |
| **FAIL** | `COMMIT-EMAIL-UNLINKABLE` | Author emails that cannot belong to any account | verified, high |
| **UNKNOWN** | `COMMIT-ATTRIBUTION` | GitHub commit attribution | possible, low |
| **SKIPPED** | `ACCOUNT-EMAILS` | Emails on your GitHub account | possible, high |
| **PASS** | `COMMIT-AUTHORSHIP` | Authors, committers and co-authors | verified, medium |
| **PASS** | `COMMIT-TIMING` | Commit dates and processing delay | verified, medium |
| **UNKNOWN** | `ACCOUNT-PRIVATE-CONTRIB` | Private contributions setting | possible, low |

### FAIL: Configured commit email (`CONFIG-EMAIL`)

Git stamps new commits with user.email. GitHub attributes a commit to an account only when the commit's author email is added to and verified on that account (or is the account's noreply address). This tool reads the setting; it never changes it.

- Set `git config --global user.email` to an address that is verified on your GitHub account, or to your GitHub noreply address.

Docs: <https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-personal-account-on-github/managing-email-preferences/setting-your-commit-email-address>

### FAIL: Author emails that cannot belong to any account (`COMMIT-EMAIL-UNLINKABLE`)

Addresses without a real mail domain (for example user@DESKTOP-ABC, user@host.local or '(none)') cannot be verified on GitHub, so commits that use them are never attributed to any account. This usually happens when Git was not configured and guessed an address from the machine name.

- Set a real email address for future commits. Existing commits keep the old address unless the history is rewritten.

Docs: <https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-personal-account-on-github/managing-email-preferences/setting-your-commit-email-address>

### WARN: Commits outside the default branch (`BRANCH-NON-DEFAULT`)

Commits that are only on feature branches are not counted until they reach the default branch. Squash and rebase merges create new commits on the default branch, so the original feature-branch commits may never be merged even though the work was counted. A local clone can also be out of date, so 'not on the local default branch' is not proof that a contribution is missing on GitHub.

- Run `git fetch`, then merge the branch into the default branch through a pull request.

Docs: <https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-github-profile/managing-contribution-settings-on-your-profile/why-are-my-contributions-not-showing-up-on-my-profile>

### WARN: Unpushed commits (`BRANCH-UNPUSHED`)

Commits that are not reachable from any remote-tracking branch have most likely not been pushed. GitHub cannot count commits it has never received. Remote-tracking refs are only updated by fetch/pull/push, so run `git fetch` first if unsure.

- Push the branch with `git push -u <remote> <branch>`.

Docs: <https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-github-profile/managing-contribution-settings-on-your-profile/why-are-my-contributions-not-showing-up-on-my-profile>

### UNKNOWN: Inspected GitHub profile (`ACCOUNT-TARGET`)

The profile whose contributions are being diagnosed. Defaults to the authenticated gh account; use --user to inspect another profile. Account-private data of other users (emails, settings) is never available.

This scan could not determine the answer. The advice applies only if it is a problem.

- Check the spelling of `--user`, or log in with `gh auth login`.

Docs: <https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-github-profile/managing-contribution-settings-on-your-profile/viewing-contributions-on-your-profile>

### UNKNOWN: Fork status (`REPO-FORK`)

Commits made in a fork are not counted on your profile. They count once they are merged into the parent repository through a pull request (then the commits in the parent count), or if the fork is detached and becomes a standalone repository.

This scan could not determine the answer. The advice applies only if it is a problem.

- Open a pull request from the fork to the parent repository.

Docs: <https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-github-profile/managing-contribution-settings-on-your-profile/why-are-my-contributions-not-showing-up-on-my-profile>

### UNKNOWN: Repository ownership and relationship (`REPO-OWNERSHIP`)

For commits in repositories you do not own, GitHub additionally requires at least one of: you are a collaborator or a member of the owning organization, you forked the repository, you opened an issue or pull request in it, or you starred it.

This scan could not determine the answer. The advice applies only if it is a problem.

- Check that you are a collaborator or member, or that you have forked, starred or opened an issue or pull request in the repository.

Docs: <https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-github-profile/managing-contribution-settings-on-your-profile/why-are-my-contributions-not-showing-up-on-my-profile>

### UNKNOWN: Repository visibility (`REPO-VISIBILITY`)

Contributions to private repositories appear to other people only as anonymized counts, and only if the profile owner has enabled the 'Private contributions' setting. Losing access to a private repository can also remove its contributions.

This scan could not determine the answer. The advice applies only if it is a problem.

- Enable 'Private contributions' in the profile's contribution settings to show anonymized counts.

Docs: <https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-github-profile/managing-contribution-settings-on-your-profile/showing-your-private-contributions-and-achievements-on-your-profile>

### UNKNOWN: GitHub commit attribution (`COMMIT-ATTRIBUTION`)

GitHub links each commit to an account by its author email. For commits already pushed to GitHub, the tool asks GitHub which account (if any) a sample commit per identity is attributed to. Only commit SHAs are sent; local email addresses are never sent to GitHub.

This scan could not determine the answer. The advice applies only if it is a problem.

- Add and verify the commit email on the account that should get the credit.
- If GitHub was not contacted, log in with `gh auth login` and scan again.

Docs: <https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-github-profile/managing-contribution-settings-on-your-profile/why-are-my-contributions-not-showing-up-on-my-profile>

### UNKNOWN: Private contributions setting (`ACCOUNT-PRIVATE-CONTRIB`)

Whether private-repository contributions are shown publicly is a profile setting that no API exposes. The tool always reports it as UNKNOWN; check it yourself on your profile page.

This scan could not determine the answer. The advice applies only if it is a problem.

- Check 'Private contributions' under 'Contribution settings' on your profile.

Docs: <https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-github-profile/managing-contribution-settings-on-your-profile/showing-your-private-contributions-and-achievements-on-your-profile>

_This report leaves out repository, branch, account and organization names, email addresses, commit IDs, dates, remote URLs, file paths and tokens. Run `contribution-doctor scan` locally to see the details behind each finding._
