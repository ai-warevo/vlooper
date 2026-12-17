"""PR cards for Telegram: list, card and the approve / request-changes / merge actions."""

from dataclasses import dataclass

import asyncpg
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from vlooper.config import Settings
from vlooper.db import get_task, tasks_with_pr
from vlooper.github.client import Gh, GhAuthError, GhError, TokenRole
from vlooper.github.review import PRView, fetch_pr_view, mark_ready, merge_pr, post_review
from vlooper.logging import redact
from vlooper.models import State, Task
from vlooper.state import MERGE_WAIT_STATES, InvalidTransition, transition
from vlooper.telegram.views import Reply

_BODY_LIMIT = 3500
_LIST_LIMIT = 10


@dataclass(frozen=True, slots=True)
class PrAction:
    """Parsed `pr:<task_id>:<action>` callback data."""

    task_id: int
    action: str


def parse_callback(data: str) -> PrAction | None:
    parts = data.split(":")
    if len(parts) != 3 or parts[0] != "pr" or not parts[1].isdigit():
        return None
    return PrAction(task_id=int(parts[1]), action=parts[2])


def _button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def _status_line(view: PRView) -> str:
    parts = [view.state]
    if view.is_draft:
        parts.append("draft")
    parts.append(f"review: {view.review_decision or 'none'}")
    if view.checks_pass or view.checks_fail:
        parts.append(f"CI {view.checks_pass}✓ {view.checks_fail}✗")
    elif view.checks_pending:
        parts.append("CI pending")
    return " · ".join(parts)


def pr_card_keyboard(task_id: int, view: PRView, *, pending: bool = False) -> InlineKeyboardMarkup:
    if pending:
        return InlineKeyboardMarkup(inline_keyboard=[[_button("Cancel", f"pr:{task_id}:cancel")]])
    rows = [
        [
            _button("Approve", f"pr:{task_id}:approve"),
            _button("Request changes", f"pr:{task_id}:changes"),
        ]
    ]
    rows.append([_button("Merge", f"pr:{task_id}:merge"), _button("Refresh", f"pr:{task_id}:view")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def pr_card_text(task: Task, view: PRView) -> str:
    body = view.body if len(view.body) <= _BODY_LIMIT else view.body[:_BODY_LIMIT] + "…"
    lines = [
        f"Task #{task.id} — {task.repo} {task.kind} #{task.number} — {task.state.value}",
        f"PR #{view.number} — {_status_line(view)}",
        "",
        view.title,
        "",
        body or "(no description)",
        "",
        view.url or "(no URL)",
    ]
    return redact("\n".join(lines))


async def pr_card_reply(pool: asyncpg.Pool, gh: Gh, settings: Settings, task: Task) -> Reply:
    try:
        view = await fetch_pr_view(gh, task.repo, settings.org, task.pr_number or 0)
    except GhError as exc:
        return Reply(f"Could not load PR for task #{task.id}: {redact(str(exc))}")
    return Reply(pr_card_text(task, view), pr_card_keyboard(task.id, view))


async def pr_list_text(pool: asyncpg.Pool, gh: Gh, settings: Settings) -> str:
    tasks = await tasks_with_pr(pool)
    waiting = sorted((t for t in tasks if t.state in MERGE_WAIT_STATES), key=lambda t: t.id)
    rest = sorted((t for t in tasks if t.state not in MERGE_WAIT_STATES), key=lambda t: -t.id)
    lines: list[str] = []
    for task in (waiting + rest)[:_LIST_LIMIT]:
        number = task.pr_number or 0
        try:
            view = await fetch_pr_view(gh, task.repo, settings.org, number)
            lines.append(f"#{task.id} {task.repo} PR#{number} — {_status_line(view)}")
        except GhError as exc:
            lines.append(f"#{task.id} {task.repo} PR#{number} — error: {redact(str(exc))}")
    if not lines:
        return "No tracked pull requests."
    return redact("\n".join(lines))


def _permission_hint(exc: GhError) -> str:
    text = (exc.stderr or str(exc)).lower()
    if isinstance(exc, GhAuthError) or "403" in text or "forbidden" in text:
        return " The reviewer token lacks access; update GH_TOKEN_REVIEWER in vpsqa."
    return ""


async def _task(pool: asyncpg.Pool, task_id: int) -> Reply | Task:
    task = await get_task(pool, task_id)
    if task is None:
        return Reply("No task found.")
    if task.pr_number is None:
        return Reply(f"Task #{task.id} has no pull request yet.")
    return task


async def handle_pr_callback(
    pool: asyncpg.Pool, gh: Gh, settings: Settings, parsed: PrAction
) -> list[Reply]:
    found = await _task(pool, parsed.task_id)
    if isinstance(found, Reply):
        return [found]
    task = found
    try:
        view = await fetch_pr_view(gh, task.repo, settings.org, task.pr_number or 0)
    except GhError as exc:
        return [Reply(f"Could not load PR: {redact(str(exc))}")]
    if parsed.action == "view":
        return [Reply(pr_card_text(task, view), pr_card_keyboard(task.id, view))]
    if parsed.action == "approve":
        return [_ask_confirm(task.id, view, "approve")]
    if parsed.action == "merge":
        return [_ask_confirm(task.id, view, "merge")]
    if parsed.action in {"approve!", "merge!"}:
        return await _execute(pool, gh, settings, task, view, parsed.action[:-1])
    return [Reply("Unknown PR action.")]


def _ask_confirm(task_id: int, view: PRView, action: str) -> Reply:
    if action == "approve":
        question = f"Approve PR #{view.number} — {view.title}?"
        yes = "Yes, approve"
    else:
        question = (
            f"Merge PR #{view.number} into {view.base_ref or 'the base branch'}?\n"
            f"{_status_line(view)}"
        )
        yes = "Yes, merge"
    return Reply(
        question,
        InlineKeyboardMarkup(
            inline_keyboard=[
                [_button(yes, f"pr:{task_id}:{action}!")],
                [_button("Cancel", f"pr:{task_id}:cancel")],
            ]
        ),
    )


async def _execute(
    pool: asyncpg.Pool,
    gh: Gh,
    settings: Settings,
    task: Task,
    view: PRView,
    action: str,
) -> list[Reply]:
    if view.state != "OPEN":
        return [Reply(f"PR #{view.number} is {view.state or 'unavailable'}; nothing to do.")]
    if action == "merge" and (view.is_draft or view.review_decision != "APPROVED"):
        return [Reply("Merge needs an approved, non-draft PR. Press Approve first.")]
    try:
        if action == "approve":
            await post_review(
                gh,
                task.repo,
                settings.org,
                view.number,
                "approve",
                "Approved from Telegram.",
                role=TokenRole.REVIEWER,
            )
            if view.is_draft:
                await mark_ready(gh, task.repo, settings.org, view.number, role=TokenRole.REVIEWER)
        else:
            await merge_pr(
                gh,
                task.repo,
                settings.org,
                view.number,
                method=settings.merge_method,
                role=TokenRole.REVIEWER,
            )
    except GhError as exc:
        return [Reply(f"GitHub refused: {redact(str(exc))}.{_permission_hint(exc)}")]
    return await _after_action(pool, gh, settings, task, view, action)


async def _after_action(
    pool: asyncpg.Pool,
    gh: Gh,
    settings: Settings,
    task: Task,
    view: PRView,
    action: str,
) -> list[Reply]:
    if action == "merge":
        await _finish_merged(pool, task)
        note = f"Merged PR #{view.number}. Task #{task.id} -> DONE."
    else:
        note = f"Approved PR #{view.number}."
    fresh = await get_task(pool, task.id)
    target = fresh or task
    try:
        card = await fetch_pr_view(gh, task.repo, settings.org, view.number)
    except GhError:
        return [Reply(note)]
    return [Reply(f"{note}\n\n{pr_card_text(target, card)}")]


async def _finish_merged(pool: asyncpg.Pool, task: Task) -> None:
    """Mirror maintenance.poll_merges so the owner sees the task finish immediately."""
    if task.state not in MERGE_WAIT_STATES:
        return
    try:
        if task.state is State.READY:
            await transition(pool, task.id, State.AWAITING_MERGE)
        await transition(pool, task.id, State.DONE)
    except InvalidTransition:
        pass


async def request_changes_reply(
    pool: asyncpg.Pool, gh: Gh, settings: Settings, task: Task, comment: str
) -> list[Reply]:
    if task.pr_number is None:
        return [Reply(f"Task #{task.id} has no pull request yet.")]
    try:
        view = await fetch_pr_view(gh, task.repo, settings.org, task.pr_number)
    except GhError as exc:
        return [Reply(f"Could not load PR: {redact(str(exc))}")]
    if view.state != "OPEN":
        return [Reply(f"PR #{view.number} is {view.state or 'unavailable'}; nothing to do.")]
    try:
        await post_review(
            gh,
            task.repo,
            settings.org,
            view.number,
            "request_changes",
            comment,
            role=TokenRole.REVIEWER,
        )
    except GhError as exc:
        return [Reply(f"GitHub refused: {redact(str(exc))}.{_permission_hint(exc)}")]
    note = (
        f"Changes requested on PR #{view.number}."
        " When the task waits for merge, the feedback starts a fix round."
    )
    return [Reply(note), Reply(pr_card_text(task, view), pr_card_keyboard(task.id, view))]
