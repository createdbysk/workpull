# Requirement 018 — Lower limits

## Requirement

Columns have lower limits as well as upper limits.
A lower limit is a replenishment signal, never a
gate: nothing refuses because a column is below
its lower limit. Most columns after In Progress
sit at zero; Backlog and Options can carry a lower
limit so downstream does not starve.

## Why

An upper limit stops a column overfilling; nothing
warns when an upstream column is draining toward
empty until downstream has no ticket to pull. The
operator then replenishes under time pressure
instead of ahead of it. A visible floor on the
columns that feed the system makes the need
apparent while there is still time to act.

## What changes

- Describe carries an optional `lower_limits`
  table, declaration-gated: undeclared means
  current behavior byte-identical.
- A partial or inconsistent declaration — naming
  an undeclared state, negative, non-integer,
  infinite, empty, or above the state's WIP
  limit — refuses at config/describe read time.
- `count` and the board header show the signal
  when a column is below its lower limit.
- The GitHub adapter accepts a `lower_limits`
  table in `workpull.toml` and passes it through
  describe.

## Success and failure

- Success: an operator glancing at count or the
  board sees a starving Backlog or Options column
  before In Progress runs dry, and no command
  ever refuses over a lower limit.
- Failure: a column below its lower limit looks
  the same as a healthy one, or the signal hardens
  into a gate that blocks work leaving a column.

## Companion documents

- Design: `design/037-lower-limits.md`
- Implementation: `implementation/018-lower-limits.md`
