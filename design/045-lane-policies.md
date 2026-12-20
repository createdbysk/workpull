# Design 045 — Lane policies

A lane can carry its own policies, the same way a
column can (design 041): the criteria a ticket must
meet to enter the lane, to stay in it, and to leave
it — what qualifies work for the expedite lane, how
the standard lane orders its queue, what the fixed
date lane promises. This step adds only a place to
track them: the backend declares a lane's policies,
Workpull carries them through describe and shows
them on the board. Nothing is tagged mechanical or
judgment, and nothing is enforced on adopt or
set-lane. Both evolve based on use, exactly as
column policies do.

## Declaration

- `lane_policies` is an optional table in describe
  output, and in `workpull.toml` on the GitHub
  adapter, passed through describe. Undeclared
  means dark (design 035): describe and board
  output are byte-identical to a board without it.
- The table requires swimlanes: lane policies
  beside no lanes declare nothing that can take
  effect, and are refused, like a default lane
  beside no swimlanes.
- The table carries at least one entry; an empty
  table declares nothing and is refused. Each entry
  names a declared lane — lanes absent from the
  table carry no policies, so a board declares only
  the lanes whose policies it tracks. Each entry is
  a non-empty list of non-empty policy strings.
  Policies are free text: Workpull stores, validates
  shape, and displays them; it never interprets
  what a policy means.
- Refusal happens where the declaration is read:
  core validates it in `validate_describe` on every
  describe read, naming the lane and the problem;
  the adapter refuses a partial or inconsistent
  table as malformed configuration on the first
  operation that reads the config.
- Describe renders the table in lane order, after
  `[policies]`. Policy strings render as TOML basic
  strings, escaped the way JSON escapes them, so a
  policy carrying a quote or a newline still parses.

## The reading surface

- The HTML board shows each lane's policies in its
  lane header cell, under the lane name and its
  count against limit, each policy a list item in a
  `lane-policies` list. A lane with no policies
  renders its header exactly as before. Policy text
  is hook output and is HTML-escaped before it
  enters the page, like every other value on it.
- The board data model carries them on the lane
  entries as `policies`, present only on lanes that
  declare them: an absent key, never null, the
  model's convention for an undeclared feature
  (design 042).
- Nothing else reads the policies. No command
  checks them and neither adopt nor set-lane
  refuses on them: this step is a place to track
  them, and the operator reads them where the work
  is.

## Choices log

- Mirror column policies over a new shape: the two
  tables differ only in what they key on, so they
  share validation, refusal discipline, and the
  track-first stance. One policies concept, read at
  the column and at the lane.
- Lane header cell over a second lane row: lanes
  already have a header cell carrying name and
  limit, so the policies ride where the lane is
  named instead of adding a row that lines up with
  nothing.
- Track first, enforce later: enforcement needs
  judgment, and judgment cannot be mechanical
  until the criteria are written down and used.
  Tagging criteria and refusing moves that miss
  them are later steps, shaped by how operators
  actually use the tracked policies.
