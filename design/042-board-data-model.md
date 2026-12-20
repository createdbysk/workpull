# Design 042 — Board data model

The HTML board is one fixed view: a stylesheet is
the only customization, and a client that wants a
different view has nothing to build from. The board
state is therefore published as a data model, and
the client builds its own front-end view from it.
`workpull board --format json` prints the model as
one JSON document. HTML stays the default output
and is deprecated: once everyone has moved to
rendering from the data model, the HTML board is
deleted.

## The model

- The model carries all the data Workpull tracks
  or derives, not a subset: the declaration
  describe carries — states in order, WIP limits,
  lower limits, swimlanes with lane limits or
  dedicated capacity slices, slack, the default
  and expedite lanes, column and lane policies,
  work item types, feature toggles — and the live
  board —
  per-state and per-lane counts, per-state
  sub-state counts, the tickets in each state with
  sub-state, lane, type, entry time, and age, lane
  totals, and the derived figures: hard caps,
  collapsible, at-limit, borrowed and unused
  slack, below-lower-limit. A client never
  recomputes a number core already knows, and
  never goes without one. A state is collapsible
  when its hard cap is infinite, the HTML board's
  collapse rule (design 032), published so a
  client view collapses the same columns. The
  sub-state counts count the state's ticket list,
  expedite tickets included.
- Declaration is backend-owned and reaches core
  through describe; derived values are computed by
  core from the declaration and the live counts.
  The model publishes both, so the split stays
  invisible to the client.
- Breaches are named explicitly as data, each kind
  distinct: `over_hard_cap` for a state whose count
  is past its hard cap, `below_lower_limit` for a
  state under its declared lower limit,
  `lane_over_slice` for a lane past its dedicated
  slice in a working state that is past its hard
  cap, and `lane_over_limit` for a lane whose
  working-state total is past its limit. The lane
  limit is a real cap only under lane limits;
  under lane capacities a lane past its slices is
  borrowing, already named per state and in the
  borrowed-slack figure, except the expedite lane,
  which has no slice and a limit of one in both
  regimes. Borrowing inside the declared slack is
  not a breach at any grain: a state past its WIP
  limit but inside its slack, and a lane past its
  slice in a state inside its hard cap, are
  borrowing, and the borrowed figure names them.
  A lane over its slice breaches only when the
  borrowing runs past the slack — the state is
  over its hard cap.
- Under lane capacities a lane's `limit` in the
  model is the lane's total dedicated capacity,
  the sum of its slices over the working states,
  and its `at_limit` means the lane's total is at
  or over that dedicated capacity. That is a
  borrowing signal, not a breach: the lane is
  living on slack somewhere, and the breaches
  list says whether any of that borrowing ran
  past the slack.
- A feature the board does not declare is absent
  from the model, never fabricated — the way
  describe and count omit it (design 035). A board
  with no capacities carries no slice or slack
  fields; a state with no lower limit carries no
  below-lower-limit signal; a ticket with no
  recorded entry carries no age. The breaches list
  is always present, empty when nothing breaches,
  because breaches are derived, not declared.
- JSON has no infinity, so an unlimited WIP limit
  or hard cap renders as the string `"inf"`, the
  rendering describe already uses. Every other
  limit and count is a JSON number.
- The model carries `generated_at`, the render
  time, one clock reading for every age in the
  model, so a client can tell how stale the
  document is. Ages render in the board's compact
  floored form beside the exact entry time.
- Ticket order inside a state is the order the
  backend lists them, preserved as the HTML board
  preserves it; sub-state is the raw
  `wait`/`in_work`/`done` value, not a display
  label, because the client owns display.
- A state's count excludes expedite-lane tickets
  (design 025), exactly as `count` reports it; the
  ticket list and the per-lane breakdown include
  them, so the expedite tickets are in the model
  and visible as expedite, never silently folded
  into the count.

## The command

- `--format` takes `html` or `json`; `html` is the
  default, and the HTML page is byte-identical to
  the page before the option existed.
- `--css` styles the HTML page and nothing else,
  so `--format json` with `--css` refuses rather
  than silently ignoring the stylesheet.
- The model reads the same hooks the HTML board
  reads — describe, count, and list-state — with
  the same validation. No new hook, no backend
  change: a backend that serves the HTML board
  serves the data model.

## Choices log

- One command, two formats, over a separate
  command: the board is one thing read two ways,
  and the HTML format's deprecation reads as a
  format retiring, not a command disappearing.
- Absent keys over nulls for undeclared features:
  describe and count already omit what is not
  declared, and the model keeps that contract, so
  presence in the model means the board declared
  it.
- Breaches as a named list over flags scattered on
  states and lanes: a client that only wants what
  is wrong reads one list, and each kind names
  itself distinctly instead of collapsing into a
  boolean whose meaning the client must guess.
- Borrowing within slack named by the borrowed
  figure, never by the breaches list, at state
  grain and lane grain alike: slack exists to be
  borrowed, so using it is the system working,
  and only borrowing past it is a breach.
- The whole inventory over the subset first asked
  for: dedicated capacity, slack, and breaches are
  examples of what a client needs, not the
  boundary; anything core tracks belongs in the
  model, or the next client asks for the next
  missing piece.
