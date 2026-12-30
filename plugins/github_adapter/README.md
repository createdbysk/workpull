# GitHub adapter

A ready-made Workpull backend for GitHub Issues in one
repository. One hook script per hook lives here, backed
by the shared module `github_backend.py`. Workpull core
knows nothing about GitHub; the hooks are set in the
environment exactly like any other backend's hooks.

## Setup

Write `workpull.toml` at the target repository root, in
the describe shape: `states` in walk order and
`[wip_limits]` with one limit per state. The first
state is intake; the last state is the single
terminal for all tickets. To partition tickets into
swimlanes, add a global `swimlanes` list, an optional
`default_lane` naming one declared lane, and a
`[lane_limits]` table with one limit per lane:
tickets in the lane at any time, independent of
the per-column limits, `inf` for no limit. To
declare an expedite class of service, add
`expedite_lane` naming one declared lane, with limit
1 in `[lane_limits]`; see `design/025-expedite.md`. To
give each lane dedicated capacity in every working
state, add a `[lane_capacities."State"]`
table per working state, one slice per lane, and a
`[slack]` table of column slack per working state
and a `[lane_slack."State"]` table declaring each
lane's slack mode (`none`, `column`, or `lane` with
a non-zero amount), the slices in a state summing
to that state's limit; see
`design/027-dedicated-lane-capacity.md`,
`design/047-lane-slack-modes.md`, and
`design/050-independent-lane-limits.md`.
`[lane_limits]` may stay beside the slices as the
lane ceiling; omitting it declares no ceiling. To route different tickets through different states,
declare named routes: a `[routes]` table mapping a
route name to the ordered states its tickets pass
through, each route starting at the first state and
ending at the last, plus a `default_route` naming the
route of a ticket that carries no route of its own.
With no routes declared, every ticket's route is the
states in order. The describe hook reads that file
through the GitHub API and prints the describe shape
rendered from it. Adapter-only keys are never
printed, because Workpull core knows nothing about
them: `routes`, `default_route`, and an optional
`github_project` naming the number of a GitHub
Project linked to the repository.

Set the repository and credential in the environment
the hooks inherit:

- `GITHUB_REPOSITORY`: the target repository, as
  `owner/name`.
- `GITHUB_TOKEN`: a credential with write access to
  the repository's issues. Every operator's hooks must
  be able to edit issue bodies, because the per-ticket
  record lives in the body. When `github_project` is
  configured, the credential also needs Projects
  write access, or moves into In Progress fail.
- `GITHUB_API_URL`: optional, defaults to
  `https://api.github.com`.
- `WORKPULL_GITHUB_CONFIG_BRANCH`: optional, the
  branch `workpull.toml` is read from. When it is
  not set, the file is read from the repository's
  default branch.

Point each Workpull hook at the matching script, in
one `workpull-hooks.toml` in the working directory,
replacing `<python>` with the Python 3.12 interpreter
and `<path>` with this directory's path:

```toml
[hooks]
describe = "<python> <path>/describe.py"
adopt = "<python> <path>/adopt.py"
prioritize = "<python> <path>/prioritize.py"
claim-ticket = "<python> <path>/claim_ticket.py"
stop = "<python> <path>/stop.py"
finish = "<python> <path>/finish.py"
continue = "<python> <path>/continue.py"
discard = "<python> <path>/discard.py"
count = "<python> <path>/count.py"
get-state = "<python> <path>/get_state.py"
list-done = "<python> <path>/list_done.py"
list-state = "<python> <path>/list_state.py"
system-move = "<python> <path>/system_move.py"
get-lane = "<python> <path>/get_lane.py"
set-lane = "<python> <path>/set_lane.py"
get-times = "<python> <path>/get_times.py"
list-intervals = "<python> <path>/list_intervals.py"
get-type = "<python> <path>/get_type.py"
release = "<python> <path>/release.py"
```

An env var still wins over the file for its command —
`DESCRIBE_HOOK`, `ADOPT_HOOK`, and so on, one per
command name above — so an existing env-var setup
keeps working; see
`../../design/040-single-backend-config.md`.

No script here answers `depends-on-behind`
(design 049). This adapter holds no depends-on
data, so it claims no check it never made. A board
that holds depends-on data wires its own
`DEPENDS_ON_BEHIND_HOOK`; core asks it what a
ticket depends on that is behind it, and a name in
the answer refuses that ticket at pull.

The lane hooks are called only when `workpull.toml`
declares `swimlanes`; a lane-free configuration never
sees them. The get-type hook is called only when
`workpull.toml` declares `types`.

## How state is stored

- A ticket is one issue. The ticket id is the issue
  number, as a string.
- A workflow state is a label named `workpull:` plus
  the state name. An adopted ticket carries exactly
  one state label, naming its work state. GitHub
  creates a label that does not exist yet when it is
  first applied, so setup needs no label step.
- A swimlane is a label named `workpull-lane:` plus
  the lane name. It never starts with `workpull:`,
  so it cannot be read as a state label. The
  get-lane hook prints the lane on the label, or
  the configured `default_lane` when the issue
  carries no lane label. Adopt applies the lane
  Workpull names (`WORKPULL_LANE`, the required
  lane argument) as the lane label when lanes are
  declared; an issue already carrying that lane's
  label keeps it, and an issue carrying a
  different lane label is refused. `set-lane` swaps
  the lane label when the presented token matches
  the claim, and discard removes the lane label
  with the state label. Count groups adopted
  issues by lane label for the counted state's
  per-lane breakdown, unlabeled issues under the
  default lane when one is configured. A ticket
  cannot start in the default lane: Workpull never
  pulls a default-lane ticket out of the first
  state, and refuses an in-progress adoption
  naming the default lane for a working state,
  until the ticket is set-lane'd into a named lane.
  Claim and finish in the default lane stay
  allowed.
- A work item type is a label named
  `workpull-type:` plus the type name, mirroring
  the lane label. Types are declared as a `types`
  list in `workpull.toml` and passed through
  describe. Adopt applies the type Workpull names
  (`WORKPULL_TYPE`, the adopt type argument) as the
  type label; an issue already carrying that type's
  label keeps it, an issue carrying a different
  type label is refused, and on a board with no
  types declared an issue carrying a type label is
  refused. The get-type hook prints the type on
  the label and fails when the issue carries none,
  as a ticket adopted before types were declared
  does. List-state and get-times emit the type
  from the label when types are declared. Discard
  keeps the type label: it names what the work
  was, not board membership.
- A route is a label named `workpull-route:` plus
  the route name, mirroring the lane label. Adopt
  keeps a route label naming a declared route,
  refuses one naming an undeclared route, and
  applies the default route's label when the issue
  carries none; on a board with no routes declared
  an issue carrying a route label is refused.
  Adopt also refuses when the state the ticket
  enters is not on its route. List-done offers
  the finished, unclaimed tickets whose route's
  next state is the named state, and system-move
  validates the move against the route; a ticket
  whose state label is off its route — a hand-edit
  — is never offered and cannot move until the
  operator repairs the label. Discard removes the
  route label with the state and lane labels.
- The expedite lane is a swimlane like any other,
  with limit 1, outside the lane-sum equality.
  Count excludes expedite-lane issues from the
  state total and shows them in the expedite
  slice of the breakdown. Claim and list-done
  order expedite tickets before ordinary ones,
  priority order within each class, so an
  expedite ticket is claimed and pulled ahead.
  Workpull exempts an expedite ticket from state
  WIP limits at pull and at in-progress adoption;
  the expedite lane total still gates entry into
  the working states, so at most one expedite
  ticket is in work at a time.
- The adapter maps Workpull states onto GitHub's
  native states; Workpull core knows nothing about
  them. A ticket that reaches the terminal state (the
  last declared state) is closed as completed, and
  discard closes the issue as not planned, in the
  same write as the label and record changes.
  Adopting a closed issue places it in the
  terminal state, and the adapter never opens an
  issue. When
  `github_project` is configured, entering the
  state named In Progress sets the project's Status
  field to In Progress; no other state is mapped.
  Closed issues drop out of the list operations:
  count, list-done, and claim see only open issues,
  while get-state still reports a closed ticket's
  label state, or the terminal state when it
  carries no label.
- Everything else lives in one marked block in the
  issue body, between `<!-- workpull:record:start -->`
  and `<!-- workpull:record:end -->`: the priority
  order key (`key`), the finished flag (`finished`,
  only while the ticket is finished in its state),
  the claim token's hash (`token_hash`, only
  while it is claimed), and the history
  (`[[history]]` entries: the state and sub-state
  each transition entered, at the time core stamped
  the hook call with `WORKPULL_TIMESTAMP`). The
  adapter rewrites only that block; the rest of the
  body is left as it is. `times` answers the
  intervals derived from the history; discard
  strips the record whole, so a discarded ticket's
  times are not provided. `metrics` reads the same
  history for every adopted ticket through the
  list-intervals hook, closed tickets included; a
  ticket with no recorded history is absent from
  that answer, and a history starting mid-life
  understates its lead time.
- Priority keys are fractional order keys: decimal
  digit strings compared as fractions, never floats.
  A prioritize move computes the midpoint after the
  anchor ticket, `WORKPULL_TOP` computes a key before
  the first key, `WORKPULL_BOTTOM` computes a key
  after the last key and distinct from every closed
  ticket key, adopt assigns a key after the maximum
  key among the tickets currently adopted, and keys
  are rebalanced back to short keys when they grow too
  long.
- Adopt brings an issue in under the state label
  Workpull names: the first state's for a new issue,
  or the matching state's for an issue that already
  carries a `workpull:` label without a record —
  work already in progress — and in the lane the
  operator names at adopt. An issue with both a
  label and a record is already adopted, and adopt
  fails for it. Workpull refuses an in-progress
  adoption when the matching state is at its limit,
  when the named lane is at its limit for a working
  state, or when the named lane is the default lane
  for a working state, before the hook runs, so a
  refused adoption writes nothing. A terminal
  target is exempt from the default-lane refusal,
  so a closed issue adopts into the terminal state
  in the named lane.
- The claim token is generated at claim time and
  returned once, in the claim hook's output. Only its
  SHA-256 hash, in hex, is stored. A lost token cannot
  be recovered from the record; clearing a stuck claim
  takes an operator editing the record by hand, outside
  Workpull.

## Tests

The adapter's tests run against a fake GitHub layer,
never the live API. Setting `WORKPULL_GITHUB_STATE_FILE`
to a JSON file selects the file-backed store the tests
use: the file holds the repository config text under
`config` and the issues under `issues`, each with a
`number`, a `body`, and `labels`, plus the native
`state`, `state_reason`, and `project_status` once
the adapter writes them.
