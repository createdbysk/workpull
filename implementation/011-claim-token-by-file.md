# Implementation 011 — Claim token by file

## Core

- `claim-ticket STATE CLAIM_FILE` in `workpull/cli.py`. The
  claim file argument type is `ClaimFileType`, a custom
  Click parameter type whose `convert` refuses `-`,
  refuses an existing
  file, and creates the file `O_CREAT | O_EXCL` at mode 600,
  returning a `ClaimFile` named tuple of path and stream.
- `claim_ticket` runs the hook, validates the claim TOML as
  before, writes it to the claim file with surrounding
  whitespace stripped and exactly one trailing newline, and
  prints only the ticket id. Any failure before the write
  closes and removes the created file; a close failure
  during cleanup does not mask the original refusal.
- `finish`, `stop`, `continue`, `discard`, and `set-lane`
  take a `TOKEN_FILE` argument of type
  `click.File("r", encoding="utf-8")`, so `-` reads stdin.
  `read_token` reads it: the claim TOML (ticket must match)
  or the raw token alone; empty, mismatched, malformed
  (including syntactically malformed claim-shaped content
  and a `claim` table), and non-UTF-8 content refuse with
  exit 2 before any hook runs.
- The token reaches hooks through `WORKPULL_TOKEN`, as
  before. No hook contract changes; the GitHub adapter is
  untouched.

## Tests

- `tests/test_claim_ticket.py`: claim TOML in the file and
  only the ticket id on stdout, mode 600, existing-file and
  `-` refusals, uncreatable path, file removed on hook
  failure, write and close failures after a successful
  claim.
- `tests/test_stop.py`: token from stdin, from a raw token
  file, and from a claim file; empty, mismatched, malformed,
  and non-UTF-8 token files refused before the hook.
- The command tests for `finish`, `continue`, `discard`, and
  `set-lane` present the token through stdin; the component
  tests claim into claim files and present those files, so
  the end-to-end path is the file path.
