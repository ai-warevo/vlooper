# vLooper v2

Autonomous AI engineer for the `ai-warevo` GitHub organization. It watches issues and pull
requests, implements the work with OpenCode in a fork, runs local checks, opens a draft pull
request, gets an automated review, and hands the PR to the owner for merge. Telegram is the
pager and the remote control.

v2 is a rewrite. The v1 tree is preserved in history under the `v1-final` tag.

## Documentation

* [AGENTS.md](AGENTS.md) — engineering rules for this repository.
* [todo/](todo/) — the local backlog: one task per file. Open repository issues stay on
  GitHub.
* [docs/OPENCODE-SPIKE.md](docs/OPENCODE-SPIKE.md) — the OpenCode V2 2.5.1 spike: CLI,
  event stream, cost and config behaviour.

## Status

vLooper v2 is implemented and deployed. Production runs the image from `VERSION` inside
the `vpsqa` stack.

The GitHub layer (PR #35) provides an async `gh` wrapper with per-role tokens and
rate-limit mapping, the T1–T4 scanner with author whitelist and watermarks,
fork/clone/fetch/rebase/push helpers, draft PR create/reuse, reviewer posting, merge
polling and the `ci_available` preflight.

The OpenCode runner provides the pinned V2 invocation, a filtered child environment,
streaming NDJSON events with a redacted zstd transcript, cost/token accounting, and
SIGTERM→SIGKILL abort. It also includes the loop guards (wall clock, steps, file progress,
repeated tool input, tokens, repeated failures) and the implement/fix/review prompt
templates.

The task pipeline and worker loop cover the full path: issue or PR task → workspace →
OpenCode implementation → detected local checks → bounded fix rounds → commit, rebase and
force-push to the fork → draft PR. They persist transitions, agent runs, check output tails
and the OpenCode session; a single advisory-lock lease serialises work; a crash recovery
pass stops interrupted tasks and pushes their WIP branch and draft PR, but only when the run
produced changes — a cancelled redeploy leaves no empty pull request to block the repository.
New issue work waits
behind the merge queue: a repository that still holds an open pull request gets no queued
issue until that pull request is merged or closed, so two change sets cannot collide. Work on
an already open pull request is the priority: a task whose own draft PR is still open is
picked before fresh intake, even from another repository. Tasks about an existing pull request
keep running — including a stopped issue retried while its own draft PR is still open — as do
review fix rounds and blocked-issue answers.

The automated review loop uses the built-in `plan` agent to review the full diff on the
escalated model; one malformed JSON answer is re-asked, and the verdict is posted as a
real GitHub review with the reviewer token. Requested changes go back through the
implementer session, local checks, a new push and a fresh review; the PR becomes ready only
on approval, bounded by `MAX_REVIEW_ROUNDS`, and a reviewer that edits the workspace has its
changes discarded and recorded. Merge polling finishes waiting tasks once a human merges
the PR.

The Telegram control surface uses aiogram long polling with a deny-all middleware for the
owner's private chat, the `/new` repository picker with issue creation and task queueing,
one throttled status card per task with stop/retry/open-PR buttons, `/logs` tails,
`/cost`, `/queue`, `/pause` and `/resume`, `/hint`, `/retry`, `/digest` and the rest of the
command set. PR review also happens from Telegram: `/prs` lists tracked pull requests with
their live state and `/pr [id]` shows a PR card (title, description, review decision and
check counts) with Approve, Request changes and Merge buttons. All PR actions run with the
reviewer token; merge requires an approved, non-draft PR, uses `MERGE_METHOD`
(default `merge`) and needs that token to have write access to the repository — otherwise
the bot answers with a hint to update `GH_TOKEN_REVIEWER` in the vault. A Telegram
request-changes review becomes a T2 fix round for tasks waiting for merge. Digests are
scheduled at `DIGEST_TIMES` in the configured `TZ`,
stopped/failed/crash alerts are sent, a `ready` alert is sent when the reviewer approves a
round and the draft PR is marked ready for review, and owner hints are stored in `kv` and
injected into the next implement/fix prompt. The auth/billing/disk alert triggers are part
of hardening.
The worker also consumes T2 owner feedback on waiting PRs (marks the PR draft, runs a fix
round, checks, pushes and re-reviews) and T4 answers on blocked issues (adds the answer as
a hint and resumes implementation). The implementer blocks by ending its final message
with `VLOOPER_BLOCKED: <question>`; vLooper posts the question on the issue, marks earlier
comments processed, alerts Telegram and keeps the workspace until the owner answers.
Reviewer-posted reviews are recorded as processed so the bot never feeds on its own
review output.

Hardening includes: a DeepSeek 402 stops the current task with a `billing` alert and
blocks new intake, a 429 or transport failure is retried once at the orchestrator level
before stopping, and a GitHub 401/403 blocks intake with an alert while a GitHub rate
limit backs off until its reset time. A maintenance loop enforces the 7-day/10-workspace
and 7-day transcript retention, blocks intake and alerts when free disk is below 5 GiB,
and unblocks when space returns. The local Compose service has memory and pid limits and
receives the proxy variables. Open work is tracked in [todo/](todo/).

## Development

Requirements: `uv` and Docker with Compose, Python 3.12 (`.python-version`).

```bash
make db-up    # local Postgres on 127.0.0.1:5433: vlooper_db + vlooper_test
make ci       # ruff, mypy, pytest (migration test uses VLOOPER_TEST_DB_DSN)
make up       # build and start Postgres + vlooper on 127.0.0.1:8090
curl http://127.0.0.1:8090/health
curl http://127.0.0.1:8090/metrics
make down
```

`make ci` defaults to the local test database
`postgresql://vlooper:vlooper@127.0.0.1:5433/vlooper_test`; set `VLOOPER_TEST_DB_DSN` to
override it. The test refuses to run against a database whose name does not end in `_test`.

Configuration comes from the environment; missing required values fail at startup.
`DB_DSN`, `GH_TOKEN_ENGINEER`, `GH_TOKEN_REVIEWER`, `TG_BOT_TOKEN`,
`TG_ALLOWED_USER_IDS` and `TG_CHAT_ID` are required. Other fields include
`HTTP_PORT`, `LOG_LEVEL`, `ORG`, the three login names, `REPOS_PATH`, `DATA_DIR`,
`WORKSPACE_DIR`, `MODEL_PROVIDERS_PATH`, `MAX_FIX_ROUNDS`,
`MAX_REVIEW_ROUNDS`, `CHECK_TIMEOUT`, `POLL_INTERVAL`, `TZ`, `DIGEST_TIMES` and the loop
limits.

The release image carries the combined C++23 toolchain (GCC 15, Clang 22 with libstdc++
and libc++, CMake 4.5, Ninja and Conan 2). Its public-ConanCenter cache lives at
`CONAN_HOME=/opt/conan2` on a persistent named volume: the first project build populates
it and later tasks reuse it, including across image updates. Compiler outputs are cached
by ccache in `/opt/ccache`; each task sets `CCACHE_BASEDIR` to its workspace so objects are
reused across the otherwise different task paths. Go is not installed. The C++
repositories use explicit `repos.yaml` checks; a repository's optional `siblings` list in
that file names dependency checkouts vLooper refreshes before each task, and the checks
run with the project's own presets. See [todo/cpp-environment.md](todo/cpp-environment.md).

Model providers and the active `default_model`/`escalated_model` are defined in one
`providers.yaml` file (mounted at `/etc/vlooper/providers.yaml` in production). Each
provider names the environment variable holding its key in `api_key_env`; secrets stay in
env/vault. Normal provider ids are `deepseek`, `tokenplan` and `zai`, with model references
such as `deepseek/deepseek-flash#high`, `tokenplan/deepseek-v4-pro` and `zai/glm-5.4`.
Only keys of active providers reach OpenCode. A new provider host must also be added to
the egress allowlist in `vpsqa`. See [.env.example](.env.example) and
`deploy/providers.example.yaml`.

`HTTP_PROXY`, `HTTPS_PROXY` and `NO_PROXY` are passed explicitly to `gh`/`git`, OpenCode
and the Telegram client; the production stack supplies them and blocks direct egress.
The complete environment of the final release is listed in [.env.example](.env.example).

Live GitHub checks against the lab repository are skipped unless `VLOOPER_LIVE_REPO` and
`GH_TOKEN_ENGINEER` are set; `GH_TOKEN_REVIEWER` additionally enables the reviewer test:
`VLOOPER_LIVE_REPO=vlooper-test-lab uv run pytest tests/test_github_live.py`.

## Deployment

Production runs inside the `vpsqa` stack: it receives `DB_DSN`, `HTTP(S)_PROXY` and all
secrets from the vpsqa Ansible vault. Those values are never committed here and never
sent to the agent. Deployment, the egress allowlist and secret handling are owned by
[vpsqa](https://github.com/ai-warevo/vpsqa).

## Release

`VERSION` is the image tag (bare `X.Y.Z`). The `on_wfd__release` workflow builds
`deploy/Dockerfile`, smokes the image, and pushes `ghcr.io/ai-warevo/vlooper:<VERSION>` and
`:latest` only from `main`. It builds from `ghcr.io/ai-warevo/ci-cpp23:gcc-15-clang-22`;
build that image from `template_cpp` first when the combined toolchain changes. Bump
`VERSION` in a commit, then run the workflow manually. The package becomes public once, by
hand, after the first push; the vpsqa stack pulls it without credentials.
