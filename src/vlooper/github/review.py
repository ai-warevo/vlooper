"""GitHub review, ready/draft, merge and PR detail operations."""

from dataclasses import dataclass
from typing import Any, Literal

from vlooper.github.client import Gh, GhError, TokenRole

ReviewVerdict = Literal["approve", "request_changes"]
MergeMethod = Literal["merge", "squash", "rebase"]


@dataclass(frozen=True, slots=True)
class PRView:
    number: int
    title: str
    body: str
    state: str
    is_draft: bool
    review_decision: str
    checks_pass: int
    checks_fail: int
    checks_pending: int
    head_ref: str
    base_ref: str
    url: str


def _check_counts(rollup: Any) -> tuple[int, int, int]:
    """Pass/fail/pending counts across CheckRun (conclusion) and StatusContext (state)."""
    passed = failed = pending = 0
    items = rollup if isinstance(rollup, list) else []
    for item in items:
        if not isinstance(item, dict):
            continue
        state = str(item.get("conclusion") or item.get("state") or "").upper()
        if state in {"SUCCESS", "NEUTRAL", "SKIPPED"}:
            passed += 1
        elif state in {"FAILURE", "TIMED_OUT", "STARTUP_FAILURE", "ERROR", "EXPECTED"}:
            failed += 1
        else:
            pending += 1
    return passed, failed, pending


async def fetch_pr_view(
    gh: Gh,
    repo: str,
    org: str,
    number: int,
    *,
    role: TokenRole = TokenRole.REVIEWER,
) -> PRView:
    data = await gh.run_json(
        [
            "pr",
            "view",
            str(number),
            "--repo",
            f"{org}/{repo}",
            "--json",
            "number,title,body,state,isDraft,reviewDecision,statusCheckRollup,headRefName,baseRefName,url",
        ],
        role=role,
    )
    if not isinstance(data, dict):
        raise GhError("gh pr view returned an unexpected payload")
    passed, failed, pending = _check_counts(data.get("statusCheckRollup"))
    return PRView(
        number=int(data.get("number", number)),
        title=str(data.get("title") or ""),
        body=str(data.get("body") or ""),
        state=str(data.get("state") or ""),
        is_draft=bool(data.get("isDraft")),
        review_decision=str(data.get("reviewDecision") or ""),
        checks_pass=passed,
        checks_fail=failed,
        checks_pending=pending,
        head_ref=str(data.get("headRefName") or ""),
        base_ref=str(data.get("baseRefName") or ""),
        url=str(data.get("url") or ""),
    )


async def merge_pr(
    gh: Gh,
    repo: str,
    org: str,
    number: int,
    *,
    method: MergeMethod = "merge",
    role: TokenRole = TokenRole.REVIEWER,
) -> None:
    await gh.run(
        ["pr", "merge", str(number), "--repo", f"{org}/{repo}", f"--{method}"],
        role=role,
    )


async def post_review(
    gh: Gh,
    repo: str,
    org: str,
    number: int,
    verdict: ReviewVerdict,
    body: str,
    *,
    role: TokenRole = TokenRole.REVIEWER,
) -> None:
    flag = "--approve" if verdict == "approve" else "--request-changes"
    await gh.run(
        [
            "pr",
            "review",
            str(number),
            "--repo",
            f"{org}/{repo}",
            flag,
            "--body",
            body,
        ],
        role=role,
    )


async def mark_ready(
    gh: Gh,
    repo: str,
    org: str,
    number: int,
    *,
    role: TokenRole = TokenRole.ENGINEER,
) -> None:
    await gh.run(["pr", "ready", str(number), "--repo", f"{org}/{repo}"], role=role)


async def mark_draft(
    gh: Gh,
    repo: str,
    org: str,
    number: int,
    *,
    role: TokenRole = TokenRole.ENGINEER,
) -> None:
    await gh.run(["pr", "ready", str(number), "--repo", f"{org}/{repo}", "--undo"], role=role)


async def review_ids_by(
    gh: Gh,
    repo: str,
    org: str,
    number: int,
    login: str,
    *,
    role: TokenRole = TokenRole.REVIEWER,
) -> list[int]:
    """Return the REST ids of all reviews on the pull request authored by login."""
    reviews = await gh.api_all(f"repos/{org}/{repo}/pulls/{number}/reviews", role=role)
    ids: list[int] = []
    for review in reviews:
        user = review.get("user")
        author = str(user.get("login") or "") if isinstance(user, dict) else ""
        if author == login and isinstance(review.get("id"), int):
            ids.append(int(review["id"]))
    return ids
