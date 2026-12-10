# Implementation 014 — A failed hook is never silent

## Core

- `workpull/cli.py` gains `_raise_hook_failure(name,
  result, secret=None, withhold_stderr=False)`, beside
  `run_hook`. It prints the refusal to stderr and raises
  `click.exceptions.Exit` with the hook's return code.
- Every hook-failure site calls it with the hook's
  environment variable name: describe (command and fetch),
  adopt, claim-ticket, prioritize, discard, count
  (command and fetch), get-state (command and fetch),
  get-times, list-done, list-state, system-move, set-lane,
  finish, continue, stop.
- Token-presenting hooks pass `secret=token`; the helper
  replaces exact occurrences in the hook's stderr with
  `[redacted]`. Claim-ticket passes `withhold_stderr=True`.
- The two probes — get-state inside adopt's target-state
  check, get-lane — keep reading non-zero as an answer
  and do not call the helper.
- The describe command's old special case (stderr verbatim
  or `describe hook failed`) is deleted; it refuses
  through the helper like every other hook.

## Tests

- `tests/test_hook_failure.py` pins the shapes: stderr
  carried, empty and whitespace-only stderr said out
  loud, token redacted from a token hook's stderr, claim
  stderr withheld with the claim file removed.
- Existing failing-hook cases across the suite assert the
  new exact output where they assert output at all.
