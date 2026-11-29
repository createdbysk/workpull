# Design 022 — Swimlanes

## What a swimlane is

- A swimlane is a named partition of tickets, declared
  by the backend in describe. A backend can partition
  its tickets into swimlanes. WIP limits apply per
  swimlane within each state, alongside the state's
  own limits, and Workpull's capacity decisions
  respect both.
- WIP is work in progress. Each state has two limits,
  the work limit and the wait limit. A per-lane limit
  is the same pair, per lane: a work limit and a wait
  limit for the lane within the state.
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

## Describe

- Describe gains an optional global `swimlanes` list
  and an optional `default_lane`, which must be a
  declared lane. The same lanes exist in every state,
  like horizontal lanes on a physical board.
- Lane names obey the state-name rules: letters,
  digits, space, hyphen, and underscore only, no
  leading or trailing whitespace, not
  whitespace-only. Lane names are unique, and the
  list is non-empty when present.
- Each state's `wip_limits` entry may carry an
  optional `lanes` table of per-lane `work` and
  `wait` limits, each a positive integer or `inf`,
  validated like a state limit. `lanes` keys must be
  declared lane names.
- A lane absent from a state's `lanes` table is
  uncapped in that state: only the state limit
  binds. An operator can cap lanes in one state and
  leave another state plain.
- No `swimlanes` key means no lanes, and the output
  is exactly the lane-free output, validated exactly
  as before. The `describe` command's normalized
  rendering gains the `swimlanes` line, the
  `default_lane` line, and the `lanes` tables when
  present, and renders the lane-free output when
  absent.

## How a ticket's lane is known

- A new hook, `GET_LANE_HOOK`, reports a ticket's
  lane. Context is `WORKPULL_TICKET` only. The hook
  prints the lane name on stdout. A non-zero exit
  means the ticket reports no lane.
- The hook is called only when describe declares
  lanes, so a lane-free backend never sees it.
- A reported lane must be a declared lane. An
  undeclared lane, an empty output, or a missing
  hook is a contract break: exit 2, no decision.
- A ticket that reports no lane when lanes are
  declared cannot be checked against a lane limit:
  a transition for it is not allowed, a pull skips
  it, and an in-progress adoption of it is refused.
  The double limit — state limit and lane limit —
  then applies to every ticket that moves.

## The default lane

- Describe may name one declared lane as
  `default_lane`. A ticket with no lane of its own
  is in the default lane: it counts against the
  default lane's work and wait limits as well as
  the state's, so the double limit applies to every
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
  definition.

## Count

- Count returns `wait` and `work` plus a `lanes`
  breakdown when describe declares swimlanes:

  ```toml
  wait = 2
  work = 3
  lanes = {"Bug" = {work = 1, wait = 1}, "Feature" = {work = 2, wait = 1}}
  ```

- The breakdown names exactly the declared
  swimlanes. When describe declares no lanes, a
  breakdown is rejected. When describe declares
  lanes, a missing breakdown is a contract break,
  exit 2.
- Shape is validated; the numbers are the backend's.
  Core does not check that the per-lane numbers sum
  to the totals.
- A waiting ticket counts as work in its lane in
  the state it left, and as wait in its lane in the
  state it waits for: the lane travels with the
  ticket, exactly as the ticket's counts do.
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
  and the ticket's lane wait count is below that
  lane's wait limit in the to-state. Reachability
  is settled from describe; no count and no lane is
  fetched for a to-state describe does not list. A
  ticket in the default lane in the first state
  cannot transition: it cannot start in the default
  lane and must be set-lane'd into a named lane
  first. The blocker bars starting only; a ticket
  past the first state in the default lane still
  transitions. See rough edge 8.
- The immediate move moves the ticket into work
  only when the state work count and its lane's
  work count are both below their limits. State
  room with a full lane means the ticket waits,
  exactly as a full state does.
- The `transition` refusal names the blocking limit
  on stderr: the state's wait limit, the lane's
  wait limit, that the ticket reports no lane, or
  that the ticket cannot start in the default lane.
  An unreachable move keeps the single refusal,
  "transition is not allowed". `can-transition`
  stays a bare boolean.

### Pull and the cascade

- The pull and the cascade walk the waiting list in
  priority order and move the first ticket whose
  lane has work capacity, when the state has
  capacity. Priority order is global, across lanes;
  lanes only gate. Capacity does not sit idle
  behind a full lane.
- Lane per candidate comes from `GET_LANE_HOOK`,
  called until a movable ticket is found or the
  list ends. A candidate that reports no lane is
  skipped. A get-lane contract break mid-walk
  surfaces like any hook failure: earlier moves
  stand, the command exits 2.
- Each step still moves one ticket out of one wait,
  so both termination arguments hold unchanged.

### Claim

- Claim is unchanged. `claim-ticket <state>` claims
  across the whole state, highest priority first.
  A ticket in work is already counted, in its lane
  and its state, so lanes have nothing to gate.
  There is no lane argument.

### Adopt and adopt-in-progress

- First-state adopt stays ungated. The backend
  assigns the ticket's lane at adopt, the same way
  it assigns the initial priority key.
- Adopt-in-progress gains the lane half of its
  gate: the matching state's work count and the
  ticket's lane work count must both be below
  their limits, else adoption is refused — exit 2,
  the adopt hook not called, no priority assigned,
  nothing written. The wait limits play no role.
  An adoption that would land in the default lane
  is refused the same way, before the lane work
  check: a ticket adopted into a later state has
  started, and a ticket cannot start in the default
  lane. First-state adopt into the default lane
  stays ungated.
- Core learns the lane from `GET_LANE_HOOK` in the
  same pre-check that learns the state, after the
  state work check passes.

## Changing lanes: set-lane

- `set-lane <ticket> <lane> <token>` moves a ticket
  to another lane. The token is the claim token,
  as in transition and discard: only the claim
  holder re-lanes a ticket. The claim itself is
  unchanged; set-lane does not move the ticket and
  does not end the claim.
- Core checks, in order: the target lane is a
  declared swimlane; the ticket's current state is
  in describe; a started ticket cannot move into
  the default lane; the target lane's work count
  in the ticket's current state is below its work
  limit. A lane with no limit entry in that state
  is uncapped. A ticket already in the target lane
  skips the capacity check: it already occupies
  its slot.
- A refusal is exit 2 with a named reason on
  stderr, and the set-lane hook is not called.
- On success core calls `SET_LANE_HOOK` with
  `WORKPULL_TICKET`, `WORKPULL_LANE`, and
  `WORKPULL_TOKEN`, and prints the ticket id the
  hook returns. A missing hook is exit 2, a failing
  hook preserves its code, and empty output is
  exit 2, as in transition.
- A waiting ticket's lane change is checked against
  the lane work count in the state get-state
  reports, which for a waiting ticket is the state
  it waits for: the check asks whether the new
  lane has work room where the ticket is heading.
  See rough edge 2.

## The GitHub adapter

- Lane membership is a label, `workpull-lane:<Lane>`.
  It must not start with `workpull:` — the state
  read returns the first `workpull:`-prefixed label
  and the system move rewrites every such label, so
  a lane label with that prefix would corrupt state
  reads. `workpull-lane:` does not match that
  prefix.
- A new `get_lane.py` hook script reads the issue's
  lane label and prints the lane name. No lane
  label and a configured default lane returns the
  default lane; no lane label and no default exits
  non-zero. A label-only issue can carry its lane
  before adopt, so the adopt-in-progress pre-check
  can learn it.
- `count_state` groups adopted issues by lane label
  for the breakdown, in declared-lane order,
  unlabeled issues under the default lane when one
  is configured. The totals are computed exactly
  as before.
- Adopt applies the default lane's label to an
  unlabeled issue at first-state adopt when lanes
  are declared and a default lane is configured,
  so the issue carries its lane visibly from
  entry. An issue that already carries a lane
  label keeps it. An unlabeled in-progress issue
  would land in the default lane, so core refuses
  its adoption before the hook runs; the operator
  labels it with a named lane first.
- A new `set_lane.py` hook script swaps lane labels
  after validating the token against the claim.
  The record is untouched, so the claim stands.
- Discard removes the lane label together with the
  state label and the record, so a discarded issue
  carries no Workpull data.
- The describe hook prints `workpull.toml` as it
  is; the operator adds `swimlanes`, `default_lane`,
  and the per-state `lanes` tables to the file.
- `claim_ticket` and `list_waiting` are unchanged:
  both sort by key across the whole state, and core
  does the lane gating.

## What stays unchanged

- Priority stays backend-owned. No hook receives
  or returns a priority value; hooks carry ticket
  ids only. The order is global and crosses lanes.
- Claim tokens: backend-issued, backend-stored,
  presented unchanged, never generated or validated
  by Workpull.
- Hook conventions: context only through
  `WORKPULL_*` environment variables, never
  interpolated; POSIX shlex parsing, no shell;
  output parsed as TOML and validated, never
  evaluated; hooks come only from operator-set
  environment.
- Exit codes: 0 means the operation happened, a
  failing hook's code is preserved, 2 means a
  contract break or a refusal.
- First-state adopt is ungated; adopt never puts a
  ticket into a wait; a refused adopt-in-progress
  assigns no priority and writes nothing.
- Release, discard, and prioritize are untouched.
  `LIST_WAITING_HOOK` unset still means pulls are
  not configured, silently, in both the cascade and
  the sweep.
- A lane-free backend — no `swimlanes` key,
  two-line counts, no get-lane hook — runs exactly
  as before.

## Choices log

- Lanes global, not per-state: one `swimlanes` list
  for the whole board, so a ticket's lane exists in
  every state and a transition's lane check is
  always defined.
- Every ticket reports a lane when lanes are
  declared: the backend applies the default lane,
  and a ticket with no reported lane does not move,
  so the double limit has no leak.
- A ticket can change lanes after adopt, through
  `set-lane`: lane membership is corrected where
  the work is, under the claim, with the target
  lane's capacity checked at move time.
- Pull skips a full lane: the first movable ticket
  in priority order moves, because capacity does
  not sit idle (requirement 004).
- `claim-ticket` takes no lane argument: claim
  picks across the whole state, and a lane argument
  can be added later without breaking that.
- Adapter lane storage is a label: pre-adopt
  progress already lives in labels, so the
  adopt-in-progress lane check is possible.
- A ticket with no lane of its own goes in the
  declared default lane, applied by the backend:
  unlabeled work stays bounded by the default
  lane's limits instead of leaking past them.
- The transition refusal names the blocking limit
  on stderr: the operator learns which limit to
  free, and `can-transition` keeps its bare
  boolean contract.
- Count arithmetic is trusted: core validates the
  breakdown's shape, and the backend owns the
  numbers, as with every count before.
- A lane limit above its state limit is a dead
  number, left to the backend: the backend decides
  limit values, and the state limit binds first.
- Started means past the first state: that is the
  progress core can see, and core has no hook to
  ask about claims. See rough edge 1.
- A ticket cannot start in the default lane,
  blocked at the transition out of the first state,
  not at the claim: set-lane needs the claim token,
  so the claim in the default lane is the only way
  the ticket gets laned.
- Adopt-in-progress into the default lane is
  refused: a ticket adopted into a later state has
  started by definition, so landing in the default
  lane would start it there.
- A started ticket in the default lane is
  unreachable through core moves, because the
  transition, adopt-in-progress, and set-lane all
  refuse it; backend-reported state can still
  present one, and its later transitions move and
  a same-lane set-lane is a no-op. See rough
  edge 8.
- `set-lane` requires the claim token: re-laning is
  the claim holder's act, mirroring transition and
  discard.
- A waiting ticket's lane change is checked
  against the destination state's lane work count:
  get-state reports the waiting-for state, and the
  check asks for work room where the ticket heads.
  See rough edge 2.
- A same-lane `set-lane` skips the capacity check:
  the ticket already occupies its slot in that
  lane, so no new room is needed.
- A same-lane `set-lane` also skips the
  started-to-default refusal: a ticket already in
  the default lane set to the default lane again
  is not a move into the lane. See rough edge 8.
- The count breakdown is keyed to the global
  `swimlanes` declaration and names exactly the
  declared lanes: every count for a lane backend
  carries it, and core validates lane membership
  uniformly in every state.
- The `count` command enforces the breakdown rule
  only when `DESCRIBE_HOOK` is set: a setup with no
  describe hook keeps counting shape-only, as
  adopt's pre-check runs only when its hook is set
  (design 021).
- A lane absent from a state's `lanes` table is
  uncapped in that state: an operator caps lanes
  where they matter and leaves other states plain.
- There is no `get-lane` command: the lane is
  reported through the hook for capacity decisions,
  and no command needs to print it.
- The command is named `set-lane`: it sets the
  ticket's lane, in keeping with the existing verbs.

## Rough edges

1. Started is defined by state alone. A claimed
   ticket still in the first state counts as not
   started and may move into the default lane; a
   waiting ticket counts by the state it waits for,
   so a ticket that left the first state into a
   wait counts as started. Core cannot see claims,
   so no finer line is available to it. A ticket
   in the default lane in the first state cannot
   transition out of it until it is set-lane'd into
   a named lane.
2. A waiting ticket's lane change checks only the
   destination state's lane work room. Its lane
   wait occupancy in that state and its lane work
   occupancy in the state it left are not checked:
   get-state reports the waiting-for state, and
   core has no read of the state a waiting ticket
   left.
3. With lanes declared and no default lane, a
   ticket nobody laned cannot transition, be
   pulled, or be adopted in progress until it is
   claimed and given a lane with `set-lane`.
   Strictness at the door is the price of the
   double limit.
4. The pull calls `GET_LANE_HOOK` once per skipped
   candidate. A long wait behind full lanes costs
   one hook call per ticket walked past.
5. Count numbers are trusted. A backend can return
   lane numbers that do not sum to the totals, and
   core decides on them as returned.
6. Lane counts are read at decision time. A slot
   filled by another actor between the count and
   the hook can overshoot a lane limit by the
   racing moves, the same low-occurrence race
   transition accepts for state limits.
7. Hand-edited lane labels are the operator's own
   setup, under the same ruling as state labels
   (design 020): the adapter reads the first lane
   label it finds, and no reading is promised for
   zero or several.
8. A started ticket in the default lane is
   unreachable through core moves: the transition
   out of the first state, in-progress adoption,
   and set-lane into the default lane all refuse
   it. Backend-reported state can still present
   one, as with hand-edited lane labels. Its later
   transitions move, because the blocker bars
   starting in the default lane only, and a
   same-lane `set-lane` to the default lane is a
   no-op that skips the started check as well as
   the capacity check.
