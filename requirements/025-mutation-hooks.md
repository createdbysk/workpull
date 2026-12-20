# Requirement 025 — Pre- and post-mutation hooks

## Requirement

A client is notified once before a board change lands
and once after it has landed, for every command that
mutates the board. Workpull already knows which
command causes the board to change; the client does
not have to poll, watch the backend, or guess.

## Why

The board data model (requirement 023) gives a client
everything it renders, but nothing tells it when to
render again. A front end built on the model is stale
the moment anyone claims, finishes, or pulls, and the
only remedies without a notification are polling on a
timer or re-reading after every command the client
itself runs — neither sees changes other operators
make through the same board.

## What changes

- Two optional hooks, `PRE_MUTATION_HOOK` and
  `POST_MUTATION_HOOK`, wired like every other hook:
  env var, or `pre-mutation` and `post-mutation` in
  `workpull-hooks.toml`, env winning. Absent means
  no-op; existing boards are unchanged.
- Every mutating command fires the pair once:
  `adopt`, `prioritize`, `claim-ticket`, `stop`,
  `finish`, `continue`, `discard`, `pull`, `set-lane`,
  `release`. Read-only commands — `describe`, `count`,
  `get-state`, `board`, `times`, `get-type` — fire
  neither.
- Context is `WORKPULL_COMMAND`,
  `WORKPULL_TIMESTAMP`, and `WORKPULL_TICKET` where
  the command names a ticket. A claim token never
  reaches either hook. Hook stdout is discarded.
- A pre-mutation failure refuses the command and the
  board does not change. A post-mutation failure is
  reported on stderr and the command still succeeds:
  the change already landed, and failure must not
  invite retrying it.

## Success and failure

- Success: a client wiring the post-mutation hook to
  a re-render stays current with every board change,
  whoever ran the command, and a client wiring the
  pre-mutation hook can refuse a change before it
  lands.
- Failure: a board change lands with no notification,
  a read-only command notifies as if something
  changed, or a failed notification makes a completed
  change look like it needs retrying.

## Companion documents

- Design: `design/044-mutation-hooks.md`
- Implementation:
  `implementation/025-mutation-hooks.md`
