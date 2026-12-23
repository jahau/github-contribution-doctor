"""The shareable report: nothing identifying from a scan may reach it."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
from typing import Any

import pytest

from contribution_doctor.catalog import RULES
from contribution_doctor.cli import main
from contribution_doctor.models import Confidence, Finding, Report, Status
from contribution_doctor.share import (
    REMEDIATION,
    build_share_report,
    render_share_json,
    render_share_markdown,
)

from conftest import FakeGh, RepoBuilder, load_fixture, run_scan, tree_digest

TOKEN = "ghp_" + "a1B2" * 9
EXAMPLE = Path(__file__).resolve().parent.parent / "docs" / "examples" / "share-report.md"
SECRETS = (
    TOKEN,
    "zelda",
    "Quillfeather",
    "secretcorp",
    "hush-project",
    "falcon-launch",
    "DESKTOP-ZQ9",
    "octo-dev",
    "alexdev",
    "acme",
    "trunk",
    "widgets",
)


@pytest.fixture
def sensitive(repo: RepoBuilder) -> RepoBuilder:
    me = ("Zelda Quillfeather", "zelda@secretcorp.example")
    repo.config("user.name", me[0]).config("user.email", me[1])
    repo.commit(author=me)
    repo.commit(author=(f"Zelda {TOKEN}", "zelda@DESKTOP-ZQ9"))
    repo.add_github_remote("secretcorp/hush-project")
    repo.git("remote", "add", "backup", f"https://{TOKEN}@git.secretcorp.example/hush-project.git")
    repo.git("switch", "-q", "-c", "falcon-launch")
    repo.commit(author=me)
    return repo


def assert_clean(text: str, repo: RepoBuilder) -> None:
    lowered = text.lower()
    for secret in (*SECRETS, str(repo.path), repo.path.parent.name):
        assert secret.lower() not in lowered, secret
    for sha in repo.git("rev-list", "--all").split():
        assert sha[:7] not in lowered
    for example in ("user@DESKTOP-ABC", "user@host.local"):  # fixed text in the rule catalogue
        text = text.replace(example, "")
    assert "@" not in text


@pytest.mark.parametrize("online", [False, True])
def test_no_sensitive_values(sensitive: RepoBuilder, online: bool) -> None:
    gh = FakeGh(sensitive.path, load_fixture("gh_context_private_org.json")) if online else None
    report = run_scan(sensitive.path, gh, user="octo-dev")
    raw = json.dumps(report.to_dict())
    assert "hush-project" in raw  # the fixture really is sensitive
    assert "falcon-launch" in raw
    data = build_share_report(report)
    assert data["scan"]["mode"] == ("online" if online else "offline")
    assert_clean(render_share_json(data), sensitive)
    assert_clean(render_share_markdown(data), sensitive)


def test_free_text_and_unknown_values_are_never_copied() -> None:
    leak = "LEAK"
    finding = Finding(
        "REPO-FORK",
        Status.WARN,
        leak,
        Confidence.HIGH,
        evidence=[leak],
        remediation=[leak],
        title=leak,
        category=leak,
        explanation=leak,
        docs=[leak],
    )
    unknown = Finding(leak, Status.FAIL, leak, Confidence.HIGH)
    report = Report(
        "1.0",
        leak,
        {"name": leak, "github": leak, leak: leak},
        {"login": leak},
        {"mode": leak, leak: leak},
        [finding, unknown],
    )
    data = build_share_report(report)
    assert leak not in render_share_json(data)
    assert leak not in render_share_markdown(data)
    assert data["scan"]["mode"] == "unknown"
    assert data["summary"]["counts"]["FAIL"] == 0


def test_every_rule_has_general_advice() -> None:
    assert set(REMEDIATION) == set(RULES)
    assert all(REMEDIATION.values())


@pytest.mark.parametrize(
    "context",
    [
        {},
        {"data": None},
        {"data": {"viewer": None, "repository": None}},
        {"data": {"viewer": {"login": "alexdev"}}, "errors": [{"path": ["repository"]}, "x"]},
    ],
)
def test_incomplete_github_responses(sensitive: RepoBuilder, context: dict[str, Any]) -> None:
    data = build_share_report(run_scan(sensitive.path, FakeGh(sensitive.path, context)))
    assert data["summary"]["counts"]["UNKNOWN"] > 0
    assert_clean(render_share_json(data), sensitive)


def test_findings_are_explained(sensitive: RepoBuilder) -> None:
    data = build_share_report(run_scan(sensitive.path))
    by_id = {f["id"]: f for f in data["findings"]}
    bad = by_id["COMMIT-EMAIL-UNLINKABLE"]
    assert bad["status"] == "FAIL"
    assert bad["explanation"]
    assert bad["remediation"]
    assert bad["docs"]
    assert by_id["REPO-SHALLOW"]["explanation"] == ""


def test_preview_writes_nothing(sensitive: RepoBuilder, capsys: pytest.CaptureFixture[str]) -> None:
    before = (tree_digest(sensitive.path), sorted(sensitive.path.iterdir()))
    assert main(["share", str(sensitive.path), "--offline", "--format", "json"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["kind"] == "contribution-share-report"
    assert "Preview only" in captured.err
    assert (tree_digest(sensitive.path), sorted(sensitive.path.iterdir())) == before


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.mark.parametrize(
    ("stdin", "extra", "code", "written"),
    [
        (Terminal("y\n"), [], 0, True),
        (Terminal("\n"), [], 1, False),
        (Terminal("n\n"), [], 1, False),
        (io.StringIO("y\n"), [], 1, False),  # not a terminal: needs --yes
        (io.StringIO(""), ["--yes"], 0, True),
    ],
)
def test_export_needs_confirmation(
    sensitive: RepoBuilder,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    stdin: io.StringIO,
    extra: list[str],
    code: int,
    written: bool,
) -> None:
    monkeypatch.setattr("sys.stdin", stdin)
    out = tmp_path / "report.md"
    args = ["share", str(sensitive.path), "--offline", "--output", str(out), *extra]
    assert main(args) == code
    assert out.exists() is written
    if written:  # the file is exactly what was previewed
        assert out.read_bytes().decode("utf-8") == capsys.readouterr().out


def test_export_never_overwrites_or_touches_git(sensitive: RepoBuilder, tmp_path: Path) -> None:
    existing = tmp_path / "report.md"
    existing.write_text("mine", encoding="utf-8")
    base = ["share", str(sensitive.path), "--offline", "--yes", "--output"]
    assert main([*base, str(existing)]) == 2
    assert existing.read_text(encoding="utf-8") == "mine"
    before = tree_digest(sensitive.path)
    assert main([*base, str(sensitive.path / ".git" / "report.md")]) == 3
    assert tree_digest(sensitive.path) == before
    assert main([*base, str(tmp_path / "missing" / "report.md")]) == 3


def test_usage_and_environment_errors(tmp_path: Path) -> None:
    assert main(["share", str(tmp_path), "--yes"]) == 2
    assert main(["share", str(tmp_path), "--offline"]) == 3


def test_documented_example_is_current(sensitive: RepoBuilder) -> None:
    data = build_share_report(run_scan(sensitive.path))
    data["tool"]["version"] = "0.0.0-test"
    text = render_share_markdown(data)
    if os.environ.get("UPDATE_SNAPSHOTS"):
        EXAMPLE.parent.mkdir(parents=True, exist_ok=True)
        EXAMPLE.write_text(text, encoding="utf-8", newline="\n")
    assert text == EXAMPLE.read_text(encoding="utf-8")
