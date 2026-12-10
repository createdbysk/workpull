# Design 034 — Board age in column

The board page shows each ticket's age in its column,
derived from the entry time the list-state hook answers
inline. Core renders; the backend derives the entry
from the history it already records (design 029).

## Where the age comes from

- The list-state answer (design 028) gains one optional
  key per ticket entry: `entered`, the timestamp the
  ticket entered the state being listed, in the stamp
  shape of design 029.

  ```toml
  [[tickets]]
  id = "42"
  substate = "wait"
  lane = "Standard"
  entered = "2026-12-08T09:00:00.000000Z"
  ```

- Inline in the list answer, not a `GET_TIMES_HOOK`
  call per ticket: design 028 made the same choice for
  lane, one hook call per state renders the whole
  board. A board with hundreds of tickets makes the
  same calls it makes today — describe, then count and
  list-state per state.
- Optional, not required: a backend that does not
  record times, and a ticket with no recorded entry,
  omit the key and the ticket renders without an age.
  Existing backends keep working unchanged; the board
  never fails for want of an age.
- `entered` is the entry into the state, across
  sub-state changes: claim, stop, finish, and continue
  inside the column do not restart the age. It is the
  start of the ticket's current stay in the column.
- Core validates the shape: `entered`, when present,
  is a timestamp string in the stamp shape, refused
  exit 2 otherwise, and an unknown key beside it is
  still named (design 031).

## Rendering

- A ticket with an entry renders its id and an age
  element: `<span class="age" title="entered ...">2d</span>`.
  The age is compact, one unit, floored: `<1m` under a
  minute, then `5m`, `3h`, `2d`, `3w`. The exact entry
  time rides in the title, so precision is one hover
  away and the page stays scannable.
- The age is computed against one clock reading for
  the whole page, core's clock (design 029), injected
  at the composition root so tests pin exact ages.
  `render_board` stays pure: the render time is an
  argument.
- A future entry — clock skew between the core that
  stamped the entry and the core rendering — clamps
  to `<1m`. A negative age is never rendered.
- A ticket with no entry renders its id alone, byte
  for byte as before this design.
- The default style colors the age muted
  (`.age { color: #666; }`). Under `--css`, `age` is
  the documented class an operator stylesheet styles
  against; omitting a rule leaves the age in the
  page's inherited style, still readable.
- Collapse (design 032) is unchanged: the age sits
  inside the ticket item, hidden with the column's
  tickets when collapsed. No JavaScript is involved;
  the age is rendered text.

## The GitHub adapter

- `list_state` derives `entered` from the record's
  history: the start of the ticket's current
  contiguous run in the listed state, walking the
  history backwards while entries name that state.
- No history — a ticket adopted before recording
  began — answers no `entered`. A history ending in a
  different state than the label reports also answers
  none: the record and the label disagree, and no age
  is better than a wrong one.
- `run_list_state` prints `entered` when present,
  after `lane`.

## Choices log

- Extend list-state, not get-times per ticket: the
  board already enumerates every ticket it renders;
  the entry time is one more fact about each, and the
  per-ticket hook would multiply calls by board size
  for data the backend holds in the same record it
  already read to list the ticket.
- Optional key, not required: times recording is
  younger than the board, and backends that predate
  it are correct backends. Requiring the key would
  break them to render a decoration.
- One floored unit, not a duration breakdown: the
  reader's question is "how stale", answered by the
  largest unit; the title carries the exact time for
  the reader who needs more.
- Design number 034: 033 is held by the silent-hook
  work in flight, so this design takes the next
  number and the two never collide at merge time.
