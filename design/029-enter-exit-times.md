# Design 029 — Enter and exit times

Core timestamps what it commands and passes the
timestamp to the executing hook; the backend stores
the per-ticket history next to the record it already
keeps; `workpull times <ticket>` reads the intervals
back. Core never stores history itself and knows no
backend: it stamps, validates, and renders.

## The stamp

- Every mutating hook call carries
  `WORKPULL_TIMESTAMP`: adopt, claim-ticket, finish,
  stop, continue, discard, and system-move (the move
  pull and finish make). One clock, core's, read at
  the moment of the call, so each event carries its
  own time and a finish that pulls stamps the finish
  and each move separately.
- The stamp is a string in ISO 8601 UTC with
  microseconds, for example
  `2026-12-09T19:00:00.000000Z`. One format
  everywhere — env, stored record, and hook answer —
  never a TOML datetime, so there is one shape to
  validate.
- Read hooks are not stamped: describe, count,
  get-state, get-lane, list-done, list-state, and
  get-times change nothing. Prioritize and set-lane
  are not stamped either: they change neither state
  nor sub-state, and intervals are per state and
  sub-state.
- The clock is injected at the composition root
  beside the hook runner, so tests pin exact stamps;
  production reads the system clock in UTC.

## The get-times hook

- `GET_TIMES_HOOK`, with `WORKPULL_TICKET` naming
  the ticket. The hook answers TOML:

  ```toml
  [[intervals]]
  state = "Backlog"
  substate = "wait"
  entered = "2026-12-09T18:00:00.000000Z"
  exited = "2026-12-09T18:05:00.000000Z"
  [[intervals]]
  state = "Backlog"
  substate = "in_work"
  entered = "2026-12-09T18:05:00.000000Z"
  ```

- `intervals` is a list of tables, possibly empty,
  in the order the ticket lived them. Each table has
  `state`, `substate`, and `entered`, plus `exited`
  when the interval has closed; the open interval,
  the one the ticket sits in now, has no `exited`.
  No other keys.
- `state` is a state name in the describe shape. It
  is not checked against the current describe:
  history can name a state the board no longer
  declares, and the answer stays readable.
- `substate` is one of `wait`, `in_work`, `done`.
  Queue time is the wait intervals, touch time the
  in-work intervals, finished-but-not-pulled time
  the done intervals.
- `entered` and `exited` are timestamp strings in
  the stamp shape, and `exited` is never before
  `entered`. Contiguity is not checked: whether
  intervals touch end to start is the backend's
  record, not core's to police.
- `times` requires `GET_TIMES_HOOK`. A missing
  hook, a failing hook, and a malformed answer all
  fail the command with no intervals printed,
  following the existing commands' failure shape.
  The answer is rendered normalized from the
  validated data, never echoed raw.

## What a transition records

The backend records the state and sub-state each
transition enters, at the stamped time:

- Adopt enters the target state in wait, including
  a closed issue adopted into the terminal state.
- Claim enters in work — unless the ticket is
  finished, when the claim is a lock on a done
  ticket and records nothing: it stays done until
  continue.
- Stop enters wait, finish enters done, continue
  enters in work, each in the ticket's current
  state.
- System-move enters the destination state in wait,
  including the terminal state: entering the
  terminal is the completion time a consumer reads,
  and the interval stays open there.
- Discard records nothing. Whether a discarded
  ticket's times are provided at all is the
  backend's choice.
- A ticket adopted before history existed has no
  earlier entries; recording starts at its next
  transition and its answer is empty until then.
  History cannot be backfilled.

## The GitHub adapter

- History lives in the per-ticket record block in
  the issue body, beside the key, the finished
  flag, and the token hash: one `[[history]]` table
  per entry, with `state`, `substate`, and
  `entered`. The write that makes a transition
  appends its entry in the same record write, so a
  transition and its time land together.
- Intervals derive from the entries on read: each
  entry exits when the next one enters, and the
  last entry is the open interval.
- A missing or malformed `WORKPULL_TIMESTAMP` on a
  mutating hook fails the operation before anything
  is written: an unrecordable transition does not
  happen.
- Discard strips the whole record, history
  included, so a discarded ticket's times are not
  provided. That is this backend's choice. An
  unadopted ticket likewise has no times. A ticket
  in the terminal state keeps its record, so its
  full history stays readable after Done.
- Prioritize and set-lane carry the history
  unchanged, as do the key rebalances in adopt and
  prioritize for every other ticket they rewrite.
- A transition whose ticket reports no state label
  fails rather than recording an entry with no
  state: the entry cannot be named, so the
  operation does not happen.

## Not here

Board-level aggregates — lead time histogram,
cumulative flow, control chart — derive from these
intervals and are a later question, whether Workpull
provides them or a separate tool does. Nothing here
computes them.
