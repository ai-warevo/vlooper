# PR review and merge from Telegram

The owner cannot open GitHub from the current phone. The Telegram bot must cover the
whole PR loop for tracked tasks:

* `/prs` — list tracked pull requests with a live status line
  (state, draft, reviewDecision, check counts).
* `/pr [task_id]` — a PR card: title, description, status and action buttons.
* Approve (confirm step) — posts an approving review with the reviewer token and
  marks the PR ready if it is still a draft, mirroring the automated reviewer.
* Request changes — asks for a comment, posts a `CHANGES_REQUESTED` review with the
  reviewer token; for tasks in READY/AWAITING_MERGE the existing T2 flow turns it
  into a fix round.
* Merge (confirm step) — refuses unless the PR is open, not a draft and approved;
  then merges with `MERGE_METHOD` (default `merge`) and moves the task to DONE.

All GitHub actions run with `GH_TOKEN_REVIEWER`. If the token lacks write access the
bot surfaces a clear error; issuing a stronger token is a vpsqa vault action.

AGENTS.md §5 is amended: the pipeline never merges; merges happen only at the
owner's explicit Telegram command.
