# Design 026 — Backend-decided routing

Different tickets follow different paths through
the states (issue 41). A ticket stops at the states
it needs and passes by the ones it does not: on a
board with a bottleneck state only some tickets
need, the tickets that need it stop there and the
tickets that do not bypass it entirely — never
counted there, never claimed there, never offered
to its pull.

Routing is the backend's decision. Workpull core
never sees a route, a kind, or a path. Core asks
the backend which tickets may pull into a state,
and the backend answers from its own routing,
looking as far back as its routing requires. The
bypass is not a feature core implements; it falls
out of who answers the pull.

## The model

- Describe declares states in order, with one WIP
  limit per state, and swimlanes as in design 023.
  There is no transitions table. The state order is
  walk and display order only; it no longer means
  every ticket passes through every state.
- The first state is intake: adopt lands there. The
  last state is the single terminal for all
  tickets, artificial if the workflow needs one.
  Working states are all the states between: every
  state but the first and the last. Lane totals
  and the lane-sum equality keep their design 023
  meanings over this derivation.
- A ticket's route — the sequence of states it
  passes through — is backend knowledge. Core has
  no route concept, no kind concept, and no path
  concept. How a backend decides a ticket's route
  is the backend's own design, below the contract.
- Sub-states, claim, finish, continue, stop,
  discard, count, get-state, set-lane, prioritize,
  and adopt are as in design 023, except where the
  pull and describe sections below reach them.

## Describe

- The describe output loses the `transitions` key.
  The required keys are `states` and `wip_limits`;
  `swimlanes`, `default_lane`, `expedite_lane`, and
  `lane_limits` remain optional as in designs 023
  and 025. A `transitions` key is an unknown key
  and is rejected with the keys message, like any
  other unknown key.
- Transition validation is gone: no source/target
  checks, no later-than-source rule. State-name,
  limit, lane, and sum validation are unchanged,
  with working states derived as above.
- The normalized rendering prints no transitions
  section.

## Pull

- The pull hook contract changes its question.
  `LIST_DONE_HOOK` receives `WORKPULL_STATE` naming
  the state being pulled into, and prints
  `tickets = [...]`: the candidates to pull into
  that state, in priority order, first is highest,
  expedite tickets first when an expedite lane is
  declared (design 025). The output shape is
  unchanged. The candidates are done, unclaimed
  tickets — the claimed-done lock of design 023 is
  unchanged, and the backend still filters claimed
  tickets out. Which states the candidates
  currently sit in is the backend's routing: a
  candidate may come from any state its route
  places before the target, however far back.
- The system move is unchanged in shape
  (`SYSTEM_MOVE_HOOK`, `WORKPULL_TICKET`,
  `WORKPULL_TO_STATE`): the hook moves a done,
  unclaimed ticket into the to-state's wait, and
  refuses a ticket that is not done, is claimed,
  or whose route does not lead to the to-state.
  The refusal rule is the backend's: core names
  only candidates the backend itself offered.
- Pull is one backwards walk. `pull` fetches
  describe once, then visits every state in
  reverse describe order — terminal first, intake
  last — and at each state loops: fresh count,
  candidates for the state, move the first
  candidate that passes the gates, print its id,
  repeat. The state is done when no candidate
  passes or the candidate list is empty. Every
  moved ticket is printed, one per line, in the
  order moved, as its move completes, as in
  design 019.
- The walk terminates: a move takes a done ticket
  and puts it in wait, so no ticket moves twice
  in one walk, and only finish creates done
  tickets. The moves in a walk are bounded by the
  done tickets at its start, whatever the
  backend's routing.
- The gates are as in designs 023 and 025, applied
  per candidate: the state limit (expedite
  candidates exempt), the lane total when the
  move enters the working states, and the
  default-lane blocker at the first state's exit.
  Two of the gates depend on where the candidate
  currently sits: a move within the working states
  needs no lane room, and only a candidate in the
  first state is blocked by the default lane. Core
  no longer knows a candidate's state from a
  predecessor derivation, so in the swimlane path
  core fetches the candidate's current state with
  `GET_STATE_HOOK`, next to the lane fetch it
  already makes. A candidate whose current state
  is not a working state needs lane room to enter
  one; a candidate in the first state in the
  default lane does not move. Outside the
  swimlane path no state is fetched: the state
  limit and the expedite test need only the lane,
  as in design 025.
- Unset `LIST_DONE_HOOK` disables the walk, as
  before: the pull sweep moves nothing and exits
  0, silently.

## Finish

- `finish <ticket> <token>` marks the ticket done
  in its state and ends the claim, as in design
  023, and then runs pull: the same backwards
  walk the `pull` command runs, in the same
  command. The immediate pull, the cascade, and
  the sweep are one mechanism now. Finish echoes
  only the finished ticket's id; the walk's moves
  are not printed, as the cascade's were not.
- Core no longer reads the finished ticket's
  current state or computes a next state: it
  cannot, because the next state is the backend's
  routing. The finished ticket moves when the
  walk reaches the state its route leads to, if
  the gates allow.
- Without `LIST_DONE_HOOK`, finish still succeeds
  and the walk moves nothing. The finished ticket
  waits in done until a pull with the hook set.
  Design 023's immediate pull worked without the
  hook because core knew the next state from
  describe; that knowledge is the backend's now.
- A walk failure leaves earlier moves applied and
  propagates its exit code, as in designs 016 and
  019. Discard still opens a slot without running
  the walk.

## GitHub adapter

Routing is adapter-private, like `github_project`
(design 024). The approach below was chosen by
experiment against the scenarios in issue 41; the
alternatives and the evidence are in the choices
log.

- `workpull.toml` may declare routes:

  ```toml
  default_route = "needs-satish"

  [routes]
  needs-satish = ["Options", "Backlog", "Satish", "Review", "Done"]
  bypass = ["Options", "Backlog", "Review", "Done"]
  ```

  A route is an ordered list of declared states,
  each state at most once, starting at the first
  state and ending at the last. `default_route`
  names the route of a ticket that carries no
  route of its own, and is required when routes
  are declared. With no routes declared, every
  ticket's route is the states in order — the
  linear board every existing configuration
  describes, unchanged.
- A ticket's route is a label,
  `workpull-route:<name>`, mirroring the lane
  label. Adopt applies it: a route label already
  on the issue naming a declared route is kept;
  one naming an undeclared route refuses the
  adoption; no label applies the default route's
  label. Adopt also refuses when the state the
  ticket enters is not on its route, so an
  in-progress adoption cannot strand a ticket off
  its route. When no routes are declared, adopt
  applies no route label and refuses none: an
  issue carrying a route label on a routeless
  board is refused, as a lane label is on a
  laneless board.
- List-done answers candidates for the named
  state: adopted, finished, unclaimed tickets
  whose route's next state after their current
  state is the named state, expedite first, then
  priority key. A ticket whose current state is
  not on its route — a hand-edited label — is
  never offered, and system-move refuses it: the
  hand-edit ruling of design 020 applies, and the
  ticket waits for the operator to repair the
  label.
- System-move validates the move against the
  ticket's route instead of a transitions table.
  Terminal is the last state: entering it closes
  the issue as completed, as in design 024.
  Discard strips the route label with the state
  and lane labels.
- The describe hook renders the describe output
  from the configuration, always: `routes` and
  `default_route` are adapter-private and never
  reach core, exactly as `github_project` never
  does. The verbatim passthrough of design 020
  ends, because the configuration now holds keys
  core must not see.
- Count, claim, get-state, and get-lane are
  unchanged. A bypassed state never sees the
  ticket: it is never counted there, never
  claimed there, never offered to its pull,
  because the ticket is never in it.

## What breaks

- A describe output carrying `transitions` is
  rejected. Backends drop the table; routing
  moves below the contract.
- A board whose terminal state is not last —
  a mid-list state with no outgoing transition —
  changes meaning: that state is a working state
  now, and the last state is the terminal. The
  single-terminal rule is the replacement: make
  the last state the terminal, artificial if
  needed.
- `LIST_DONE_HOOK` implementations answer a new
  question with the same env and output shape.
  A hook still listing done tickets in the named
  state offers the wrong candidates.
- Finish without `LIST_DONE_HOOK` no longer pulls
  its own ticket.
- Pull on a swimlane board calls `GET_STATE_HOOK`
  per candidate into a working state. A backend
  with swimlanes must provide it; every backend
  that supports finish, set-lane, or
  adopt-in-progress already does.
- The GitHub adapter's `workpull.toml` loses
  `[transitions]` and may gain `[routes]` and
  `default_route`. A configuration still carrying
  `[transitions]` is malformed to the adapter.

## Test plan

- Describe: the new key set, the keys message, a
  `transitions` key rejected, working-state
  derivation in the sum equality (a mid-list state
  counts as working; the last state does not).
- Pull: the walk asks candidates per state in
  reverse order; a candidate from two states back
  moves; gates per candidate unchanged (state
  limit, lane room on entry, no room within
  working states, default-lane blocker from the
  first state, expedite exemption); termination
  with a backend offering a ticket for a state
  behind the walk.
- Finish: marks done, then walks; the finished
  ticket moves in the same command when its
  target has room; without the list hook nothing
  moves; a walk failure propagates.
- Component (mock backend with per-ticket
  routes): the bottleneck board — one ticket
  stops at the bottleneck, another bypasses it
  end to end, never counted, claimed, or offered
  there; genuinely different sequences on one
  board.
- Adapter: routes config parsing and validation,
  route label at adopt (kept, refused, defaulted),
  candidates-for-state from routes, system-move
  route validation, terminal as last state,
  describe rendering without private keys, and
  the bottleneck board end to end on the fake
  store.

## Choices log

- The backend answers the pull, rather than core
  computing routes from a declared graph: routing
  knowledge is backend knowledge, like priority
  (design 015) and state placement (design 021).
  Core never receiving a route is the same shape
  as core never receiving a priority value.
- Candidates are a list, not one next ticket per
  ask: core walks the list applying gates per
  candidate, as today. One-at-a-time would force
  core to tell the backend "not that one" after
  every gate refusal — a stateful conversation
  for no gain.
- The walk visits every state, intake included:
  whether anything routes into the first state is
  the backend's answer, not core's assumption.
  The walk's shape stays one rule.
- Finish runs the whole walk rather than a
  targeted pull of its own ticket: core cannot
  name the finished ticket's next state, and a
  targeted variant would need a second contract
  for the same gates. One walk, two triggers.
- Core fetches a candidate's current state for
  the lane gates instead of trusting the backend
  to pre-filter: the lane total is core's gate,
  computed from core's counts, and "enters the
  working states" is a fact about the candidate
  core must read, not a routing decision it must
  trust. The fetch sits beside the lane fetch
  core already makes.
- Adapter routes are named in configuration and
  carried as a label, chosen by experiment over
  two alternatives. Per-ticket paths stored in
  the issue record express the same sequences but
  duplicate the path into every record, strand
  every ticket adopted before paths existed, and
  give the operator no surface to set or change
  a route short of hand-editing the record.
  Skip lists — a linear order with per-state skip
  labels — express bypass but not genuinely
  different sequences: a ticket that reviews
  before it backlogs cannot be said. Named routes
  express every sequence, are declared once,
  mirror the lane label's operator surface (label
  the issue, then adopt), and leave the record
  untouched. With no routes declared the route
  is the states in order, so an existing
  configuration keeps its exact behavior.
- A route must start at the first state, end at
  the last, and name each state at most once:
  adopt lands in the first state, every ticket
  ends at the single terminal, and a repeated
  state would make "next" underivable from the
  current state alone. A configuration breaking
  these is malformed, loudly, rather than
  stranding tickets silently.
- The adapter's describe always renders: the
  configuration holds adapter-private keys now
  (`routes`, `default_route`, `github_project`),
  and verbatim passthrough would leak them to
  core, which rejects unknown keys.

## What this supersedes

- Design 001: the describe contract loses
  `transitions` — the keys, the validation, and
  the rendering.
- Design 016: candidates come from the backend's
  routing, not from a predecessor's done list;
  the system move's refusal rule is the route,
  not a transition.
- Design 019: the sweep is the backwards walk
  asking candidates per state; there is no
  predecessor.
- Design 020: the adapter's configuration loses
  `[transitions]`, gains adapter-private routes,
  and its describe renders instead of passing the
  file through.
- Design 023: the transition graph section — "a
  linear chain for now; branching arrives later
  with ticket kinds" — is superseded. There is
  no graph in core and no kind in the contract;
  branching is backend routing. The predecessor
  derivation, the immediate pull, and the cascade
  are replaced by the walk. Working states are
  all but the first and last state, replacing
  "no outgoing transition" as the terminal test.
- Design 024: terminal means the last declared
  state, not a state with no outgoing transition.
  The native-state mapping is otherwise unchanged.
- Designs 005, 008, 009, 012, 013, 015, 018, 021,
  022, and 025 are unchanged in their contracts,
  except where the pull and describe shapes above
  reach them.
