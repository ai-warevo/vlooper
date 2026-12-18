# Bring the oversized modules back under 300 lines and enforce the limit

**Status: pending.**

## Why

AGENTS.md §2 says source files stay under 300 lines, and three are already over:
`src/vlooper/db.py` (321), `src/vlooper/pipeline/delivery.py` (315),
`src/vlooper/pipeline/task.py` (303). Nothing catches this: `make ci` runs ruff, mypy and pytest,
and none of them look at file length, so the rule currently holds only by memory. Splitting later
is harder, which is exactly how these three got there.

`db.py` and `task.py` are also the two files every change touches — the queue queries, the run
rows, the hint store, `_ALLOWED`, `transition`, `task_lease`, `recover`. Length there is a review
cost for every future task, not just a style number.

## Acceptance criteria

1. A new test asserts every `src/vlooper/**/*.py` is under 300 lines, so the §2 rule is enforced
   by `make ci` instead of by discipline. It reads files only — no database, no fixtures.
2. `db.py` drops under the limit by moving cohesive groups out, not by shrinking formatting: the
   hint/kv store (`add_hint`, `kv_get`, `kv_set`, `kv_pop`, `_hint_list`, `archive_hints`,
   `pop_hints`, `hint_history`) and the run-row helpers (`start_run`, `finish_run`,
   `set_run_check_output`, `interrupt_open_runs`, `record_attempt`) are separate responsibilities
   from pool/migration/task-row access. Same module layout (`src/vlooper/`), no new layer.
3. `pipeline/delivery.py` drops under the limit by extracting PR metadata assembly
   (`Details`/`Prepared` construction, `details`, `_default_branch`) or by deleting the thin
   `safe`/`subject` wrappers in favour of the existing `pipeline/report.py` functions — choose the
   smaller of the two and say which in the commit message.
4. `pipeline/task.py` needs only a small margin: move `recover`, `_recover_wip` and `_prune`
   (crash recovery and workspace retention, a distinct responsibility) into a sibling module in
   `src/vlooper/pipeline/`.
5. Pure movement: no behaviour, SQL, signature or state-machine change, no new dependency, no
   re-export shim that keeps two import paths alive. Callers are updated to the new module.
6. `make ci` passes with the same test count and results as before, plus the new length test.

## Files

- `src/vlooper/db.py` and the modules split from it
- `src/vlooper/pipeline/delivery.py`
- `src/vlooper/pipeline/task.py`
- `tests/test_layout.py` (new)

## Dependencies

- None. Land it before tasks that add behaviour to `db.py` or `task.py`, so they do not widen the
  breach first.

## Out of scope

- Renaming existing modules, changing function signatures for taste, splitting `metrics.py` or any
  file already under the limit, and adding a formatter or linter plugin to enforce length.
