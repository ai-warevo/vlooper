"""PR body and progress text: sanitised, generated without leaking host paths."""

import re
from pathlib import Path

from vlooper.logging import redact
from vlooper.pipeline.checks import CheckResult

_INTERNAL_URL = re.compile(
    r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|"
    r"192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|"
    r"[A-Za-z0-9.-]+\.internal)(?::\d+)?(?:/\S*)?",
    re.IGNORECASE,
)
_HOST_ROOT = re.compile(r"(?<![\w.-])/(?:app|opt/vpsqa)(?=/|$)(?:/[\w./-]*)?")

MAX_SUBJECT = 72

_CONVENTIONAL_RE = re.compile(
    r"(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)"
    r"(\([A-Za-z0-9._/-]+\))?!?: \S.*"
)
_FIX_HINT_RE = re.compile(
    r"\b(fix\w*|bugs?|regress\w*|crash\w*|broken|fail\w*|error\w*|incorrect|wrong)\b",
    re.IGNORECASE,
)


def sanitize_text(text: str, *, data_dir: Path, workspace_dir: Path) -> str:
    cleaned = redact(text.replace("\x00", ""))
    for root in (workspace_dir, data_dir):
        pattern = re.escape(str(root)) + r"(?=/|$)(?:/[\w./-]*)?"
        cleaned = re.sub(pattern, "<host>", cleaned)
    cleaned = _INTERNAL_URL.sub("<internal-url>", cleaned)
    return _HOST_ROOT.sub("<host>", cleaned)


def normalize_subject(text: str) -> str:
    """Collapse to one conventional-commit subject line, at most MAX_SUBJECT characters."""
    line = " ".join(text.replace("\x00", "").split()).rstrip(".")
    if len(line) <= MAX_SUBJECT:
        return line
    truncated = line[:MAX_SUBJECT].rsplit(" ", 1)[0].rstrip()
    return truncated or line[:MAX_SUBJECT].rstrip()


def extract_subject(summary: str) -> str | None:
    """Return the summary's first line when it is a Conventional Commits subject."""
    for line in summary.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if _CONVENTIONAL_RE.fullmatch(stripped):
            return normalize_subject(stripped)
        return None
    return None


def fallback_subject(title: str) -> str:
    """Build a subject from the issue title when the implementer gave none."""
    kind = "fix" if _FIX_HINT_RE.search(title) else "feat"
    return normalize_subject(f"{kind}: {title}")


def describe_checks(result: CheckResult | None) -> str:
    if result is None:
        return "No automated checks were found; the change is verified by the implementer only."
    if result.passed:
        suffix = " (timed out)" if result.timed_out else ""
        return f"`{result.command}` passed locally (exit {result.exit_code}){suffix}."
    suffix = " (timed out)" if result.timed_out else ""
    return f"`{result.command}` failed locally (exit {result.exit_code}){suffix}."


def build_pr_body(
    *,
    kind: str,
    number: int,
    summary: str,
    checks: CheckResult | None,
    stop_reason: str | None = None,
) -> str:
    changed = summary.strip() or "No summary was returned by the implementer."
    if stop_reason:
        changed = (
            f"Work in progress: vLooper stopped this task with reason `{stop_reason}`.\n\n{changed}"
        )
    link = f"Closes #{number}" if kind == "issue" else f"Updates pull request #{number}"
    assumptions = (
        "Any assumptions made by the implementer are recorded in the summary above; "
        "the orchestrator adds none."
    )
    return (
        f"{link}\n\n"
        f"## What changed\n\n{changed}\n\n"
        f"## How checked\n\n{describe_checks(checks)}\n\n"
        f"## Assumptions\n\n{assumptions}\n"
    )
