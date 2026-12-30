"""Command-line interface.

Exit codes:
    0  scan completed, no FAIL findings (and no WARN findings with --strict);
       readiness report written, no failed item (and no missing item with --strict);
       share report shown or written, whatever the findings are;
       comparison shown, no problem is new or more severe
    1  scan completed, at least one FAIL finding (or WARN with --strict);
       readiness report written, at least one failed item (or missing item with --strict);
       share report not written because it was not confirmed;
       comparison shown, at least one problem is new or more severe
    2  invalid command-line usage
    3  environment error: Git missing, path is not a repository, Git failure or timeout;
       for readiness: gh missing or not logged in, rate limit, inaccessible repository;
       for compare: a snapshot cannot be read or is not a supported scan report
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from contribution_doctor import __version__
from contribution_doctor.catalog import RULES
from contribution_doctor.engine import DEFAULT_HISTORY, MAX_HISTORY, ScanOptions, scan
from contribution_doctor.github import GhClient, GitHubError, valid_login
from contribution_doctor.gitio import GitError, GitTimeout, GitUnavailable
from contribution_doctor.models import Report, Status
from contribution_doctor.privacy import scrub_secrets
from contribution_doctor.render import render_json, render_markdown, render_text
from contribution_doctor.repo import RepoError

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2
EXIT_ENV = 3

_SUBCOMMANDS = ("scan", "rules", "readiness", "share", "compare")


def _history(value: str) -> int:
    try:
        n = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be an integer") from exc
    if not 1 <= n <= MAX_HISTORY:
        raise argparse.ArgumentTypeError(f"must be between 1 and {MAX_HISTORY}")
    return n


def _login(value: str) -> str:
    value = value.lstrip("@")
    if not valid_login(value):
        raise argparse.ArgumentTypeError(f"'{value}' is not a valid GitHub username")
    return value


def _timeout(value: str) -> float:
    try:
        t = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a number of seconds") from exc
    if not 1 <= t <= 600:
        raise argparse.ArgumentTypeError("must be between 1 and 600 seconds")
    return t


def _slug(value: str) -> str:
    from contribution_doctor.readiness import valid_slug

    if not valid_slug(value):
        raise argparse.ArgumentTypeError(f"'{value}' is not an OWNER/NAME repository")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="contribution-doctor",
        description="Read-only diagnostics for Git commits missing from a GitHub "
        "contribution graph. Never modifies your repository or Git configuration.",
        epilog="Exit codes: 0 no failures, 1 failures found, 2 usage error, 3 environment error.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p = sub.add_parser("scan", help="diagnose a repository (default command)")
    p.add_argument("path", nargs="?", default=".", help="repository path (default: .)")
    p.add_argument(
        "--user",
        type=_login,
        metavar="LOGIN",
        help="GitHub profile to diagnose (default: the gh-authenticated account)",
    )
    p.add_argument(
        "--format",
        choices=("text", "json", "markdown"),
        default="text",
        help="output format (default: text); markdown suits GitHub Actions job summaries",
    )
    p.add_argument(
        "--offline", action="store_true", help="do not contact GitHub; local checks only"
    )
    p.add_argument(
        "--history",
        type=_history,
        default=DEFAULT_HISTORY,
        metavar="N",
        help=f"maximum number of commits to scan (default: {DEFAULT_HISTORY})",
    )
    p.add_argument(
        "--explain",
        action="store_true",
        help="show background, evidence and documentation for every finding",
    )
    p.add_argument(
        "--email",
        action="append",
        default=[],
        metavar="ADDRESS",
        help="treat this author email as yours (repeatable); never sent to GitHub",
    )
    p.add_argument(
        "--show-emails",
        action="store_true",
        help="print full email addresses instead of masked ones",
    )
    p.add_argument("--strict", action="store_true", help="exit with 1 on WARN findings too")
    p.add_argument(
        "--color",
        choices=("auto", "always", "never"),
        default="auto",
        help="colorize text output (default: auto; honours NO_COLOR)",
    )
    p.add_argument(
        "--timeout",
        type=_timeout,
        default=30.0,
        metavar="SECONDS",
        help="timeout for each git/gh call (default: 30)",
    )

    sub.add_parser("rules", help="list all diagnostic rule IDs")

    r = sub.add_parser(
        "readiness",
        help="report what a repository documents for new contributors (read-only)",
        description="List whether contributing guidelines, license information, test commands, "
        "a pull request template, a code of conduct, a security policy and machine-readable "
        "prerequisites are available. Reads a local checkout (no network) or, with "
        "--github-repo, a GitHub repository through gh with one GraphQL request. Never runs "
        "documented commands and never opens issues or pull requests.",
    )
    r.add_argument("path", nargs="?", help="local checkout to inspect (default: .)")
    r.add_argument(
        "--github-repo",
        type=_slug,
        metavar="OWNER/NAME",
        help="inspect this GitHub repository through gh instead of a local checkout",
    )
    r.add_argument(
        "--format",
        choices=("text", "json", "markdown"),
        default="text",
        help="output format (default: text); markdown prints a checklist",
    )
    r.add_argument(
        "--strict", action="store_true", help="exit with 1 when information is missing too"
    )
    r.add_argument(
        "--timeout",
        type=_timeout,
        default=30.0,
        metavar="SECONDS",
        help="timeout for the gh call (default: 30)",
    )

    s = sub.add_parser(
        "share",
        help="show or export a report without names, emails, paths or commit IDs",
        description="Run the same read-only scan and print a report that contains only rule "
        "IDs, statuses, counts and general advice. Without --output this is a preview and "
        "nothing is written. With --output the preview is shown first and the file is written "
        "after you confirm.",
    )
    s.add_argument("path", nargs="?", default=".", help="repository path (default: .)")
    s.add_argument("--user", type=_login, metavar="LOGIN", help="GitHub profile to diagnose")
    s.add_argument(
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="report format (default: markdown)",
    )
    s.add_argument("--offline", action="store_true", help="do not contact GitHub")
    s.add_argument(
        "--history",
        type=_history,
        default=DEFAULT_HISTORY,
        metavar="N",
        help=f"maximum number of commits to scan (default: {DEFAULT_HISTORY})",
    )
    s.add_argument(
        "--email",
        action="append",
        default=[],
        metavar="ADDRESS",
        help="treat this author email as yours (repeatable); never included in the report",
    )
    s.add_argument(
        "--timeout",
        type=_timeout,
        default=30.0,
        metavar="SECONDS",
        help="timeout for each git/gh call (default: 30)",
    )
    s.add_argument(
        "--output",
        metavar="FILE",
        help="write the report to this new file after the preview; never overwrites",
    )
    s.add_argument(
        "--yes", action="store_true", help="with --output: write without asking for confirmation"
    )
    c = sub.add_parser(
        "compare",
        help="compare two saved scan reports (never contacts GitHub or reads a repository)",
        description="Compare two files saved with `scan --format json` and show which findings "
        "are new, changed, resolved, unchanged or incomparable. Reads only the two files.",
    )
    c.add_argument("before", metavar="BEFORE", help="the older snapshot (JSON)")
    c.add_argument("after", metavar="AFTER", help="the newer snapshot (JSON)")
    c.add_argument(
        "--format",
        choices=("text", "json", "markdown"),
        default="text",
        help="output format (default: text)",
    )
    c.add_argument(
        "--details",
        action="store_true",
        help="also print text from the snapshots, including names (text format only; do not "
        "share it)",
    )
    return parser


def _translate_legacy(argv: list[str]) -> list[str]:
    """Map the v0.1 interface (`doctor.py --repo PATH`) onto `scan PATH`."""
    if argv and (argv[0] in _SUBCOMMANDS or argv[0] in ("-h", "--help", "--version")):
        return argv
    out: list[str] = ["scan"]
    path: str | None = None
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--repo" and i + 1 < len(argv):
            path = argv[i + 1]
            i += 2
            continue
        if arg.startswith("--repo="):
            path = arg.split("=", 1)[1]
        else:
            out.append(arg)
        i += 1
    if path is not None:
        out.insert(1, path)
    return out


def _enable_windows_ansi() -> bool:
    if os.name != "nt":
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))
    except Exception:
        return False


def _use_color(choice: str) -> bool:
    if choice == "never":
        return False
    if choice == "always":
        return _enable_windows_ansi() or True
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    return sys.stdout.isatty() and _enable_windows_ansi()


def _print_rules() -> int:
    for rule in RULES.values():
        net = " (GitHub)" if rule.needs_github else ""
        print(f"{rule.id:<26} {rule.category:<11} {rule.title}{net}")
    return EXIT_OK


def _write_utf8(text: str) -> None:
    """Write UTF-8 regardless of the console code page (job summary files are UTF-8)."""
    sys.stdout.flush()
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is None:
        sys.stdout.write(text)
        return
    buffer.write(text.encode("utf-8", errors="replace"))
    buffer.flush()


def _err(msg: str) -> None:
    print(f"contribution-doctor: error: {scrub_secrets(msg)}", file=sys.stderr)


_GITHUB_ERRORS = {
    "not_installed": "the GitHub CLI (gh) is needed for --github-repo; a local checkout can "
    "be checked without it",
    "not_authenticated": "gh is not logged in; run `gh auth login` (this tool never reads the "
    "token)",
    "rate_limited": "the GitHub API rate limit is exhausted; try again later (nothing was retried)",
}


def _readiness(args: argparse.Namespace) -> int:
    from contribution_doctor.readiness import (
        collect_github,
        collect_local,
        evaluate,
        render_readiness_json,
        render_readiness_markdown,
        render_readiness_text,
    )

    if args.github_repo and args.path is not None:
        _err("give either a local path or --github-repo, not both")
        return EXIT_USAGE
    if args.github_repo:
        try:
            evidence = collect_github(GhClient(timeout=args.timeout), args.github_repo)
        except GitHubError as exc:
            _err(_GITHUB_ERRORS.get(exc.kind, str(exc)))
            return EXIT_ENV
    else:
        path = args.path or "."
        if not os.path.isdir(path):
            _err(f"path does not exist or is not a directory: {path}")
            return EXIT_ENV
        evidence = collect_local(Path(path))
    report = evaluate(evidence)
    if args.format == "json":
        _write_utf8(render_readiness_json(report))
    elif args.format == "markdown":
        _write_utf8(render_readiness_markdown(report))
    else:
        _write_utf8(render_readiness_text(report))
    counts = report.counts()
    if counts["failed"] or (args.strict and counts["missing"]):
        return EXIT_FINDINGS
    return EXIT_OK


def _scan(args: argparse.Namespace, *, show_emails: bool = False) -> Report | None:
    """Run the scan; print an error and return None when it cannot run."""
    if not os.path.isdir(args.path):
        _err(f"path does not exist or is not a directory: {args.path}")
        return None

    options = ScanOptions(
        path=args.path,
        user=args.user,
        offline=args.offline,
        history=args.history,
        emails=args.email,
        show_emails=show_emails,
        timeout=args.timeout,
    )
    try:
        return scan(options)
    except GitUnavailable as exc:
        _err(f"{exc} Install Git from https://git-scm.com/downloads.")
        return None
    except RepoError as exc:
        _err(f"not a Git repository: {exc}")
        return None
    except GitTimeout as exc:
        _err(f"{exc}. Try a larger --timeout or a smaller --history.")
        return None
    except GitError as exc:
        _err(f"{exc}: {exc.stderr}")
        return None


def _share(args: argparse.Namespace) -> int:
    from contribution_doctor.share import (
        build_share_report,
        render_share_json,
        render_share_markdown,
        write_new_file,
    )

    if args.yes and not args.output:
        _err("--yes only makes sense with --output")
        return EXIT_USAGE
    if args.output and os.path.lexists(args.output):
        _err("the output file already exists; choose a new name (nothing was overwritten)")
        return EXIT_USAGE
    report = _scan(args)
    if report is None:
        return EXIT_ENV
    data = build_share_report(report)
    text = render_share_json(data) if args.format == "json" else render_share_markdown(data)
    _write_utf8(text)
    if not args.output:
        print("Preview only; use --output FILE to export it.", file=sys.stderr)
        return EXIT_OK
    if not args.yes:
        if not sys.stdin.isatty():
            _err("nothing was written: confirm in a terminal, or pass --yes")
            return EXIT_FINDINGS
        print("Write exactly this report to the file? [y/N] ", end="", file=sys.stderr, flush=True)
        if sys.stdin.readline().strip().lower() not in ("y", "yes"):
            print("Nothing was written.", file=sys.stderr)
            return EXIT_FINDINGS
    try:
        write_new_file(Path(args.output), text)
    except OSError as exc:
        _err(f"could not write the report: {exc.strerror or exc}")
        return EXIT_ENV
    print("Report written.", file=sys.stderr)
    return EXIT_OK


def _compare(args: argparse.Namespace) -> int:
    from contribution_doctor.compare import (
        SnapshotError,
        build_comparison,
        got_worse,
        load_snapshot,
        render_comparison_json,
        render_comparison_markdown,
        render_comparison_text,
    )

    if args.details and args.format != "text":
        _err("--details works only with --format text, because its output is not for sharing")
        return EXIT_USAGE
    snapshots = []
    for label, path in (("first", args.before), ("second", args.after)):
        try:
            snapshots.append(load_snapshot(Path(path)))
        except SnapshotError as exc:
            _err(f"the {label} snapshot cannot be used: {exc}")
            return EXIT_ENV
        except (OSError, ValueError) as exc:  # ValueError: a null byte in the path
            reason = getattr(exc, "strerror", None) or "invalid path"
            _err(f"could not read the {label} snapshot: {reason}")
            return EXIT_ENV
    before, after = snapshots
    data = build_comparison(before, after)
    if args.format == "json":
        _write_utf8(render_comparison_json(data))
    elif args.format == "markdown":
        _write_utf8(render_comparison_markdown(data))
    else:
        _write_utf8(render_comparison_text(data, (before, after) if args.details else None))
    return EXIT_FINDINGS if got_worse(data) else EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(errors="replace")

    args_list = _translate_legacy(list(sys.argv[1:] if argv is None else argv))
    parser = build_parser()
    try:
        args = parser.parse_args(args_list)
    except SystemExit as exc:  # argparse exits 2 on usage errors, 0 on --help
        return int(exc.code or 0)

    if args.command == "rules":
        return _print_rules()
    if args.command == "readiness":
        return _readiness(args)
    if args.command == "share":
        return _share(args)
    if args.command == "compare":
        return _compare(args)

    report = _scan(args, show_emails=args.show_emails)
    if report is None:
        return EXIT_ENV

    if args.format == "json":
        sys.stdout.write(render_json(report))
    elif args.format == "markdown":
        _write_utf8(render_markdown(report, explain=args.explain))
    else:
        sys.stdout.write(render_text(report, explain=args.explain, color=_use_color(args.color)))

    statuses = {f.status for f in report.findings}
    if Status.FAIL in statuses or (args.strict and Status.WARN in statuses):
        return EXIT_FINDINGS
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
