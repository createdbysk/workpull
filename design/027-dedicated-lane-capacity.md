# Design 027 — Dedicated lane capacity per column

Each lane holds dedicated capacity in every
column, with two forms of slack on top (issue 42;
per-lane slack modes, design 047). One tall lane bogarts a column's
WIP limit and starves the other lanes: lane
totals cap a lane across the working states,
but nothing caps a lane's share inside one
column, so a lane with many tickets fills a
column and a lane with room to spare waits
upstream. The fix gives every lane a slice
of every working column: the slices sum to
the column's WIP limit, its dedicated WIP,
and slack sits on top of that limit — excess
capacity reserved for burst loads. It comes in
two forms (design 047): column slack, which only
a lane in `column` mode may borrow when its own
slice is full, and lane slack, declared per lane
with a non-zero amount, which only that lane can
borrow. Each lane declares a slack mode in every
working state — `none`, `column`, or `lane` —
and borrows from exactly one pool: a lane with
its own slack does not get to use the column's.
No double dips. Slack is not a lane and not a
carve-out of the limit: it is capacity declared
beyond the slices, and nothing sits in it.

This design is an opt-in schema evolution,
built on a branch for evaluation against real
use before it is committed to. A board that
does not declare slices keeps designs 023 and
025 exactly: shared column limit, lane totals,
the sum equality.

## The model

- A lane's slice of a working state is the
  number of seats that lane owns in that
  state. The slices in a working state add
  up to the state's WIP limit: the limit is
  the state's dedicated WIP, what the lanes
  add up to. A lane's seats are its own: no
  other lane's tickets take them.
- Slack is excess capacity on top of a
  state's WIP limit, reserved for burst
  loads, in two forms: column slack, borrowed
  only by lanes in `column` mode, and lane
  slack, a per-lane amount borrowed only by
  that lane (design 047). It is not a lane,
  not a place, and not carved out of the
  limit: no ticket is in slack, slack has no
  work of its own to protect, and no slice
  shrinks to fund it. A lane past its own
  slice in a state may borrow a seat from the
  one pool its mode names — its own amount in
  `lane` mode, the state's unused column slack
  in `column` mode, nothing in `none` mode.
  Dedicated slices are never borrowed — only
  slack. There is no eviction: a borrowed seat
  is held until that ticket finishes. The
  state's hard cap is derived, not declared:
  its WIP limit plus its column slack plus the
  lane-mode amounts.
- Slack usage is a tuning signal: a lane
  borrowing chronically has an undersized
  slice, slack never touched is oversized,
  and slack exhausted often means total
  capacity is too tight. Core derives the
  borrowed seats from counts, split by pool,
  and reports them in count output, so the
  operator can watch burst frequency over time
  and fix the capacity reservation. History is
  the operator's to sample; core keeps no event
  log.
- A lane's total is the sum of its slices
  over the working states. There is no
  separate lane-total cap: the slices are the
  cap, column by column.
- The expedite lane stands outside the
  slices, as it stands outside the sum
  equality (design 025). It has no slice
  entries, its tickets consume no slice and
  no slack, and its limit-1 rule is computed
  from counts as today.
- Everything else is as in designs 023, 025,
  and 026: sub-states, claim, finish, the
  backwards walk, backend routing, the
  default-lane blocker, the claimed-done lock.

## Describe

- `lane_capacities` is an optional table of
  tables: one entry per working state, each a
  table with one entry per non-expedite
  swimlane, each entry a non-negative integer
  — that lane's slice of that state. Zero is
  allowed: a lane that owns no seat in a
  state. `inf` is rejected, as for lane
  limits, so the sums stay checkable.
- `slack` is an optional table with one entry
  per working state, each a non-negative
  integer — that state's column slack, borrowed
  only by lanes in `column` mode. Zero is
  allowed, and `inf` is rejected. It is
  present exactly when `lane_capacities` is
  present: slices come with column slack
  declared, and column slack without slices
  means nothing. Column slack zero alone is not
  strict dedication: a `lane`-mode lane still
  borrows its own amount.
- `lane_slack` is an optional table of tables,
  present exactly when `lane_capacities` is
  present: one entry per working state, each a
  table with one entry per non-expedite
  swimlane, each entry declaring that lane's
  slack mode in that state — `none`, `column`,
  or `lane` with a non-zero integer `amount`,
  present exactly in `lane` mode (design 047).
  Every lane declares a mode in every working
  state; an undeclared mode refuses, naming the
  lane and the state. The expedite lane declares
  no mode.
- With swimlanes declared, exactly one of
  `lane_limits` and `lane_capacities` is
  present. `lane_limits` is today's schema
  (design 023); `lane_capacities` is this
  design's. Both together are rejected: two
  caps on the same lane would leave no rule
  for which one binds.
- Validation, when `lane_capacities` is
  present: swimlanes are required; the keys
  of both tables are exactly the working
  states (all but the first and last state,
  design 026), so the first state and the
  terminal state carry no slices and no
  slack — lane capacity binds in the working
  states only, as lane totals do today; each
  state's slice table and slack-mode table name
  exactly the non-expedite swimlanes; the slices
  in a state sum to that state's WIP limit,
  which is therefore finite; neither slack form
  participates in that sum — both are declared
  on top of the limit, column slack any
  non-negative size, lane amounts non-zero; the
  default
  lane has slice entries like every lane,
  normally zero, because its tickets never
  enter the working states (design 023).
  With no working state, both tables are
  empty and gate nothing, as `lane_limits`
  does today.
- The normalized rendering prints a
  `[lane_capacities."State"]` section per
  working state in describe order, lanes in
  swimlane order, in place of `[lane_limits]`,
  a `[slack]` section with one entry per
  working state in describe order, and a
  `[lane_slack."State"."Lane"]` section per
  working state and lane, mode and amount.

## Pull gates

The walk is design 026's. The gates per
candidate into a working state, when slices
are declared, replace the lane-total gate:

- The state limit gate reads the derived
  hard cap: an ordinary candidate needs the
  state's count below its WIP limit plus its
  column slack plus the lane-mode amounts; an
  expedite candidate is exempt
  (design 025). Outside the working states
  the cap is the declared limit, as today.
- The slice gate: a candidate in lane L may
  enter state S when L has room in S — its
  own slice is not full
  (`count.lanes[L] < capacities[S][L]`), or
  the one pool L's slack mode names has room
  (design 047): in `lane` mode, L below its
  slice plus its amount; in `column` mode,
  S has unused column slack to borrow; in
  `none` mode, never past the slice. Column
  borrowed seats in S are the column-mode
  lanes' excess over their slices summed, and
  unused column slack is `slack[S]` minus those
  seats; lane borrowed seats are the lane-mode
  lanes' excess summed, each against its own
  amount. Core derives both from the count
  breakdown against describe; the backend
  designates nothing.
- The slice gate applies to every pull into
  a working state, including a move within
  the working states. Under lane totals such
  a move needed no room, because the lane
  total did not change; under slices the
  ticket leaves one column's slice and takes
  a seat in another's, and that seat must be
  its lane's own or its slack pool's. This is
  the point of the dedicated slices.
- An expedite candidate is exempt from the
  slice gate, as from the state limit.
  Entering the working states still needs
  the expedite total below 1, computed from
  the count breakdowns over the working
  states, as today. A move within the
  working states needs no expedite room, as
  today.
- The default-lane blocker is unchanged: a
  candidate in the first state in the default
  lane does not move. Core still fetches the
  candidate's current state beside its lane
  in the swimlane path (design 026); under
  slices the fetch serves the blocker only.
- A pull into the first state or the
  terminal state is gated by the declared
  state limit alone (expedite exempt), as
  today: slices bind in the working states
  only.

## Adopt and set-lane

- Adopt in progress into a working state is
  gated by the derived hard cap (expedite
  exempt, design 025) and the slice gate for
  the named lane in that state: own slice
  room or room in the pool its mode names.
  The default-lane
  refusal is unchanged, and a terminal target
  is exempt from both lane refusals, as
  today. Adopting into the expedite lane
  needs the expedite total below 1, as
  today. First-state adopt is ungated, as
  today.
- Set-lane for a ticket in a working state
  needs the target lane to have room in that
  state: own slice room or room in the pool
  its mode names, computed on the counts
  before the change. Set-lane into the
  expedite lane needs the expedite total below
  1, as today. Set-lane out of the expedite
  lane (de-escalation, design 025) also needs
  room under the derived hard cap, limit plus
  column slack plus lane-mode amounts: the
  count excludes expedite tickets, so
  de-escalation raises the counted WIP by one,
  and slack room is room. The same-lane
  skip and the started-ticket default-lane
  refusal are unchanged. Set-lane outside
  the working states is ungated, as today.

## Count

- The count hook contract is unchanged: one
  number per state, expedite excluded, plus
  the per-lane breakdown when swimlanes are
  declared. Borrowed seats appear in their
  own lane's slice of the breakdown, over
  that lane's dedicated slice — that is what
  borrowing looks like in the numbers.
- The count command's output under
  capacities is rendered by core: the
  backend's numbers in normalized form, plus
  `slack_borrowed` and `lane_slack_borrowed`,
  the seats currently borrowed from the
  column pool and from lane pools, derived
  from the breakdown against describe and
  split by mode (design 047). The figures
  appear for working states only — slices bind
  there only — and are reported even at zero,
  because an untouched slack is itself a tuning
  signal. Without
  capacities the count output is the hook's
  text exactly as before. Sampling the
  readout over time is the operator's; core
  keeps no history.

## GitHub adapter

- `workpull.toml` carries the same keys:
  `[lane_capacities]`, `[slack]`, and
  `[lane_slack]` sections.
  Both are core describe keys, so the
  describe hook renders them with the rest
  of the configuration; they are not
  adapter-private. Semantic validation is
  core's, as for `lane_limits` today: the
  adapter renders, core validates.
- Count, claim, list-done, and every other
  hook are unchanged. The adapter reports
  per-lane counts as today; the slice and
  borrowing arithmetic is core's.
- The dogfood configuration is unchanged by
  this design: adopting slices on the
  dogfood board is a configuration decision
  for real-world evaluation, not part of
  this change.

## What breaks

- Nothing for a board without slices: the
  schema, gates, and rendering are designs
  023/025/026 exactly. The only visible
  change is the describe keys message, which
  now names `slack`, `lane_capacities`, and
  `lane_slack` among the allowed keys.
- A board with slices: `lane_limits` must
  go. A configuration carrying both is
  rejected. The lane-total gate is replaced
  by the slice gate, so a move within the
  working states can now be refused where
  lane totals let it through — that refusal
  is the dedicated slices working. The
  declared WIP limit of a working state
  becomes its dedicated WIP, and the state
  holds up to the limit plus its column slack
  plus the lane-mode amounts. Every lane must
  also declare a slack mode in every working
  state (design 047); undeclared refuses.
- Backends need no hook changes: count
  already reports the per-lane breakdown the
  slice arithmetic reads.

## Test plan

- Describe: slices happy path and rendering;
  column slack and lane slack modes required
  with capacities and rejected without;
  capacities and lane
  limits together rejected; slice sums per
  state against the state limit, with slack
  of any size on top accepted; keys of the
  tables exactly the working states; entries
  exactly the non-expedite lanes; zero slices
  and zero column slack; `inf`, negative, bool,
  and non-integer slices and slack rejected;
  undeclared modes, zero lane amounts, and the
  expedite lane named in `lane_slack` rejected;
  no
  working states with the empty tables.
- Pull: a starved lane's ticket enters its
  dedicated seat while a tall lane is at its
  slice; a column-mode lane past its slice
  borrows unused column slack; borrowing
  refused when the pool its mode names is
  exhausted; a lane-mode lane refuses with its
  own slack spent while column slack sits
  unused, and other lanes cannot consume its
  slack; a `none`-mode lane refuses past its
  slice; a lane cannot take another
  lane's unused dedicated seat; a move
  within the working states needs slice room
  in the target; expedite exempt and still
  capped at one in the working states; the
  default-lane blocker still applies;
  terminal and first-state targets ungated
  by slices.
- Adopt and set-lane: slice room, borrowed
  room, and refusal in a working state;
  terminal adopt exempt; expedite adopt and
  set-lane still capped at one.
- Count: under capacities both borrowed
  figures are reported for a working state,
  at zero and above, split by pool; first and
  terminal states carry no figure.
- Component (real CLI, GitHub adapter, fake
  store): the starvation board — a tall lane
  at its slice does not starve a waiting
  lane; borrowing from each slack pool end to
  end, with the borrowed figures in count
  output;
  dedicated seats never borrowed; and a
  board without slices behaving exactly as
  today, tall lane filling the shared column
  included.
- Adapter: describe rendering with slices,
  column slack, and lane slack modes; malformed
  slice and slack tables refused at render.

## Choices log

- Slices are keyed state-then-lane
  (`lane_capacities."In Progress".Bug`):
  dedicated capacity is per column, and the
  sum that must check is per column, so the
  column is the outer key and each column's
  table stands alone.
- Slack sits on top of the slices, not
  carved out of the limit (Satish,
  2026-12-06, superseding this design's
  partition reading): the WIP limit is what
  the lanes add up to — the dedicated WIP —
  and slack is excess capacity reserved for
  burst loads, declared beyond it. In the
  partition reading, adding slack meant
  shrinking a slice; on top, no slice funds
  the burst capacity, and slack usage reads
  as how often the board runs beyond its
  dedicated WIP — the signal that tunes the
  reservation. The hard cap is derived
  (limit plus column slack plus lane-mode
  amounts, design 047), never declared.
- The declared `wip_limits` entry of a
  working state stays, as the dedicated WIP,
  equality-checked against the slice sum.
  Deriving it from the slices was rejected:
  `wip_limits` is one entry per state on
  every board (designs 001 and 026), and a
  derived entry would split that shape.
  Ignoring the declared value was rejected:
  a number nothing reads is dead
  configuration. Declared and checked, the
  limit means the same thing with and
  without slices — the reserved capacity —
  and the equality catches slices that do
  not add up to the intended reservation. A
  consequence: a working state's dedicated
  WIP is at least 1, as every declared limit
  is positive, so a column of pure slack
  with no dedicated seat is not expressible.
- Slack is a quantity, not a lane (Satish,
  2026-12-06, overruling this design's first
  build, which declared a slack lane holding
  tickets): a lane is a class of work, and
  slack is headroom, not a class — column slack
  owned by no lane, lane slack an amount owned
  by one lane (design 047). As a
  lane it competed for its own seats and
  could starve a dedicated lane — the
  failure this design exists to prevent. As
  a number on top of the limit, nothing sits
  in slack and the question of how a ticket
  enters it dissolves.
- `slack` and `lane_slack` are required
  exactly when `lane_capacities` is present:
  the outcome names slack as part of the
  design, and a board that wants strict
  dedication declares column slack of zero
  with every lane in `none` mode, which says so
  in the numbers instead of in a missing key.
- Column slack is keyed by state in its own
  table, beside the slice tables, and lane slack
  modes by state then lane in theirs: burst
  capacity is per column, and separate tables
  keep the lane namespace clean — a lane may
  still be named "Slack" without colliding with
  the headroom quantities.
- Slices cover exactly the working states:
  lane capacity has only ever bound in the
  working states (design 023), and slices in
  the first or terminal state would be
  numbers nothing reads.
- The expedite lane has no slice entries and
  declares no slack mode: it stands outside
  every sum (design 025), and an entry for it
  would either join the slice sum — breaking
  the outside-the-sums rule — or sit unread.
  Its limit-1 rule keeps its count-based form.
- Borrowing is derived by core from the
  count breakdown, not designated by the
  backend and not tracked (Satish,
  2026-12-06): the backend owns knowledge
  core cannot derive — priority order,
  routes, where a ticket sits — and borrowed
  seats are pure arithmetic on numbers core
  already has. A backend designation could
  only disagree with the counts, leaving
  core enforcing limits against a number it
  cannot verify. Core reads counts at
  decision time (design 023), and a borrowed
  seat is exactly a lane over its slice, so
  the breakdown against describe is the
  whole accounting. No hook learns a new
  question.
- The borrowed figures are exposed in count
  output as `slack_borrowed` and
  `lane_slack_borrowed`, split by pool,
  rendered by
  core under capacities, for working states
  only (Satish, 2026-12-06): slack usage
  over time — burst frequency — is the
  tuning signal for the reservation, and the
  readout is free at every count once core
  derives it. History and sampling stay
  operator-side; no event log in core, and
  the HTML view is not built yet and is not
  designed for here. Core renders the count
  in normalized form rather than echoing the
  hook's text: the borrowed figures are
  core-derived, so the output is core's
  rendering, as describe's is.
- The slice gate replaces the lane-total
  gate instead of joining it: the settled
  design makes lane totals the sum of
  slices, so a separate total cap would
  double-cap the same lane with no rule for
  which binds.
- A move within the working states needs
  slice room: the exemption under lane
  totals rested on the total not changing,
  and under dedicated slices the seat taken
  is in a different column. Keeping the exemption
  would let a lane hold seats it does not
  own in a column by arriving from another
  working state.
- Slack holds no tickets (Satish,
  2026-12-06): slack by its nature is left
  alone for when needed. The first build let
  tickets sit in a slack lane; that choice
  is overruled, and with slack as a quantity
  rather than a lane there is nothing to
  refuse at adopt or set-lane — no ticket
  can be in slack because slack is not a
  place.
- The default lane carries slice entries,
  normally zero: the table names every lane
  so the per-state sum is one rule, and a
  non-zero default slice is dead capacity
  the operator declared, as a non-zero
  default lane limit is today.

## What this supersedes

- Design 023, when slices are declared: the
  lane total as the lane gate (pull,
  adopt-in-progress, set-lane) and the
  sum equality over `lane_limits` are
  replaced by per-state slices and their
  per-state sums. Without slices, design 023
  is untouched.
- Design 025, when slices are declared: the
  expedite lane's limit lives in counts
  rather than a `lane_limits` entry of 1;
  the exemption, the exclusion from counts,
  and the outside-the-sums rule are
  unchanged.
- Design 001: the describe contract gains
  `slack`, `lane_capacities`, and `lane_slack`
  as allowed keys, with the validation and
  rendering above.
- Designs 005, 008, 009, 012, 013, 015, 016,
  018, 019, 020, 021, 022, 024, and 026 are
  unchanged in their contracts, except where
  the describe keys above reach them.
