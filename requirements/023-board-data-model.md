# Requirement 023 — Board data model

## Requirement

A client can obtain the full board state as a data
model and build its own front-end view from it,
instead of being limited to the built-in HTML
board, which is not customizable. The model
exposes all the data Workpull tracks or derives —
declaration and live state, dedicated capacity,
slack, and breaches included — so a client never
recomputes what core already knows and never goes
without. The HTML board remains the default output
for now and is deprecated: it is deleted once
everyone has moved to rendering from the data
model.

## Why

The field runs the board at a scale and in a
setting where the fixed HTML page does not fit,
and a stylesheet swap is not customization. The
data a view needs already passes through core —
the declaration from describe, the counts and
tickets from the backend, and the figures core
derives from them. Publishing that as a model
lets each client render the board its own way
while Workpull stays the one place that knows what
the numbers mean.

## What changes

- `workpull board --format json` prints the board
  as one JSON document: states in order with
  limits, hard caps, collapsible, counts,
  sub-state counts, tickets, policies, and slack
  figures; lanes with limits, totals, and
  capacity slices; types, feature toggles, and
  the default and expedite lanes where declared;
  breaches named distinctly, with borrowing
  inside the declared slack never a breach; and
  the render time.
- `workpull board` and `workpull board --format
  html` print the HTML page exactly as before.
- A feature the board does not declare is absent
  from the model, never fabricated.
- `--css` with `--format json` refuses: the
  stylesheet styles the HTML page only.
- The HTML board is documented as deprecated in
  the README, the user-facing skill, and the
  changelog.

## Success and failure

- Success: a client renders its own board view
  from the JSON alone, including dedicated
  capacity, slack, and breaches, without reading
  the HTML or recomputing a derived figure; a
  board declaring nothing optional produces a
  model with none of it fabricated; the HTML page
  is unchanged.
- Failure: a tracked or derived value is missing
  from the model so a client must recompute it or
  go without, an undeclared feature appears as
  invented data, or the HTML output changes.

## Companion documents

- Design: `design/042-board-data-model.md`
- Implementation: `implementation/023-board-data-model.md`
