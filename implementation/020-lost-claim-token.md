# Implementation 020 — Lost claim token

## Files

- `workpull/cli.py`: `release` and `release_command`.
  `release` reads `RELEASE_HOOK` from the
  environment — `RELEASE_HOOK is not set`, exit 2,
  when absent — and runs it with
  `WORKPULL_TICKET` and the mutating-hook stamp
  `WORKPULL_TIMESTAMP`, no token anywhere. A
  failing hook refuses through `_raise_hook_failure`
  with no secret; an empty hook answer refuses as
  `release hook returned no ticket id`, exit 2.
  The ticket id the hook returns is echoed.
- `plugins/github_adapter/github_backend.py`:
  `release_ticket` and `run_release`.
  `release_ticket` requires the issue and its
  record, refuses `ticket is not claimed` when
  no token hash is present, and otherwise clears
  the hash, keeping the priority key. An
  unfinished ticket's history gains a wait entry
  in its current state at the stamped time; a
  finished ticket's history is untouched.
  `run_release` requires `WORKPULL_TICKET` and
  the timestamp and returns `(0, ticket + "\n")`
  or `(1, "")` on an adapter failure.
- `plugins/github_adapter/release.py` (new): the
  release hook script, the same shape as
  `stop.py`.
- `tests/test_release.py` (new): core happy
  paths, a real hook, missing hook, failing hook
  with the exact refusal, empty ticket id, help.
- `tests/test_github_adapter.py`: release
  clears the claim and returns the ticket to
  wait, refuses an unclaimed ticket (twice, the
  second refusal the same), keeps a finished
  claimed ticket done, makes the old token
  refuse stop and finish, refuses an unknown
  ticket, and the `run_release` file-store
  cases.
- `tests/test_workpull_cli.py`: the top-level
  help command list gains `release`.
- `.agents/skills/workpull/SKILL.md`: the claim
  workflow gains the lost-token step, and the
  command list gains `release`.
- `README.md` and
  `plugins/github_adapter/README.md`: the
  release hook and its wiring.
- `CHANGELOG.md`: the Unreleased Added entry,
  action to wire `RELEASE_HOOK`.

## Decisions

- Release refuses an unclaimed ticket rather
  than succeeding silently, so running it twice
  is an error the operator sees, not a write
  they cannot tell happened.
- A finished claimed ticket stays done on
  release. Its claim is a lock, not work in
  progress; clearing the lock must not change
  what the work already is.
- No revocation list: the stored hash is the
  only copy of the token, so clearing it is the
  invalidation.
