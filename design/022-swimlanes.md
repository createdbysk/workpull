# Design 022 — Swimlanes

Superseded in part by `design/023-three-substate-model.md`:
lane limits are one number, and lane totals count
tickets in working states across sub-states.

Superseded in part by `design/025-expedite.md`:
set-lane's capacity check gains the de-escalation
state-limit refusal — set-lane out of the expedite
lane into an ordinary lane is refused in a working
state at its limit.

## What a swimlane is

- A swimlane is a named partition of tickets, declared
  by the backend in describe. A backend can partition
  its tickets into swimlanes. Columns have limits and
  rows have limits. Cells do not have limits.
- Columns are states. Each state has its own work
  limit and wait limit, as before. Rows are swimlanes.
  Each swimlane has one work limit and one wait limit
  across the working states. There is no per-state
  lane limit and no per-cell limit.
- WIP is work in progress. A lane limit is the same
  pair as a state limit, one work limit and one wait
  limit, held once per lane for the whole board.
- The sum of the state work limits over the working
  states equals the sum of the lane work limits, and
  the same holds for wait. Describe validation
  enforces both equalities.
- The backend owns lane membership. Workpull never
  assigns a ticket to a lane and never invents one.
  Lane definitions and limits live in describe
  output; per-ticket lane membership lives in backend
  metadata, reported through a hook. Core stores
  nothing.
- A lane is not a readiness signal. Readiness stays
  a state, not a color. A lane is a partition, like
  state. A ticket has a state, a claim, a priority,
  and a lane, and nothing else (requirement 006).

## Working states

- A working state is a state that is neither the
  first state in describe order nor terminal. A
  terminal state has no outgoing transition.
- The first state and terminal states are not
  working states. Their limits do not enter the
  sums, and tickets in them do not contribute to
  lane totals.
- A board with no working states has no lane
  capacity decisions: an empty transitions table
  makes every state terminal, a single state is
  both first and terminal, and a two-state board
  of first plus terminal has nothing between them.
  Lanes on such a board are inert partitions.

## Describe

- Describe gains an optional global `swimlanes` list,
  an optional `default_lane`, which must be a
  declared lane, and a `lane_limits` table. The same
  lanes exist in every state, like horizontal lanes
  on a physical board.
- Lane names obey the state-name rules: letters,
  digits, space, hyphen, and underscore only, no
  leading or trailing whitespace, not
  whitespace-only. Lane names are unique, and the
  list is non-empty when present.
- `lane_limits` is present exactly when `swimlanes`
  is present. It holds exactly one entry per declared
  lane, each an inline table with exactly `work` and
  `wait`, each a positive integer. A lane limit is
  finite: `inf` is rejected for a lane limit.
- Each state's `wip_limits` entry holds exactly
  `work` and `wait`, as before. There is no `lanes`
  table inside a state's entry.
- When swimlanes are declared, a working state's
  `work` and `wait` limits are finite: `inf` is
  rejected for a working state. The first state and
  terminal states may still be `inf`; they are
  excluded from the sums.
- When swimlanes are declared and at least one
  working state exists, validation enforces the
  sums: the working states' work limits sum to the
  lanes' work limits, and the working states' wait
  limits sum to the lanes' wait limits. With no
  working state there is nothing to sum, and the
  sum check does not apply.
- No `swimlanes` key means no lanes, and the output
  is exactly the lane-free output, validated exactly
  as before. The `describe` command's normalized
  rendering gains the `swimlanes` line, the
  `default_lane` line, and a `[lane_limits]` table
  in declared-lane order when present, and renders
  the lane-free output when absent.

## How a ticket's lane is known

- A hook, `GET_LANE_HOOK`, reports a ticket's lane.
  Context is `WORKPULL_TICKET` only. The hook prints
  the lane name on stdout. A non-zero exit means the
  ticket reports no lane.
- The hook is called only when describe declares
  lanes and a lane decision is needed, so a lane-free
  backend never sees it, and a move that no lane
  limit gates does not call it.
- A reported lane must be a declared lane. An
  undeclared lane, an empty output, or a missing
  hook is a contract break: exit 2, no decision.
- A ticket that reports no lane when a lane decision
  is needed cannot be checked against a lane limit:
  a transition for it is not allowed, a pull skips
  it, and an in-progress adoption of it is refused.
  The double limit — state limit and lane limit —
  then applies to every ticket that moves into or
  within the working states.

## The default lane

- Describe may name one declared lane as
  `default_lane`. A ticket with no lane of its own
  is in the default lane: it counts against the
  default lane's work and wait totals as well as the
  state's, so the double limit applies to every
  ticket, uniformly.
- The backend applies the default. Its get-lane hook
  returns the default lane for a ticket with no lane
  of its own, and its adopt hook records the ticket
  in the default lane at first-state adopt. Core
  never substitutes the default itself.
- The default lane is pre-work only: once work
  starts, a ticket cannot move into the default
  lane. Started means the ticket's state is past
  the first state. That is what core can see from
  get-state; core has no hook to ask about claims.
  See rough edge 1.
- A ticket cannot start in the default lane: a
  ticket in the default lane cannot transition out
  of the first state. It is claimed in the default
  lane and set-lane'd into a named lane first.
  Set-lane needs the claim token, so the claim in
  the default lane stays allowed and the blocker
  sits at the transition, not the claim. An
  in-progress adoption that would land in the
  default lane is refused the same way: a ticket
  adopted into a later state has started by
  definition. The blocker is not a capacity check
  and applies whether or not the destination is a
  working state.

## Lane totals

- A ticket contributes to its lane's totals only
  while it is in a working state: as work in the
  working state it occupies, or as wait for a
  working state it waits for. A waiting ticket
  counts as work in its lane in the state it left,
  when that state is a working state, and as wait
  in its lane in the state it waits for, when that
  state is a working state: the lane travels with
  the ticket, exactly as the ticket's counts do.
- Tickets in the first state and in terminal states
  do not contribute to lane totals, and no capacity
  decision in those states is gated by a lane limit.
- A lane's work total is the sum of its per-state
  work counts over the working states. Its wait
  total is the sum of its per-state wait counts
  over the working states. Every lane capacity
  decision compares a lane total with the lane's
  one limit. No decision compares a per-state lane
  count with a limit, because cells have no limits.

## Count

- Count returns `wait` and `work` for one state,
  plus a `lanes` breakdown when describe declares
  swimlanes:

  ```toml
  wait = 2
  work = 3
  lanes = {"Bug" = {work = 1, wait = 1}, "Feature" = {work = 2, wait = 1}}
  ```

- The breakdown names exactly the declared
  swimlanes and reports that state's slice of each
  lane: the lane's work and wait counts within the
  counted state. The slice is information. The lane
  limit binds the board-wide total, which core
  computes by summing the slices over the working
  states. The hook contract is unchanged in shape:
  one state per call, counts for that state.
- When describe declares no lanes, a breakdown is
  rejected. When describe declares lanes, a missing
  breakdown is a contract break, exit 2.
- Shape is validated; the numbers are the backend's.
  Core does not check that the per-lane numbers sum
  to the totals.
- The `count` command fetches describe only when
  `DESCRIBE_HOOK` is set, the same shape as adopt's
  pre-check in design 021. With no describe hook,
  count validates shape only, as before. Wherever
  counts feed a capacity decision, describe is
  already fetched, and the required-or-rejected
  rule is enforced there.

## Capacity decisions

### Transition

- A transition is allowed when the edge exists, the
  to-state's wait count is below its wait limit,
  and, when the to-state is a working state, the
  ticket's lane wait total is below that lane's wait
  limit. Reachability is settled from describe; no
  count and no lane is fetched for a to-state
  describe does not list. A ticket in the default
  lane in the first state cannot transition: it
  cannot start in the default lane and must be
  set-lane'd into a named lane first. The blocker
  bars starting only; a ticket past the first state
  in the default lane still transitions. See rough
  edge 8.
- The lane is fetched only when a lane decision is
  needed: the to-state is a working state, or the
  ticket is in the first state and a default lane is
  declared, so the start blocker can be checked. A
  move into a terminal state from a working state
  fetches no lane and is gated by the state limit
  alone.
- The immediate move moves the ticket into work
  only when the state work count is below its limit
  and the lane has work room. The lane has work room
  when the ticket's move does not raise the lane
  work total past its limit: a ticket already counted
  in the lane work total, in work in a working
  state, keeps the total unchanged by moving to work
  in another working state, and a ticket entering
  the working states from the first state needs the
  lane work total below its limit. State room with
  a full lane means the ticket waits, exactly as a
  full state does.
- The `transition` refusal names the blocking limit
  on stderr: the state's wait limit, the lane's wait
  limit, that the ticket reports no lane, or that
  the ticket cannot start in the default lane. An
  unreachable move keeps the single refusal,
  "transition is not allowed". `can-transition`
  stays a bare boolean.

### Pull and the cascade

- The pull and the cascade walk the waiting list in
  priority order and move the first ticket whose
  lane has work room, when the state has capacity.
  Priority order is global, across lanes; lanes only
  gate. Capacity does not sit idle behind a full
  lane.
- Lane work room on a pull follows the same rule as
  the immediate move. A candidate waiting for a
  working state whose every predecessor is a working
  state is already counted in its lane's work total,
  in the state it left, so moving it into work
  leaves the total unchanged and the lane does not
  gate it. Any other candidate needs its lane work
  total below the lane's work limit. A pull into a
  terminal state fetches no lane and is gated by the
  state limit alone.
- Lane per candidate comes from `GET_LANE_HOOK`,
  called until a movable ticket is found or the list
  ends. A candidate that reports no lane is skipped.
  A get-lane contract break mid-walk surfaces like
  any hook failure: earlier moves stand, the command
  exits 2.
- Each step still moves one ticket out of one wait,
  so both termination arguments hold unchanged.

### Claim

- Claim is unchanged. `claim-ticket <state>` claims
  across the whole state, highest priority first. A
  ticket in work is already counted, in its lane and
  its state, so lanes have nothing to gate. There is
  no lane argument.

### Adopt and adopt-in-progress

- First-state adopt stays ungated. The backend
  assigns the ticket's lane at adopt, the same way
  it assigns the initial priority key.
- Adopt-in-progress gains the lane half of its gate
  when the matching state is a working state: the
  matching state's work count and the ticket's lane
  work total must both be below their limits, else
  adoption is refused — exit 2, the adopt hook not
  called, no priority assigned, nothing written.
  The wait limits play no role. Adoption into a
  terminal state is gated by the state work limit
  alone. An adoption that would land in the default
  lane is refused the same way, before the lane work
  check: a ticket adopted into a later state has
  started, and a ticket cannot start in the default
  lane. First-state adopt into the default lane
  stays ungated.
- Core learns the lane from `GET_LANE_HOOK` in the
  same pre-check that learns the state, after the
  state work check passes.

## Changing lanes: set-lane

- `set-lane <ticket> <lane> <token>` moves a ticket
  to another lane. The token is the claim token, as
  in transition and discard: only the claim holder
  re-lanes a ticket. The claim itself is unchanged;
  set-lane does not move the ticket and does not end
  the claim.
- Core checks, in order: the target lane is a
  declared swimlane; the ticket's current state is
  in describe; a started ticket cannot move into
  the default lane; and, when the ticket's current
  state is a working state, the target lane's work
  total is below its work limit. A ticket already in
  the target lane skips the capacity check: it
  already occupies its slot.
- A ticket in the first state contributes to no lane
  total, so set-lane there can never refuse on
  capacity. A ticket in a terminal state likewise
  has no capacity check. Moving between lanes
  changes both lanes' totals; the check asks whether
  the target lane has work room for the ticket where
  it is heading.
- A refusal is exit 2 with a named reason on stderr,
  and the set-lane hook is not called.
- On success core calls `SET_LANE_HOOK` with
  `WORKPULL_TICKET`, `WORKPULL_LANE`, and
  `WORKPULL_TOKEN`, and prints the ticket id the hook
  returns. A missing hook is exit 2, a failing hook
  preserves its code, and empty output is exit 2, as
  in transition.
- A waiting ticket's lane change is checked against
  the target lane's work total, which counts the
  ticket in the working state it left when that
  state is a working state. Its wait occupancy is
  not checked. See rough edge 2.

## The GitHub adapter

- Lane membership is a label, `workpull-lane:<Lane>`.
  It must not start with `workpull:` — the state
  read returns the first `workpull:`-prefixed label
  and the system move rewrites every such label, so
  a lane label with that prefix would corrupt state
  reads. `workpull-lane:` does not match that
  prefix.
- A `get_lane.py` hook script reads the issue's lane
  label and prints the lane name. No lane label and
  a configured default lane returns the default lane;
  no lane label and no default exits non-zero. A
  label-only issue can carry its lane before adopt,
  so the adopt-in-progress pre-check can learn it.
- `count_state` groups adopted issues by lane label
  for the breakdown, in declared-lane order,
  unlabeled issues under the default lane when one
  is configured. The breakdown is the counted
  state's slice of each lane. The totals are computed
  exactly as before, and core sums the slices over
  the working states for lane decisions.
- Adopt applies the default lane's label to an
  unlabeled issue at first-state adopt when lanes
  are declared and a default lane is configured, so
  the issue carries its lane visibly from entry. An
  issue that already carries a lane label keeps it.
  An unlabeled in-progress issue would land in the
  default lane, so core refuses its adoption before
  the hook runs; the operator labels it with a named
  lane first.
- A `set_lane.py` hook script swaps lane labels
  after validating the token against the claim. The
  record is untouched, so the claim stands.
- Discard removes the lane label together with the
  state label and the record, so a discarded issue
  carries no Workpull data.
- The describe hook prints `workpull.toml` as it is;
  the operator adds `swimlanes`, `default_lane`, and
  the `lane_limits` table to the file.
- `claim_ticket` and `list_waiting` are unchanged:
  both sort by key across the whole state, and core
  does the lane gating.

## What stays unchanged

- Priority stays backend-owned. No hook receives or
  returns a priority value; hooks carry ticket ids
  only. The order is global and crosses lanes.
- Claim tokens: backend-issued, backend-stored,
  presented unchanged, never generated or validated
  by Workpull.
- Hook conventions: context only through
  `WORKPULL_*` environment variables, never
  interpolated; POSIX shlex parsing, no shell; output
  parsed as TOML and validated, never evaluated;
  hooks come only from operator-set environment.
- Exit codes: 0 means the operation happened, a
  failing hook's code is preserved, 2 means a
  contract break or a refusal.
- First-state adopt is ungated; adopt never puts a
  ticket into a wait; a refused adopt-in-progress
  assigns no priority and writes nothing.
- Release, discard, and prioritize are untouched.
  `LIST_WAITING_HOOK` unset still means pulls are not
  configured, silently, in both the cascade and the
  sweep.
- A lane-free backend — no `swimlanes` key, two-line
  counts, no get-lane hook — runs exactly as before.

## Choices log

- Lanes global, not per-state: one `swimlanes` list
  for the whole board, so a ticket's lane exists in
  every state and a transition's lane check is always
  defined.
- Lane limits live in one `lane_limits` table, one
  work limit and one wait limit per lane, required
  exactly when swimlanes are declared: rows have
  limits, and a lane without limits is not a lane
  in this model.
- The sum equalities are validation-enforced, not
  guidance: the working states' work limits sum to
  the lanes' work limits and likewise for wait, so
  the column limits and the row limits describe the
  same board capacity.
- `inf` is rejected for working-state limits and for
  lane limits when swimlanes are declared: a sum
  with an infinite term cannot equal anything, so
  finite limits are what make the equalities
  checkable. First-state and terminal limits may be
  `inf` and are excluded from the sums.
- Working states are the states that are neither
  first nor terminal: only they hold work that
  counts toward lane totals, so only they enter the
  sums and the totals.
- With no working state the sum check does not
  apply and lanes gate nothing: there is no working
  capacity for the sums to describe, and no ticket
  contributes to a lane total.
- Every capacity decision checks the lane total,
  never a per-state lane count: transition wait
  admission, the immediate move to work, pull
  candidate skipping, adopt-in-progress, and
  set-lane all compare a board-wide lane total with
  the lane's one limit.
- A move that leaves the lane work total unchanged
  needs no lane work room: a ticket already counted
  in the total, in work in a working state or
  waiting from one, occupies its slot before and
  after the move, so the limit is already respected.
- Pull decides already-counted from describe alone:
  a candidate waiting for a working state whose
  every predecessor is a working state must have
  left a working state, so it is already in the
  total. Core has no read of the state a waiting
  ticket left, and describe settles it when every
  predecessor agrees. See rough edge 9.
- Set-lane checks the target lane's work total when
  the ticket's state is a working state, and checks
  nothing on capacity in the first or a terminal
  state: the ticket's work slot is what set-lane
  moves between lanes, and a ticket outside the
  working states occupies no slot. Wait occupancy
  is not checked. See rough edge 2.
- The count breakdown stays per state, as
  information, and the lane limit binds the sum
  core computes over the working states: the hook
  contract keeps one state per call, and no hook
  needs to know which states are working.
- Every ticket reports a lane when lanes are
  declared and a lane decision is needed: the
  backend applies the default lane, and a ticket
  with no reported lane does not move into or
  within the working states, so the double limit
  has no leak.
- A ticket can change lanes after adopt, through
  `set-lane`: lane membership is corrected where the
  work is, under the claim, with the target lane's
  capacity checked at move time.
- Pull skips a full lane: the first movable ticket
  in priority order moves, because capacity does not
  sit idle (requirement 004).
- `claim-ticket` takes no lane argument: claim picks
  across the whole state, and a lane argument can be
  added later without breaking that.
- Adapter lane storage is a label: pre-adopt progress
  already lives in labels, so the adopt-in-progress
  lane check is possible.
- A ticket with no lane of its own goes in the
  declared default lane, applied by the backend:
  unlabeled work stays bounded by the default lane's
  limits instead of leaking past them.
- The transition refusal names the blocking limit on
  stderr: the operator learns which limit to free,
  and `can-transition` keeps its bare boolean
  contract.
- Count arithmetic is trusted: core validates the
  breakdown's shape, and the backend owns the
  numbers, as with every count before.
- Started means past the first state: that is the
  progress core can see, and core has no hook to ask
  about claims. See rough edge 1.
- A ticket cannot start in the default lane, blocked
  at the transition out of the first state, not at
  the claim: set-lane needs the claim token, so the
  claim in the default lane is the only way the
  ticket gets laned.
- Adopt-in-progress into the default lane is refused:
  a ticket adopted into a later state has started by
  definition, so landing in the default lane would
  start it there.
- A started ticket in the default lane is unreachable
  through core moves, because the transition,
  adopt-in-progress, and set-lane all refuse it;
  backend-reported state can still present one, and
  its later transitions move and a same-lane set-lane
  is a no-op. See rough edge 8.
- `set-lane` requires the claim token: re-laning is
  the claim holder's act, mirroring transition and
  discard.
- A same-lane `set-lane` skips the capacity check:
  the ticket already occupies its slot in that lane,
  so no new room is needed.
- A same-lane `set-lane` also skips the
  started-to-default refusal: a ticket already in the
  default lane set to the default lane again is not a
  move into the lane. See rough edge 8.
- The count breakdown is keyed to the global
  `swimlanes` declaration and names exactly the
  declared lanes: every count for a lane backend
  carries it, and core validates lane membership
  uniformly in every state.
- The `count` command enforces the breakdown rule
  only when `DESCRIBE_HOOK` is set: a setup with no
  describe hook keeps counting shape-only, as adopt's
  pre-check runs only when its hook is set (design
  021).
- There is no `get-lane` command: the lane is reported
  through the hook for capacity decisions, and no
  command needs to print it.
- The command is named `set-lane`: it sets the
  ticket's lane, in keeping with the existing verbs.

## Rough edges

1. Started is defined by state alone. A claimed ticket
   still in the first state counts as not started and
   may move into the default lane; a waiting ticket
   counts by the state it waits for, so a ticket that
   left the first state into a wait counts as started.
   Core cannot see claims, so no finer line is
   available to it. A ticket in the default lane in
   the first state cannot transition out of it until
   it is set-lane'd into a named lane.
2. A waiting ticket's lane change checks only the
   target lane's work total. Its wait occupancy in
   the target lane is not checked: get-state reports
   the waiting-for state, and core has no read of the
   state a waiting ticket left, so the work slot is
   the occupancy set-lane can settle.
3. With lanes declared and no default lane, a ticket
   nobody laned cannot transition into a working
   state, be pulled into one, or be adopted into one
   until it is claimed and given a lane with
   `set-lane`. Strictness at the door is the price of
   the double limit.
4. The pull calls `GET_LANE_HOOK` once per skipped
   candidate. A long wait behind full lanes costs one
   hook call per ticket walked past.
5. Count numbers are trusted. A backend can return
   lane numbers that do not sum to the totals, and
   core decides on them as returned.
6. Lane totals are read at decision time. A slot
   filled by another actor between the count and the
   hook can overshoot a lane limit by the racing
   moves, the same low-occurrence race transition
   accepts for state limits.
7. Hand-edited lane labels are the operator's own
   setup, under the same ruling as state labels
   (design 020): the adapter reads the first lane
   label it finds, and no reading is promised for zero
   or several.
8. A started ticket in the default lane is unreachable
   through core moves: the transition out of the first
   state, in-progress adoption, and set-lane into the
   default lane all refuse it. Backend-reported state
   can still present one, as with hand-edited lane
   labels. Its later transitions move, because the
   blocker bars starting in the default lane only, and
   a same-lane `set-lane` to the default lane is a
   no-op that skips the started check as well as the
   capacity check.
9. A pull into a working state with mixed
   predecessors — some working, some the first state —
   cannot tell from describe whether a candidate is
   already counted in its lane's work total, so it
   requires the total below the limit. A candidate
   that left a working state is then held to one slot
   of conservatism: the lane must be below its limit,
   not at it, for that candidate to move.
