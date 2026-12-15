# Confirm DeepSeek 402/429/transport error strings

**Status: pending.**

## Why

`failures.provider_error_kind` classifies provider failures from text: 402 and
`Insufficient Balance` as billing, 429/free-limit as rate limit, and timeout/connection
markers as transport. The tests use generic strings, and the old plan noted that the exact
strings from the live provider had not been observed. DeepSeek is now the active
provider. A wrong classification can retry a billing failure or stop a task on a
transient error.

## Acceptance criteria

1. Capture the actual OpenCode/DeepSeek failure text for a billing error, a rate limit,
   and a transport failure. Prefer naturally occurring output or a documented provider
   payload; do not deliberately drain billing or hammer the provider to produce one.
2. Add those strings to `tests/test_failures.py` and confirm `provider_error_kind`
   returns `billing`, `rate_limit` or `transport`.
3. Adjust the matching in `src/vlooper/failures.py` only where the observed strings are
   not classified. Billing still blocks intake and alerts; rate-limit and transport still
   get the single orchestrator retry before stopping.
4. Existing tests pass (`make ci`). The captured evidence is recorded in the commit or a
   comment, and this task is removed.

## Files

- `src/vlooper/failures.py`
- `tests/test_failures.py`

## Dependencies

- Live/provider access for the error text (owner); secrets never appear in this repo or
  in task text.

## Out of scope

- Changing providers, retry policy or billing configuration.
