"""Privacy-safe report for sharing (``contribution-doctor share``).

The report is built from an allowlist instead of by redacting the normal report. Only these
values from a scan are used: rule IDs, statuses, confidence levels, the ``verified`` flag, the
scan mode, two booleans and the number of scanned commits. Every sentence comes from the rule
catalogue or from the constants in this module. Descriptions, evidence and remediation of a
scan contain names, so they are never copied.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from contribution_doctor.catalog import RULES
from contribution_doctor.models import Report, Status

KIND = "contribution-share-report"
SCHEMA_VERSION = 1
MODES = ("online", "offline", "local-only")
DETAILED = (Status.FAIL, Status.WARN, Status.UNKNOWN)

NOTE = (
    "This report leaves out repository, branch, account and organization names, email "
    "addresses, commit IDs, dates, remote URLs, file paths and tokens. Run "
    "`contribution-doctor scan` locally to see the details behind each finding."
)

UNKNOWN_NOTE = (
    "This scan could not determine the answer. The advice applies only if it is a problem."
)

# General advice per rule. It must not depend on scan data; that is what makes it shareable.
REMEDIATION: dict[str, tuple[str, ...]] = {
    "REPO-STATE": (
        "Create a first commit if the repository is empty.",
        "If HEAD is detached, create a branch with `git switch -c <branch-name>` and push it.",
    ),
    "REPO-SHALLOW": ("Run `git fetch --unshallow` and scan again.",),
    "REMOTE-GITHUB": ("Push the repository to github.com and add it as a remote.",),
    "REPO-DEFAULT-BRANCH": (
        "Merge your work into the default branch shown in the GitHub repository settings.",
        "Refresh the local pointer with `git remote set-head <remote> --auto`.",
    ),
    "BRANCH-NON-DEFAULT": (
        "Run `git fetch`, then merge the branch into the default branch through a pull request.",
    ),
    "BRANCH-UNPUSHED": ("Push the branch with `git push -u <remote> <branch>`.",),
    "REPO-FORK": ("Open a pull request from the fork to the parent repository.",),
    "REPO-OWNERSHIP": (
        "Check that you are a collaborator or member, or that you have forked, starred or "
        "opened an issue or pull request in the repository.",
    ),
    "REPO-VISIBILITY": (
        "Enable 'Private contributions' in the profile's contribution settings to show "
        "anonymized counts.",
    ),
    "CONFIG-EMAIL": (
        "Set `git config --global user.email` to an address that is verified on your GitHub "
        "account, or to your GitHub noreply address.",
    ),
    "COMMIT-IDENTITIES": (
        "Add every address you commit with under GitHub Settings -> Emails.",
        "If identities were not recognised as yours, pass them with `--email` or select the "
        "profile with `--user`.",
    ),
    "COMMIT-EMAIL-UNLINKABLE": (
        "Set a real email address for future commits. Existing commits keep the old address "
        "unless the history is rewritten.",
    ),
    "COMMIT-ATTRIBUTION": (
        "Add and verify the commit email on the account that should get the credit.",
        "If GitHub was not contacted, log in with `gh auth login` and scan again.",
    ),
    "ACCOUNT-EMAILS": (
        "Add and verify the missing addresses under GitHub Settings -> Emails.",
        "If the list could not be read, `gh auth refresh -h github.com -s user` allows it.",
    ),
    "COMMIT-AUTHORSHIP": (
        "This is expected for commits written by others. For shared work, add a "
        "Co-authored-by trailer.",
    ),
    "COMMIT-TIMING": (
        "Wait up to 24 hours after pushing.",
        "If commits are dated in the future, check the clock of the computer that made them.",
    ),
    "GH-AUTH": ("Install the GitHub CLI and run `gh auth login`, or try again later.",),
    "ACCOUNT-TARGET": ("Check the spelling of `--user`, or log in with `gh auth login`.",),
    "ACCOUNT-PRIVATE-CONTRIB": (
        "Check 'Private contributions' under 'Contribution settings' on your profile.",
    ),
}


def build_share_report(report: Report) -> dict[str, Any]:
    """Return the shareable form of *report*; unknown rules and modes are not copied."""
    findings: list[dict[str, Any]] = []
    counts = {s.value: 0 for s in Status}
    for f in report.findings:
        rule = RULES.get(f.rule_id)
        if rule is None:
            continue
        status = Status(f.status)
        counts[status.value] += 1
        findings.append(
            {
                "id": rule.id,
                "title": rule.title,
                "category": rule.category,
                "status": status.value,
                "confidence": f.confidence.value,
                "verified": bool(f.verified),
                "explanation": rule.explanation if status in DETAILED else "",
                "remediation": list(REMEDIATION[rule.id]) if status in DETAILED else [],
                "docs": list(rule.docs) if status in DETAILED else [],
            }
        )
    mode = report.scan.get("mode")
    return {
        "kind": KIND,
        "schema_version": SCHEMA_VERSION,
        "tool": {"name": "github-contribution-doctor", "version": report.tool_version},
        "scan": {
            "mode": mode if mode in MODES else "unknown",
            "commits_scanned": int(report.scan.get("commits_scanned") or 0),
            "history_truncated": bool(report.scan.get("history_truncated")),
            "shallow": bool(report.repository.get("shallow")),
        },
        "summary": {"counts": counts},
        "findings": findings,
        "note": NOTE,
    }


def render_share_json(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def render_share_markdown(data: dict[str, Any]) -> str:
    scan, counts = data["scan"], data["summary"]["counts"]
    limit = " (history limit reached)" if scan["history_truncated"] else ""
    shallow = ", shallow clone" if scan["shallow"] else ""
    order = (Status.FAIL, Status.WARN, Status.UNKNOWN, Status.PASS, Status.SKIPPED)
    out = [
        "## Contribution diagnostics (shareable)",
        "",
        f"GitHub Contribution Doctor {data['tool']['version']}, {scan['mode']} scan, "
        f"{scan['commits_scanned']} commits scanned{limit}{shallow}",
        "",
        "**Summary:** " + " · ".join(f"{s.value} {counts[s.value]}" for s in order),
        "",
        "| Status | Rule | Check | Basis |",
        "| --- | --- | --- | --- |",
    ]
    for f in data["findings"]:
        basis = f"{'verified' if f['verified'] else 'possible'}, {f['confidence']}"
        out.append(f"| **{f['status']}** | `{f['id']}` | {f['title']} | {basis} |")
    out.append("")
    for status in DETAILED:
        for f in data["findings"]:
            if f["status"] != status.value:
                continue
            out += [f"### {f['status']}: {f['title']} (`{f['id']}`)", "", f["explanation"], ""]
            if status is Status.UNKNOWN:
                out += [UNKNOWN_NOTE, ""]
            out += [*(f"- {step}" for step in f["remediation"]), ""]
            out += [f"Docs: <{f['docs'][0]}>", ""]
    out.append(f"_{data['note']}_")
    return "\n".join(out) + "\n"


def write_new_file(path: Path, text: str) -> None:
    """Create *path* with *text*. Never replaces a file and never writes into ``.git``."""
    if ".git" in (part.lower() for part in path.resolve().parts):
        raise OSError("refusing to write inside a .git directory")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(text.encode("utf-8"))
