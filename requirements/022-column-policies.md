# Requirement 022 — Column policies

## Requirement

Every column can carry its own policies: the
criteria a ticket must meet to enter the column,
to start work in it, to finish in it, and to
leave it. This first step adds only a place to
track them. Workpull's job is to let the backend
declare policies per column and to read them
back. Workpull does not specify any policy
content, does not tag criteria, and does not
enforce policies on transition — those evolve
based on use.

## Why

Column policies live today in a team's head or
in a document away from the board, so the rule a
column runs by is not visible where the work is.
Putting the policies on the board, beside the
column they govern, makes them readable at the
moment a ticket is moved — before anything is
built to enforce them, which needs judgment no
mechanical check can supply.

## What changes

- Describe carries an optional `policies` table,
  declaration-gated: undeclared means current
  behavior byte-identical.
- A partial or inconsistent declaration — naming
  an undeclared state, a value that is not a
  list, an empty list, a non-string or empty
  policy, or an empty table — refuses at
  config/describe read time.
- The board shows each column's policies in a
  second header row.
- The GitHub adapter accepts a `policies` table
  in `workpull.toml` and passes it through
  describe.

## Success and failure

- Success: an operator declares a column's
  policies in config and reads them back on the
  board beside that column, and a board declaring
  none renders exactly as before.
- Failure: policies are silently dropped, a
  malformed declaration is silently ignored, or
  a policy's text is rendered as markup instead
  of escaped text.

## Companion documents

- Design: `design/041-column-policies.md`
- Implementation: `implementation/022-column-policies.md`
