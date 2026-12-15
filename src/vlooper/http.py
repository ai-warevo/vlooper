"""Internal HTTP server: health and Prometheus metrics."""

import logging

import asyncpg
from aiohttp import web

from vlooper.metrics import Metrics, render_metrics

log = logging.getLogger(__name__)

_POOL: web.AppKey[asyncpg.Pool] = web.AppKey("pool", asyncpg.Pool)
_METRICS: web.AppKey[Metrics] = web.AppKey("metrics", Metrics)


async def health(request: web.Request) -> web.Response:
    try:
        await request.app[_POOL].fetchval("SELECT 1")
    except Exception:
        return web.json_response({"status": "unavailable"}, status=503)
    return web.json_response({"status": "ok"})


async def metrics_view(request: web.Request) -> web.Response:
    try:
        text = await render_metrics(request.app[_POOL], request.app[_METRICS])
    except Exception:
        log.exception("metrics collection failed")
        return web.Response(text="metrics unavailable\n", status=503)
    return web.Response(
        text=text,
        headers={"Content-Type": "text/plain; version=0.0.4; charset=utf-8"},
    )


def create_app(pool: asyncpg.Pool, metrics: Metrics) -> web.Application:
    app = web.Application()
    app[_POOL] = pool
    app[_METRICS] = metrics
    app.router.add_get("/health", health)
    app.router.add_get("/metrics", metrics_view)
    return app
