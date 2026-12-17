"""Telegram command handlers and the /new issue flow."""

import re

import asyncpg
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from vlooper.config import Settings
from vlooper.db import add_hint, get_task, insert_task
from vlooper.github.client import Gh, GhError
from vlooper.github.scanner import Scanner
from vlooper.logging import redact
from vlooper.models import State, Task
from vlooper.state import InvalidTransition, requeue
from vlooper.telegram import pr as pr_actions
from vlooper.telegram import views
from vlooper.telegram.control import Control
from vlooper.telegram.views import Reply

_HELP = """Commands:
/new — choose a repository and create an issue
/status [id] — current state and summary
/pr [id] — PR card: title, description, status and actions
/prs — tracked pull requests and their status
/queue — queued and running tasks
/stop [id] — stop the current task
/retry [id] [hint] — requeue a stopped or failed task
/hint [id] <text> — add a hint for the next agent prompt
/logs [id] [n] — last n transcript lines
/cost — today, this month and current task spend
/pause — stop taking new tasks
/resume — resume intake
/digest — send the digest now
/help — this list"""


def _chunks(text: str, limit: int = 3900) -> list[str]:
    chunks: list[str] = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")
    chunks.append(text)
    return chunks


class Commands:
    def __init__(
        self,
        *,
        pool: asyncpg.Pool,
        settings: Settings,
        gh: Gh,
        scanner: Scanner,
        control: Control,
    ) -> None:
        self._pool = pool
        self._settings = settings
        self._gh = gh
        self._scanner = scanner
        self._control = control
        self._pending: dict[int, str] = {}
        self._review_pending: dict[int, int] = {}

    async def handle_message(self, user_id: int, text: str) -> list[Reply]:
        clean = text.strip()
        if not clean:
            return []
        if clean.startswith("/"):
            token, _, args = clean.partition(" ")
            command = token[1:].split("@", 1)[0].lower()
            return await self._dispatch(command, args.strip())
        repo = self._pending.pop(user_id, None)
        if repo is not None:
            return [await self._create_issue(repo, clean)]
        review_task = self._review_pending.pop(user_id, None)
        if review_task is not None:
            return await self._submit_review_comment(user_id, review_task, clean)
        return [Reply("Use /new to start a task, or /help.")]

    async def handle_callback(self, user_id: int, data: str) -> list[Reply]:
        if data.startswith("stop:"):
            return await self.handle_message(user_id, "/stop " + data[5:])
        if data.startswith("retry:"):
            return await self.handle_message(user_id, "/retry " + data[6:])
        parsed = pr_actions.parse_callback(data)
        if parsed is not None:
            return await self._handle_pr_callback(user_id, parsed)
        if not data.startswith("new:"):
            return []
        repo = data[4:]
        try:
            available = await self._scanner.list_repos()
        except GhError as exc:
            return [Reply(f"Could not list repositories: {redact(str(exc))}")]
        if repo not in available:
            return [Reply("That repository is not available.")]
        self._pending[user_id] = repo
        self._review_pending.pop(user_id, None)
        return [Reply(f"Send the task text for {self._settings.org}/{repo}.")]

    async def _handle_pr_callback(self, user_id: int, parsed: pr_actions.PrAction) -> list[Reply]:
        if parsed.action == "changes":
            task = await self._target(parsed.task_id)
            if task is None or task.pr_number is None:
                return [Reply("That task has no pull request.")]
            self._review_pending[user_id] = task.id
            self._pending.pop(user_id, None)
            return [Reply(f"Send the change-request comment for PR of task #{task.id}.")]
        if parsed.action == "cancel":
            self._review_pending.pop(user_id, None)
            return [Reply("Cancelled.")]
        return await pr_actions.handle_pr_callback(self._pool, self._gh, self._settings, parsed)

    async def _submit_review_comment(self, user_id: int, task_id: int, comment: str) -> list[Reply]:
        task = await get_task(self._pool, task_id)
        if task is None:
            return [Reply("No task found.")]
        return await pr_actions.request_changes_reply(
            self._pool, self._gh, self._settings, task, comment
        )

    async def _dispatch(self, command: str, args: str) -> list[Reply]:
        if command == "new":
            return await self._new()
        if command == "status":
            return await self._status(args)
        if command == "pr":
            return await self._pr_card(args)
        if command == "prs":
            return [Reply(await pr_actions.pr_list_text(self._pool, self._gh, self._settings))]
        if command == "queue":
            return [Reply(await views.queue_text(self._pool, self._control))]
        if command == "stop":
            return self._stop(args)
        if command == "retry":
            return await self._retry(args)
        if command == "hint":
            return await self._hint(args)
        if command == "logs":
            return await self._logs(args)
        if command == "cost":
            return [Reply(await views.cost_text(self._pool, self._settings, self._control))]
        if command == "pause":
            self._control.pause()
            return [Reply("Intake paused. The current task is not interrupted.")]
        if command == "resume":
            self._control.resume()
            return [Reply("Intake resumed.")]
        if command == "digest":
            return [Reply(await views.digest_text(self._pool, self._settings))]
        if command == "help":
            return [Reply(_HELP)]
        return [Reply("Unknown command. Use /help.")]

    async def _new(self) -> list[Reply]:
        try:
            repos = await self._scanner.list_repos()
        except GhError as exc:
            return [Reply(f"Could not list repositories: {redact(str(exc))}")]
        if not repos:
            return [Reply("No repositories are available.")]
        buttons = [
            InlineKeyboardButton(text=repo, callback_data=f"new:{repo}") for repo in repos[:50]
        ]
        rows = [buttons[index : index + 2] for index in range(0, len(buttons), 2)]
        return [Reply("Choose a repository:", InlineKeyboardMarkup(inline_keyboard=rows))]

    async def _create_issue(self, repo: str, text: str) -> Reply:
        title = (text.splitlines()[0].strip() or "vLooper task")[:120]
        try:
            url = await self._gh.run_text(
                [
                    "issue",
                    "create",
                    "--repo",
                    f"{self._settings.org}/{repo}",
                    "--title",
                    title,
                    "--body",
                    text,
                    "--assignee",
                    self._settings.bot_login,
                ]
            )
        except GhError as exc:
            return Reply(f"Could not create the issue: {redact(str(exc))}")
        match = re.search(r"/issues/(\d+)", url)
        if match is None:
            return Reply("Issue was created but its number could not be read.")
        task = await insert_task(self._pool, repo=repo, kind="issue", number=int(match.group(1)))
        queued = f"\nQueued as task #{task.id}." if task is not None else ""
        return Reply(f"Issue created: {url}{queued}")

    async def _target(self, task_id: int | None) -> Task | None:
        target = task_id if task_id is not None else self._control.current_task_id
        if target is None:
            target = await views.latest_task_id(self._pool)
        if target is None:
            return None
        return await get_task(self._pool, target)

    @staticmethod
    def _split_id(args: str) -> tuple[int | None, str]:
        token, _, rest = args.strip().partition(" ")
        if token.isdigit():
            return int(token), rest.strip()
        return None, args.strip()

    async def _status(self, args: str) -> list[Reply]:
        task_id, _ = self._split_id(args)
        task = await self._target(task_id)
        if task is None:
            return [Reply("No task found.")]
        return [Reply(await views.status_text(self._pool, task, self._settings))]

    async def _pr_card(self, args: str) -> list[Reply]:
        task_id, _ = self._split_id(args)
        task_id = task_id if task_id is not None else await views.latest_task_id(self._pool)
        if task_id is None:
            return [Reply("No task found.")]
        task = await get_task(self._pool, task_id)
        if task is None:
            return [Reply("No task found.")]
        if task.pr_number is None:
            return [Reply(f"Task #{task.id} has no pull request yet.")]
        return [await pr_actions.pr_card_reply(self._pool, self._gh, self._settings, task)]

    def _stop(self, args: str) -> list[Reply]:
        task_id, _ = self._split_id(args)
        current = self._control.current_task_id
        if current is None:
            return [Reply("No task is running.")]
        if task_id is not None and task_id != current:
            return [Reply(f"Task #{task_id} is not currently running.")]
        self._control.stop_current()
        return [Reply(f"Stopping task #{current}. A WIP PR will be ensured.")]

    async def _retry(self, args: str) -> list[Reply]:
        task_id, hint = self._split_id(args)
        task = await self._target(task_id)
        if task is None:
            return [Reply("No task found.")]
        if task.state not in {State.STOPPED, State.FAILED, State.CANCELLED}:
            return [Reply(f"Task #{task.id} is {task.state.value}; it was not retried.")]
        if hint:
            await self._add_hint(task.id, hint)
        try:
            await requeue(self._pool, task.id)
        except InvalidTransition:
            return [Reply(f"Task #{task.id} could not be requeued.")]
        paused = " Intake is paused." if self._control.paused else ""
        return [Reply(f"Task #{task.id} requeued.{paused}")]

    async def _hint(self, args: str) -> list[Reply]:
        task_id, hint = self._split_id(args)
        if not hint:
            return [Reply("Usage: /hint [id] <text>")]
        task = await self._target(task_id)
        if task is None:
            return [Reply("No task found.")]
        await self._add_hint(task.id, hint)
        return [Reply(f"Hint added to task #{task.id}.")]

    async def _add_hint(self, task_id: int, hint: str) -> None:
        await add_hint(self._pool, task_id, hint)

    async def _logs(self, args: str) -> list[Reply]:
        tokens = args.split()
        task_id: int | None = None
        count = 40
        if tokens and tokens[0].isdigit():
            task_id = int(tokens.pop(0))
        if tokens and tokens[0].isdigit():
            count = max(1, min(int(tokens.pop(0)), 200))
        task = await self._target(task_id)
        if task is None:
            return [Reply("No task found.")]
        lines = await views.log_tail(self._pool, self._settings, task.id, count)
        if not lines:
            return [Reply(f"No transcript lines for task #{task.id}.")]
        header = f"Task #{task.id}, last {count} lines:\n"
        return [Reply(chunk) for chunk in _chunks(header + "\n".join(lines))]


def help_text() -> str:
    return _HELP
