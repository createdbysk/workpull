# Design 032 — Collapse infinite-limit board columns

Extends the board view (design 028): a column whose cap is
infinite — its WIP limit, plus column slack and
lane-mode amounts under lane capacities (designs
027, 047), the same cap the header renders —
collapses
to its header and expands again in the browser. Finite
columns render exactly as design 028 left them.

## Markup

- The header cell of an infinite-limit column carries the
  `collapsible` class and the state name in a `data-state`
  attribute, and holds a toggle button before the state
  name: class `collapse-toggle`, `aria-expanded="true"`,
  an `aria-label` naming the column, text `-`.
- Every body cell in that column — one per swimlane row —
  carries the same `collapsible` class and `data-state`
  attribute. A table column is the set of its cells, so
  the class and the identity live on each cell; collapsing
  acts on all of them together and the rows hold together.
- State names are charset-validated by describe and still
  HTML-escaped, quote included, where they enter an
  attribute.

## Script

- One inline script, static text, embedded only when at
  least one column can collapse. An all-finite board is
  byte-identical to the page before this design, apart
  from the default style's collapse rules.
- No hook value is interpolated into the script. It finds
  the toggle buttons, reads the state name from the header
  cell's `data-state`, and compares `dataset` values cell
  by cell, so no name is spliced into a selector or a
  string literal.
- Clicking a toggle adds or removes the `collapsed` class
  on every cell of that column, flips `aria-expanded`, and
  swaps the button text between `-` and `+`.
- The choice persists in `localStorage` under
  `workpull-board-collapsed:<state>`, `collapsed` or
  `expanded`. On load the script applies the stored
  choice, so a regenerated page opens as it was left.
  Storage failures — a browser that refuses storage for a
  file opened from disk — are caught and ignored; the
  toggle still works for the page in hand.
- Without JavaScript the button is inert and every column
  renders expanded, as before.

## Style

- The default style gains three rules: the toggle's
  margin, `th.collapsed, td.collapsed { width: 1%; }` so
  the column shrinks to its header, and
  `td.collapsed .substate { display: none; }` so the
  ticket groups hide while the header stays.
- `--css` replaces the whole style as before. The classes
  — `collapsible`, `collapse-toggle`, `collapsed` — are
  the contract an operator stylesheet styles against;
  a stylesheet without collapse rules leaves the toggle
  working and the column full width, tickets still hidden
  only if it says so.

## Choices log

- Vanilla script, no framework: the state is one boolean
  per column, the page must work from disk with no
  network, and a framework would add a build step or a
  CDN dependency to a stdlib-only project for that.
- Class on cells, not `visibility: collapse` on a `col`:
  collapsing the column element would hide the header
  with the tickets, and the header staying visible is
  the requirement.
- Script only when a column can collapse: an all-finite
  board carries no dead script.
- Design number 032: 031 is taken by the unknown-keys
  design landing beside this one; requirement and
  implementation take 013 for the same reason.
