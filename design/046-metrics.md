# Design 046 — Metrics

An operator gets flow metrics for the board — lead
time, throughput, cumulative flow, aging, per-state
time — as data a client renders, the same stance as
the board data model (design 042): Workpull exposes
data, clients build views. There is no HTML
dashboard in core. Aggregates live in core, computed
from the intervals the backend already records
(design 029), so every backend gets the same
arithmetic and no client recomputes it.

## The command

- `workpull metrics` is read-only and prints one
  JSON document. It never fires the mutation hooks
  (design 044), and no claim token is part of its
  context.
- The document carries `generated_at`, the declared
  `states`, `working_states`, and `terminal_state`,
  then `lead_time`, `throughput`,
  `cumulative_flow`, `aging`, and `per_state_time`,
  with `by_type` and `by_lane` breakdowns where
  tickets carry the dimension. A feature the board
  does not declare is absent, never null or
  fabricated, the data model's convention.
  Timestamps are ISO 8601 UTC; durations are seconds
  as numbers. Ordering is deterministic everywhere.

## The hook

- The backend supplies raw history through one new
  hook: `LIST_INTERVALS_HOOK`, or `list-intervals`
  in `workpull-hooks.toml`, resolved env-over-file
  like every other hook (design 040). Metrics is
  opt-in by wiring: a missing hook refuses naming
  the hook, never a silent empty document.
- The answer is TOML: `[[tickets]]` tables, one per
  ticket with recorded intervals, each with `id`,
  `intervals`, and `lane` and `type` where the
  backend has them; `[[tickets.intervals]]` tables
  in the order the ticket lived them, each with
  `state`, `substate`, `entered`, and `exited` when
  closed. The open interval has no `exited` and is
  last. Lane names a declared swimlane and type a
  declared type; a board declaring neither dimension
  takes neither key.
- Validation is exact-shape with unknown keys named
  (design 031). Refused: a duplicate ticket, an
  empty interval list, an undeclared state, lane, or
  type, a bad sub-state or timestamp, a timestamp
  in the future, entered running backwards, exited
  before entered, overlapping intervals, and an open
  interval that is not last. Unlike `times`, history
  naming a state describe no longer declares
  refuses: metrics are computed against the current
  board, and an undeclared state has no place in
  them. Gaps between intervals are allowed: a gap
  is time in no state.

## The arithmetic

- Lead time is first entry into a working state to
  first entry into the terminal state after it. A
  ticket adopted into the terminal state never
  started and has no lead time. Percentiles 50, 85,
  and 95 are nearest-rank, no interpolation: every
  percentile is a lead time a ticket actually had.
  No completed ticket means no `percentiles` key.
  The per-ticket lead times ride in the document,
  so a client draws the distribution.
- Throughput counts entries into the terminal state
  per UTC day, zero-filled from the first interval's
  day to today, so a client charts it without gap
  logic.
- Cumulative flow counts, per UTC day, the tickets
  in each state at day end, over the same days; the
  current day counts at `generated_at`. A ticket in
  a gap between intervals is in no state that day.
- Aging lists open tickets outside the terminal
  state, oldest first: current state and sub-state,
  when the current contiguous run in that state
  began, and its age in seconds. A ticket whose
  last interval closed outside the terminal state
  is not aging.
- Per-state time totals every interval in the state,
  the open interval counted to `generated_at`, with
  the distinct ticket count, for every declared
  state in order.
- Breakdowns group lead time and throughput by type
  and by lane, in declaration order, only for
  groups tickets actually carry. Lane is the lane
  the backend reports now; a lane change is not
  stamped, so no earlier lane is known.

## The GitHub adapter

- `list-intervals` answers every adopted ticket's
  intervals from its record history, closed tickets
  included, in ticket-number order, with the lane
  and type labels where declared. A ticket with no
  recorded history is absent: a record written
  before history existed cannot be backfilled, and
  recording starts at its next transition, so its
  earlier life is not provided rather than
  fabricated. A discarded ticket is absent the same
  way: discard strips the record. A history that
  starts mid-life understates that ticket's lead
  time and per-state totals; nothing marks it.

## Choices log

- Aggregates in core over a client library: the
  intervals and the declaration are already core's
  contracts, so the arithmetic is written once and
  every client reads the same numbers.
- One bulk hook over per-ticket `get-times` calls:
  metrics read the whole board, and one answer is
  one consistent snapshot.
- Nearest-rank percentiles over interpolation: a
  percentile that is a real ticket's lead time is
  auditable against the per-ticket list beside it.
- Zero-filled daily series over sparse days: the
  chart a client draws needs the zeros, and core
  knows the range.
