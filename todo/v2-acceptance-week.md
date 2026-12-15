# v2 acceptance — one uninterrupted unattended week

**Status: pending.** The owner deferred the clean week on 2026-12-16.

## Why

Criterion 10 of the v2 acceptance is the only item still open in the handover. The
previous acceptance record is in local git at `git show 8e6b16d:PLAN.md`; the criteria are
at `git show 8e6b16d:SPEC.md`. Production runs the 2.0.10 image with the expanded `/metrics`
and DeepSeek as the active provider, so the remaining claim is a clean week with a real
cost comparison.

## Acceptance criteria

1. The owner records a UTC start time and the starting values: total
   `vlooper_cost_usd_total` (summed over roles), `vlooper_tasks`, used disk space, and the
   vlooper container's `RestartCount` and `StartedAt`.
2. The next 7 × 24 hours run without a vlooper restart, deploy, configuration change or
   manual `/retry`. A human merge of a ready PR is allowed.
3. At least one real task runs during the window with nonzero spend; with no runs the
   cost comparison is 0/0 and does not demonstrate the report.
4. At the end, the same values are captured. `StartedAt` is unchanged and there is no
   crash loop; used disk is still below 50%; the week's log volume is recorded.
5. `abs(vlooper_cost_delta - provider_cost_delta) / provider_cost_delta <= 0.05` for the
   same window, using the DeepSeek provider usage report. The DeepSeek key is used only
   by vLooper during the window.
6. The measurements and the provider comparison are recorded in the closing commit or a
   GitHub issue/PR comment, and this task is removed when criterion 10 is signed off.

## Files

No source changes. The deployment and metrics live in the `vpsqa` stack and the
production container.

## Dependencies

- 2.0.10 deployed with the expanded metrics and DeepSeek as the active provider.
- The owner is available to take the start and end snapshots and the provider report.
- A real assigned issue for the week (required by criterion 3).

## Out of scope

- Code, configuration or provider changes during the window.
- Backup and restore; that is a separate task.
