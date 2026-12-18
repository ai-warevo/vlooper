# Keep only a recent window of GitHub poll latency samples

**Status: pending.**

## Why

`Metrics.polls` is a plain `list[float]`, and the worker loop appends one entry per scan
(`__main__.py` records `time.monotonic() - scan_started` in the `finally` of every
`scanner.scan()`). Nothing ever trims it, so it grows for the whole uptime — at
`poll_interval=60` that is roughly 43k floats a month.

The cost is not only memory: `render_metrics` feeds the whole list to `_histogram`, which rescans
it once per `_BUCKETS` bound plus a `sum()`, so every Prometheus scrape gets more expensive the
longer the process runs. The samples exist to answer "is scanning slow *now*", which a window
answers better than an append-only history — and the dataclass already documents itself as
counters that "survive a single run but not a process restart", so a rolling window matches the
declared semantics instead of narrowing a promise.

## Acceptance criteria

1. `Metrics.polls` becomes a bounded `collections.deque` with a module-level window constant
   (order of a few hundred samples, covering at least several hours at the default
   `poll_interval`). One line plus the constant; no new configuration field (AGENTS.md §1), no
   dependency.
2. `record_poll` keeps clamping negative values to `0.0` and stays safe to call from the worker
   loop as today.
3. `render_metrics` is unchanged apart from iterating the bounded collection: `len()`, iteration
   and the `sum`/`_count` lines keep producing the same numbers for a windowed sample. The
   `vlooper_github_poll_seconds` metric name and help text do not change.
4. Existing assertions still pass untouched: `tests/test_http.py` expects
   `vlooper_github_poll_seconds_count 1` after one `record_poll(0.2)`, and
   `tests/test_worker.py` expects `len(metrics.polls) == 2` after two scans.
5. New check in `tests/test_http.py`: record more samples than the window and assert the count
   equals the window, that the oldest samples are gone, and that the rendered `_sum` matches the
   surviving window. `make ci` passes.

## Files

- `src/vlooper/metrics.py`
- `tests/test_http.py`

## Dependencies

- None. Independent of the other open tasks.

## Out of scope

- Precomputed bucket accumulators, summary metrics, a `runs`-table retention job, and any change
  to the DB-backed `vlooper_tasks`, `vlooper_cost_usd_total` or guard-trip series.
