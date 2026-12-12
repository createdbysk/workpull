# Design 041 — Column policies

A column can carry its own policies: the criteria
a ticket must meet to enter the column, to start
work in it, to finish in it, and to leave it. In
most cases the entry criterion and the wait
criterion are the same, and the done criterion and
the exit criterion are the same. This first step
adds only a place to track them: the backend
declares a column's policies, Workpull carries
them through describe and shows them on the
board. Nothing is tagged yet — no criterion is
marked mechanical or judgment — and nothing is
enforced on transition. Both evolve based on use:
enforcement needs judgment, which cannot be
mechanical, except for the mechanical part, which
a backend schema can define.

## Declaration

- `policies` is an optional table in describe
  output, and in `workpull.toml` on the GitHub
  adapter, passed through describe. Undeclared
  means dark (design 035): describe and board
  output are byte-identical to a board without it.
- The table carries at least one entry; an empty
  table declares nothing and is refused. Each entry
  names a declared state — states absent from the
  table carry no policies, so a board declares
  only the columns whose policies it tracks. Each
  entry is a non-empty list of non-empty policy
  strings. Policies are free text: Workpull
  stores, validates shape, and displays them; it
  never interprets what a policy means.
- Refusal happens where the declaration is read:
  core validates it in `validate_describe` on every
  describe read, naming the state and the problem;
  the adapter refuses a partial or inconsistent
  table as malformed configuration on the first
  operation that reads the config.
- Describe renders the table in state order, after
  `[lower_limits]`. Policy strings render as TOML
  basic strings, escaped the way JSON escapes
  them, so a policy carrying a quote or a newline
  still parses.

## The reading surface

- The board shows each column's policies in a
  second header row, one cell per column, each
  policy a list item. A column with no policies
  renders an empty cell, so the row lines up with
  the header above it. Policy text is hook output
  and is HTML-escaped before it enters the page,
  like every other value on it.
- The row rides along only when policies are
  declared; an undeclared board's page is
  unchanged. No custom stylesheet rule is added:
  the row carries the `policies` class for an
  operator's own stylesheet to style.
- Nothing else reads the policies. No command
  checks them and no transition refuses on them:
  this step is a place to track them, and the
  operator reads them where the work is.

## Choices log

- Track first, enforce later: enforcement needs
  judgment, and judgment cannot be mechanical
  until the criteria are written down and used.
  Tagging criteria mechanical or judgment, and
  refusing transitions that miss them, are later
  steps, shaped by how operators actually use the
  tracked policies.
- Partial table over one entry per state: most
  columns carry no policies, and forcing an entry
  per state makes every board spell out an empty
  list for each of them. Absence is no policies.
- Free text over a structured criterion: a
  structured shape would decide now what a policy
  can say, before any operator has written one.
  The mechanical part of a policy gets its schema
  when enforcement is designed, from real
  policies, not in advance.
