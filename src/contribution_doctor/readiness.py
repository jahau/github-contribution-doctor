"""Contribution-readiness report (``contribution-doctor readiness``).

Answers one question for a single repository: is what a new contributor needs to know written
down, and where? The repository is either a local checkout (read from disk, never contacting
GitHub) or a GitHub repository read through ``gh`` with one GraphQL query.

The report only says whether information is available and where to find it. It never
summarises, interprets or invents a project's contribution policy, never runs a documented
command, and never opens issues or pull requests.

Item states
-----------
available  the information exists and is usable
missing    the information was not found; ask the maintainers before assuming anything
failed     the information exists but does not meet a basic requirement: an empty file, or a
           documented command that names an npm script or make target the repository does
           not define
unknown    the item could not be checked, for example a file that is not UTF-8 text
"""

from __future__ import annotations

import enum
import json
import os
import re
import stat
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from contribution_doctor import __version__
from contribution_doctor.github import GhClient, GitHubError

MAX_FILE_BYTES = 1024 * 1024
MAX_COMMANDS = 10

_DOCS = "https://docs.github.com/en"
_HEALTH = f"{_DOCS}/communities/setting-up-your-project-for-healthy-contributions"
DOC_CONTRIBUTING = f"{_HEALTH}/setting-guidelines-for-repository-contributors"
DOC_LICENSE = f"{_HEALTH}/adding-a-license-to-a-repository"
DOC_CODE_OF_CONDUCT = f"{_HEALTH}/adding-a-code-of-conduct-to-your-project"
DOC_SECURITY = (
    f"{_DOCS}/code-security/how-tos/report-and-fix-vulnerabilities/"
    "configure-vulnerability-reporting/add-security-policy"
)
DOC_PR_TEMPLATE = (
    f"{_DOCS}/communities/using-templates-to-encourage-useful-issues-and-pull-requests/"
    "creating-a-pull-request-template-for-your-repository"
)
DOC_DEV_CONTAINER = (
    f"{_DOCS}/codespaces/setting-up-your-project-for-codespaces/"
    "adding-a-dev-container-configuration/introduction-to-dev-containers"
)

NOTE = (
    "This report lists what the repository documents and where. It does not describe or "
    "interpret the project's contribution policy: read the linked files. Documented commands "
    "were not run."
)
ORG_DEFAULT_NOTE = (
    "An organization-wide default file may still apply on GitHub; check with "
    "`--github-repo OWNER/NAME`."
)

# Locations GitHub searches for community health files, in its order of precedence.
_HEALTH_DIRS = (".github", "", "docs")
_DOC_EXT = r"(?:\.(?:md|markdown|rst|txt|adoc|org))?"
_CONTRIBUTING_RE = re.compile(rf"^contributing{_DOC_EXT}$", re.IGNORECASE)
_COC_RE = re.compile(rf"^code[_-]of[_-]conduct{_DOC_EXT}$", re.IGNORECASE)
_SECURITY_RE = re.compile(rf"^security{_DOC_EXT}$", re.IGNORECASE)
_PR_TEMPLATE_RE = re.compile(r"^pull_request_template(?:\.(?:md|markdown|txt))?$", re.IGNORECASE)
_PR_TEMPLATE_DIR = "pull_request_template"
_README_RE = re.compile(rf"^readme{_DOC_EXT}$", re.IGNORECASE)
_LICENSE_RE = re.compile(r"^(?:licen[cs]e|copying)(?:[.-][\w.-]*)?$", re.IGNORECASE)
_MAKEFILE_NAMES = ("GNUmakefile", "makefile", "Makefile")
PREREQUISITE_FILES = (
    ".nvmrc",
    ".node-version",
    ".python-version",
    ".tool-versions",
    "rust-toolchain",
    "rust-toolchain.toml",
    "go.mod",
    "package.json",
    "pyproject.toml",
    ".devcontainer/devcontainer.json",
    ".devcontainer.json",
    ".github/dco.yml",
)

# Commands recognised as test commands when they appear in a code block or inline code span.
TEST_COMMAND_RE = re.compile(
    r"""^(?:
        (?:python3?|py)\s+-m\s+(?:pytest|unittest|tox|nox)
      | (?:pytest|tox|nox|ctest|rspec|phpunit|vendor/bin/phpunit)
      | (?:uv|poetry|pdm|hatch|pipenv)\s+run\s+(?:pytest|tox|nox|test)
      | hatch\s+test
      | (?:npm|pnpm|yarn)\s+(?:run\s+)?test[\w:.-]*
      | bun\s+(?:run\s+)?test[\w:.-]*
      | deno\s+test
      | go\s+test
      | cargo\s+(?:test|nextest)
      | (?:mvn|\./mvnw|mvnw)\s+(?:[\w:.=-]+\s+)*(?:test|verify)
      | (?:gradle|\./gradlew|gradlew)\s+(?:[\w:.=-]+\s+)*(?:test|check)
      | make\s+(?:test|check)[\w.-]*
      | dotnet\s+test
      | (?:bundle\s+exec\s+)?rake\s+(?:test|spec)
      | bundle\s+exec\s+rspec
      | composer\s+(?:run(?:-script)?\s+)?test[\w:.-]*
      | swift\s+test
      | mix\s+test
      | just\s+test[\w.-]*
    )(?=\s|$)""",
    re.VERBOSE,
)
_PROMPT_RE = re.compile(r"^\s*(?:\$|>|%|PS[^>]*>)\s+")
_FENCE_RE = re.compile(r"^\s*(```+|~~~+)")
_CODE_SPAN_RE = re.compile(r"`([^`\n]+)`")
_SCRIPT_RE = re.compile(
    r"^(npm|pnpm|yarn)\s+(?:run(?:-script)?\s+)?([\w:.@/-]+)(?:\s+--(?:\s.*)?)?$"
)
_MAKE_RE = re.compile(r"^make\s+([\w.-]+)$")
_MAKE_TARGET_RE = re.compile(r"^([^\s:=#][^:=]*?)\s*::?(?!=)")
_REQUIRES_PYTHON_RE = re.compile(r"""^\s*requires-python\s*=\s*["']([^"'\n]+)["']""", re.MULTILINE)
_RUST_CHANNEL_RE = re.compile(r"""^\s*channel\s*=\s*["']([^"'\n]+)["']""", re.MULTILINE)
_GO_RE = re.compile(r"^(go|toolchain)\s+(\S+)\s*$", re.MULTILINE)


class State(str, enum.Enum):
    AVAILABLE = "available"
    MISSING = "missing"
    FAILED = "failed"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Doc:
    """A file found in the repository. ``text`` is None when it is not readable text."""

    path: str
    text: str | None
    url: str | None = None


@dataclass(frozen=True)
class Location:
    path: str
    line: int | None = None
    url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "line": self.line, "url": self.url}

    def label(self) -> str:
        return f"{self.path}:{self.line}" if self.line else self.path


@dataclass
class Item:
    id: str
    title: str
    state: State
    summary: str
    locations: list[Location] = field(default_factory=list)
    details: list[str] = field(default_factory=list)
    docs: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "state": self.state.value,
            "summary": self.summary,
            "locations": [loc.to_dict() for loc in self.locations],
            "details": list(self.details),
            "docs": self.docs,
        }


@dataclass
class Evidence:
    """Everything the item checks look at, collected from disk or from GitHub."""

    mode: str  # local | github
    target: str
    contributing: list[Doc] = field(default_factory=list)
    licenses: list[Doc] = field(default_factory=list)
    license_id: str | None = None  # SPDX ID reported by GitHub
    license_name: str | None = None
    readmes: list[Doc] = field(default_factory=list)
    pr_templates: list[Doc] = field(default_factory=list)
    codes_of_conduct: list[Doc] = field(default_factory=list)
    code_of_conduct_name: str | None = None
    security: list[Doc] = field(default_factory=list)
    security_enabled: bool | None = None  # GitHub's isSecurityPolicyEnabled
    package_json: Doc | None = None
    makefile: Doc | None = None
    prerequisites: list[Doc] = field(default_factory=list)
    repository_url: str | None = None
    archived: bool | None = None
    api_requests: int = 0
    rate_limit_remaining: int | None = None


@dataclass
class ReadinessReport:
    evidence: Evidence
    items: list[Item]

    def counts(self) -> dict[str, int]:
        return {s.value: sum(1 for i in self.items if i.state is s) for s in State}

    def to_dict(self) -> dict[str, Any]:
        ev = self.evidence
        out: dict[str, Any] = {
            "schema_version": 1,
            "kind": "contribution-readiness",
            "tool": {"name": "github-contribution-doctor", "version": __version__},
            "read_only": True,
            "target": {
                "mode": ev.mode,
                "repository": ev.target if ev.mode == "github" else None,
                "directory": ev.target if ev.mode == "local" else None,
                "archived": ev.archived,
            },
            "summary": self.counts(),
            "items": [i.to_dict() for i in self.items],
            "note": NOTE,
        }
        if ev.mode == "github":
            out["api"] = {
                "requests": ev.api_requests,
                "rate_limit_remaining": ev.rate_limit_remaining,
            }
        return out


# --------------------------------------------------------------------------- local checkout


def _is_link(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )


def _entries(root: Path, rel: str) -> list[tuple[str, Path]]:
    """Regular, non-link files directly inside ``rel`` (sorted), as (relative path, path)."""
    directory = root / rel if rel else root
    if rel and _is_link(directory):
        return []
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return []
    out = []
    for name in names:
        path = directory / name
        if _is_link(path) or not path.is_file():
            continue
        out.append((f"{rel}/{name}" if rel else name, path))
    return out


def _read_local(path: Path, rel: str) -> Doc:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return Doc(rel, None)
        data = path.read_bytes()
    except OSError:
        return Doc(rel, None)
    try:
        return Doc(rel, data.decode("utf-8-sig"))
    except UnicodeDecodeError:
        return Doc(rel, None)


def _find(root: Path, dirs: Iterable[str], pattern: re.Pattern[str]) -> list[Doc]:
    found = []
    for rel in dirs:
        for relpath, path in _entries(root, rel):
            if pattern.match(path.name):
                found.append(_read_local(path, relpath))
    return found


def collect_local(root: Path) -> Evidence:
    """Collect evidence from a checkout on disk. Reads files only; nothing is executed."""
    ev = Evidence("local", root.resolve().name or ".")
    ev.contributing = _find(root, _HEALTH_DIRS, _CONTRIBUTING_RE)
    ev.codes_of_conduct = _find(root, _HEALTH_DIRS, _COC_RE)
    ev.security = _find(root, _HEALTH_DIRS, _SECURITY_RE)
    ev.readmes = _find(root, ("",), _README_RE)
    ev.licenses = _find(root, ("",), _LICENSE_RE)
    ev.pr_templates = _find(root, _HEALTH_DIRS, _PR_TEMPLATE_RE)
    for rel in _HEALTH_DIRS:
        for name in _subdirs(root, rel):
            if name.lower() == _PR_TEMPLATE_DIR:
                sub = f"{rel}/{name}" if rel else name
                ev.pr_templates += [
                    _read_local(path, relpath)
                    for relpath, path in _entries(root, sub)
                    if path.suffix.lower() in (".md", ".markdown", ".txt")
                ]
    files = {relpath: path for relpath, path in _entries(root, "")}
    if "package.json" in files:
        ev.package_json = _read_local(files["package.json"], "package.json")
    for name in _MAKEFILE_NAMES:
        if name in files:
            ev.makefile = _read_local(files[name], name)
            break
    for rel in PREREQUISITE_FILES:
        path = root.joinpath(*rel.split("/"))
        parent_link = any(_is_link(p) for p in path.parents if p != root and root in p.parents)
        if not parent_link and not _is_link(path) and path.is_file():
            ev.prerequisites.append(_read_local(path, rel))
    return ev


def _subdirs(root: Path, rel: str) -> list[str]:
    directory = root / rel if rel else root
    try:
        return sorted(
            n
            for n in os.listdir(directory)
            if (directory / n).is_dir() and not _is_link(directory / n)
        )
    except OSError:
        return []


# --------------------------------------------------------------------------- GitHub

_REMOTE_FILES = {
    "readme_md": "README.md",
    "readme_rst": "README.rst",
    "readme_plain": "README",
    "license_plain": "LICENSE",
    "license_md": "LICENSE.md",
    "license_txt": "LICENSE.txt",
    "copying": "COPYING",
    "coc_github": ".github/CODE_OF_CONDUCT.md",
    "coc_root": "CODE_OF_CONDUCT.md",
    "coc_docs": "docs/CODE_OF_CONDUCT.md",
    "security_github": ".github/SECURITY.md",
    "security_root": "SECURITY.md",
    "security_docs": "docs/SECURITY.md",
    "package_json": "package.json",
    "makefile": "Makefile",
    **{f"pre_{i}": path for i, path in enumerate(PREREQUISITE_FILES)},
}
_BLOB = "... on Blob { isBinary isTruncated text }"
READINESS_QUERY = (
    "query($owner: String!, $name: String!) {\n"
    "  rateLimit { remaining }\n"
    "  repository(owner: $owner, name: $name) {\n"
    "    nameWithOwner url isArchived\n"
    "    contributingGuidelines { body resourcePath url }\n"
    "    codeOfConduct { name url body }\n"
    "    licenseInfo { spdxId name }\n"
    "    isSecurityPolicyEnabled securityPolicyUrl\n"
    "    pullRequestTemplates { filename body }\n"
    + "".join(
        f'    {alias}: object(expression: "HEAD:{path}") {{ {_BLOB} }}\n'
        for alias, path in _REMOTE_FILES.items()
    )
    + "  }\n}\n"
)
_SLUG_RE = re.compile(r"^([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9_.-]{1,100})$")


def valid_slug(slug: str) -> bool:
    match = _SLUG_RE.match(slug)
    if match is None:
        return False
    return "--" not in match.group(1) and match.group(2) not in (".", "..")


def _relative(url_path: str | None, name_with_owner: str) -> str | None:
    """Path inside the repository from a GitHub ``/owner/name/blob/ref/path`` resource path."""
    if not url_path:
        return None
    prefix = f"/{name_with_owner}/blob/"
    if url_path.lower().startswith(prefix.lower()):
        rest = url_path[len(prefix) :]
        return rest.split("/", 1)[1] if "/" in rest else None
    return None


def collect_github(client: GhClient, slug: str) -> Evidence:
    """Collect evidence for ``owner/name`` with one read-only GraphQL query.

    Raises GitHubError for a missing gh, missing login, rate limit, network failure or an
    inaccessible repository.
    """
    owner, name = slug.split("/", 1)
    body = client.graphql(READINESS_QUERY, {"owner": owner, "name": name})
    data = body.get("data") or {}
    repo = data.get("repository")
    if not isinstance(repo, dict):
        raise GitHubError(
            "not_found",
            f"repository {slug} was not found or is not accessible with the current gh login",
        )
    nwo = str(repo.get("nameWithOwner") or slug)
    url = str(repo.get("url") or f"https://github.com/{nwo}")
    ev = Evidence("github", nwo, repository_url=url, archived=repo.get("isArchived"))
    ev.api_requests = 1
    remaining = (data.get("rateLimit") or {}).get("remaining")
    ev.rate_limit_remaining = remaining if isinstance(remaining, int) else None

    def blob(alias: str) -> Doc | None:
        obj = repo.get(alias)
        if not isinstance(obj, dict) or not obj:
            return None
        path = _REMOTE_FILES[alias]
        text = None if obj.get("isBinary") else obj.get("text")
        return Doc(path, text if isinstance(text, str) else None, f"{url}/blob/HEAD/{path}")

    guide = repo.get("contributingGuidelines")
    if isinstance(guide, dict) and (guide.get("url") or guide.get("resourcePath")):
        path = _relative(guide.get("resourcePath"), nwo) or "CONTRIBUTING (organization default)"
        ev.contributing = [Doc(path, str(guide.get("body") or ""), guide.get("url"))]
    coc = repo.get("codeOfConduct")
    if isinstance(coc, dict) and coc.get("url"):
        coc_path = _relative(str(coc["url"]).replace("https://github.com", ""), nwo)
        ev.codes_of_conduct = [
            Doc(coc_path or "code of conduct (organization default)", coc.get("body"), coc["url"])
        ]
        ev.code_of_conduct_name = coc.get("name")
    else:
        ev.codes_of_conduct = [d for a in ("coc_github", "coc_root", "coc_docs") if (d := blob(a))]
    lic = repo.get("licenseInfo")
    if isinstance(lic, dict):
        ev.license_id, ev.license_name = lic.get("spdxId"), lic.get("name")
    ev.licenses = [
        d for a in ("license_plain", "license_md", "license_txt", "copying") if (d := blob(a))
    ]
    enabled = repo.get("isSecurityPolicyEnabled")
    ev.security_enabled = enabled if isinstance(enabled, bool) else None
    ev.security = [
        d for a in ("security_github", "security_root", "security_docs") if (d := blob(a))
    ]
    if enabled and not ev.security and repo.get("securityPolicyUrl"):
        ev.security = [Doc("security policy", None, str(repo["securityPolicyUrl"]))]
    for tpl in repo.get("pullRequestTemplates") or []:
        if isinstance(tpl, dict) and tpl.get("filename"):
            ev.pr_templates.append(Doc(str(tpl["filename"]), str(tpl.get("body") or "")))
    ev.readmes = [d for a in ("readme_md", "readme_rst", "readme_plain") if (d := blob(a))]
    ev.package_json = blob("package_json")
    ev.makefile = blob("makefile")
    ev.prerequisites = [d for i in range(len(PREREQUISITE_FILES)) if (d := blob(f"pre_{i}"))]
    return ev


# --------------------------------------------------------------------------- items


def _loc(doc: Doc, line: int | None = None) -> Location:
    return Location(doc.path, line, doc.url)


def _empty(doc: Doc) -> bool:
    return doc.text is not None and not doc.text.strip()


def _document_item(
    item_id: str,
    title: str,
    docs: list[Doc],
    doc_url: str,
    missing: str,
    *,
    local: bool,
    org_default: bool = True,
    details: list[str] | None = None,
) -> Item:
    if not docs:
        extra = [ORG_DEFAULT_NOTE] if local and org_default else []
        return Item(item_id, title, State.MISSING, missing, details=extra, docs=doc_url)
    doc = docs[0]
    shadowed = [f"Also present (not used by GitHub): {d.path}" for d in docs[1:]]
    if _empty(doc):
        return Item(
            item_id,
            title,
            State.FAILED,
            f"{doc.path} exists but is empty.",
            [_loc(doc)],
            shadowed,
            doc_url,
        )
    return Item(
        item_id,
        title,
        State.AVAILABLE,
        "Found.",
        [_loc(doc)],
        [*(details or []), *shadowed],
        doc_url,
    )


def _contributing(ev: Evidence) -> Item:
    return _document_item(
        "CONTRIBUTING",
        "Contributing guide",
        ev.contributing,
        DOC_CONTRIBUTING,
        "No CONTRIBUTING file was found in the repository root, docs/ or .github/.",
        local=ev.mode == "local",
    )


def _license(ev: Evidence) -> Item:
    title = "License information"
    details: list[str] = []
    if ev.license_id:
        if ev.license_id in ("NOASSERTION", "OTHER"):
            details.append("GitHub could not identify the license; read the file itself.")
        else:
            details.append(f"GitHub identifies the license as {ev.license_id} ({ev.license_name}).")
    if ev.licenses:
        return _document_item(
            "LICENSE", title, ev.licenses, DOC_LICENSE, "", local=False, details=details
        )
    if ev.license_id and ev.repository_url:
        return Item(
            "LICENSE",
            title,
            State.AVAILABLE,
            "GitHub detects a license file.",
            [Location("license", None, ev.repository_url)],
            details,
            DOC_LICENSE,
        )
    declared = _package_license(ev.package_json)
    if declared:
        return Item(
            "LICENSE",
            title,
            State.AVAILABLE,
            f"package.json declares the license {declared!r}; no license file was found.",
            [_loc(ev.package_json)] if ev.package_json else [],
            details,
            DOC_LICENSE,
        )
    return Item(
        "LICENSE",
        title,
        State.MISSING,
        "No LICENSE or COPYING file was found in the repository root.",
        docs=DOC_LICENSE,
    )


def _package_license(doc: Doc | None) -> str | None:
    data = _json(doc)
    value = data.get("license") if data else None
    return value if isinstance(value, str) and value.strip() else None


def _json(doc: Doc | None) -> dict[str, Any] | None:
    if doc is None or doc.text is None:
        return None
    try:
        data = json.loads(doc.text)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def extract_test_commands(doc: Doc) -> list[tuple[str, int]]:
    """Return (command, line) pairs for test commands in code blocks and inline code."""
    if doc.text is None:
        return []
    found: list[tuple[str, int]] = []
    fence: str | None = None
    for number, raw in enumerate(doc.text.splitlines(), start=1):
        if fence is not None:
            if raw.strip().startswith(fence):
                fence = None
                continue
            candidates = [raw]
        elif m := _FENCE_RE.match(raw):
            fence = m.group(1)
            continue
        else:
            candidates = _CODE_SPAN_RE.findall(raw)
        for candidate in candidates:
            command = " ".join(_PROMPT_RE.sub("", candidate).split())
            if command and TEST_COMMAND_RE.match(command):
                found.append((command, number))
    return found


def _make_targets(doc: Doc) -> set[str] | None:
    """Explicit targets of a Makefile, or None if it includes other files."""
    if doc.text is None:
        return None
    targets: set[str] = set()
    for line in doc.text.splitlines():
        if re.match(r"^-?s?include\s", line):
            return None
        if m := _MAKE_TARGET_RE.match(line):
            targets.update(m.group(1).split())
    return targets


def _validate(command: str, ev: Evidence) -> str | None:
    """Explain why a documented command cannot work as written, or return None."""
    if m := _SCRIPT_RE.match(command):
        script = m.group(2)
        data = _json(ev.package_json)
        if data is None or data.get("workspaces") is not None:
            return None
        scripts = data.get("scripts")
        if not isinstance(scripts, dict):
            scripts = {}
        if script not in scripts:
            return f"`{command}` runs the script `{script}`, but package.json does not define it."
        return None
    if (m := _MAKE_RE.match(command)) and ev.makefile is not None:
        targets = _make_targets(ev.makefile)
        if targets is not None and m.group(1) not in targets:
            return (
                f"`{command}` names the target `{m.group(1)}`, but {ev.makefile.path} "
                "does not define it."
            )
    return None


def _test_commands(ev: Evidence) -> Item:
    title = "Documented test commands"
    sources = [d for d in [*ev.contributing[:1], *ev.readmes[:1]] if d.text]
    if not sources:
        return Item(
            "TEST-COMMANDS",
            title,
            State.MISSING,
            "There is no readable CONTRIBUTING or README file to look for test commands in.",
            docs=DOC_CONTRIBUTING,
        )
    seen: dict[str, Location] = {}
    for doc in sources:
        for command, line in extract_test_commands(doc):
            seen.setdefault(command, _loc(doc, line))
    if not seen:
        return Item(
            "TEST-COMMANDS",
            title,
            State.MISSING,
            "No test command was found in code blocks or inline code in "
            + " or ".join(d.path for d in sources)
            + ".",
            docs=DOC_CONTRIBUTING,
        )
    problems = [p for c in seen if (p := _validate(c, ev))]
    shown = list(seen.items())[:MAX_COMMANDS]
    commands = ", ".join(f"`{c}`" for c, _ in shown)
    more = len(seen) - len(shown)
    details = [f"`{c}` ({loc.label()})" for c, loc in shown]
    if more > 0:
        details.append(f"... and {more} more")
    if problems:
        return Item(
            "TEST-COMMANDS",
            title,
            State.FAILED,
            "A documented test command refers to something the repository does not define.",
            [loc for _, loc in shown],
            [*problems, *details],
            DOC_CONTRIBUTING,
        )
    return Item(
        "TEST-COMMANDS",
        title,
        State.AVAILABLE,
        commands + (f" and {more} more" if more else ""),
        [loc for _, loc in shown],
        ["Commands are listed as documented; they were not run."],
        DOC_CONTRIBUTING,
    )


def _pr_template(ev: Evidence) -> Item:
    title = "Pull request template"
    templates = ev.pr_templates
    if not templates:
        details = [ORG_DEFAULT_NOTE] if ev.mode == "local" else []
        return Item(
            "PR-TEMPLATE",
            title,
            State.MISSING,
            "No pull request template was found.",
            details=details,
            docs=DOC_PR_TEMPLATE,
        )
    empty = [t for t in templates if _empty(t)]
    if empty:
        return Item(
            "PR-TEMPLATE",
            title,
            State.FAILED,
            ", ".join(t.path for t in empty) + " exists but is empty.",
            [_loc(t) for t in templates],
            docs=DOC_PR_TEMPLATE,
        )
    return Item(
        "PR-TEMPLATE",
        title,
        State.AVAILABLE,
        "Found.",
        [_loc(t) for t in templates],
        docs=DOC_PR_TEMPLATE,
    )


def _code_of_conduct(ev: Evidence) -> Item:
    details = []
    if ev.code_of_conduct_name:
        details.append(f"GitHub identifies it as: {ev.code_of_conduct_name}.")
    return _document_item(
        "CODE-OF-CONDUCT",
        "Code of conduct",
        ev.codes_of_conduct,
        DOC_CODE_OF_CONDUCT,
        "No code of conduct was found in the repository root, docs/ or .github/.",
        local=ev.mode == "local",
        details=details,
    )


def _security(ev: Evidence) -> Item:
    if ev.mode == "github" and ev.security_enabled is None and not ev.security:
        return Item(
            "SECURITY",
            "Security policy",
            State.UNKNOWN,
            "GitHub did not say whether a security policy exists.",
            docs=DOC_SECURITY,
        )
    return _document_item(
        "SECURITY",
        "Security policy",
        ev.security,
        DOC_SECURITY,
        "No SECURITY file was found in the repository root, docs/ or .github/.",
        local=ev.mode == "local",
    )


def _first_value(text: str) -> str | None:
    for line in text.splitlines():
        value = line.split("#", 1)[0].strip()
        if value:
            return value
    return None


def _prerequisite_values(doc: Doc) -> tuple[list[str], bool]:
    """Declared prerequisite values in a file, and whether a value-only file is empty."""
    name = doc.path
    text = doc.text or ""
    if name in (".nvmrc", ".node-version", ".python-version", "rust-toolchain"):
        value = _first_value(text)
        label = {
            ".nvmrc": "Node.js",
            ".node-version": "Node.js",
            ".python-version": "Python",
            "rust-toolchain": "Rust toolchain",
        }[name]
        return ([f"{label} `{value}` ({name})"] if value else []), value is None
    if name == ".tool-versions":
        values = [
            f"`{v}` (.tool-versions)" for line in text.splitlines() if (v := _first_value(line))
        ]
        return values, not values
    if name == "rust-toolchain.toml":
        m = _RUST_CHANNEL_RE.search(text)
        return ([f"Rust toolchain `{m.group(1)}` ({name})"] if m else []), False
    if name == "go.mod":
        labels = {"go": "Go", "toolchain": "Go toolchain"}
        return [f"{labels[k]} `{v}` (go.mod)" for k, v in _GO_RE.findall(text)], False
    if name == "package.json":
        data = _json(doc) or {}
        out = []
        engines = data.get("engines")
        if isinstance(engines, dict):
            out += [
                f"engines.{k} `{v}` (package.json)"
                for k, v in sorted(engines.items())
                if isinstance(v, str)
            ]
        if isinstance(data.get("packageManager"), str):
            out.append(f"packageManager `{data['packageManager']}` (package.json)")
        return out, False
    if name == "pyproject.toml":
        m = _REQUIRES_PYTHON_RE.search(text)
        return ([f"requires-python `{m.group(1)}` (pyproject.toml)"] if m else []), False
    if name in (".devcontainer/devcontainer.json", ".devcontainer.json"):
        return [f"Dev container configuration ({name})"], False
    if name == ".github/dco.yml":
        return ["DCO app configuration (.github/dco.yml)"], False
    return [], False


def _prerequisites(ev: Evidence) -> Item:
    title = "Machine-readable prerequisites"
    values: list[str] = []
    locations: list[Location] = []
    empty: list[str] = []
    unreadable: list[str] = []
    for doc in ev.prerequisites:
        if doc.text is None:
            unreadable.append(doc.path)
            continue
        found, is_empty = _prerequisite_values(doc)
        if is_empty:
            empty.append(doc.path)
            locations.append(_loc(doc))
        if found:
            values += found
            locations.append(_loc(doc))
    details = [*values, *(f"{p} could not be read as text." for p in unreadable)]
    if empty:
        return Item(
            "PREREQUISITES",
            title,
            State.FAILED,
            ", ".join(empty) + " exists but declares no value.",
            locations,
            details,
            DOC_DEV_CONTAINER,
        )
    if values:
        return Item(
            "PREREQUISITES",
            title,
            State.AVAILABLE,
            f"{len(values)} declared value(s).",
            locations,
            details,
            DOC_DEV_CONTAINER,
        )
    if unreadable:
        return Item(
            "PREREQUISITES",
            title,
            State.UNKNOWN,
            "Some prerequisite files could not be read.",
            details=details,
            docs=DOC_DEV_CONTAINER,
        )
    return Item(
        "PREREQUISITES",
        title,
        State.MISSING,
        "No runtime versions, dev container or sign-off configuration are declared in a "
        "machine-readable file.",
        docs=DOC_DEV_CONTAINER,
    )


def _unreadable(item: Item, docs: list[Doc]) -> Item:
    """Turn an item into UNKNOWN when its primary file exists but is not readable text."""
    if item.state is State.AVAILABLE and docs and docs[0].text is None and docs[0].url is None:
        return Item(
            item.id,
            item.title,
            State.UNKNOWN,
            f"{docs[0].path} exists but could not be read as UTF-8 text.",
            item.locations,
            item.details,
            item.docs,
        )
    return item


def evaluate(ev: Evidence) -> ReadinessReport:
    items = [
        _unreadable(_contributing(ev), ev.contributing),
        _unreadable(_license(ev), ev.licenses),
        _test_commands(ev),
        _pr_template(ev),
        _unreadable(_code_of_conduct(ev), ev.codes_of_conduct),
        _unreadable(_security(ev), ev.security),
        _prerequisites(ev),
    ]
    return ReadinessReport(ev, items)


# --------------------------------------------------------------------------- rendering

MAX_LOCATIONS_SHOWN = 10


def _source_line(ev: Evidence) -> str:
    if ev.mode == "github":
        remaining = (
            f", {ev.rate_limit_remaining} remaining" if ev.rate_limit_remaining is not None else ""
        )
        archived = "; the repository is archived" if ev.archived else ""
        return f"GitHub repository, {ev.api_requests} API request{remaining}{archived}"
    return "local checkout; GitHub was not contacted"


def render_readiness_json(report: ReadinessReport) -> str:
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n"


def render_readiness_text(report: ReadinessReport) -> str:
    from contribution_doctor.render import _clean

    ev = report.evidence
    pad = " " * 14
    out = [
        "Contribution readiness (read-only)",
        f"{'Repository' if ev.mode == 'github' else 'Directory'}: {_clean(ev.target)}  "
        f"({_source_line(ev)})",
        "",
    ]
    for item in report.items:
        out.append(f"{('[' + item.state.value.upper() + ']').ljust(13)} {item.title}")
        out.append(pad + _clean(item.summary))
        for loc in item.locations[:MAX_LOCATIONS_SHOWN]:
            out.append(pad + _clean(loc.label()) + (f"  {_clean(loc.url)}" if loc.url else ""))
        out += [pad + _clean(d) for d in item.details]
        if item.state in (State.MISSING, State.FAILED) and item.docs:
            out.append(f"{pad}How to add it: {item.docs}")
        out.append("")
    counts = report.counts()
    out.append("Summary  " + "  ".join(f"{s.value} {counts[s.value]}" for s in State))
    out.append("")
    out.append("Note: " + NOTE)
    return "\n".join(out) + "\n"


def render_readiness_markdown(report: ReadinessReport) -> str:
    from contribution_doctor.render import _md_code, _md_inline, _md_link, md_escape

    ev = report.evidence
    out = [
        f"## Contribution readiness: {_md_code(ev.target)}",
        "",
        f"Read-only check ({md_escape(_source_line(ev))}). Each item is *available*, *missing* "
        "(not found; ask the maintainers), *failed* (present but not usable) or *unknown* "
        "(could not be checked).",
        "",
    ]
    for item in report.items:
        mark = "x" if item.state is State.AVAILABLE else " "
        state = item.state.value if item.state is State.AVAILABLE else f"**{item.state.value}**"
        out.append(f"- [{mark}] **{md_escape(item.title)}** ({state}): {_md_inline(item.summary)}")
        for loc in item.locations[:MAX_LOCATIONS_SHOWN]:
            link = f" {_md_link(loc.url)}" if loc.url else ""
            out.append(f"  - {_md_code(loc.label())}{link}")
        out += [f"  - {_md_inline(d)}" for d in item.details]
        if item.state in (State.MISSING, State.FAILED) and item.docs:
            out.append(f"  - How to add it: {_md_link(item.docs)}")
    counts = report.counts()
    out += [
        "",
        "**Summary:** " + ", ".join(f"{counts[s.value]} {s.value}" for s in State) + ".",
        "",
        f"> {md_escape(NOTE)}",
    ]
    return "\n".join(out) + "\n"
