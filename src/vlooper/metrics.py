"""Prometheus metrics: database state at scrape time plus in-process counters."""

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

import asyncpg

from vlooper.agent.guard import GuardReason
from vlooper.models import State

_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 300.0)
_ROLES = ("implement", "fix", "review")
_EVENT_TYPES = ("step_start", "step_finish", "text", "tool_use", "error", "retry")


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


@dataclass(slots=True)
class Metrics:
    """Counters that survive a single run but not a process restart."""

    events: Counter[str] = field(default_factory=Counter)
    polls: list[float] = field(default_factory=list)

    def record_event(self, kind: str) -> None:
        self.events[kind] += 1

    def record_poll(self, seconds: float) -> None:
        self.polls.append(max(seconds, 0.0))


def _counter(name: str, help_text: str, label: str, values: dict[str, object]) -> list[str]:
    lines = [f"# HELP {name} {help_text}", f"# TYPE {name} counter"]
    for key, value in sorted(values.items()):
        lines.append(f'{name}{{{label}="{_escape(key)}"}} {value}')
    return lines


def _histogram(name: str, help_text: str, groups: dict[str, list[float]]) -> list[str]:
    lines = [f"# HELP {name} {help_text}", f"# TYPE {name} histogram"]
    for labels, samples in sorted(groups.items()):
        for bound in _BUCKETS:
            selector = f'{labels},le="{bound}"' if labels else f'le="{bound}"'
            count = sum(1 for sample in samples if sample <= bound)
            lines.append(f"{name}_bucket{{{selector}}} {count}")
        selector = f'{labels},le="+Inf"' if labels else 'le="+Inf"'
        lines.append(f"{name}_bucket{{{selector}}} {len(samples)}")
        selector = f"{{{labels}}}" if labels else ""
        lines.append(f"{name}_sum{selector} {sum(samples)}")
        lines.append(f"{name}_count{selector} {len(samples)}")
    return lines


async def render_metrics(pool: asyncpg.Pool, metrics: Metrics) -> str:
    """Render the current worker state in the Prometheus text format."""
    task_rows = await pool.fetch("SELECT state, count(*) AS total FROM tasks GROUP BY state")
    tasks = {str(row["state"]): int(row["total"]) for row in task_rows}

    cost_rows = await pool.fetch("SELECT role, SUM(cost_usd) AS total FROM runs GROUP BY role")
    costs: dict[str, object] = {role: Decimal(0) for role in _ROLES}
    for row in cost_rows:
        costs[str(row["role"])] = row["total"]

    duration_rows = await pool.fetch(
        "SELECT role, EXTRACT(EPOCH FROM (finished_at - started_at)) AS seconds "
        "FROM runs WHERE finished_at IS NOT NULL"
    )
    durations: dict[str, list[float]] = {role: [] for role in _ROLES}
    for row in duration_rows:
        durations.setdefault(str(row["role"]), []).append(max(float(row["seconds"]), 0.0))

    guard_rows = await pool.fetch(
        "SELECT reason, count(*) AS total FROM runs WHERE reason = ANY($1::text[]) GROUP BY reason",
        [reason.value for reason in GuardReason],
    )
    guards: dict[str, object] = {reason.value: 0 for reason in GuardReason}
    for row in guard_rows:
        guards[str(row["reason"])] = int(row["total"])

    events: dict[str, object] = {kind: 0 for kind in _EVENT_TYPES}
    events.update(metrics.events)

    lines = [
        "# HELP vlooper_up Whether the worker process is alive.",
        "# TYPE vlooper_up gauge",
        "vlooper_up 1",
        "# HELP vlooper_tasks Tasks by state.",
        "# TYPE vlooper_tasks gauge",
    ]
    for state in State:
        lines.append(f'vlooper_tasks{{state="{state.value}"}} {tasks.get(state.value, 0)}')
    lines += _counter("vlooper_cost_usd_total", "Cost in USD by run role.", "role", costs)
    lines += _histogram(
        "vlooper_run_duration_seconds",
        "Finished run duration in seconds by role.",
        {f'role="{_escape(role)}"': samples for role, samples in durations.items()},
    )
    lines += _counter(
        "vlooper_opencode_events_total",
        "OpenCode NDJSON events by type.",
        "type",
        events,
    )
    lines += _histogram(
        "vlooper_github_poll_seconds",
        "GitHub scan poll latency in seconds.",
        {"": metrics.polls},
    )
    lines += _counter("vlooper_guard_trips_total", "Guard trips by reason.", "reason", guards)
    return "\n".join(lines) + "\n"
