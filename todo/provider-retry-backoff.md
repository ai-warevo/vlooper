# Wait before the transient provider retry

**Status: pending.**

## Why

`Executor._recorded_run` retries a transient provider failure with no delay at all: after
`retryable_provider_error(result.error)` it logs `retrying transient provider error` and hits
`continue`, starting the second OpenCode run immediately. A 429/free-limit response usually means
"come back later", so the retry re-enters the same wall, writes a second `runs` row with its own
cost, and burns the only retry the task gets. When both attempts fail back-to-back the task stops
with `rate_limit` a few seconds after it started, which is the worst possible outcome for the
unattended week in `todo/v2-acceptance-week.md`: a provider blip that a minute of patience would
have absorbed.

`github.client.retry_delay` exists but is a 1s/2s ladder tuned for transient `gh` errors; a
provider rate limit needs tens of seconds, and changing that shared helper would silently alter
GitHub retry timing. Use a module constant instead.

## Acceptance criteria

1. One module-level constant in `src/vlooper/pipeline/execute.py` (e.g.
   `_PROVIDER_RETRY_DELAY_SECONDS`) and a single awaited wait before the `continue` of the
   transient retry branch. No new configuration field, no new abstraction, no change to
   `github/client.py` or `github/pr.py`.
2. The wait is cancellation-aware: if the `cancel` event passed into `_recorded_run` is set, the
   retry returns without finishing the delay — same shape as `_wait`/`asyncio.wait_for` in
   `__main__.py`, so an owner `/stop` still lands promptly (AGENTS.md §6).
3. Only one retry, as today. `retryable_provider_error` semantics and the billing
   fast-path (`block` + alert, no retry) are unchanged.
4. Extend `tests/test_pipeline_failures.py::test_rate_limited_run_is_retried_once` with a
   recorder around the module's `asyncio.sleep`: exactly one wait, with the configured delay,
   issued before the second run row is created. `test_persistent_rate_limit_stops_after_one_retry`
   keeps passing and gains the same wait assertion (two waits, one per retry slot).
5. `make ci` passes; the recorded `runs` rows and their costs are unchanged apart from timing.

## Files

- `src/vlooper/pipeline/execute.py`
- `tests/test_pipeline_failures.py`

## Dependencies

- `todo/deepseek-error-strings.md` should land first or together: the wait duration is a guess
  until the real provider message is known. If the captured DeepSeek text carries a retry-after
  hint, honouring it replaces the constant.

## Out of scope

- More than one retry, per-error-class delays, exponential growth across task attempts, and any
  change to GitHub-side backoff.
