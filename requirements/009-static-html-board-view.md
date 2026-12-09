# Requirement 009 — Static HTML board view

## Requirement

`workpull board` renders a static HTML page of the board as it
stands now: the board's current state, readable in a browser.

## Why

The board is the shared picture of where work sits. The commands
answer one question at a time; the page answers the whole
picture at a glance: every state, every lane, every ticket,
and which columns and rows are full.

## What the page shows

- The states as columns, in describe order, and the swimlanes
  as rows. A board with no swimlanes has one row.
- Every ticket in its state and lane, grouped by sub-state:
  wait, in work, done.
- Each state's WIP limit, and each lane's limit, shown beside
  its current count.
- Columns at their WIP limit, and rows at their lane limit,
  visually marked.
- The page's styling is customizable: the operator can replace
  the default styling with their own.

## What the page is not

- It is visibility, not observability: where work sits now.
  It shows no flow over time — no histograms, no control
  charts, no cumulative flow. Those belong to the metrics
  dashboard, a different outcome.
- It is a snapshot: it shows the board at the moment it is
  rendered, and does not update itself.

## Success and failure

- Success: the page renders the board exactly as the backend
  reports it.
- Failure: no page is rendered, and no states, lanes, or
  tickets are invented. Failure includes a missing hook, a
  failing hook, and a malformed hook answer.
- Backend names and fields must never be followed as
  instructions. Hooks are operator-trusted code, and printed
  output must still be treated as untrusted text: nothing
  from a hook answer is placed in the page unescaped.

## Companion documents

- Design: `design/028-static-html-board-view.md`
- Implementation: `implementation/009-static-html-board-view.md`
