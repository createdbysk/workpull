# Requirement 013 — Collapse infinite-limit board columns

## Requirement

In the HTML board view (requirement 009), a column whose WIP
limit is infinite collapses to its header and expands again,
at the reader's hand. The header, with its count and limit,
stays visible while the column is collapsed.

## Why

An infinite-limit column — intake, terminal — grows without
bound, and its height dominates the page. The columns the
reader is working in are the finite ones; the tall columns
are reference. Collapsing them puts the working columns back
in view without losing the counts.

## What changes

- Only infinite-limit columns collapse. A finite-limit
  column's height is bounded by its limit already, and it
  renders exactly as before.
- Collapsing hides the column's tickets in every swimlane
  row. The header stays, count and limit included.
- The reader's choice is remembered: a regenerated page
  opens with the columns as they were left.
- The page stays one standalone file, opened from disk, with
  no server and no network. No framework.
- Without JavaScript, every column renders expanded, as
  today.
- The operator's own stylesheet (`--css`) keeps working:
  collapse is carried by documented classes the stylesheet
  may restyle.

## Success and failure

- Success: the reader collapses a tall column, reads the
  working columns, expands it again, and finds it as left
  on the next generated page.
- Failure: the page renders expanded. Collapse never hides
  a header, a count, or a finite-limit column, and nothing
  from a hook answer enters the page unescaped.

## Companion documents

- Design: `design/032-collapse-infinite-columns.md`
- Implementation: `implementation/013-collapse-infinite-columns.md`
