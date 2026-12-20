# Requirement 027 — Metrics

## Requirement

An operator can get flow metrics for the board —
lead-time distribution, throughput, work in progress
over time as cumulative flow, aging, and per-state
time — as data a client renders, consistent with
the board data model: Workpull exposes data, clients
build views. There is no HTML dashboard in core.
Breakdowns by work item type and by lane ride along
where the board carries those dimensions.

## Why

The intervals are already recorded (design 029) and
`times` answers them one ticket at a time, but flow
questions are board questions: how long work takes,
how much finishes per day, where work piles up, what
is aging. Answering them outside Workpull means
every client re-derives the same arithmetic from raw
intervals and drifts. Core computes once, from the
declaration it already validates, and clients render.

## What changes

- A read-only `metrics` command prints one JSON
  document. It fires no mutation hook.
- One new backend hook, `list-intervals`, answers
  every ticket's intervals with lane and type where
  the backend has them. Metrics is opt-in by wiring
  it: unwired, the command refuses naming the hook.
- Malformed interval history — undeclared state,
  lane, or type, overlapping intervals, timestamps
  out of order or in the future, unknown keys —
  refuses in the established shape instead of
  producing numbers from bad data.
- The GitHub adapter implements the hook from stored
  history and labels, closed tickets included, and
  states its reconstruction limits: tickets adopted
  before history existed, and discarded tickets, are
  absent rather than fabricated.

## Success and failure

- Success: an operator wires one hook and reads
  lead time with percentiles, daily throughput,
  cumulative flow, aging, and per-state time as one
  document, and a board with no history reads as
  empty series, not an error.
- Failure: metrics silently empty when the hook is
  unwired, numbers computed from malformed history,
  or a client forced to recompute a figure core
  already knows.

## Companion documents

- Design: `design/046-metrics.md`
- Implementation: `implementation/027-metrics.md`
