# Alert the owner when the reviewer requests changes

**Status: pending.**

## Why

`Reviewer.review_loop` alerts on nothing but the terminal states. When `senior-architect`
returns `request_changes`, the only visible effects are a `FIXING_REVIEW` status card (throttled
edit of one message) and the review body posted to GitHub by `github.review.post_review`. The
owner cannot open GitHub from the current phone — that constraint is the premise of
`todo/pr-control-from-telegram.md` — so a rejected round is exactly the moment the unattended
loop goes quiet: no message says the reviewer objected, what it objected to, or that another fix
round and more money are being spent.

The approved case already alerts (`ready` in `Notifier.notify_task`, commit `e60aafc`); this is
the symmetric half.

## Acceptance criteria

1. `Reviewer.review_loop` sends one alert on the rejection path, before `_fix_and_push`, through
   the existing `TaskPipeline._alert` callback — no new config field, no new notifier, no new
   state. Null-guard the callback the way `TaskPipeline._billing_alert` does.
2. Kind is `changes_requested`. Text names the task id, the pull request link, the round as
   `round <review_rounds>/<settings.max_review_rounds>`, and the review body. The body is already
   sanitized by `Reviewer._safe` before `post_review`; reuse that value, do not pass raw agent
   text, and do not add a second truncation helper — `Notifier.send` chunks long messages.
3. No duplicate messages: the rejection alert fires once per rejected round; the `STOPPED` alert
   from `Notifier.notify_task` still carries the `review_rounds` exhaustion case, so the
   max-rounds path must not emit `changes_requested` as well. `READY`, `DONE` and the T2
   `feedback_loop` entry are unchanged — the owner wrote that comment themselves.
4. Test in `tests/test_pipeline_review.py` using the `alert=` parameter of the pipeline fixture:
   a rejecting reviewer produces exactly one `changes_requested` alert containing the review body
   and the round counter; an approving reviewer produces none. `make ci` passes.

## Files

- `src/vlooper/pipeline/reviewer.py`
- `tests/test_pipeline_review.py`

## Dependencies

- None. `TaskPipeline._alert` is already wired to `Notifier.alert` in `__main__._serve`.

## Out of scope

- Showing the review body in `/pr` or `/prs`, review-round telemetry, changing verdict parsing or
  `max_review_rounds` defaults.
