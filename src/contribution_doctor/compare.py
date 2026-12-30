"""Comparison of two saved scan reports (``contribution-doctor compare``).

Works only on two files written by ``scan --format json``: no Git, no network, no writes.
Findings are matched by rule ID, which is stable. Two principles keep the result honest:

* A finding without a result (``UNKNOWN``, ``SKIPPED`` or not in the snapshot) is never a
  sign that something changed, so it is always ``incomparable``.
* A finding is only compared when the two scans looked at the same thing. A different
  profile, identity match, default branch or level of GitHub access can change a result
  without any change in the commits.

Like ``share``, the report is built from an allowlist: rule IDs, statuses, confidence levels,
the scan mode, booleans and commit counts. Snapshots contain names, so their free text is
only used to detect differences. It is printed by ``--details`` alone.
"""

from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from contribution_doctor import __version__
from contribution_doctor.catalog import RULES
from contribution_doctor.models import Confidence, Status
from contribution_doctor.privacy import tagged_email
from contribution_doctor.render import _clean, _wrap
from contribution_doctor.share import MODES, REMEDIATION

KIND = "contribution-comparison-report"
SCHEMA_VERSION = 1
SCAN_SCHEMA_VERSION = 1
MAX_BYTES = 5 * 1024 * 1024
MAX_FINDINGS = 1000
MAX_COUNT = 10**9

NEW, CHANGED, RESOLVED = "new", "changed", "resolved"
UNCHANGED, INCOMPARABLE = "unchanged", "incomparable"
CHANGES = (NEW, CHANGED, RESOLVED, INCOMPARABLE, UNCHANGED)

PROBLEM = (Status.FAIL, Status.WARN)
NO_RESULT = (Status.UNKNOWN, Status.SKIPPED)

# Rules whose result depends on which commits were read and on whose commits they are.
COMMIT_RULES = frozenset(
    {
        "BRANCH-NON-DEFAULT",
        "COMMIT-IDENTITIES",
        "COMMIT-EMAIL-UNLINKABLE",
        "COMMIT-ATTRIBUTION",
        "ACCOUNT-EMAILS",
        "COMMIT-AUTHORSHIP",
        "COMMIT-TIMING",
    }
)
PROFILE_RULES = COMMIT_RULES | {"ACCOUNT-TARGET", "REPO-OWNERSHIP", "CONFIG-EMAIL"}
# Rules that read local facts only; GitHub access makes no difference to them.
LOCAL_RULES = frozenset(
    {"GH-AUTH", "REPO-STATE", "REPO-SHALLOW", "REMOTE-GITHUB", "BRANCH-UNPUSHED"}
)
ALL_RULES = frozenset(RULES)


@dataclass(frozen=True)
class ScopeRule:
    title: str
    explanation: str
    affects: frozenset[str] = frozenset()  # rules that cannot be compared because of it


SCOPE: dict[str, ScopeRule] = {
    "repository": ScopeRule(
        "Different repositories",
        "The snapshots do not name the same repository, so nothing in them can be compared.",
        ALL_RULES,
    ),
    "github_access": ScopeRule(
        "Different access to GitHub",
        "Only one of the scans could ask GitHub. The other one had to rely on local signals.",
        ALL_RULES - LOCAL_RULES,
    ),
    "profile": ScopeRule(
        "Different GitHub profile",
        "The scans were made for different profiles, or logged in as different accounts.",
        PROFILE_RULES,
    ),
    "identity_matching": ScopeRule(
        "Different idea of which commits are yours",
        "An author identity that counted as yours in the first scan does not in the second, or "
        "this could not be checked. The Git user name or email, --user or --email may differ.",
        COMMIT_RULES,
    ),
    "identity_gained": ScopeRule(
        "More commits counted as yours",
        "An author identity that did not count as yours in the first scan does in the second.",
        COMMIT_RULES,
    ),
    "default_branch": ScopeRule(
        "Different default branch",
        "The scans compared branches with a different default branch.",
        frozenset({"BRANCH-NON-DEFAULT"}),
    ),
    "history_window": ScopeRule(
        "Different part of the history",
        "The history limit or the depth of the clone differs, so the scans read different "
        "commits. Differences in wording and counts are ignored.",
    ),
    "configured_email": ScopeRule(
        "Different configured email",
        "Git's user.email was not the same. This alone does not change older commits.",
    ),
    "current_branch": ScopeRule(
        "Different current branch",
        "Another branch was checked out. All branches are scanned, so this alone does not "
        "change the results.",
    ),
    "email_masking": ScopeRule(
        "Different email masking",
        "Only one of the snapshots was saved with --show-emails. Differences in wording are "
        "ignored.",
    ),
    "tool_version": ScopeRule(
        "Different tool version",
        "The snapshots come from different versions of this tool. Differences in wording are "
        "ignored.",
    ),
    "order": ScopeRule(
        "Snapshots may be in the wrong order",
        "The first snapshot is newer than the second one. Give the older snapshot first.",
    ),
}

REASONS: dict[str, str] = {
    "missing_before": "The first snapshot does not contain this check.",
    "missing_after": "The second snapshot does not contain this check.",
    "no_result_before": "The first scan did not get a result for this check.",
    "no_result_after": "The second scan did not get a result for this check.",
    "limited_history_before": "The first scan did not read the whole history, so the problem "
    "may have been there already.",
    "limited_history_after": "The second scan did not read the whole history, so the problem "
    "may still be there.",
    **{f"scope_{key}": f"{rule.title}." for key, rule in SCOPE.items() if rule.affects},
}

GRAPH_NOTE = (
    "A resolved finding means that this tool no longer sees the problem. It does not guarantee "
    "that GitHub has updated, or will update, the contribution graph."
)
NOTES = (
    GRAPH_NOTE,
    "An incomparable finding is neither resolved nor new. Repeat both scans with the same "
    "options to compare it.",
    "Snapshots do not record every option, and branches deleted between the scans are no "
    "longer read. Only the two files were compared; Git and GitHub were not contacted.",
)
PRIVACY_NOTE = (
    "This report leaves out repository, branch, account and author names, email addresses, "
    "commit IDs, dates, URLs from the repository, file paths and tokens. The snapshots "
    "themselves contain some of these."
)
DETAILS_NOTE = "--details shows text from the snapshots, including names. Do not share it."

_OTHER_KINDS = {
    "contribution-share-report": "a share report",
    "contribution-readiness": "a readiness report",
    KIND: "a comparison report",
}
_VERSION = re.compile(r"\d{1,4}(?:\.\d{1,4}){1,3}")
_CONFIG_EMAIL = re.compile(r"user\.email = (.+) \((?:not )?used by .*\)", re.DOTALL)
_MASKED = re.compile(r".+ #[0-9a-f]{4}", re.DOTALL)
_IDENTITY = re.compile(
    r"(?P<email>\S+(?: #[0-9a-f]{4})?) \(.*\): \d+ commits?, \S+ "
    r"\[(?P<owner>yours|probably yours|other account|unknown owner)(?: - .*)?\]",
    re.DOTALL,
)


class SnapshotError(Exception):
    """The snapshot cannot be used. The message never quotes the file's content."""


@dataclass(frozen=True)
class SnapshotFinding:
    rule_id: str
    status: Status
    confidence: Confidence
    verified: bool
    description: str
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class Snapshot:
    tool_version: str
    generated_at: datetime | None
    repository: str | None
    github: str | None
    head_branch: str | None
    default_branch: str | None
    shallow: bool
    login: str | None
    authenticated_as: str | None
    mode: str
    history_limit: int
    commits_scanned: int
    history_truncated: bool
    emails_masked: bool
    findings: dict[str, SnapshotFinding] = field(default_factory=dict)
    unrecognised: int = 0

    @property
    def online(self) -> bool:
        return self.mode == "online"

    @property
    def limited(self) -> bool:
        return self.history_truncated or self.shallow


# ------------------------------------------------------------------------------ reading


def _dict(parent: dict[str, Any], key: str) -> dict[str, Any]:
    value = parent.get(key)
    if not isinstance(value, dict):
        raise SnapshotError(f"'{key}' is missing or is not an object")
    return value


def _bool(parent: dict[str, Any], key: str) -> bool:
    value = parent.get(key)
    if not isinstance(value, bool):
        raise SnapshotError(f"'{key}' is missing or is not true or false")
    return value


def _count(parent: dict[str, Any], key: str) -> int:
    value = parent.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_COUNT:
        raise SnapshotError(f"'{key}' is missing or is not a valid number")
    return value


def _text(parent: dict[str, Any], key: str) -> str | None:
    value = parent.get(key)
    if value is not None and not isinstance(value, str):
        raise SnapshotError(f"'{key}' is not text")
    return value or None


def _finding(raw: Any) -> SnapshotFinding:
    if not isinstance(raw, dict):
        raise SnapshotError("a finding is not an object")
    rule_id, description, evidence = raw.get("id"), raw.get("description"), raw.get("evidence")
    if not isinstance(rule_id, str) or not rule_id:
        raise SnapshotError("a finding has no rule ID")
    if (
        not isinstance(description, str)
        or not isinstance(evidence, list)
        or not all(isinstance(e, str) for e in evidence)
    ):
        raise SnapshotError("a finding has an invalid description or evidence")
    try:
        status, confidence = Status(raw.get("status")), Confidence(raw.get("confidence"))
    except ValueError:
        raise SnapshotError("a finding has an unknown status or confidence") from None
    return SnapshotFinding(
        rule_id, status, confidence, _bool(raw, "verified"), description, tuple(evidence)
    )


def parse_snapshot(data: Any) -> Snapshot:
    """Validate the decoded JSON of ``scan --format json``."""
    if not isinstance(data, dict):
        raise SnapshotError("it is not a scan report")
    kind = data.get("kind")
    if kind is not None:
        name = _OTHER_KINDS.get(kind, "") if isinstance(kind, str) else ""
        raise SnapshotError(f"it is {name or 'another kind of report'}, not a scan report")
    tool = data.get("tool")
    if not isinstance(tool, dict) or tool.get("name") != "github-contribution-doctor":
        raise SnapshotError("it is not a scan report of this tool")
    schema = data.get("schema_version")
    if isinstance(schema, bool) or schema != SCAN_SCHEMA_VERSION:
        raise SnapshotError(
            f"its schema version is not supported (supported: {SCAN_SCHEMA_VERSION})"
        )
    repository, profile, scan = (_dict(data, k) for k in ("repository", "profile", "scan"))
    mode = scan.get("mode")
    if mode not in MODES:
        raise SnapshotError("'mode' is missing or unknown")
    raw_findings = data.get("findings")
    if not isinstance(raw_findings, list):
        raise SnapshotError("'findings' is missing or is not a list")
    if len(raw_findings) > MAX_FINDINGS:
        raise SnapshotError(f"it has more than {MAX_FINDINGS} findings")
    findings: dict[str, SnapshotFinding] = {}
    for finding in map(_finding, raw_findings):
        if finding.rule_id in findings:
            raise SnapshotError("it has two findings with the same rule ID")
        findings[finding.rule_id] = finding
    version = tool.get("version")
    known = isinstance(version, str) and _VERSION.fullmatch(version)
    try:
        generated = datetime.fromisoformat(str(data.get("generated_at")))
    except ValueError:
        generated = None
    return Snapshot(
        tool_version=str(version) if known else "unknown",
        generated_at=generated if generated and generated.tzinfo else None,
        repository=_text(repository, "name"),
        github=_text(repository, "github"),
        head_branch=_text(repository, "head_branch"),
        default_branch=_text(repository, "default_branch"),
        shallow=_bool(repository, "shallow"),
        login=_text(profile, "login"),
        authenticated_as=_text(profile, "authenticated_as"),
        mode=mode,
        history_limit=_count(scan, "history_limit"),
        commits_scanned=_count(scan, "commits_scanned"),
        history_truncated=_bool(scan, "history_truncated"),
        emails_masked=_bool(scan, "emails_masked"),
        findings={k: v for k, v in findings.items() if k in RULES},
        unrecognised=sum(k not in RULES for k in findings),
    )


def load_snapshot(path: Path) -> Snapshot:
    """Read and validate one snapshot. Raises SnapshotError or OSError."""
    if not stat.S_ISREG(os.stat(path).st_mode):  # opening a pipe or device could block
        raise SnapshotError("it is not a regular file")
    with path.open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise SnapshotError(f"it is larger than {MAX_BYTES // (1024 * 1024)} MiB")
    # `>` in Windows PowerShell 5 writes UTF-16 with a byte order mark.
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        text = raw.decode(encoding)
    except UnicodeDecodeError:
        # Redirected output on Windows can use a legacy code page. JSON syntax is ASCII and
        # the free text is only compared, so any one-to-one mapping will do.
        text = raw.decode("latin-1")
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise SnapshotError("it is not valid JSON") from None
    return parse_snapshot(data)


# ---------------------------------------------------------------------------- comparing


def _same(a: str | None, b: str | None) -> bool:
    return (a or "").casefold() == (b or "").casefold()


def _same_repository(a: Snapshot, b: Snapshot) -> bool:
    if a.github and b.github:
        return _same(a.github, b.github)
    # Without two GitHub names (a remote may have been added) only the folder name is left.
    return a.repository is not None and _same(a.repository, b.repository)


def _tagged(address: str) -> str:
    return address if _MASKED.fullmatch(address) else tagged_email(address)


def _config_email(snapshot: Snapshot) -> str | None:
    """The masked user.email, "" when it was not set, None when the snapshot does not tell."""
    finding = snapshot.findings.get("CONFIG-EMAIL")
    if finding is None:
        return None
    for line in finding.evidence:
        match = _CONFIG_EMAIL.fullmatch(line)
        if match:
            return _tagged(match[1])
    return "" if not finding.evidence and finding.status == Status.WARN else None


def _owners(snapshot: Snapshot) -> tuple[dict[str, bool], bool]:
    """Masked author email -> counted as the user's own; and whether the list is complete."""
    finding = snapshot.findings.get("COMMIT-IDENTITIES")
    if finding is None:
        return {}, False
    owners: dict[str, bool] = {}
    complete = True
    for line in finding.evidence:
        match = _IDENTITY.fullmatch(line)
        if match:
            owners[_tagged(match["email"])] = match["owner"] in ("yours", "probably yours")
        else:  # "... and N more"
            complete = False
    return owners, complete


def _scope_differences(a: Snapshot, b: Snapshot) -> list[str]:
    email_changed = _config_email(a) != _config_email(b)
    owners_a, complete_a = _owners(a)
    owners_b, complete_b = _owners(b)
    lost = any(mine and not owners_b.get(email, mine) for email, mine in owners_a.items())
    gained = any(not mine and owners_b.get(email, mine) for email, mine in owners_a.items())
    unclear = email_changed and not (complete_a and complete_b)
    both_logged_in = a.authenticated_as and b.authenticated_as
    window = (a.history_limit, a.shallow) != (b.history_limit, b.shallow)
    found = {
        "repository": not _same_repository(a, b),
        "github_access": a.online != b.online,
        "profile": not _same(a.login, b.login)
        or (bool(both_logged_in) and not _same(a.authenticated_as, b.authenticated_as)),
        "identity_matching": lost or unclear,
        "identity_gained": gained,
        "default_branch": a.default_branch != b.default_branch,
        "history_window": window and (a.limited or b.limited),
        "configured_email": email_changed,
        "current_branch": a.head_branch != b.head_branch,
        "email_masking": a.emails_masked != b.emails_masked,
        "tool_version": a.tool_version != b.tool_version,
        "order": bool(a.generated_at and b.generated_at and a.generated_at > b.generated_at),
    }
    return [key for key in SCOPE if found[key]]


def _classify(
    before: SnapshotFinding | None,
    after: SnapshotFinding | None,
    a: Snapshot,
    b: Snapshot,
    scope: list[str],
) -> tuple[str, list[str], list[str]]:
    """Return (change, reasons, changed fields) for one rule."""
    if before is None or after is None:
        sides = (("missing_before", before), ("missing_after", after))
        return INCOMPARABLE, [name for name, side in sides if side is None], []
    rule_id = before.rule_id
    blocking = {key for key in scope if rule_id in SCOPE[key].affects}
    if rule_id == "COMMIT-ATTRIBUTION" and after.status == Status.PASS and after.verified:
        # Linking an email to the account makes its commits yours. That is the fix itself, and
        # GitHub confirmed the result, so it does not make the two scans incomparable.
        blocking.discard("identity_gained")
    reasons = [f"scope_{key}" for key in SCOPE if key in blocking]
    if before.status in NO_RESULT:
        reasons.append("no_result_before")
    if after.status in NO_RESULT:
        reasons.append("no_result_after")
    if reasons:
        return INCOMPARABLE, reasons, []

    was, now = before.status in PROBLEM, after.status in PROBLEM
    if was and not now:
        if rule_id in COMMIT_RULES and b.limited:
            return INCOMPARABLE, ["limited_history_after"], []
        return RESOLVED, [], ["status"]
    if now and not was:
        if rule_id in COMMIT_RULES and a.limited:
            return INCOMPARABLE, ["limited_history_before"], []
        return NEW, [], ["status"]

    fields = [
        name
        for name in ("status", "confidence", "verified")
        if getattr(before, name) != getattr(after, name)
    ]
    same_wording = not {"history_window", "email_masking", "tool_version"} & set(scope)
    if (
        was
        and same_wording
        and (before.description, before.evidence) != (after.description, after.evidence)
    ):
        fields.append("details")
    return (CHANGED if fields else UNCHANGED), [], fields


def _explain(
    change: str,
    before: SnapshotFinding | None,
    after: SnapshotFinding | None,
    reasons: list[str],
    fields: list[str],
) -> str:
    if change == NEW:
        return "The first scan did not find this problem. The second one does."
    if change == RESOLVED:
        return "The first scan found this problem. The second one does not find it any more."
    if change == INCOMPARABLE:
        text = " ".join(REASONS[r] for r in reasons)
        if after is not None and after.status in PROBLEM:
            text += " The second scan reports a problem, but it may not be new."
        elif before is not None and before.status in PROBLEM:
            text += " The first scan reported a problem. Do not treat it as resolved."
        return text
    if change == UNCHANGED or before is None or after is None:
        return ""
    parts = []
    if "status" in fields:
        worse = after.status.severity > before.status.severity
        parts.append(f"The problem is {'more' if worse else 'less'} severe than before.")
    if "confidence" in fields or "verified" in fields:
        parts.append("The certainty of the result changed.")
    if "details" in fields:
        parts.append(
            "The problem is still there, but its description or evidence changed (use "
            "--details to see it)."
            if "status" not in fields
            else "Its description or evidence changed too."
        )
    return " ".join(parts)


def _side(finding: SnapshotFinding | None) -> dict[str, Any] | None:
    if finding is None:
        return None
    return {
        "status": finding.status.value,
        "confidence": finding.confidence.value,
        "verified": finding.verified,
    }


def _snapshot_info(s: Snapshot) -> dict[str, Any]:
    return {
        "tool_version": s.tool_version,
        "mode": s.mode,
        "commits_scanned": s.commits_scanned,
        "history_truncated": s.history_truncated,
        "shallow": s.shallow,
        "unrecognised_findings": s.unrecognised,
    }


def build_comparison(a: Snapshot, b: Snapshot) -> dict[str, Any]:
    """Compare snapshot *a* (older) with *b* (newer). The result holds no snapshot text."""
    scope = _scope_differences(a, b)
    findings: list[dict[str, Any]] = []
    counts = dict.fromkeys(CHANGES, 0)
    for rule in RULES.values():
        before, after = a.findings.get(rule.id), b.findings.get(rule.id)
        if before is None and after is None:
            continue
        change, reasons, fields = _classify(before, after, a, b, scope)
        counts[change] += 1
        problem = after is not None and after.status in PROBLEM
        findings.append(
            {
                "id": rule.id,
                "title": rule.title,
                "category": rule.category,
                "change": change,
                "before": _side(before),
                "after": _side(after),
                "changed_fields": fields,
                "reasons": reasons,
                "explanation": _explain(change, before, after, reasons, fields),
                "problem_in_second": problem,
                "remediation": list(REMEDIATION[rule.id]) if problem else [],
                "docs": list(rule.docs) if problem else [],
            }
        )
    findings.sort(key=lambda f: CHANGES.index(f["change"]))
    return {
        "kind": KIND,
        "schema_version": SCHEMA_VERSION,
        "tool": {"name": "github-contribution-doctor", "version": __version__},
        "before": _snapshot_info(a),
        "after": _snapshot_info(b),
        "scope_differences": [
            {
                "id": key,
                "title": SCOPE[key].title,
                "explanation": SCOPE[key].explanation,
                "affects": [r for r in RULES if r in SCOPE[key].affects],
            }
            for key in scope
        ],
        "summary": {"counts": counts},
        "findings": findings,
        "notes": [*NOTES, PRIVACY_NOTE],
    }


def got_worse(data: dict[str, Any]) -> bool:
    """True if a problem is new or more severe. Incomparable findings do not count."""
    for f in data["findings"]:
        if f["change"] == NEW:
            return True
        if f["change"] == CHANGED:
            before, after = Status(f["before"]["status"]), Status(f["after"]["status"])
            if after in PROBLEM and after.severity > before.severity:
                return True
    return False


# ---------------------------------------------------------------------------- rendering


def _status(side: dict[str, Any] | None) -> str:
    return str(side["status"]) if side else "none"


def _info_line(info: dict[str, Any]) -> str:
    line = f"{info['mode']} scan, {info['commits_scanned']} commits scanned"
    if info["history_truncated"]:
        line += " (history limit reached)"
    if info["shallow"]:
        line += ", shallow clone"
    line += f", tool version {info['tool_version']}"
    if info["unrecognised_findings"]:
        line += f", {info['unrecognised_findings']} unrecognised findings left out"
    return line


def _is_brief(f: dict[str, Any]) -> bool:
    """Findings with no problem on either side need no explanation of their own."""
    problems = [s.value for s in PROBLEM]
    sides = (_status(f["before"]), _status(f["after"]))
    return f["change"] in (UNCHANGED, INCOMPARABLE) and not any(s in problems for s in sides)


def _brief_groups(data: dict[str, Any]) -> list[tuple[str, list[dict[str, Any]]]]:
    brief = [f for f in data["findings"] if _is_brief(f)]
    return [
        ("Not comparable, no problem reported", [f for f in brief if f["change"] == INCOMPARABLE]),
        ("Unchanged, no problem", [f for f in brief if f["change"] == UNCHANGED]),
    ]


def render_comparison_json(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _detail_lines(label: str, finding: SnapshotFinding | None, pad: str) -> list[str]:
    if finding is None:
        return []
    out = _wrap(f"{label}: {_clean(finding.description)}", pad + "    ", pad + "  ")
    for line in finding.evidence:
        out += _wrap(_clean(line), pad + "      ", pad + "    - ")
    return out


def render_comparison_text(
    data: dict[str, Any], details: tuple[Snapshot, Snapshot] | None = None
) -> str:
    """Terminal output. *details* adds names and other text from the two snapshots."""
    pad = " " * 15
    out = [
        f"GitHub Contribution Doctor {data['tool']['version']}  (comparison, read-only)",
        f"First:  {_info_line(data['before'])}",
        f"Second: {_info_line(data['after'])}",
    ]
    if details:
        out += ["", *_wrap(DETAILS_NOTE, "")]
    out.append("")
    if data["scope_differences"]:
        out.append("The scans differ in scope:")
        for d in data["scope_differences"]:
            out += _wrap(f"{d['title']}: {d['explanation']}", "    ", "  - ")
        out.append("")
    for f in data["findings"]:
        if _is_brief(f):
            continue
        out.append(f"{'[' + f['change'].upper() + ']':<14} {f['id']}  {f['title']}")
        out.append(f"{pad}{_status(f['before'])} -> {_status(f['after'])}")
        out += _wrap(f["explanation"], pad) if f["explanation"] else []
        if details:
            for label, snapshot in zip(("First", "Second"), details, strict=True):
                out += _detail_lines(label, snapshot.findings.get(f["id"]), pad)
        if f["remediation"]:
            out.append(pad + "What to do:")
            for step in f["remediation"]:
                out += _wrap(step, pad + "    ", pad + "  - ")
            out.append(f"{pad}Docs: {f['docs'][0]}")
        out.append("")
    out.append("Summary")
    counts = data["summary"]["counts"]
    out.append("  " + "  ".join(f"{change} {counts[change]}" for change in CHANGES))
    for title, group in _brief_groups(data):
        if group:
            listed = ", ".join(
                f["id"]
                if f["change"] == UNCHANGED
                else f"{f['id']} ({_status(f['before'])} -> {_status(f['after'])})"
                for f in group
            )
            out += _wrap(f"{title}: {listed}", "    ", "  ")
    out.append("")
    for note in data["notes"]:
        if details and note == PRIVACY_NOTE:
            continue
        out += _wrap(note, "  ")
    return "\n".join(out) + "\n"


def render_comparison_markdown(data: dict[str, Any]) -> str:
    counts = data["summary"]["counts"]
    out = [
        "## Contribution diagnostics: comparison",
        "",
        f"GitHub Contribution Doctor {data['tool']['version']}",
        "",
        f"- First snapshot: {_info_line(data['before'])}",
        f"- Second snapshot: {_info_line(data['after'])}",
        "",
        "**Summary:** " + " · ".join(f"{change} {counts[change]}" for change in CHANGES),
        "",
    ]
    if data["scope_differences"]:
        out += ["### The scans differ in scope", ""]
        out += [f"- **{d['title']}.** {d['explanation']}" for d in data["scope_differences"]]
        out.append("")
    if data["findings"]:
        out += ["| Change | Rule | Check | First | Second |", "| --- | --- | --- | --- | --- |"]
        for f in data["findings"]:
            out.append(
                f"| **{f['change']}** | `{f['id']}` | {f['title']} | {_status(f['before'])} | "
                f"{_status(f['after'])} |"
            )
        out.append("")
    for f in data["findings"]:
        if _is_brief(f):
            continue
        out += [f"### {f['change'].capitalize()}: {f['title']} (`{f['id']}`)", ""]
        out += [f"{_status(f['before'])} → {_status(f['after'])}. {f['explanation']}".strip(), ""]
        if f["remediation"]:
            out += [*(f"- {step}" for step in f["remediation"]), ""]
            out += [f"Docs: <{f['docs'][0]}>", ""]
    out += ["### How to read this", "", *(f"- {note}" for note in data["notes"])]
    return "\n".join(out) + "\n"
