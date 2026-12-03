"""`contribution-doctor readiness`: local fixtures, mocked GitHub API, rendering and CLI.

The Markdown snapshots live in tests/snapshots/. Regenerate them after an intentional
change with:

    UPDATE_SNAPSHOTS=1 pytest tests/test_readiness.py
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
from pathlib import Path
from typing import Any

import pytest

from contribution_doctor import cli
from contribution_doctor.github import GhClient, GitHubError
from contribution_doctor.readiness import (
    PREREQUISITE_FILES,
    Doc,
    State,
    collect_github,
    collect_local,
    evaluate,
    extract_test_commands,
    render_readiness_json,
    render_readiness_markdown,
    render_readiness_text,
    valid_slug,
)

from conftest import tree_digest

SNAPSHOTS = Path(__file__).parent / "snapshots"

COMPLETE = {
    ".github/CONTRIBUTING.md": "# Contributing\n\nRun the tests:\n\n```console\n$ npm test\n```\n",
    "README.md": "# Widgets\n\nUse `npm run lint` for style checks.\n",
    "LICENSE": "MIT License\n\nCopyright (c) 2026 Example\n",
    "package.json": json.dumps(
        {
            "name": "widgets",
            "license": "MIT",
            "scripts": {"test": "vitest run", "lint": "eslint ."},
            "engines": {"node": ">=20"},
            "packageManager": "pnpm@9.0.0",
        },
        indent=2,
    ),
    ".nvmrc": "20\n",
    ".github/pull_request_template.md": "## What does this change?\n",
    "CODE_OF_CONDUCT.md": "# Code of conduct\n\nBe kind.\n",
    "SECURITY.md": "# Security\n\nReport issues privately.\n",
}


def make_tree(root: Path, files: dict[str, str | bytes]) -> Path:
    for rel, content in files.items():
        path = root.joinpath(*rel.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8", newline="\n")
    return root


def items(root: Path) -> dict[str, Any]:
    return {i.id: i for i in evaluate(collect_local(root)).items}


def states(root: Path) -> dict[str, str]:
    return {k: v.state.value for k, v in items(root).items()}


def check_snapshot(name: str, actual: str) -> None:
    path = SNAPSHOTS / name
    if os.environ.get("UPDATE_SNAPSHOTS"):
        path.write_text(actual, encoding="utf-8", newline="\n")
    assert path.exists(), f"missing snapshot {name}; run with UPDATE_SNAPSHOTS=1"
    assert actual == path.read_text(encoding="utf-8"), f"output differs from snapshot {name}"


# ------------------------------------------------------------------ local checkouts


def test_complete_local_checkout(tmp_path: Path) -> None:
    root = make_tree(tmp_path / "widgets", COMPLETE)
    found = items(root)
    assert {k: v.state for k, v in found.items()} == {
        "CONTRIBUTING": State.AVAILABLE,
        "LICENSE": State.AVAILABLE,
        "TEST-COMMANDS": State.AVAILABLE,
        "PR-TEMPLATE": State.AVAILABLE,
        "CODE-OF-CONDUCT": State.AVAILABLE,
        "SECURITY": State.AVAILABLE,
        "PREREQUISITES": State.AVAILABLE,
    }
    assert found["CONTRIBUTING"].locations[0].path == ".github/CONTRIBUTING.md"
    assert found["TEST-COMMANDS"].summary == "`npm test`"
    assert found["TEST-COMMANDS"].locations[0].label() == ".github/CONTRIBUTING.md:6"
    assert found["PREREQUISITES"].details == [
        "Node.js `20` (.nvmrc)",
        "engines.node `>=20` (package.json)",
        "packageManager `pnpm@9.0.0` (package.json)",
    ]


def test_empty_directory_reports_missing_information(tmp_path: Path) -> None:
    found = items(tmp_path)
    assert {i.state for i in found.values()} == {State.MISSING}
    assert any("organization-wide default" in d for d in found["SECURITY"].details)
    assert found["LICENSE"].docs.startswith("https://docs.github.com/")


def test_empty_files_are_failed_requirements(tmp_path: Path) -> None:
    root = make_tree(
        tmp_path,
        {
            "CONTRIBUTING.md": "\n  \n",
            "LICENSE": "",
            ".github/PULL_REQUEST_TEMPLATE/feature.md": "",
            ".github/PULL_REQUEST_TEMPLATE/bugfix.md": "Describe the fix.\n",
            ".nvmrc": "# only a comment\n",
            "SECURITY.md": "Report privately.\n",
        },
    )
    found = items(root)
    assert found["CONTRIBUTING"].state is State.FAILED
    assert found["CONTRIBUTING"].summary == "CONTRIBUTING.md exists but is empty."
    assert found["LICENSE"].state is State.FAILED
    assert found["PR-TEMPLATE"].state is State.FAILED
    assert found["PR-TEMPLATE"].summary == (
        ".github/PULL_REQUEST_TEMPLATE/feature.md exists but is empty."
    )
    assert found["PREREQUISITES"].state is State.FAILED
    assert found["SECURITY"].state is State.AVAILABLE
    # Missing information and failed requirements stay distinct.
    assert found["CODE-OF-CONDUCT"].state is State.MISSING


def test_github_precedence_and_case_insensitive_names(tmp_path: Path) -> None:
    root = make_tree(
        tmp_path,
        {
            "contributing.md": "Root guide with `pytest`.\n",
            ".github/Contributing.md": "Preferred guide with `tox -e py`.\n",
            "docs/Security.md": "Report privately.\n",
            "code-of-conduct.md": "Be kind.\n",
        },
    )
    found = items(root)
    assert found["CONTRIBUTING"].locations[0].path == ".github/Contributing.md"
    assert found["CONTRIBUTING"].details == ["Also present (not used by GitHub): contributing.md"]
    assert found["SECURITY"].locations[0].path == "docs/Security.md"
    assert found["CODE-OF-CONDUCT"].state is State.AVAILABLE
    assert found["TEST-COMMANDS"].summary == "`tox -e py`"


def test_license_from_package_metadata_only(tmp_path: Path) -> None:
    root = make_tree(tmp_path, {"package.json": '{"license": "Apache-2.0"}'})
    lic = items(root)["LICENSE"]
    assert lic.state is State.AVAILABLE
    assert "'Apache-2.0'" in lic.summary
    assert "no license file" in lic.summary


def test_non_utf8_file_is_unknown(tmp_path: Path) -> None:
    root = make_tree(tmp_path, {"CONTRIBUTING.md": b"Caf\xe9 rules\n"})
    assert items(root)["CONTRIBUTING"].state is State.UNKNOWN


def test_oversized_file_is_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from contribution_doctor import readiness

    monkeypatch.setattr(readiness, "MAX_FILE_BYTES", 8)
    root = make_tree(tmp_path, {"CONTRIBUTING.md": "Long enough to be skipped.\n"})
    assert items(root)["CONTRIBUTING"].state is State.UNKNOWN


def test_links_are_not_followed(tmp_path: Path) -> None:
    outside = make_tree(tmp_path / "outside", {"CONTRIBUTING.md": "Secret guide.\n"})
    root = tmp_path / "repo"
    root.mkdir()
    try:
        (root / "CONTRIBUTING.md").symlink_to(outside / "CONTRIBUTING.md")
        (root / ".github").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available")
    assert items(root)["CONTRIBUTING"].state is State.MISSING


# ------------------------------------------------------------------ test commands


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "```sh\n$ python -m pytest -q\n> go test ./...\nnpm install\n```\n",
            ["python -m pytest -q", "go test ./..."],
        ),
        ("Run `cargo test` and then `cargo build`.\n", ["cargo test"]),
        ("```\nPS C:\\src> dotnet test\n```\n", ["dotnet test"]),
        ("Install `pytest-cov` and `pytest-xdist`.\n", []),
        ("Our test suite uses pytest.\n", []),
        ("```yaml\nrun: make check\n```\n", []),
        ("`./gradlew clean test`, `mvn -B verify`\n", ["./gradlew clean test", "mvn -B verify"]),
        ("~~~\nnpm run test:unit -- --watch\n~~~\n", ["npm run test:unit -- --watch"]),
    ],
)
def test_extract_test_commands(text: str, expected: list[str]) -> None:
    assert [c for c, _ in extract_test_commands(Doc("CONTRIBUTING.md", text))] == expected


def test_documented_npm_script_must_exist(tmp_path: Path) -> None:
    root = make_tree(
        tmp_path,
        {
            "CONTRIBUTING.md": "```\nnpm run test:unit\nnpm test\n```\n",
            "package.json": '{"scripts": {"test": "vitest"}}',
        },
    )
    item = items(root)["TEST-COMMANDS"]
    assert item.state is State.FAILED
    assert item.details[0] == (
        "`npm run test:unit` runs the script `test:unit`, but package.json does not define it."
    )


def test_scripts_in_workspaces_are_not_validated(tmp_path: Path) -> None:
    root = make_tree(
        tmp_path,
        {
            "CONTRIBUTING.md": "Run `pnpm test:unit`.\n",
            "package.json": '{"workspaces": ["packages/*"], "scripts": {}}',
        },
    )
    assert items(root)["TEST-COMMANDS"].state is State.AVAILABLE


def test_documented_make_target_must_exist(tmp_path: Path) -> None:
    files = {"CONTRIBUTING.md": "Run `make test`.\n", "Makefile": "build:\n\tgo build\n"}
    assert items(make_tree(tmp_path / "a", files))["TEST-COMMANDS"].state is State.FAILED
    files["Makefile"] = "build test: deps\n\tgo test\n"
    assert items(make_tree(tmp_path / "b", files))["TEST-COMMANDS"].state is State.AVAILABLE
    files["Makefile"] = "include common.mk\nbuild:\n"
    assert items(make_tree(tmp_path / "c", files))["TEST-COMMANDS"].state is State.AVAILABLE


def test_test_commands_missing_when_none_documented(tmp_path: Path) -> None:
    root = make_tree(tmp_path, {"README.md": "# Project\n\nNo commands here.\n"})
    item = items(root)["TEST-COMMANDS"]
    assert item.state is State.MISSING
    assert item.summary == "No test command was found in code blocks or inline code in README.md."


def test_prerequisite_files(tmp_path: Path) -> None:
    root = make_tree(
        tmp_path,
        {
            ".tool-versions": "nodejs 20.11.0\npython 3.12.1 # pinned\n",
            "go.mod": "module example.com/x\n\ngo 1.22\n",
            "rust-toolchain.toml": '[toolchain]\nchannel = "1.79"\n',
            "pyproject.toml": '[project]\nrequires-python = ">=3.11"\n',
            ".devcontainer/devcontainer.json": "{ // comments are fine\n}\n",
            ".github/dco.yml": "require:\n  members: false\n",
        },
    )
    assert items(root)["PREREQUISITES"].details == [
        "`nodejs 20.11.0` (.tool-versions)",
        "`python 3.12.1` (.tool-versions)",
        "Rust toolchain `1.79` (rust-toolchain.toml)",
        "Go `1.22` (go.mod)",
        "requires-python `>=3.11` (pyproject.toml)",
        "Dev container configuration (.devcontainer/devcontainer.json)",
        "DCO app configuration (.github/dco.yml)",
    ]


# ------------------------------------------------------------------ safety


def test_local_mode_is_read_only_and_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from conftest import ExplodingGh

    root = make_tree(tmp_path / "widgets", COMPLETE)
    before = tree_digest(root)

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("local readiness must not start processes or use the network")

    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(cli, "GhClient", lambda **_: ExplodingGh())
    assert cli.main(["readiness", str(root)]) == 0
    assert tree_digest(root) == before
    out = capsys.readouterr().out
    assert "GitHub was not contacted" in out
    assert str(tmp_path) not in out


def test_markdown_escapes_repository_content(tmp_path: Path) -> None:
    root = make_tree(
        tmp_path / "x",
        {
            "CONTRIBUTING.md": "Run `pytest <img src=x onerror=alert(1)>` and `pytest @team`.\n",
            ".github/PULL_REQUEST_TEMPLATE/![img](x).md": "Template\n",
        },
    )
    md = render_readiness_markdown(evaluate(collect_local(root)))
    assert "<img" not in md.replace("`pytest <img src=x onerror=alert(1)>`", "")
    assert "`pytest <img src=x onerror=alert(1)>`" in md
    assert "![img](x)" not in md.replace("`.github/PULL_REQUEST_TEMPLATE/![img](x).md`", "")


# ------------------------------------------------------------------ mocked GitHub API


class FakeRunner:
    """Stands in for subprocess.run inside GhClient, so gh error handling is exercised."""

    def __init__(self, returncode: int = 0, stdout: Any = None, stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.calls: list[tuple[list[str], bytes]] = []

    def __call__(self, cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        self.calls.append((cmd, kwargs.get("input") or b""))
        out = self.stdout if isinstance(self.stdout, str) else json.dumps(self.stdout or {})
        return subprocess.CompletedProcess(
            cmd, self.returncode, out.encode("utf-8"), self.stderr.encode("utf-8")
        )


def blob(text: str) -> dict[str, Any]:
    return {"isBinary": False, "isTruncated": False, "text": text}


def github_response(**overrides: Any) -> dict[str, Any]:
    repo: dict[str, Any] = {
        "nameWithOwner": "acme/widgets",
        "url": "https://github.com/acme/widgets",
        "isArchived": False,
        "contributingGuidelines": {
            "body": "# Contributing\n\n```\npnpm test\n```\n",
            "resourcePath": "/acme/widgets/blob/main/.github/CONTRIBUTING.md",
            "url": "https://github.com/acme/widgets/blob/main/.github/CONTRIBUTING.md",
        },
        "codeOfConduct": {
            "name": "Contributor Covenant",
            "url": "https://github.com/acme/.github/blob/main/CODE_OF_CONDUCT.md",
            "body": "Be kind.",
        },
        "licenseInfo": {"spdxId": "MIT", "name": "MIT License"},
        "isSecurityPolicyEnabled": True,
        "securityPolicyUrl": "https://github.com/acme/widgets/security/policy",
        "pullRequestTemplates": [{"filename": "PULL_REQUEST_TEMPLATE.md", "body": "Describe it."}],
        "readme_md": blob("# Widgets\n"),
        "license_plain": blob("MIT License\n"),
        "package_json": blob('{"scripts": {"test": "vitest"}, "engines": {"node": ">=20"}}'),
    }
    for i, path in enumerate(PREREQUISITE_FILES):
        repo[f"pre_{i}"] = repo["package_json"] if path == "package.json" else None
    repo.update(overrides)
    return {"data": {"rateLimit": {"remaining": 4321}, "repository": repo}}


def remote(runner: FakeRunner, slug: str = "acme/widgets") -> Any:
    return evaluate(collect_github(GhClient(executable="gh", runner=runner), slug))


def test_github_repository_with_one_request() -> None:
    runner = FakeRunner(stdout=github_response())
    report = remote(runner)
    found = {i.id: i for i in report.items}
    assert {k: v.state for k, v in found.items()} == {
        "CONTRIBUTING": State.AVAILABLE,
        "LICENSE": State.AVAILABLE,
        "TEST-COMMANDS": State.AVAILABLE,
        "PR-TEMPLATE": State.AVAILABLE,
        "CODE-OF-CONDUCT": State.AVAILABLE,
        "SECURITY": State.AVAILABLE,
        "PREREQUISITES": State.AVAILABLE,
    }
    assert found["CODE-OF-CONDUCT"].locations[0].path == "code of conduct (organization default)"
    assert found["SECURITY"].locations[0].url == "https://github.com/acme/widgets/security/policy"
    assert found["LICENSE"].details == ["GitHub identifies the license as MIT (MIT License)."]
    assert len(runner.calls) == 1
    cmd, payload = runner.calls[0]
    assert cmd[:4] == ["gh", "api", "--hostname", "github.com"]
    assert cmd[4] == "graphql"
    query = json.loads(payload)
    assert query["variables"] == {"owner": "acme", "name": "widgets"}
    assert "mutation" not in query["query"]
    data = report.to_dict()
    assert data["api"] == {"requests": 1, "rate_limit_remaining": 4321}
    assert data["target"]["repository"] == "acme/widgets"


def test_github_missing_files_and_unidentified_license() -> None:
    runner = FakeRunner(
        stdout=github_response(
            contributingGuidelines=None,
            codeOfConduct=None,
            isSecurityPolicyEnabled=False,
            securityPolicyUrl=None,
            pullRequestTemplates=[],
            licenseInfo={"spdxId": "NOASSERTION", "name": "Other"},
            package_json=None,
            **{f"pre_{i}": None for i in range(len(PREREQUISITE_FILES))},
        )
    )
    found = {i.id: i for i in remote(runner).items}
    assert found["CONTRIBUTING"].state is State.MISSING
    assert found["CODE-OF-CONDUCT"].state is State.MISSING
    assert found["SECURITY"].state is State.MISSING
    assert found["PR-TEMPLATE"].state is State.MISSING
    assert found["PREREQUISITES"].state is State.MISSING
    assert found["TEST-COMMANDS"].state is State.MISSING
    assert found["LICENSE"].state is State.AVAILABLE
    assert "could not identify the license" in found["LICENSE"].details[0]
    # Organization defaults are already resolved by GitHub, so no hint is added remotely.
    assert found["CONTRIBUTING"].details == []


def test_github_rate_limit(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = FakeRunner(
        1,
        {"errors": [{"type": "RATE_LIMITED", "message": "API rate limit exceeded for user ID 1."}]},
        "gh: API rate limit exceeded for user ID 1.\n",
    )
    with pytest.raises(GitHubError) as exc:
        remote(runner)
    assert exc.value.kind == "rate_limited"
    monkeypatch.setattr(cli, "GhClient", lambda **_: GhClient(executable="gh", runner=runner))
    assert cli.main(["readiness", "--github-repo", "acme/widgets"]) == cli.EXIT_ENV
    err = capsys.readouterr().err
    assert "rate limit is exhausted" in err
    assert "nothing was retried" in err
    assert len(runner.calls) == 2  # one attempt per run, no retries


def test_github_inaccessible_repository(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    body = {
        "data": {"rateLimit": {"remaining": 4908}, "repository": None},
        "errors": [
            {
                "type": "NOT_FOUND",
                "path": ["repository"],
                "message": "Could not resolve to a Repository with the name 'acme/secret'.",
            }
        ],
    }
    runner = FakeRunner(
        1, body, "gh: Could not resolve to a Repository with the name 'acme/secret'.\n"
    )
    monkeypatch.setattr(cli, "GhClient", lambda **_: GhClient(executable="gh", runner=runner))
    assert cli.main(["readiness", "--github-repo", "acme/secret"]) == cli.EXIT_ENV
    assert "not found or is not accessible" in capsys.readouterr().err


def _without_gh() -> GhClient:
    client = GhClient(executable="gh")
    client.executable = None  # as if `gh` were not on PATH
    return client


@pytest.mark.parametrize(
    ("client", "message"),
    [
        (_without_gh(), "GitHub CLI (gh) is needed"),
        (
            GhClient(
                executable="gh",
                runner=FakeRunner(
                    4, "", "To get started with GitHub CLI, please run:  gh auth login\n"
                ),
            ),
            "gh is not logged in",
        ),
    ],
)
def test_github_unavailable(
    client: GhClient,
    message: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli, "GhClient", lambda **_: client)
    assert cli.main(["readiness", "--github-repo", "acme/widgets"]) == cli.EXIT_ENV
    assert message in capsys.readouterr().err


def test_tokens_in_gh_errors_are_never_printed(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2"
    runner = FakeRunner(1, "", f"error: request failed for token {token}\n")
    monkeypatch.setattr(cli, "GhClient", lambda **_: GhClient(executable="gh", runner=runner))
    assert cli.main(["readiness", "--github-repo", "acme/widgets"]) == cli.EXIT_ENV
    captured = capsys.readouterr()
    assert token not in captured.err
    assert token not in captured.out
    assert token not in runner.calls[0][1].decode("utf-8")


# ------------------------------------------------------------------ output and CLI


def test_markdown_snapshot_local(tmp_path: Path) -> None:
    root = make_tree(tmp_path / "widgets", {**COMPLETE, "SECURITY.md": ""})
    (root / "CODE_OF_CONDUCT.md").unlink()
    check_snapshot("readiness_local.md", render_readiness_markdown(evaluate(collect_local(root))))


def test_markdown_snapshot_github() -> None:
    report = remote(FakeRunner(stdout=github_response(pullRequestTemplates=[])))
    check_snapshot("readiness_github.md", render_readiness_markdown(report))


def test_outputs_are_deterministic(tmp_path: Path) -> None:
    one = make_tree(tmp_path / "a" / "widgets", COMPLETE)
    two = make_tree(tmp_path / "b" / "c" / "widgets", COMPLETE)
    for render in (render_readiness_json, render_readiness_markdown, render_readiness_text):
        assert render(evaluate(collect_local(one))) == render(evaluate(collect_local(two)))
    data = json.loads(render_readiness_json(evaluate(collect_local(one))))
    assert data["schema_version"] == 1
    assert data["kind"] == "contribution-readiness"
    assert data["target"] == {
        "mode": "local",
        "repository": None,
        "directory": "widgets",
        "archived": None,
    }
    assert "api" not in data
    assert data["summary"] == {"available": 7, "missing": 0, "failed": 0, "unknown": 0}


def test_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    complete = make_tree(tmp_path / "complete", COMPLETE)
    assert cli.main(["readiness", str(complete)]) == cli.EXIT_OK
    assert cli.main(["readiness", str(tmp_path / "empty-dir-does-not-exist")]) == cli.EXIT_ENV
    empty = tmp_path / "empty"
    empty.mkdir()
    assert cli.main(["readiness", str(empty)]) == cli.EXIT_OK  # missing is not failed
    assert cli.main(["readiness", str(empty), "--strict"]) == cli.EXIT_FINDINGS
    broken = make_tree(tmp_path / "broken", {"CONTRIBUTING.md": ""})
    assert cli.main(["readiness", str(broken), "--format", "json"]) == cli.EXIT_FINDINGS
    assert cli.main(["readiness", str(complete), "--github-repo", "acme/widgets"]) == cli.EXIT_USAGE
    assert cli.main(["readiness", "--github-repo", "not a slug"]) == cli.EXIT_USAGE
    capsys.readouterr()


@pytest.mark.parametrize(
    ("slug", "ok"),
    [
        ("acme/widgets", True),
        ("acme/.github", True),
        ("a/b.c-d_e", True),
        ("acme/..", False),
        ("-acme/x", False),
        ("ac--me/x", False),
        ("acme", False),
        ("acme/x/y", False),
        ("acme/x?y", False),
    ],
)
def test_valid_slug(slug: str, ok: bool) -> None:
    assert valid_slug(slug) is ok


def test_existing_commands_are_unchanged(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["rules"]) == cli.EXIT_OK
    assert "COMMIT-EMAIL-UNLINKABLE" in capsys.readouterr().out
    assert cli._translate_legacy(["--repo", "x", "--offline"]) == ["scan", "x", "--offline"]
    assert cli._translate_legacy(["readiness", "x"]) == ["readiness", "x"]
