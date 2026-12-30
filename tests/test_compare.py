"""Snapshot comparison: classification, scope, validation, privacy and read-only behaviour."""

from __future__ import annotations

import copy
import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from contribution_doctor import __version__
from contribution_doctor.catalog import RULES
from contribution_doctor.cli import main
from contribution_doctor.compare import (
    ALL_RULES,
    CHANGES,
    COMMIT_RULES,
    MAX_BYTES,
    MAX_FINDINGS,
    PROFILE_RULES,
    REASONS,
    SCOPE,
    SnapshotError,
    build_comparison,
    got_worse,
    load_snapshot,
    parse_snapshot,
    render_comparison_json,
    render_comparison_markdown,
    render_comparison_text,
)
from contribution_doctor.models import Report
from contribution_doctor.render import render_json

from conftest import ME, FakeGh, RepoBuilder, load_fixture, run_scan, tree_digest

EXAMPLE = Path(__file__).resolve().parent.parent / "docs" / "examples" / "comparison-report.md"
SNAPSHOTS = Path(__file__).parent / "snapshots"
TOKEN = "ghp_" + "a1B2" * 9
BAD = ("Alex Morgan", "alex@DESKTOP-ZQ9")
OTHER = ("Alice Smith", "alice@smith.dev")
Data = dict[str, Any]


def as_data(report: Report) -> Data:
    """A snapshot exactly as `scan --format json` writes it."""
    data: Data = json.loads(render_json(report))
    return data


def compare(before: Data | Report, after: Data | Report) -> Data:
    a, b = (as_data(x) if isinstance(x, Report) else x for x in (before, after))
    return build_comparison(parse_snapshot(a), parse_snapshot(b))


def item(data: Data, rule_id: str) -> Data:
    found: Data = next(f for f in data["findings"] if f["id"] == rule_id)
    return found


def scope(data: Data) -> set[str]:
    return {d["id"] for d in data["scope_differences"]}


@pytest.fixture
def mine(repo: RepoBuilder) -> RepoBuilder:
    """Two linkable commits, pushed; nothing wrong except what a test adds."""
    repo.config("user.name", ME[0]).config("user.email", ME[1])
    repo.commit()
    repo.commit()
    repo.add_github_remote()
    return repo


@pytest.fixture
def base(mine: RepoBuilder) -> Data:
    return as_data(run_scan(mine.path, user="alexdev"))


# ----------------------------------------------------------------------- classification


def test_identical_snapshots(base: Data) -> None:
    data = compare(base, base)
    assert data["scope_differences"] == []
    assert not got_worse(data)
    assert {f["change"] for f in data["findings"]} == {"unchanged", "incomparable"}
    # Checks without a result are never called unchanged, let alone resolved.
    for f in data["findings"]:
        no_result = f["before"]["status"] in ("UNKNOWN", "SKIPPED")
        assert (f["change"] == "incomparable") is no_result, f["id"]
    assert sum(data["summary"]["counts"].values()) == len(RULES)


def test_new_changed_and_resolved(mine: RepoBuilder, base: Data) -> None:
    mine.commit()
    unpushed = as_data(run_scan(mine.path, user="alexdev"))
    data = compare(base, unpushed)
    assert item(data, "BRANCH-UNPUSHED")["change"] == "new"
    assert item(data, "BRANCH-UNPUSHED")["remediation"]
    assert got_worse(data)

    mine.commit()
    more = as_data(run_scan(mine.path, user="alexdev"))
    data = compare(unpushed, more)
    changed = item(data, "BRANCH-UNPUSHED")
    assert (changed["change"], changed["changed_fields"]) == ("changed", ["details"])
    assert not got_worse(data)

    mine.push("main")
    data = compare(more, run_scan(mine.path, user="alexdev"))
    assert item(data, "BRANCH-UNPUSHED")["change"] == "resolved"
    assert item(data, "BRANCH-UNPUSHED")["remediation"] == []
    assert not got_worse(data)


@pytest.mark.parametrize(
    ("before", "after", "worse"), [("WARN", "FAIL", True), ("FAIL", "WARN", False)]
)
def test_severity_change(base: Data, before: str, after: str, worse: bool) -> None:
    a, b = copy.deepcopy(base), copy.deepcopy(base)
    item(a, "REMOTE-GITHUB")["status"] = before
    item(b, "REMOTE-GITHUB")["status"] = after
    data = compare(a, b)
    found = item(data, "REMOTE-GITHUB")
    assert (found["change"], found["changed_fields"]) == ("changed", ["status"])
    assert ("more severe" if worse else "less severe") in found["explanation"]
    assert got_worse(data) is worse


@pytest.mark.parametrize("other", ["PASS", "WARN", "FAIL", "UNKNOWN", "SKIPPED"])
@pytest.mark.parametrize("empty", ["UNKNOWN", "SKIPPED"])
@pytest.mark.parametrize("reverse", [False, True])
def test_missing_result_is_never_a_change(
    base: Data, other: str, empty: str, reverse: bool
) -> None:
    a, b = copy.deepcopy(base), copy.deepcopy(base)
    item(a, "REMOTE-GITHUB")["status"] = empty if reverse else other
    item(b, "REMOTE-GITHUB")["status"] = other if reverse else empty
    data = compare(a, b)
    found = item(data, "REMOTE-GITHUB")
    assert found["change"] == "incomparable"
    assert not got_worse(data)
    if other in ("WARN", "FAIL"):
        expected = "may not be new" if reverse else "Do not treat it as resolved"
        assert expected in found["explanation"]


def test_rules_missing_from_one_snapshot(base: Data) -> None:
    less = copy.deepcopy(base)
    less["findings"] = [f for f in less["findings"] if f["id"] != "REMOTE-GITHUB"]
    assert item(compare(base, less), "REMOTE-GITHUB")["reasons"] == ["missing_after"]
    assert item(compare(less, base), "REMOTE-GITHUB")["reasons"] == ["missing_before"]
    gone = compare(less, less)
    assert "REMOTE-GITHUB" not in {f["id"] for f in gone["findings"]}


# --------------------------------------------------------------- email settings, identity


def test_changed_email_setting(repo: RepoBuilder) -> None:
    repo.config("user.name", BAD[0]).config("user.email", BAD[1])
    repo.commit(author=BAD)
    before = run_scan(repo.path, user="alexdev")
    repo.config("user.email", "1+alexdev@users.noreply.github.com")
    data = compare(before, run_scan(repo.path, user="alexdev"))
    assert scope(data) == {"configured_email"}
    assert item(data, "CONFIG-EMAIL")["change"] == "resolved"
    # The name still matches, so the old commits still count as the user's: nothing is fixed.
    assert item(data, "COMMIT-EMAIL-UNLINKABLE")["change"] == "unchanged"


def test_unmatched_identity_is_not_resolved(repo: RepoBuilder) -> None:
    """After changing user.email the old commits stop matching. They are still broken."""
    repo.config("user.name", "Someone Else").config("user.email", BAD[1])
    repo.commit(author=BAD)
    before = as_data(run_scan(repo.path, user="alexdev"))
    repo.config("user.email", ME[1])
    after = as_data(run_scan(repo.path, user="alexdev"))
    assert item(before, "COMMIT-EMAIL-UNLINKABLE")["status"] == "FAIL"
    assert item(after, "COMMIT-EMAIL-UNLINKABLE")["status"] == "PASS"
    data = compare(before, after)
    assert "identity_matching" in scope(data)
    found = item(data, "COMMIT-EMAIL-UNLINKABLE")
    assert found["change"] == "incomparable"
    assert "Do not treat it as resolved" in found["explanation"]


def test_email_option_is_noticed(mine: RepoBuilder) -> None:
    bad = ("Old Laptop", "me@laptop")
    mine.commit(author=bad)
    before = run_scan(mine.path, user="alexdev")
    data = compare(before, run_scan(mine.path, user="alexdev", emails=[bad[1]]))
    assert "identity_gained" in scope(data)
    assert item(data, "COMMIT-EMAIL-UNLINKABLE")["change"] == "incomparable"
    assert item(data, "COMMIT-EMAIL-UNLINKABLE")["problem_in_second"]
    assert not got_worse(data)


def test_identity_list_that_was_cut_off(mine: RepoBuilder) -> None:
    for n in range(12):
        mine.commit(author=(f"Person {n}", f"p{n}@example-{n}.dev"))
    before = run_scan(mine.path, user="alexdev")
    assert "identity_matching" not in scope(compare(before, before))
    mine.config("user.email", OTHER[1])
    assert "identity_matching" in scope(compare(before, run_scan(mine.path, user="alexdev")))


def test_linking_an_email_on_github_resolves_attribution(mine: RepoBuilder) -> None:
    context = load_fixture("gh_context_owner.json")
    before = run_scan(mine.path, FakeGh(mine.path, context, logins={ME[1]: "second-account"}))
    after = run_scan(mine.path, FakeGh(mine.path, context, logins={ME[1]: "alexdev"}))
    data = compare(before, after)
    assert scope(data) == {"identity_gained"}
    assert item(data, "COMMIT-ATTRIBUTION")["change"] == "resolved"
    back = compare(after, before)
    assert item(back, "COMMIT-ATTRIBUTION")["change"] == "incomparable"


def test_masked_and_full_emails_are_the_same_address(mine: RepoBuilder, base: Data) -> None:
    full = as_data(run_scan(mine.path, user="alexdev", show_emails=True))
    assert ME[1] in json.dumps(full)
    data = compare(base, full)
    assert scope(data) == {"email_masking"}
    assert ME[1] not in render_comparison_json(data)
    assert data["summary"]["counts"]["changed"] == 0


# ----------------------------------------------------------------- branch and scan scope


def test_branch_context(mine: RepoBuilder, base: Data) -> None:
    mine.git("switch", "-q", "-c", "topic")
    data = compare(base, run_scan(mine.path, user="alexdev"))
    assert scope(data) == {"current_branch"}
    assert item(data, "BRANCH-NON-DEFAULT")["change"] == "unchanged"
    mine.commit()
    data = compare(base, run_scan(mine.path, user="alexdev"))
    assert item(data, "BRANCH-NON-DEFAULT")["change"] == "new"

    mine.push("topic")
    before = run_scan(mine.path, user="alexdev")
    mine.git("remote", "set-head", "origin", "topic")
    data = compare(before, run_scan(mine.path, user="alexdev"))
    assert scope(data) == {"default_branch"}
    assert item(data, "BRANCH-NON-DEFAULT")["change"] == "incomparable"


def test_limited_history_does_not_resolve_or_add(mine: RepoBuilder) -> None:
    mine.commit(author=(ME[0], "alex@DESKTOP-ZQ9"))
    before = run_scan(mine.path, user="alexdev", history=3)
    mine.commit()
    mine.commit()
    after = run_scan(mine.path, user="alexdev", history=2)
    data = compare(before, after)
    assert scope(data) == {"history_window"}
    found = item(data, "COMMIT-EMAIL-UNLINKABLE")
    assert (found["change"], found["reasons"]) == ("incomparable", ["limited_history_after"])
    found = item(compare(after, before), "COMMIT-EMAIL-UNLINKABLE")
    assert (found["change"], found["reasons"]) == ("incomparable", ["limited_history_before"])
    # A higher limit that was not reached makes no difference.
    full = [run_scan(mine.path, user="alexdev", history=n) for n in (100, 200)]
    assert scope(compare(*full)) == set()


def test_github_access(mine: RepoBuilder, base: Data) -> None:
    gh = FakeGh(mine.path, load_fixture("gh_context_owner.json"), logins={ME[1]: "alexdev"})
    online = as_data(run_scan(mine.path, gh, user="alexdev"))
    for data in (compare(base, online), compare(online, base)):
        assert scope(data) == {"github_access"}
        assert item(data, "COMMIT-IDENTITIES")["change"] == "incomparable"
        assert item(data, "REPO-FORK")["change"] == "incomparable"
        assert item(data, "BRANCH-UNPUSHED")["change"] == "unchanged"
    local_only = copy.deepcopy(base)
    local_only["scan"]["mode"] = "local-only"
    assert scope(compare(base, local_only)) == set()


def test_profile_repository_version_and_order(mine: RepoBuilder, base: Data) -> None:
    data = compare(base, run_scan(mine.path, user="octo-dev"))
    assert "profile" in scope(data)
    assert item(data, "COMMIT-EMAIL-UNLINKABLE")["change"] == "incomparable"

    other = copy.deepcopy(base)
    other["repository"]["github"] = "alexdev/other"
    data = compare(base, other)
    assert scope(data) == {"repository"}
    assert data["summary"]["counts"]["incomparable"] == len(RULES)
    # A remote that was added is a change in the same repository.
    other["repository"]["github"] = None
    assert scope(compare(other, base)) == set()
    other["repository"]["name"] = "elsewhere"
    assert scope(compare(other, base)) == {"repository"}

    newer = copy.deepcopy(base)
    newer["tool"]["version"] = "9.9.9"
    newer["generated_at"] = "2027-01-01T00:00:00+00:00"
    assert scope(compare(base, newer)) == {"tool_version"}
    assert scope(compare(newer, base)) == {"tool_version", "order"}


def test_tables_name_real_rules() -> None:
    assert set(RULES) >= COMMIT_RULES
    assert set(RULES) >= PROFILE_RULES
    assert all(rule.affects <= ALL_RULES for rule in SCOPE.values())
    assert {f"scope_{k}" for k, rule in SCOPE.items() if rule.affects} <= set(REASONS)


# ---------------------------------------------------------------------------- validation


def _set(*path: str | int, value: Any) -> Callable[[Data], None]:
    def change(data: Any) -> None:
        for key in path[:-1]:
            data = data[key]
        data[path[-1]] = value

    return change


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (_set("schema_version", value=2), "schema version"),
        (_set("schema_version", value=True), "schema version"),
        (_set("schema_version", value="1"), "schema version"),
        (_set("kind", value="contribution-share-report"), "a share report"),
        (_set("kind", value="contribution-readiness"), "a readiness report"),
        (_set("kind", value=["LEAK"]), "another kind"),
        (_set("tool", value={"name": "LEAK"}), "of this tool"),
        (_set("tool", value=None), "of this tool"),
        (_set("scan", value=[]), "'scan'"),
        (_set("scan", "mode", value="LEAK"), "'mode'"),
        (_set("scan", "mode", value=["LEAK"]), "'mode'"),
        (_set("scan", "commits_scanned", value=-1), "'commits_scanned'"),
        (_set("scan", "history_limit", value=True), "'history_limit'"),
        (_set("scan", "history_truncated", value="no"), "'history_truncated'"),
        (_set("repository", "name", value={"LEAK": 1}), "'name'"),
        (_set("profile", "login", value=5), "'login'"),
        (_set("findings", value={}), "'findings'"),
        (_set("findings", value=[{}] * (MAX_FINDINGS + 1)), "more than"),
        (_set("findings", 0, value="LEAK"), "not an object"),
        (_set("findings", 0, "id", value=None), "no rule ID"),
        (_set("findings", 0, "id", value="REPO-FORK"), "same rule ID"),
        (_set("findings", 0, "status", value="LEAK"), "status or confidence"),
        (_set("findings", 0, "status", value=["LEAK"]), "status or confidence"),
        (_set("findings", 0, "confidence", value=None), "status or confidence"),
        (_set("findings", 0, "verified", value=1), "'verified'"),
        (_set("findings", 0, "evidence", value=["ok", 1]), "description or evidence"),
        (_set("findings", 0, "description", value=None), "description or evidence"),
    ],
)
def test_malformed_snapshots(
    base: Data,
    change: Callable[[Data], None],
    message: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    good, bad = tmp_path / "good.json", tmp_path / "bad.json"
    good.write_text(json.dumps(base), encoding="utf-8")
    change(base)
    bad.write_text(json.dumps(base), encoding="utf-8")
    assert main(["compare", str(good), str(bad)]) == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "second snapshot" in captured.err
    assert message in captured.err
    assert "LEAK" not in captured.err
    assert main(["compare", str(bad), str(good)]) == 3
    assert "first snapshot" in capsys.readouterr().err


@pytest.mark.parametrize(
    "content",
    [b"", b"{", b"[]", b"null", b"\xff\xfe\x00", b"[" * 200_000, b'{"a": ' + b"9" * 5000 + b"}"],
    ids=["empty", "cut-off", "list", "null", "bad-utf16", "deep", "long-number"],
)
def test_files_that_are_not_reports(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "x.json"
    path.write_bytes(content)
    with pytest.raises(SnapshotError):
        load_snapshot(path)


def test_size_limit_and_unreadable_paths(
    base: Data, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "x.json"
    text = json.dumps(base).encode()
    path.write_bytes(text + b" " * (MAX_BYTES - len(text)))
    load_snapshot(path)
    path.write_bytes(text + b" " * (MAX_BYTES - len(text) + 1))
    with pytest.raises(SnapshotError, match="larger than 5 MiB"):
        load_snapshot(path)
    for bad in (tmp_path, tmp_path / "missing.json", "nul\0byte"):
        assert main(["compare", str(bad), str(path)]) == 3
    assert str(tmp_path) not in capsys.readouterr().err


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
def test_named_pipe_does_not_block(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "pipe")
    with pytest.raises(SnapshotError, match="regular file"):
        load_snapshot(tmp_path / "pipe")


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_encodings_of_redirected_output(base: Data, tmp_path: Path, encoding: str) -> None:
    base["repository"]["name"] = "häkki"
    path = tmp_path / "x.json"
    path.write_bytes(json.dumps(base, ensure_ascii=False).encode(encoding))
    data = build_comparison(load_snapshot(path), load_snapshot(path))
    assert data["summary"]["counts"]["incomparable"] < len(RULES)


# ------------------------------------------------------------------------------- privacy


@pytest.fixture
def sensitive(repo: RepoBuilder) -> tuple[RepoBuilder, Data, Data]:
    me = ("Zelda Quillfeather", "zelda@DESKTOP-ZQ9")
    repo.config("user.name", me[0]).config("user.email", me[1])
    repo.commit(author=me)
    repo.commit(author=(f"Zelda {TOKEN}", "zelda@secretcorp.example"))
    repo.add_github_remote("secretcorp/hush-project")
    before = as_data(run_scan(repo.path, user="octo-dev", show_emails=True))
    repo.config("user.email", "zelda@secretcorp.example")
    repo.git("switch", "-q", "-c", "falcon-launch")
    repo.commit(author=me)
    return repo, before, as_data(run_scan(repo.path, user="octo-dev", show_emails=True))


def test_reports_contain_nothing_identifying(sensitive: tuple[RepoBuilder, Data, Data]) -> None:
    repo, before, after = sensitive
    assert "falcon-launch" in json.dumps(after)  # the snapshots really are sensitive
    data = compare(before, after)
    assert data["summary"]["counts"]["new"]
    secrets = ["zelda", "quillfeather", "secretcorp", "hush-project", "falcon", "desktop-zq9"]
    secrets += ["octo-dev", "widgets", TOKEN.lower(), str(repo.path).lower(), "2026-0"]
    secrets += [sha[:7] for sha in repo.git("rev-list", "--all").split()]
    for render in (render_comparison_json, render_comparison_markdown, render_comparison_text):
        text = render(data)
        for secret in secrets:
            assert secret not in text.lower(), secret


def test_hostile_snapshot_text_is_never_copied(base: Data) -> None:
    leak = "LEAK](https://evil.example)<script>\x1b[31m"
    for f in base["findings"]:
        f.update(title=leak, category=leak, description=leak, evidence=[leak], docs=[leak])
        f.update(remediation=[leak], explanation=leak, status="FAIL", extra=leak)
    base["findings"].append({**base["findings"][0], "id": leak})
    base["tool"]["version"] = base["generated_at"] = leak
    for part in ("repository", "profile", "scan"):
        base[part][leak] = leak
    base["repository"].update(name=leak, github=leak, head_branch=leak, default_branch=leak)
    worse = copy.deepcopy(base)
    worse["findings"][3]["description"] += "!"
    data = compare(base, worse)
    assert data["before"]["unrecognised_findings"] == 1
    assert data["before"]["tool_version"] == "unknown"
    for render in (render_comparison_json, render_comparison_markdown, render_comparison_text):
        assert "LEAK" not in render(data)
        assert "\x1b" not in render(data)
    snapshots = (parse_snapshot(base), parse_snapshot(worse))
    detailed = render_comparison_text(data, snapshots)
    assert "LEAK" in detailed
    assert "\x1b" not in detailed


def test_details_show_snapshot_text_with_a_warning(
    mine: RepoBuilder, base: Data, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mine.commit()
    after = as_data(run_scan(mine.path, user="alexdev"))
    item(after, "BRANCH-UNPUSHED")["evidence"].append(f"token {TOKEN}")
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(base), encoding="utf-8")
    b.write_text(json.dumps(after), encoding="utf-8")
    assert main(["compare", str(a), str(b), "--details"]) == 1
    out = capsys.readouterr().out
    assert "1 local commit (1 by you)" in out
    assert "Do not share it" in out
    assert "This report leaves out" not in out
    assert TOKEN not in out
    assert main(["compare", str(a), str(b), "--details", "--format", "markdown"]) == 2


# ----------------------------------------------------------------------- CLI and read-only


def test_cli_formats_and_exit_codes(
    mine: RepoBuilder,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The whole path from `scan --format json`; compare itself starts no process at all."""
    paths = [tmp_path / "before.json", tmp_path / "after.json"]
    for path in paths:
        main(["scan", str(mine.path), "--offline", "--user", "alexdev", "--format", "json"])
        path.write_text(capsys.readouterr().out, encoding="utf-8")
        mine.commit()
    contents = [p.read_bytes() for p in paths]
    digest = tree_digest(mine.path)
    files = sorted(tmp_path.rglob("*"))

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("compare must not start Git or gh")

    before, after = map(str, paths)
    with monkeypatch.context() as patch:
        patch.chdir(mine.path)
        patch.setattr(subprocess, "run", forbidden)
        patch.setattr(subprocess, "Popen", forbidden)
        assert main(["compare", before, after, "--format", "json"]) == 1
        data = json.loads(capsys.readouterr().out)
        assert (data["kind"], data["schema_version"]) == ("contribution-comparison-report", 1)
        assert data["tool"]["version"] == __version__
        assert main(["compare", before, after, "--format", "markdown"]) == 1
        assert "### New: Unpushed commits (`BRANCH-UNPUSHED`)" in capsys.readouterr().out
        assert main(["compare", before, after]) == 1
        assert "[NEW]" in capsys.readouterr().out
        assert main(["compare", before, before]) == 0
        assert main(["compare", after, before]) == 0
        assert main(["compare", before]) == 2
    assert [p.read_bytes() for p in paths] == contents
    assert sorted(tmp_path.rglob("*")) == files
    assert tree_digest(mine.path) == digest


def test_every_format_explains_the_graph(base: Data) -> None:
    data = compare(base, base)
    for render in (render_comparison_json, render_comparison_markdown, render_comparison_text):
        assert "does not guarantee" in " ".join(render(data).split())


@pytest.fixture
def documented(repo: RepoBuilder) -> Data:
    repo.config("user.name", ME[0]).config("user.email", BAD[1])
    repo.commit(author=BAD)
    repo.add_github_remote()
    repo.commit(author=BAD)
    before = run_scan(repo.path, user="alexdev")
    repo.config("user.email", "1+alexdev@users.noreply.github.com")
    repo.push("main")
    repo.git("switch", "-q", "-c", "topic")
    repo.commit(author=BAD)
    repo.commit(author=(ME[0], "1+alexdev@users.noreply.github.com"))
    repo.push("topic")
    data = compare(before, run_scan(repo.path, user="alexdev"))
    for part in ("before", "after"):
        data[part]["tool_version"] = "0.0.0-test"
    data["tool"]["version"] = "0.0.0-test"
    return data


@pytest.mark.parametrize(
    ("path", "render"),
    [
        (EXAMPLE, render_comparison_markdown),
        (SNAPSHOTS / "comparison.txt", render_comparison_text),
        (SNAPSHOTS / "comparison.json", render_comparison_json),
    ],
    ids=["markdown", "text", "json"],
)
def test_golden_output(documented: Data, path: Path, render: Callable[[Data], str]) -> None:
    text = render(documented)
    assert {f["change"] for f in documented["findings"]} == set(CHANGES)
    if os.environ.get("UPDATE_SNAPSHOTS"):
        path.write_text(text, encoding="utf-8", newline="\n")
    assert text == path.read_text(encoding="utf-8")
