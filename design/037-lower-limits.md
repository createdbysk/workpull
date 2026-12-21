# Design 037 — Lower limits

A column can declare a lower limit as well as its
upper WIP limit. The lower limit is a replenishment
signal, never a gate: nothing refuses because a
column is below it. It exists so a starving column
is visible before downstream runs dry — Backlog and
Options carry one, most columns after In Progress
sit at zero, meaning no signal.

## Declaration

- `lower_limits` is an optional table in describe
  output, and in `workpull.toml` on the GitHub
  adapter, passed through describe. Undeclared
  means dark (design 035): count and board output
  are byte-identical to a board without it.
- The table carries at least one entry; an empty
  table declares nothing and is refused. Each entry
  names a declared state — states absent from the
  table carry no signal, so a board declares only
  the columns it watches. Each entry is a single
  non-negative integer, not above that state's WIP
  limit; `inf`, a negative, a boolean, and a
  non-integer are refused. A lower limit of zero is
  the explicit no-signal setting.
- Refusal happens where the declaration is read:
  core validates it in `validate_describe` on every
  describe read, naming the state and the problem;
  the adapter refuses a partial or inconsistent
  table as malformed configuration on the first
  operation that reads the config. A lower limit
  above the upper limit could never be satisfied
  without breaking the upper limit, so it is a
  configuration error, not a permanent signal.
- Describe renders the table in state order, after
  `[wip_limits]`.

## The signal

- `count <state>` for a state with a declared lower
  limit appends one line after the backend's count
  output: `below_lower_limit = true` when the count
  is below the lower limit, `below_lower_limit =
  false` at or above it. A state with no declared
  lower limit prints exactly what it printed
  before. Under lane capacities the line follows
  `slack_borrowed` and `lane_slack_borrowed`.
- The board header for a column below its lower
  limit carries the `below-lower-limit` class and
  the words `below lower limit N` beside the
  count/limit. The default stylesheet tints such a
  header only on boards declaring lower limits, so
  an undeclared board's page is unchanged; a custom
  `--css` stylesheet styles the class itself.
- Nothing else reads the lower limit. Claim, pull,
  adopt, finish, and set-lane neither check it nor
  refuse on it: replenishment is the operator's
  decision, and the signal only makes the need
  visible.

## Choices log

- Signal, not gate: a gate would refuse work
  leaving a column to protect a downstream column,
  which inverts pull — work closer to done gets
  attention first. The lower limit informs the
  replenishment decision; it does not make it.
- Partial table over one entry per state: most
  columns sit at zero forever, and forcing an entry
  per state makes every board spell out no-signal
  for each of them. Absence is the zero.
- Lower limit bounded by the WIP limit, not the
  hard cap under slack: both slack forms are burst
  capacity
  beyond the dedicated WIP, and a replenishment
  floor inside the burst zone would signal during
  normal operation.
