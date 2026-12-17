from pathlib import Path

from vlooper.pipeline.checks import CheckResult
from vlooper.pipeline.report import (
    build_pr_body,
    describe_checks,
    extract_subject,
    fallback_subject,
    normalize_subject,
    sanitize_text,
)


def test_sanitize_removes_secrets_paths_and_internal_urls() -> None:
    text = (
        "token ghp_abcdefghijklmnopqrstuvwxyz012345 "
        "/data/workspaces/demo--issue1/src/app.py "
        "http://127.0.0.1:8090/health "
        "/application"
    )
    cleaned = sanitize_text(text, data_dir=Path("/data"), workspace_dir=Path("/data/workspaces"))
    assert "ghp_" not in cleaned
    assert "/data/workspaces" not in cleaned
    assert "127.0.0.1" not in cleaned
    assert "http://" not in cleaned
    assert "/application" in cleaned


def test_pr_body_has_summary_checks_assumptions_and_stop_reason() -> None:
    failed = CheckResult("test.sh", 1, False, False, "boom", 0.1)
    body = build_pr_body(
        kind="issue",
        number=4,
        summary="Changed the parser.",
        checks=failed,
        stop_reason="fix_rounds",
    )
    assert "Closes #4" in body
    assert "Changed the parser." in body
    assert "Work in progress" in body
    assert "`fix_rounds`" in body
    assert "`test.sh` failed locally" in body
    assert "## Assumptions" in body
    assert describe_checks(None).startswith("No automated checks were found")


def test_extract_subject_accepts_the_first_conventional_line() -> None:
    assert (
        extract_subject("fix(parser): reject empty input\n\nChanged x.py.")
        == "fix(parser): reject empty input"
    )
    assert extract_subject("feat!: new api\n") == "feat!: new api"
    assert extract_subject("chore(release): 1.2.3") == "chore(release): 1.2.3"
    assert extract_subject("refactor: tidy the loop.") == "refactor: tidy the loop"


def test_extract_subject_rejects_non_conventional_first_line() -> None:
    assert extract_subject("Implemented the parser fix.") is None
    assert extract_subject("## Summary\nfix: hidden subject") is None
    assert extract_subject("feature: not a type") is None
    assert extract_subject("fix:") is None
    assert extract_subject("") is None


def test_normalize_subject_collapses_and_truncates_on_word_boundary() -> None:
    assert normalize_subject("  fix:  a\nb  ") == "fix: a b"
    assert normalize_subject("fix: done.") == "fix: done"
    long = "fix: " + "word " * 30
    subject = normalize_subject(long)
    assert len(subject) <= 72
    assert subject.endswith("word")


def test_fallback_subject_guesses_the_type_from_the_title() -> None:
    assert fallback_subject("Fix the parser") == "fix: Fix the parser"
    assert fallback_subject("Search crashes on empty input") == (
        "fix: Search crashes on empty input"
    )
    assert fallback_subject("Add streaming parser") == "feat: Add streaming parser"
    assert fallback_subject("Fixer for the widget").startswith("fix:")
