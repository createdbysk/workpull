# Design 023 — Three sub-states under one limit per state

Superseded in part by `design/025-expedite.md`:
when an expedite lane is declared, count
excludes expedite tickets, the expedite lane
stands outside the sum equality, claim and
list-done take expedite tickets first, and
set-lane de-escalation out of the expedite lane
is refused in a working state at its limit.

Superseded in part by
`design/026-backend-decided-routing.md`: the
transition graph is gone — describe carries no
transitions table and routing is the backend's;
the predecessor derivation, the immediate pull,
and the cascade are replaced by the backwards
walk asking candidates per state; working states
are all but the first and last state, and the
last state is the single terminal.

Superseded in part by
`design/027-dedicated-lane-capacity.md`: when a
board declares `lane_capacities`, the lane total
as the lane gate and the sum equality over
`lane_limits` are replaced by per-state slices
and their per-state sums. Without slices this
design is untouched.

## The model

- Each state holds tickets in three sub-states:
  wait (arrived, not started), in work (claimed,
  being worked), and done (finished, awaiting
  pull). A ticket is in exactly one sub-state of
  exactly one state at any time.
- States are the interface. Sub-states are
  implementation detail: they never appear in
  describe, count, or get-state output, and no
  command names a sub-state. The backend tracks
  sub-state placement; Workpull decides capacity
  from state totals.
- One WIP limit per state covers all three
  sub-states. There is no work limit and no wait
  limit. Count returns one number per state: the
  total tickets in the state, across all three
  sub-states.
- The transition graph is a linear chain: each
  state has at most one outgoing transition and
  at most one incoming transition. Linearity is
  an invariant, not validated; behavior on a
  cyclic or branching graph is undefined.
- Tickets move between states only by pull. No
  worker command moves a ticket between states.
  A state pulls done tickets from the previous
  state into its own wait while its total is
  below its limit.
- A ticket has a state, a claim, a priority, and
  a lane, and nothing else (requirement 006).
  Sub-state is derived from two backend facts per
  ticket: whether it is claimed, and whether it
  is finished. Finished means done, claimed or
  not. Not finished and claimed means in work.
  Not finished and unclaimed means wait.

## Claim

- Claim is the distributed lock, as in design
  005: backend-issued token, backend-stored,
  presented unchanged, never generated or
  validated by Workpull (design 015).
- `claim-ticket <state>` picks the top unclaimed
  ticket in the state among wait and done
  tickets, in priority order. Claiming a wait
  ticket moves it to in work. Claiming a done
  ticket leaves it done, claimed, until continue
  moves it to in work. No unclaimed ticket in
  wait or done means exit 1 from the hook, and
  no claim.
- In work if and only if claimed and not
  finished. The claim ends on finish, stop,
  or discard. A claim taken on a done ticket
  precedes continue and survives it. There is
  no claim expiry.

## Finish, continue, stop

- `finish <ticket> <token>` moves a ticket from
  in work to done, inside its state, and ends
  the claim. It replaces transition: there is
  no to-state argument, and finishing is never
  refused for capacity, because done is internal
  to the state and the ticket keeps the budget
  it already held. The finish hook
  (`FINISH_HOOK`, `WORKPULL_TICKET`,
  `WORKPULL_TOKEN`) validates the token against
  the claim and that the ticket is in work, and
  prints the ticket id. A token that does not
  match, or a ticket not in work, means exit 1
  and no move.
- `continue <ticket> <token>` moves a ticket
  from done to in work, inside its state. It
  requires a fresh claim first: claim the done
  ticket, then continue with that claim's token.
  The claim stays. The continue hook
  (`CONTINUE_HOOK`, `WORKPULL_TICKET`,
  `WORKPULL_TOKEN`) validates the token and that
  the ticket is done, and prints the ticket id.
  Continue is not a backward move: no state
  transition happens.
- `stop <ticket> <token>` moves a ticket from
  in work to wait, inside its state, and ends
  the claim. It replaces release: the worker
  stops, the ticket returns to wait for the next
  claim. The stop hook (`STOP_HOOK`,
  `WORKPULL_TICKET`, `WORKPULL_TOKEN`) validates
  the token and that the ticket is in work, and
  prints the ticket id.
- Finish, continue, and stop share the result
  shape of the commands they replace: hook exit
  0 with the bare ticket id means done; a
  non-zero exit preserves its code and prints
  nothing; exit 0 with empty stdout is exit 2;
  a missing hook is exit 2.
- `can-transition` is removed, and there is no
  can-finish. Finish has no capacity refusal for
  core to predict, and core cannot see claims or
  sub-states, so there is no decision for a
  can-command to report. The finish hook's exit
  code is the answer.
- `discard` is unchanged (design 018): claim
  holder only, token invalid afterwards.

## Pull and the cascade

- The system moves tickets between states. The
  mover is the system, with no claim and no
  token, through `SYSTEM_MOVE_HOOK`
  (`WORKPULL_TICKET`, `WORKPULL_TO_STATE`), as in
  design 016. The hook moves a done ticket from
  its state into the to-state's wait. A ticket
  not done in the to-state's predecessor, or a
  ticket with a claim, means exit 1 and no
  move.
- Candidates come from `LIST_DONE_HOOK`
  (`WORKPULL_STATE` only), which prints
  `tickets = [...]`, the unclaimed done
  tickets in that state in priority order,
  first is highest. A claimed done ticket is
  not a pull candidate: the claim is the
  lock, and the system does not move locked
  tickets. It
  replaces `LIST_WAITING_HOOK`. The immediate
  pull on finish does not need it: the ticket
  is known. Unset disables only the cascade
  and the pull sweep: finish still succeeds
  and pulls its own ticket, no cascade runs,
  and the pull sweep moves nothing and exits
  0, silently, as in designs 016 and 019.
- The predecessor of a state is derived from
  describe transitions, not from any hook: the
  state whose transition target is this state.
  The linear invariant makes the predecessor
  unique; the first state has none.
- The cascade is piggybacked on finish, the
  command that makes a ticket pullable. After
  the finish hook marks the ticket done,
  Workpull checks the next state for capacity:
  a fresh count below its limit, and lane room
  when lanes gate the move. With capacity, the
  system pulls the just-finished ticket into
  the next state's wait in the same finish
  command. That pull opens a slot in the state
  the ticket left, and the backward cascade
  runs from there: pull the highest-priority
  movable done ticket from the predecessor into
  the opened state, one per open slot, each
  step gated by a fresh count, one state at a
  time toward the first state, stopping at the
  first pull that moves nothing or at a state
  with no predecessor. Without capacity, the
  ticket stays done and no cascade runs, because
  no slot opened.
- `pull` sweeps as in design 019, adapted: fetch
  describe once, visit states in reverse order,
  and in each state loop — fresh count; at the
  limit, the state is done; list the
  predecessor's done tickets; empty, the state
  is done; move the first movable ticket into
  wait and print its id; loop. The first state
  has no predecessor and is skipped. One pass
  is enough, by the same downstream-first
  argument as design 019. Every moved ticket is
  printed, one per line, in the order moved, as
  its move completes.
- Discard opens a slot and does not trigger the
  cascade, as in design 019: the pull sweep
  covers slots opened outside finish. Stop,
  continue, and claim change no state's total
  and trigger nothing.
- A cascade or sweep failure leaves earlier
  moves applied, nothing rolled back, as in
  designs 016 and 019.

## Describe

- `wip_limits` holds exactly one entry per
  state, a single value: a positive integer, or
  `inf` for unlimited. The `work`/`wait` pair
  is gone. Validation rejects a zero, negative,
  string, table, or other non-integer non-`inf`
  value, and a state missing from or extra in
  the table, as before.
- `lane_limits`, when swimlanes are declared,
  holds exactly one entry per lane, a single
  non-negative integer. Zero is allowed: a lane
  with limit zero holds no tickets in the
  working states. `inf` is rejected for a lane
  limit, and for a working state's limit when
  lanes are declared, so the sum stays
  checkable, as in design 022.
- The sum equality is one: the working states'
  limits sum to the lanes' limits, enforced by
  validation when lanes are declared and at
  least one working state exists. Working
  states are defined as in design 022.
- The normalized rendering prints the single
  values in place of the pairs; everything else
  about describe (names, transitions, trust) is
  as in design 001. Transition validation is
  unchanged: a target must be later than its
  source. Linearity is not validated.

## Count

- Count returns one number per state:

  ```toml
  count = 3
  ```

  plus a `lanes` breakdown when describe
  declares swimlanes, one number per lane, that
  state's slice of the lane:

  ```toml
  count = 3
  lanes = {"Bug" = 1, "Feature" = 2}
  ```

- The breakdown names exactly the declared
  lanes, is required exactly when lanes are
  declared, and is rejected otherwise, as in
  design 022. Shape is validated; the numbers
  are the backend's, and no sum against the
  total is checked. When an expedite lane is
  declared, the count excludes its tickets and
  the breakdown still shows them (design 025).
- The `count` command fetches describe only
  when `DESCRIBE_HOOK` is set, as in design 022;
  wherever counts feed a capacity decision,
  describe is already fetched and the
  required-or-rejected rule is enforced there.

## Get-state

- Get-state returns the state the ticket is in,
  and nothing else. A done ticket reports its
  own state. The waiting-for rule of design 013
  is gone: there is no wait state for a ticket
  to be in, only sub-states the interface does
  not name.

## Adopt

- Adopt lands a ticket in the first state's
  wait, ungated, as in design 009. Adopt in
  progress (design 021) lands the ticket in the
  reported state's wait, capacity-checked
  against that state's single limit, and the
  lane total when the state is a working state:
  refused, exit 2, adopt hook not called, no
  priority assigned, when either is at its
  limit. The pre-check shape, hook context
  (`WORKPULL_TICKET` and `WORKPULL_LANE`, plus
  `WORKPULL_TO_STATE` only on the in-progress
  path), and refusal reporting are as in design
  021.
- Adopt takes a required lane argument (issue
  #36): `adopt <ticket> <lane>`, the sentinel
  `WORKPULL_NO_LANE` on a board without
  swimlanes, validated symmetrically against
  describe on every adopt. The ticket arrives in
  the named lane in whichever state it enters,
  first state included. The lane gates at adopt
  compare the named lane; the get-lane hook is
  not consulted during adopt.
- "Adopt never puts a ticket into a wait" is
  reversed in wording only: wait is now a
  sub-state of the state the ticket enters, not
  a queue for another state, so landing in wait
  is landing in the state, not started.

## Swimlanes

- One limit number per lane. A lane's total is
  the sum of its per-state counts over the
  working states, across all sub-states: a
  ticket counts in its lane while it is in a
  working state, in any sub-state. Tickets in
  the first state and terminal states do not
  contribute, as in design 022.
- Every capacity decision compares the lane
  total with the lane's one limit: pull
  candidate gating, adopt-in-progress, and
  set-lane. A move that leaves the lane total
  unchanged needs no lane room: pulling a
  ticket from a working state's done into
  another working state's wait keeps it counted
  in the same lane total, so the lane does not
  gate it. A pull from the first state into a
  working state enters the working states and
  needs the lane total below its limit. A pull
  into a terminal state fetches no lane and is
  gated by the state limit alone.
- Pull walks the predecessor's done list in
  priority order and moves the first ticket
  whose lane has room, skipping a full lane and
  a ticket that reports no lane, as in design
  022. Lane per candidate comes from
  `GET_LANE_HOOK`, unchanged.
- The default lane is pre-work only, as in
  design 022. A ticket in the default lane
  cannot leave the first state: pull and the
  cascade never pull a default-lane ticket out
  of the first state, so it stays done there
  until set-lane'd into a named lane. Claim and
  finish in the first state in the default lane
  stay allowed: set-lane needs the claim token,
  so the claim is the only way the ticket gets
  laned. Adopt-in-progress into the default
  lane is refused when the target is a working
  state, and set-lane into the default lane for
  a started ticket is refused, as in design
  022. A terminal target is exempt from the
  adopt refusal: lane totals count working
  states only, and a terminal ticket is not in
  work. Started still means past the first
  state, what core can see from get-state.
- Set-lane is unchanged in shape: claim holder
  only, target lane declared, started tickets
  cannot move into the default lane, and when
  the ticket's state is a working state the
  target lane's total must be below its limit.
  A same-lane set-lane skips the capacity check.
- A ticket that reports no lane when a lane
  decision is needed does not move into or
  within the working states: a pull skips it,
  as in design 022. Adopt needs no reported
  lane: the operator names the lane at adopt,
  and the lane gates compare the named lane.

## What this supersedes

- Design 001: the `wip_limits` pair shape and
  its validation. Replaced by one value per
  state.
- Design 005: which tickets claim can pick.
  Claim now picks among wait and done tickets;
  the lock itself is unchanged.
- Design 009 and 021: adopt lands in wait; the
  capacity gate compares the single limit; the
  no-wait-entry rule is reversed in wording.
- Design 010: release is replaced by stop.
- Design 011: transition is replaced by finish.
  No to-state, no wait-state entry, no capacity
  check.
- Design 012: count returns one number, not
  wait and work.
- Design 013: the waiting-for rule is removed.
- Design 014: can-transition is removed, with
  no can-finish.
- Design 016: the system move is triggered by
  finish, not transition; candidates are done
  tickets of the predecessor, listed by
  `LIST_DONE_HOOK`; the gate is the state total
  against the single limit.
- Design 019: the sweep pulls from the
  predecessor's done into wait; the gate is the
  state total against the single limit.
- Design 022: lane limits are one number; lane
  totals count tickets in working states across
  sub-states; the sum equality is single; the
  default-lane blocker sits at pull, not at a
  worker transition; set-lane compares the one
  lane total.
- `design/ticket-lifetime.md` and
  `design/event-storm-mapping.md` are
  historical snapshots of the old model,
  superseded by this design.
- Designs 002, 003, 008, 015, 018, and 020 are
  unchanged in their contracts, except where
  the hook and output shapes above reach them.

## Choices log

- One bare value per state in `wip_limits`, and
  one bare value per lane in `lane_limits`: the
  pair carried two meanings in its field names;
  one limit needs no field name, and a bare
  value cannot be misread as a pair.
- Zero is allowed for a lane limit: a lane that
  holds nothing in the working states is a
  legitimate partition, and the sum equality
  still checks with zero as a term.
- `count` is the field name for the state total:
  the command is count, and the number is the
  count of tickets in the state.
- Claim picks among wait and done tickets:
  continue needs a fresh claim on a done ticket,
  and claim-ticket is the only claim command, so
  done tickets must be claimable. Priority order
  across both keeps claim's one rule: top
  unclaimed ticket in the state.
- Sub-state is derived from claimed and
  finished, with finished winning: a claimed
  done ticket awaiting continue is still done,
  because continue, not the claim, is the act
  that returns it to work.
- A claimed done ticket is not a pull
  candidate: the claim is the lock, and the
  system does not move locked tickets, so
  `LIST_DONE_HOOK` lists only unclaimed done
  tickets and `SYSTEM_MOVE_HOOK` refuses a
  claimed one.
- The cascade piggybacks on finish only: finish
  is the command that makes a ticket pullable,
  and a pull is the only worker-triggered event
  that opens a slot. Discard opens a slot too,
  and stays with the sweep, as in design 019.
- The immediate pull on finish mirrors Event 8:
  a finished ticket whose next state has
  capacity moves in the same command, so finish
  followed by pull is the common path, not two
  commands.
- No can-finish: finish is never refused for
  capacity, and core cannot see claims or
  sub-states, so a can-command would have no
  decision to report.
- `LIST_DONE_HOOK` names the state whose done
  tickets it lists, and core derives the
  predecessor from describe: the done tickets
  live in the predecessor, and the linear
  invariant makes the predecessor unique, so
  the backend needs no predecessor knowledge.
- The default-lane blocker sits at pull: there
  is no worker transition out of the first state
  left to block, and pull is the only way out,
  so the blocker refuses the pull.
- The linear invariant is not validated:
  describe validation already rejects a target
  at or before its source, and behavior beyond
  the invariant is undefined rather than
  policed.
- The lane at adopt is named by the operator
  (issue #36), not reported by the backend:
  adopt predates lanes, and the backend-reported
  lane left no path for a ticket outside the
  system to acquire one. The argument is
  required, the sentinel `WORKPULL_NO_LANE`
  stands for no lane on an unlaned board, and
  describe is fetched on every adopt to validate
  the two symmetrically. The named lane reaches
  the hook as `WORKPULL_LANE`, always present,
  as set-lane's lane does.
- A terminal target is exempt from the
  default-lane refusal at adopt: lane totals
  count working states only, so the refusal's
  purpose — keeping untriaged tickets out of
  work — does not reach a terminal ticket. This
  is what lets a closed ticket adopt into the
  terminal state on a swimlane board (design
  024).
- The get-lane hook is not consulted during
  adopt: the named lane is the lane, and asking
  the backend too would leave two answers with
  no rule for which wins. A backend that finds
  the ticket already recorded in a different
  lane refuses, as it does for a disagreeing
  state label.

## Rough edges

1. Continuing a lower-priority done ticket can
   require claiming higher-priority wait tickets
   first, because claim picks by priority across
   wait and done and the worker does not choose
   the ticket. Priority order is global, as in
   design 022.
2. A claimed done ticket awaiting continue
   counts in its state's total and its lane's
   total, as any done ticket does. The claim
   changes no count.
3. Lane totals and state totals are read at
   decision time. A slot filled by another actor
   between the count and the move can overshoot
   a limit by the racing moves, the same race
   designs 016 and 022 accept.
4. Hand-edited backend state can present a
   started ticket in the default lane, as in
   design 022 rough edge 8. Pulls of it within
   the working states move; only leaving the
   first state is blocked, and it is already
   past it.
