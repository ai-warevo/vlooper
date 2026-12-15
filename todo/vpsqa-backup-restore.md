# Demonstrate backup and restore for vLooper's database

**Status: pending.** The implementation belongs to `vpsqa`.

## Why

The delivered v2 plan required a demonstrated backup and restore. Database backups are
owned by the `vpsqa` stack, not vLooper. On 2026-12-16 the `vpsqa` repository had no
`backup/` directory: `backup.sh` and `restore.sh` were absent and the cron entry was
guarded until they exist. The active `vlooper_db` therefore has no automated backup path.
`vpsqa`'s own PLAN 4.1/4.2 already tracks the implementation; this file tracks the v2
acceptance dependency and its evidence.

## Acceptance criteria

1. The backup/restore work is implemented in `vpsqa` (its PLAN 4.1/4.2 or a narrower
   scope agreed there). Backups cover `vlooper_db`, land in the backup directory, are
   recorded in the `backups` table, and run from cron.
2. A real `vlooper_db` backup is restored into a clean database; the restore shows the
   schema migrations and representative data are present.
3. The restore test is run from the backup files, not against the live database, as
   `vpsqa`'s plan requires.
4. The backup and restore result is recorded in the closing commit or a GitHub comment,
   and this task is removed.
5. No secret, vault content or credential appears in output, commits or the repo.
   `vpsqa` local checks pass for the changed files.

## Files

- `vpsqa`: `backup/`, `Makefile`, the backup cron role, and its docs.
- No vLooper source changes.

## Dependencies

- `vpsqa` PLAN 4.1 and 4.2, and its `backups` table.
- The owner runs the live/vault-backed steps; agents only change local files.

## Out of scope

- Offsite backups (`vpsqa` says they are not implemented).
- Changes to the vLooper PostgreSQL schema or application.
