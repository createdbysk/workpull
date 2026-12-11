# Requirement 015 — Board shows age in column

## Requirement

In the HTML board view (requirement 009), each ticket
shows how long it has been in its column, so stale work
is visible at a glance. The age comes from the enter and
exit times of requirement 010.

## Why

A column count says how much work sits in a state, not
how long it has sat there. A ticket that entered this
morning and one that entered three weeks ago render the
same today, and the stale one is the one that needs
attention. The times are already recorded; the board is
where the reader looks.

## What changes

- A ticket with a recorded entry into its column shows
  a compact age beside its id: minutes, hours, days, or
  weeks, one unit. The exact entry time is available on
  the element.
- Claiming, stopping, finishing, and continuing inside
  the column do not restart the age: it measures the
  column, not the sub-state.
- A ticket with no recorded entry — adopted before
  recording began, or a backend that does not answer
  entry times — renders exactly as today, with no age.
  The board never fails for want of an age.
- Rendering the board does not multiply hook calls: the
  age rides the answer that already lists the column's
  tickets, not one call per ticket.
- The page stays one standalone file, complete without
  JavaScript. Collapse (requirement 013) is unchanged.
- The operator's own stylesheet (`--css`) keeps
  working: the age is carried by a documented class the
  stylesheet may restyle.

## Success and failure

- Success: the reader sees at a glance which tickets
  have sat longest in each column, and can read the
  exact entry time when it matters.
- Failure: a ticket renders without an age, as today.
  A malformed entry time in a hook answer refuses the
  page, as any malformed answer does, and nothing from
  a hook answer enters the page unescaped.

## Companion documents

- Design: `design/034-board-age-in-column.md`
- Implementation: `implementation/015-board-age-in-column.md`
