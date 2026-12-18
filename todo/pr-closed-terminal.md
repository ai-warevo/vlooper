# Stop merge polling when the pull request is closed unmerged

**Status: pending.**

## Why

`maintenance.Maintenance.poll_merges` only reacts to `status.merged`. A pull request closed
without a merge keeps its task in `READY`/`AWAITING_MERGE` forever: `state.transition` allows
`AWAITING_MERGE -> STOPPED`, but nothing calls it. Every poll cycle therefore spends another
`gh pr view` on a dead task, and because both merge-wait states are in `ACTIVE_STATES` ⊂
`PROTECTED_STATES`, `prune_workspaces` and `prune_logs` never reclaim that task's workspace or
transcripts. The leak is permanent and grows with every abandoned PR.

A second, smaller gap in the same loop: when the owner merges manually on GitHub, the task
moves to `DONE` through `transition()` directly, so `_notify` never runs and Telegram shows no
completion message beyond a possibly throttled status card.

## Acceptance criteria

1. `poll_merges` treats a closed-and-not-merged PR (`status.state == "CLOSED"`, not
   `status.merged`) as terminal: transition the task to `STOPPED` with a new
   `StopReason.PR_CLOSED = "pr_closed"` and alert the owner through the existing
   `Maintenance._alert` callback, guarded for `None` exactly like the disk guard.
2. The `DONE` transition in the same loop sends an alert naming the task id and the PR link,
   so a manual merge is visible in Telegram without opening GitHub.
3. `merge` and `READY` behaviour is unchanged: the `READY -> AWAITING_MERGE` step keeps going
   through `transition()` without `_notify`, so the `ready` alert from `Notifier.notify_task`
   does not fire a second time.
4. A task whose `pr_number` is missing, or whose `pr_status` call raises, is skipped or logged
   as today; one failing task must not stop the loop for the others.
5. New test in `tests/test_merge_polling.py`: a tracked task in `AWAITING_MERGE` whose PR
   reports `state="CLOSED", merged=False` ends in `STOPPED` with `last_error = "pr_closed"` and
   produces one `Alert (pr_closed)` message. The existing merged case gains an assertion for the
   `done` alert. `make ci` passes.

## Files

- `src/vlooper/maintenance.py`
- `src/vlooper/state.py`
- `tests/test_merge_polling.py`

## Dependencies

- None. `github.pr.pr_status` already returns `PRStatus.state`, so no new GitHub call is needed.

## Out of scope

- Reopening, recreating or commenting on closed PRs; automatic merging (AGENTS.md §5 keeps
  merges at the owner's explicit `/pr` command); retention changes for other states.
