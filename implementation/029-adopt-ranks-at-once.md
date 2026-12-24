# Implementation 029 — Adopt ranks the ticket at once

Core `adopt` in `workpull/cli.py` checks the
prioritize hook before any mutation and refuses
with `PRIORITIZE_HOOK is not set` when the board
sets none. After the adopt hook returns a ticket
id, core calls the prioritize hook with
`WORKPULL_TICKET` and `WORKPULL_AFTER` set to
`WORKPULL_BOTTOM`. A hook failure surfaces through
the standard hook-failure refusal; an empty answer
refuses with `prioritize hook returned no ticket
id`. The post-mutation hook still fires once, after
both calls.

The GitHub adapter names `BOTTOM_SENTINEL` in
`github_backend.py`. `prioritize_ticket` ranks the
ticket below every open ticket and picks a key
distinct from every closed ticket key.

Tests: `tests/test_adopt_rank.py` pins the hook
sequence, the pre-mutation refusal, and the failure
surface. `tests/test_github_adapter.py` pins the
bottom key below the line and distinct board-wide.
