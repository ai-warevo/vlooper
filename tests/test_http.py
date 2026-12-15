import asyncio
from decimal import Decimal
from typing import cast

import asyncpg
from aiohttp.test_utils import TestClient, TestServer

from vlooper.db import create_pool
from vlooper.http import create_app
from vlooper.metrics import Metrics, render_metrics


class _FakePool:
    def __init__(self, ok: bool) -> None:
        self._ok = ok

    async def fetchval(self, query: str) -> object:
        if not self._ok:
            raise OSError("database down")
        return 1

    async def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        if not self._ok:
            raise OSError("database down")
        if "FROM tasks" in query:
            return [{"state": "DONE", "total": 2}]
        if "SUM(cost_usd)" in query:
            return [{"role": "implement", "total": Decimal("1.25")}]
        if "EXTRACT(EPOCH" in query:
            return [{"role": "implement", "seconds": 12.5}]
        if "GROUP BY reason" in query:
            return [{"reason": "steps", "total": 1}]
        return []


def test_health_ok_and_metrics() -> None:
    async def scenario() -> None:
        metrics = Metrics()
        metrics.record_event("step_finish")
        metrics.record_event("step_finish")
        metrics.record_poll(0.2)
        app = create_app(cast(asyncpg.Pool, _FakePool(ok=True)), metrics)
        async with TestClient(TestServer(app)) as client:
            response = await client.get("/health")
            assert response.status == 200
            assert await response.json() == {"status": "ok"}
            response = await client.get("/metrics")
            assert response.status == 200
            text = await response.text()
            assert "vlooper_up 1" in text
            assert 'vlooper_tasks{state="DONE"} 2' in text
            assert 'vlooper_cost_usd_total{role="implement"} 1.25' in text
            assert 'vlooper_opencode_events_total{type="step_finish"} 2' in text
            assert 'vlooper_run_duration_seconds_count{role="implement"} 1' in text
            assert "vlooper_github_poll_seconds_count 1" in text
            assert 'vlooper_guard_trips_total{reason="steps"} 1' in text

    asyncio.run(scenario())


def test_metrics_query_the_database(clean_db: str) -> None:
    async def scenario() -> None:
        pool = await create_pool(clean_db)
        try:
            task_id = await pool.fetchval(
                "INSERT INTO tasks (repo, kind, number, state) VALUES ($1, $2, $3, $4) "
                "RETURNING id",
                "demo",
                "issue",
                1,
                "DONE",
            )
            await pool.execute(
                "INSERT INTO runs (task_id, role, started_at, finished_at, cost_usd, reason) "
                "VALUES ($1, 'implement', now() - interval '5 seconds', now(), 0.5, 'steps')",
                task_id,
            )
            text = await render_metrics(pool, Metrics())
            assert 'vlooper_tasks{state="DONE"} 1' in text
            assert 'vlooper_cost_usd_total{role="implement"} 0.500000' in text
            assert 'vlooper_run_duration_seconds_count{role="implement"} 1' in text
            assert 'vlooper_guard_trips_total{reason="steps"} 1' in text
        finally:
            await pool.close()

    asyncio.run(scenario())


def test_health_reports_database_failure() -> None:
    async def scenario() -> None:
        app = create_app(cast(asyncpg.Pool, _FakePool(ok=False)), Metrics())
        async with TestClient(TestServer(app)) as client:
            response = await client.get("/health")
            assert response.status == 503

    asyncio.run(scenario())
