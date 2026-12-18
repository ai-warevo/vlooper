import asyncio
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from tests.pipeline_support import (
    PR_BRANCH,
    REPO,
    _events,
    _settings,
    _tool,
    init_git_repos,
    review_events,
    run_git,
    write_pipeline_opencode,
)
from vlooper.__main__ import _pick_new_task, _select_resume, _worker_loop
from vlooper.config import ReposConfig
from vlooper.db import create_pool, get_task, insert_task
from vlooper.github.client import Gh, GhAuthError, GhRateLimitError
from vlooper.github.scanner import Scanner
from vlooper.metrics import Metrics
from vlooper.models import ScanResult, State, Task, Trigger
from vlooper.state import requeue
from vlooper.telegram.control import Control


class AuthFailScanner:
    def __init__(self) -> None:
        self.calls = 0

    async def scan(self) -> ScanResult:
        self.calls += 1
        raise GhAuthError("HTTP 401: Bad credentials")


class RateLimitScanner:
    def __init__(self, stop: asyncio.Event) -> None:
        self.calls = 0
        self.called_at: list[float] = []
        self._stop = stop

    async def scan(self) -> ScanResult:
        self.calls += 1
        self.called_at.append(time.monotonic())
        if self.calls == 1:
            raise GhRateLimitError(
                "API rate limit exceeded",
                reset_at=datetime.now(UTC) + timedelta(seconds=0.01),
            )
        self._stop.set()
        return ScanResult(triggers=[], open_prs={})


def test_worker_auth_failure_alerts_and_blocks_intake(tmp_path: Path, clean_db: str) -> None:
    settings = _settings(clean_db, tmp_path)
    repos = ReposConfig(org="ai-warevo", exclude=["vpsqa"])
    scanner = AuthFailScanner()
    alerts: list[tuple[str, str]] = []

    async def scenario() -> None:
        pool = await create_pool(clean_db)
        try:
            control = Control()
            stop = asyncio.Event()

            async def notify(_task: Task, _note: str | None) -> None:
                raise AssertionError("no task should run")

            async def alert(kind: str, text: str) -> None:
                alerts.append((kind, text))
                stop.set()

            await _worker_loop(
                settings,
                repos,
                pool,
                Gh("engineer-test-token", "reviewer-test-token"),
                cast(Scanner, scanner),
                control,
                notify,
                alert,
                stop,
                provider_env={"DEEPSEEK_API_KEY": "worker-test-key"},
                model_default="deepseek/deepseek-flash#high",
                model_escalated="deepseek/deepseek-v4-pro#high",
            )
            assert scanner.calls == 1
            assert control.blocked_reason == "github_auth"
        finally:
            await pool.close()

    asyncio.run(scenario())
    assert alerts and alerts[0][0] == "github_auth"


def test_worker_backs_off_until_rate_limit_reset(tmp_path: Path, clean_db: str) -> None:
    settings = _settings(clean_db, tmp_path)
    repos = ReposConfig(org="ai-warevo", exclude=["vpsqa"])

    async def scenario() -> None:
        pool = await create_pool(clean_db)
        try:
            control = Control()
            stop = asyncio.Event()
            scanner = RateLimitScanner(stop)
            metrics = Metrics()

            async def notify(_task: Task, _note: str | None) -> None:
                raise AssertionError("no task should run")

            async def alert(kind: str, _text: str) -> None:
                raise AssertionError(f"unexpected alert {kind}")

            await _worker_loop(
                settings,
                repos,
                pool,
                Gh("engineer-test-token", "reviewer-test-token"),
                cast(Scanner, scanner),
                control,
                notify,
                alert,
                stop,
                provider_env={"DEEPSEEK_API_KEY": "worker-test-key"},
                model_default="deepseek/deepseek-flash#high",
                model_escalated="deepseek/deepseek-v4-pro#high",
                metrics=metrics,
            )
            assert scanner.calls == 2
            assert scanner.called_at[1] - scanner.called_at[0] >= 0.9
            assert len(metrics.polls) == 2
            assert all(seconds > 0 for seconds in metrics.polls)
            assert not control.blocked
        finally:
            await pool.close()

    asyncio.run(scenario())


class TriggerScanner:
    def __init__(self, triggers: list[Trigger], stop: asyncio.Event) -> None:
        self._triggers = triggers
        self._stop = stop
        self.calls = 0
        self.seen: list[int | None] = []

    async def scan(self) -> ScanResult:
        self.calls += 1
        if self.calls == 1:
            return ScanResult(triggers=list(self._triggers), open_prs={})
        self._stop.set()
        return ScanResult(triggers=[], open_prs={})

    async def mark_seen(self, trigger: Trigger) -> None:
        self.seen.append(trigger.comment_id)


def test_worker_consumes_t2_feedback_and_marks_seen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clean_db: str
) -> None:
    tools = _tool(tmp_path, monkeypatch)
    settings = _settings(clean_db, tmp_path)
    workspace = settings.workspace_dir / "demo--issue1"
    init_git_repos(tmp_path, workspace)
    run_git(["checkout", "-b", PR_BRANCH], workspace)
    (workspace / "change.txt").write_text("change\n", encoding="utf-8")
    run_git(["add", "-A"], workspace)
    run_git(
        [
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-m",
            "prior change",
        ],
        workspace,
    )
    write_pipeline_opencode(
        tools.bin_dir / "opencode",
        log_path=tmp_path / "opencode.jsonl",
        responses=[_events("Renamed the field."), review_events("approve", "Looks good.")],
        write_after=0,
    )

    async def scenario() -> None:
        pool = await create_pool(clean_db)
        try:
            task = await insert_task(
                pool,
                repo=REPO,
                kind="issue",
                number=1,
                state=State.READY,
                branch=PR_BRANCH,
                pr_number=7,
            )
            assert task is not None
            stop = asyncio.Event()
            trigger = Trigger(
                source="T2",
                repo=REPO,
                kind="issue",
                number=1,
                task_id=task.id,
                author="loktionov129",
                comment_id=101,
                body="Please rename x.",
                review_state="CHANGES_REQUESTED",
            )
            scanner = TriggerScanner([trigger], stop)
            control = Control()

            async def notify(_task: Task, _note: str | None) -> None:
                return None

            async def alert(kind: str, _text: str) -> None:
                raise AssertionError(f"unexpected alert {kind}")

            await _worker_loop(
                settings,
                ReposConfig(org="ai-warevo", exclude=["vpsqa"]),
                pool,
                Gh("engineer-test-token", "reviewer-test-token"),
                cast(Scanner, scanner),
                control,
                notify,
                alert,
                stop,
                provider_env={"DEEPSEEK_API_KEY": "worker-test-key"},
                model_default="deepseek/deepseek-flash#high",
                model_escalated="deepseek/deepseek-v4-pro#high",
            )
            assert scanner.seen == [101]
            final = await get_task(pool, task.id)
            assert final is not None and final.state is State.READY and final.attempts == 1
        finally:
            await pool.close()

    asyncio.run(scenario())


def test_worker_ignores_terminal_review_feedback(tmp_path: Path, clean_db: str) -> None:
    settings = _settings(clean_db, tmp_path)

    async def scenario() -> None:
        pool = await create_pool(clean_db)
        try:
            task = await insert_task(
                pool, repo=REPO, kind="issue", number=1, state=State.DONE, pr_number=7
            )
            assert task is not None
            stop = asyncio.Event()
            trigger = Trigger(
                source="T2",
                repo=REPO,
                kind="issue",
                number=1,
                task_id=task.id,
                author="loktionov129",
                comment_id=101,
                body="late feedback",
                review_state="CHANGES_REQUESTED",
            )
            scanner = TriggerScanner([trigger], stop)
            control = Control()

            async def notify(_task: Task, _note: str | None) -> None:
                raise AssertionError("terminal task must not run")

            async def alert(kind: str, _text: str) -> None:
                raise AssertionError(f"unexpected alert {kind}")

            await _worker_loop(
                settings,
                ReposConfig(org="ai-warevo", exclude=["vpsqa"]),
                pool,
                Gh("engineer-test-token", "reviewer-test-token"),
                cast(Scanner, scanner),
                control,
                notify,
                alert,
                stop,
                provider_env={"DEEPSEEK_API_KEY": "worker-test-key"},
                model_default="deepseek/deepseek-flash#high",
                model_escalated="deepseek/deepseek-v4-pro#high",
            )
            assert scanner.seen == []
            final = await get_task(pool, task.id)
            assert final is not None and final.state is State.DONE
        finally:
            await pool.close()

    asyncio.run(scenario())


def test_select_resume_groups_by_task_and_state(clean_db: str) -> None:
    async def scenario() -> None:
        pool = await create_pool(clean_db)
        try:
            blocked = await insert_task(
                pool, repo=REPO, kind="issue", number=1, state=State.BLOCKED
            )
            ready = await insert_task(
                pool, repo=REPO, kind="issue", number=2, state=State.READY, pr_number=7
            )
            done = await insert_task(
                pool, repo=REPO, kind="issue", number=3, state=State.DONE, pr_number=8
            )
            assert blocked is not None and ready is not None and done is not None
            answer = Trigger(
                source="T4",
                repo=REPO,
                kind="issue",
                number=1,
                task_id=blocked.id,
                author="loktionov129",
                comment_id=201,
                body="answer",
            )
            first = Trigger(
                source="T2",
                repo=REPO,
                kind="issue",
                number=2,
                task_id=ready.id,
                author="loktionov129",
                comment_id=101,
                body="one",
                review_state="CHANGES_REQUESTED",
            )
            second = Trigger(
                source="T2",
                repo=REPO,
                kind="issue",
                number=2,
                task_id=ready.id,
                author="loktionov129",
                comment_id=102,
                body="two",
                review_state="COMMENTED",
            )
            stale = Trigger(
                source="T2",
                repo=REPO,
                kind="issue",
                number=3,
                task_id=done.id,
                author="loktionov129",
                comment_id=301,
                body="late",
                review_state="CHANGES_REQUESTED",
            )
            selected = await _select_resume(pool, [answer, first, second, stale])
            assert selected is not None
            task, group = selected
            assert task.id == blocked.id and [item.comment_id for item in group] == [201]
            selected = await _select_resume(pool, [first, second, stale])
            assert selected is not None
            task, group = selected
            assert task.id == ready.id
            assert [item.comment_id for item in group] == [101, 102]
        finally:
            await pool.close()

    asyncio.run(scenario())


def test_pick_new_task_skips_repositories_with_open_pull_requests(clean_db: str) -> None:
    gated = {REPO: frozenset({18}), "other": frozenset({9})}

    async def scenario() -> None:
        pool = await create_pool(clean_db)
        try:
            held_issue = await insert_task(pool, repo=REPO, kind="issue", number=1)
            other = await insert_task(pool, repo="other", kind="issue", number=2)
            assert held_issue is not None and other is not None
            ungated = await _pick_new_task(pool, ScanResult([], {}))
            assert ungated is not None and ungated.id == held_issue.id
            picked = await _pick_new_task(pool, ScanResult([], {REPO: frozenset({18})}))
            assert picked is not None and picked.id == other.id
            assert await _pick_new_task(pool, ScanResult([], gated)) is None
            # Work on an existing pull request stays pickable while its repository is gated.
            pull = await insert_task(pool, repo=REPO, kind="pr", number=3, pr_number=3)
            assert pull is not None
            resumed = await _pick_new_task(pool, ScanResult([], gated))
            assert resumed is not None and resumed.id == pull.id
        finally:
            await pool.close()

    asyncio.run(scenario())


def test_pick_new_task_prefers_work_on_an_open_pull_request(clean_db: str) -> None:
    """Continuing an open pull request outranks fresh intake, even from another repository."""

    async def scenario() -> None:
        pool = await create_pool(clean_db)
        try:
            fresh = await insert_task(pool, repo="other", kind="issue", number=1)
            stopped = await insert_task(
                pool, repo=REPO, kind="issue", number=2, state=State.STOPPED, pr_number=18
            )
            assert fresh is not None and stopped is not None
            requeued = await requeue(pool, stopped.id)
            assert requeued.id > fresh.id
            picked = await _pick_new_task(pool, ScanResult([], {REPO: frozenset({18})}))
            assert picked is not None and picked.id == requeued.id
            # Without an open pull request to continue, intake stays oldest first.
            idle = await _pick_new_task(pool, ScanResult([], {}))
            assert idle is not None and idle.id == fresh.id
        finally:
            await pool.close()

    asyncio.run(scenario())


def test_pick_new_task_requeues_issue_whose_own_pr_is_open(clean_db: str) -> None:
    """A stopped task retried while its own draft PR is still open must not deadlock."""

    async def scenario() -> None:
        pool = await create_pool(clean_db)
        try:
            stopped = await insert_task(
                pool, repo=REPO, kind="issue", number=1, state=State.STOPPED, pr_number=18
            )
            stranger = await insert_task(pool, repo=REPO, kind="issue", number=2)
            assert stopped is not None and stranger is not None
            gate = ScanResult([], {REPO: frozenset({18})})
            assert await _pick_new_task(pool, gate) is None
            requeued = await requeue(pool, stopped.id)
            assert requeued.state is State.NEW
            picked = await _pick_new_task(pool, gate)
            assert picked is not None and picked.id == requeued.id
        finally:
            await pool.close()

    asyncio.run(scenario())


class GateScanner:
    """Reports an open pull request in REPO on every poll."""

    def __init__(self, stop: asyncio.Event) -> None:
        self._stop = stop
        self.calls = 0

    async def scan(self) -> ScanResult:
        self.calls += 1
        if self.calls == 2:
            self._stop.set()
        return ScanResult(triggers=[], open_prs={REPO: frozenset({18})})

    async def mark_seen(self, trigger: Trigger) -> None:
        raise AssertionError("no trigger should be acknowledged")


def test_worker_holds_queued_task_while_pull_request_is_open(tmp_path: Path, clean_db: str) -> None:
    settings = _settings(clean_db, tmp_path)

    async def scenario() -> None:
        pool = await create_pool(clean_db)
        try:
            task = await insert_task(pool, repo=REPO, kind="issue", number=1)
            assert task is not None
            stop = asyncio.Event()
            scanner = GateScanner(stop)
            control = Control()

            async def notify(_task: Task, _note: str | None) -> None:
                raise AssertionError("gated task must not start")

            async def alert(kind: str, _text: str) -> None:
                raise AssertionError(f"unexpected alert {kind}")

            await _worker_loop(
                settings,
                ReposConfig(org="ai-warevo", exclude=["vpsqa"]),
                pool,
                Gh("engineer-test-token", "reviewer-test-token"),
                cast(Scanner, scanner),
                control,
                notify,
                alert,
                stop,
                provider_env={"DEEPSEEK_API_KEY": "worker-test-key"},
                model_default="deepseek/deepseek-flash#high",
                model_escalated="deepseek/deepseek-v4-pro#high",
            )
            assert scanner.calls == 2
            final = await get_task(pool, task.id)
            assert final is not None and final.state is State.NEW and final.attempts == 0
        finally:
            await pool.close()

    asyncio.run(scenario())
