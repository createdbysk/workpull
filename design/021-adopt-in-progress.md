# Design 021 — Adopt a ticket already in progress

Superseded in part by `design/023-three-substate-model.md`:
adopt lands in wait, and the capacity gate compares
the single limit.

Superseded in part by issue #36: adopt takes a
required lane argument. The lane comes from the
argument, not from the backend; describe is fetched
on every adopt to validate it; the get-lane hook is
not consulted during adopt; and a terminal target
is exempt from the default-lane gate.

Superseded in part by `design/025-expedite.md`:
an adoption naming the expedite lane is exempt
from the matching state's limit; the lane-total
gate still applies.

## Command

- `adopt <ticket> <lane>`
- Ticket id and lane, no state. The lane is
  required. On a board that declares swimlanes the
  lane is one of the declared lanes; on a board
  without swimlanes the lane is the sentinel
  `WORKPULL_NO_LANE`. Validation is symmetric: a
  laned board rejects the sentinel and any
  undeclared lane name, and an unlaned board
  rejects any lane name. A refused lane exits 2
  before the adopt hook runs.
- A ticket that is not in progress enters Workpull in
  the first state, ungated, exactly as design 009
  specifies, in the named lane: a first-state
  adoption with a non-default lane enters the first
  state already laned, with no set-lane needed.
- A ticket that is already in progress enters Workpull
  in the state that matches its progress, subject to
  that state's capacity. It does not enter in the
  first state, and it is not moved afterwards.

## How Workpull learns the matching state

- The backend owns state knowledge, and hooks are how
  it speaks. Workpull learns the matching state from
  the existing get-state hook, before it calls the
  adopt hook, the same check-first shape transition
  uses in design 011.
- The get-state hook's contract covers a ticket that
  is not yet adopted: when the backend ticket already
  has progress in a state, the hook returns that
  state; when it has none, the hook exits non-zero.
  For an adopted ticket the hook behaves as design
  013 specifies, including returning the waiting-for
  state for a waiting ticket.
- Adopt runs the pre-check only when `GET_STATE_HOOK`
  is set. With no get-state hook configured, adopt
  behaves exactly as design 009 specifies, and a
  backend that rejects an in-progress ticket at its
  adopt hook keeps rejecting it.
- A get-state exit non-zero means the ticket reports
  no state. Adopt proceeds as a first-state adoption.
  A get-state exit 0 with empty stdout breaks the
  get-state contract: adopt exits 2 and adopts
  nothing, as the get-state command does.
- When get-state returns a state, adopt fetches
  describe to interpret it. A state describe does not
  list is a contract break: adopt exits 2, prints no
  ticket id, and does not call the adopt hook.
- When the returned state is the first state, adopt
  proceeds as a first-state adoption, ungated. An
  already adopted ticket in the first state reaches
  the adopt hook and is rejected there, as today.

## Capacity decision

- Describe is fetched on every adopt, before the
  get-state pre-check, to validate the lane
  argument against the declared swimlanes. A
  missing describe hook exits 2 before any other
  hook runs, as a missing adopt hook does.
- When the returned state is not the first state,
  adopt fetches a fresh count for that state and
  compares its work count against the state's work
  limit from describe. An `inf` work limit always
  has capacity. This is the same describe-plus-count
  gate transition and pull use; the backend provides
  the count and Workpull decides.
- The lane gates compare the named lane, never a
  backend-reported one: the get-lane hook is not
  consulted during adopt. When the matching state
  is a working state, an adoption naming the
  default lane is refused, and the named lane's
  total must be below its limit. A terminal target
  is exempt from the default-lane refusal: lane
  totals count working states only, so a terminal
  ticket holds no lane capacity, and the
  default-lane blocker exists to keep untriaged
  tickets out of work, which a terminal ticket is
  not in.
- Count reports adopted tickets. A ticket that is
  not yet adopted does not count against any state's
  capacity, so the ticket being adopted never counts
  itself against the slot it is about to take.
- Capacity available: adopt calls the adopt hook to
  place the ticket in work in the matching state.
- No capacity: adoption is refused. Adopt does not
  call the adopt hook, assigns no priority, writes
  nothing, exits 2, and prints no ticket id. The
  operator frees capacity and adopts again.
- Adopt never puts a ticket into a wait. A waiting
  ticket counts as work in the state it left, and a
  ticket adopted in progress left no Workpull state,
  so there is no state for it to count against while
  waiting. Refusal keeps the count contract of
  design 012 unchanged. The matching state's wait
  limit therefore plays no role in adopt.
- The count is the gate at adopt time. A slot filled
  by another actor between the count and the adopt
  hook can overshoot the limit by the racing
  adoptions, the same low-occurrence race transition
  accepts.

## Hook interface

- The adopt hook is `ADOPT_HOOK`, as in design 009,
  with the same command parsing and the same rule
  that context arrives only through environment
  variables.
- Context: `WORKPULL_TICKET` and `WORKPULL_LANE`
  always. `WORKPULL_LANE` carries the lane the
  operator named, or `WORKPULL_NO_LANE` on a board
  without swimlanes. On an in-progress adoption,
  and only then, the context also carries
  `WORKPULL_TO_STATE`, naming the matching state
  the ticket enters in work.
- The backend hook assigns the ticket the state
  Workpull names — the first state, or
  `WORKPULL_TO_STATE` — records it in the named
  lane, and assigns its initial priority. Workpull
  does not compute the key, does not assign the
  state itself, and does not check capacity inside
  the hook: the capacity decision is Workpull's,
  made before the hook runs. A backend that finds
  the ticket already recorded in a different lane
  refuses rather than guessing, as it does for a
  state label that disagrees with the named state.
- A backend hook that receives no `WORKPULL_TO_STATE`
  for a ticket already in progress in a non-first
  state rejects it with a non-zero exit, as today.
  That covers a backend whose get-state hook does
  not report progress states: the ticket is refused,
  never silently adopted into the first state.
- Hook output is unchanged: exit 0 with the bare
  ticket id on stdout means adopted. No TOML is
  involved in adopt output, so there is nothing to
  parse and nothing to evaluate.
- Missing hooks are errors, as in transition: no
  `DESCRIBE_HOOK` exits 2 on every adopt, because
  the lane argument is validated against describe;
  no `COUNT_HOOK` when the pre-check needs one
  exits 2; a failing hook preserves its exit code,
  and invalid describe or count output exits 2. No
  adoption is invented.

## Adopt result

- Adopted, in either path: the CLI exits 0 and
  prints the ticket id, and nothing else, for the
  Unix pipeline.
- Refused, lane not valid for the board (the
  sentinel or an undeclared name on a laned board,
  a lane name on an unlaned board): the CLI exits
  2, prints no ticket id, and reports the refusal
  on stderr. The adopt hook is not called.
- Refused, matching state at its work limit: the
  CLI exits 2, prints no ticket id, and reports the
  refusal on stderr. Nothing is written and no
  priority is assigned.
- Refused, backend reports a state not in describe:
  the CLI exits 2, prints no ticket id, and reports
  the refusal on stderr. The adopt hook is not
  called.
- Adopt hook exit non-zero means not adopted. The
  CLI preserves that exit code and prints no ticket
  id. That covers a ticket already adopted, a
  ticket in progress the hook was not told to place,
  and a race, as a hook failure.
- Adopt hook exit 0 with empty stdout means not
  adopted, as in design 009: the CLI exits 2 and
  prints no ticket id.
- A missing adopt hook means no adoption. The CLI
  exits 2 before any other hook runs, and no
  adoption is invented.
- The CLI does not validate a ticket. The backend
  validates it. An already adopted ticket in a
  non-first state whose state is full is refused by
  the capacity gate before the adopt hook runs;
  either way it is not adopted and nothing changes.

## Priority

- An in-progress adoption carries a priority like
  any other adopted ticket: the backend assigns a
  key after the maximum key among the tickets
  currently adopted, so adoption order among live
  tickets is priority order until a prioritize move
  changes it. Priority has no relationship to state,
  and the matching state does not change the key.
- A refused adoption assigns no key. The adopt hook
  is not called, so no key is issued and no later
  adoption's key is affected.

## GitHub adapter

- In the GitHub adapter, an issue carrying a
  `workpull:` state label but no per-ticket record
  is a ticket in progress that is not yet adopted.
  The label names its matching state. An issue
  carrying both a state label and a record is
  already adopted, and adopting it fails.
- Get-state returns the label's state for a
  label-only issue, so the core pre-check learns the
  matching state. Count counts only adopted issues
  (label and record) as work, and adopted records as
  wait, so a label-only issue consumes no capacity
  before adoption. Operations over adopted tickets
  skip label-only issues; a malformed record still
  fails.
- Adopt writes, per case. In every successful
  case on a board that declares swimlanes, the
  named lane's label is applied with the state
  label and the record, unless the issue already
  carries that lane's label:
  - No label, no `WORKPULL_TO_STATE`: the first
    state's label and the record with the initial
    key, as today.
  - Label naming the first state, no record, no
    `WORKPULL_TO_STATE`: the record only. The label
    is already the first state's and is not
    duplicated.
  - Label naming a non-first state, no record,
    `WORKPULL_TO_STATE` naming that same state: the
    record only, with the initial key after the
    maximum among currently adopted tickets. The
    ticket is in work in that state from adoption;
    claim picks it up there, unclaimed.
  - Label naming a non-first state, no record, no
    `WORKPULL_TO_STATE`: fails, writes nothing.
  - `WORKPULL_TO_STATE` naming a state the label
    does not name, or set with no label at all:
    fails, writes nothing.
  - A lane label naming a lane other than the one
    Workpull names, or any lane label on a board
    without swimlanes: fails, writes nothing. The
    label and the named lane disagree, and the
    adapter does not guess which is right.
  - Record already present: fails, writes nothing.
- The full-state case never reaches the adapter:
  core refuses before calling the adopt hook, so the
  adapter writes no label and no record for a
  refused adoption.
- Key rebalancing on adopt, when the new key grows
  too long, spreads keys over the adopted tickets
  including the newly adopted one, preserving
  waiting states and claim hashes, and writes the
  new ticket's label and record together, as today.

## What it does not do

- No wait entry on adopt. A full matching state
  refuses the adoption; it does not queue the
  ticket.
- No move of an adopted ticket. Adopting an already
  adopted ticket fails in every state; moving one
  is transition's job.
- No capacity gate on first-state adoption. The
  first state stays ungated, as in design 009.
- No create, no prioritize. Adopt only brings the
  ticket in and assigns its initial priority.
