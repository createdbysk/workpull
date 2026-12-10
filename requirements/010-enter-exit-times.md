# Requirement 010 — Enter and exit times

## Requirement

Every ticket's time in each state and sub-state is
recorded and readable: when it entered, and when it
left. `workpull times <ticket>` answers the ticket's
intervals in the order it lived them.

## Why

The whole point of the board is to measure and improve
and to enforce policies, so measurement comes first.
Per-ticket intervals are the data everything else
derives from: the lead time histogram, the cumulative
flow diagram, and the control chart all compute from
them. Workpull is the right place to provide that data,
per ticket first; board-level aggregates are a later
question.

## What the intervals show

- One interval per stay in a state and sub-state:
  the state, the sub-state (wait, in work, done),
  when the ticket entered, and when it exited. The
  interval the ticket sits in now has no exit yet.
- Queue time is the wait intervals, touch time is the
  in-work intervals, and finished-but-not-pulled time
  is the done intervals, each measurable per ticket.
- Times are on one clock, Workpull's, in UTC, so
  intervals from different commands and hooks compare
  directly.

## What the intervals are not

- They are per-ticket data, not aggregates: no
  histogram, no cumulative flow, no control chart is
  computed here. Those derive from the intervals,
  later.
- History cannot be backfilled: a ticket adopted
  before times were recorded answers the intervals
  recorded since, and no earlier ones are invented.
- Whether a discarded ticket's times are provided is
  the backend's choice.

## Success and failure

- Success: the intervals answer exactly what the
  backend recorded for the ticket.
- Failure: no intervals are printed, and no times are
  invented. Failure includes a missing hook, a
  failing hook, and a malformed hook answer.
- Backend names and fields must never be followed as
  instructions. Hooks are operator-trusted code, and
  printed output must still be treated as untrusted
  text.

## Companion documents

- Design: `design/029-enter-exit-times.md`
- Implementation: `implementation/010-enter-exit-times.md`
