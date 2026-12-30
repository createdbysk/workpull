# Changelog

What changed for an operator pulling a new version: what
breaks, what is new, and what action a board's config or
tooling needs. Entries land in Unreleased with the change
that makes them true. Cutting a release moves Unreleased
under that version's heading and opens a fresh Unreleased
above it; each version is tagged `v<version>` and its
section here is the release notes. An operator reads the
sections between the version they run and the version
they pull.

## Unreleased

## [0.6.0]

### Breaking / Action required

- Lane limits stand independent of the per-column
  limits (design 050, #73, lane limits independent
  of per-column limits). Each lane holds its own
  limit on tickets in the lane at any time, like
  the expedite lane at one, so a low-priority lane
  cannot build inventory ahead of the bottleneck.
  The sum rule is gone: lane limits no longer sum
  to the working-state limits, and `inf` declares
  no limit, consistent with columns. Action:
  re-read every `[lane_limits]` number before
  pulling this version — the same numbers change
  meaning from a share of working room to a hard
  lane ceiling, and a lane whose share was smaller
  than its real inventory now refuses pulls.
  Capacities boards may add `[lane_limits]` as a
  ceiling on top of the slices; declaring none
  keeps the old behavior.

## [0.5.1]

### Changed

- Histogram grain is configurable (#72,
  configurable histogram grain). The stakeholder
  sets a grain of a number of hours or a number of
  days; one grain runs throughout, with no switch
  at one day. Only buckets holding lead times
  show, each labeled on the x axis; the y axis
  shows counts in normal order. Action: none.

## [0.5.0]

### Added

- Lead time histogram prototype (#70, lead time
  histogram; #71, basic responsive histogram).
  `pulled-work-metrics/index.html` renders lead
  times from a metrics JSON document: buckets by
  hours under one day and by days beyond, lane
  drop-down with stacked lane colors across the
  entire system, time range filter, legend, basic
  responsive layout. Action: none. Open the page
  and pick a metrics JSON document, or read the
  bundled sample.

## [0.4.0]

### Breaking / Action required

- Adopt ranks the ticket at once (design 048, #68,
  adopt ranks the ticket at once). The product owner
  adopts a ticket and it takes its place in line,
  below every ticket already in line; no ticket
  travels the board unranked. Core calls the
  prioritize hook with `WORKPULL_BOTTOM` after the
  adopt hook, and `prioritize <ticket>
  WORKPULL_BOTTOM` ranks a ticket below the line by
  hand. Action: a board with no prioritize hook
  must wire one before it pulls this version;
  adopt refuses before any mutation until it does.
  Boards with a prioritize hook need no action.

### Added

- Pull asks what a ticket depends on that is behind
  it (design 049, #69, pull asks what B depends on
  that is behind B). A board can wire
  `DEPENDS_ON_BEHIND_HOOK`, or `depends-on-behind`
  in the hooks config. Core asks the backend once
  per ticket it would pull, with `WORKPULL_TICKET`
  and `WORKPULL_TO_STATE`. The backend answers
  `behind = [...]` in TOML: each name is what the
  ticket depends on that is behind it. An empty
  list moves the ticket. A name refuses that
  ticket, names each blocker on stderr, and pull
  continues with other tickets. Workpull holds no
  depends-on data and judges no position; the
  backend holds both. Action: none. A board with
  no such hook pulls exactly as before.

## [0.3.0]

### Breaking / Action required

- Slack is declared per lane (design 047, #67,
  per-lane slack modes). Each column has two forms
  of slack: column slack only a lane in `column`
  mode may borrow, and lane slack only that lane
  can borrow. Every
  non-expedite lane in every working state declares
  a slack mode in a new `[lane_slack]` table:
  `none`, `column`, or `lane` with a non-zero
  `amount`. A lane with its own slack does not get
  to use the column's slack. Action: on a
  capacities board, add `[lane_slack]` declaring a
  mode for every lane in every working state —
  `column` everywhere preserves the previous
  borrowing behavior — before pulling this version;
  an undeclared mode refuses at config read, naming
  the lane and column. Boards without lane
  capacities are unchanged. This change releases
  as v0.3.0.

## [0.2.1]

### Added

- Flow metrics are one JSON document a client
  renders (#44, metrics dashboard). `workpull
  metrics` computes lead time per completed ticket
  with nearest-rank percentiles, throughput per UTC
  day, cumulative flow per state per day, aging open
  tickets, and per-state time totals, with breakdowns
  by type and by lane where tickets carry them. Core
  computes from every ticket's intervals, answered by
  the new `list-intervals` hook
  (`LIST_INTERVALS_HOOK`, or `list-intervals` in
  `workpull-hooks.toml`); the GitHub adapter answers
  it from stored history, closed tickets included.
  Action: wire the new hook to use metrics; unwired,
  `metrics` refuses naming the hook, and nothing else
  changes. See `design/046-metrics.md`.
- A client is notified around every board change
  (#63, pre- and post-mutation hooks).
  `PRE_MUTATION_HOOK` runs once before a change lands
  and `POST_MUTATION_HOOK` once after, for every
  mutating command — `adopt`, `prioritize`,
  `claim-ticket`, `stop`, `finish`, `continue`,
  `discard`, `pull`, `set-lane`, `release` — and
  neither fires for a read-only command. The hooks
  also resolve from `pre-mutation` and
  `post-mutation` entries in `workpull-hooks.toml`,
  env winning, like every other hook. Context is
  `WORKPULL_COMMAND`, `WORKPULL_TIMESTAMP`, and
  `WORKPULL_TICKET` where the command names a ticket;
  a claim token never reaches either hook, and hook
  stdout is discarded. A pre-mutation failure refuses
  the command and the board does not change. A
  post-mutation failure is reported on stderr and the
  command still succeeds, because the change already
  landed. Action: none unless adopting; wire the
  post hook to a re-render to keep a board view
  current. See `design/044-mutation-hooks.md`.
- Lanes can carry their own policies, in addition
  to column policies (#65, lane policies). A
  `[lane_policies]` table in `workpull.toml` names
  each lane's policies as free text; the board data
  model carries them on the lane entries and the
  HTML board shows them in the lane header. This
  step only tracks policies: nothing is enforced on
  adopt or set-lane, and a partial or inconsistent
  declaration refuses where the config is read.
  Action: none unless adopting. See
  `design/045-lane-policies.md`.

## [0.2.0]

### Breaking / Action required

- Claim tokens travel by file, never by stdout or argv
  (#49, claim token by file). `claim-ticket` now takes a
  required claim-file argument —
  `workpull claim-ticket <state> <claim-file>` — creates
  it mode 600, writes the claim TOML there, and prints
  only the ticket id; `-` is refused, there is no stdout
  form. `finish`, `stop`, `continue`, and `discard` take
  `<ticket> <token-file>` and `set-lane` takes
  `<ticket> <lane> <token-file>`, where the token file
  holds the claim TOML or the raw token, or is `-` for
  stdin. Action: update every script and wrapper that
  captured the claim from stdout or passed the token as
  an argument, in the same pull; the old forms refuse.
  The claim file must not already exist — each claim
  takes a fresh path. Delete the claim file when the
  claim ends.
- A partial or inconsistent board declaration now
  refuses where the config is read, on the first
  operation, instead of being silently ignored or
  failing only where the feature is exercised (#58,
  declaration is the feature gate). This covers routes
  declared without a `default_route`, a `default_route`
  with no routes or naming none, an empty or malformed
  routes table — a route that is not a list, names an
  undeclared or repeated state, or does not run from
  the first state to the last — a `github_project`
  that is not a positive integer, a default or
  expedite lane beside no swimlanes, naming no
  declared swimlane, or equal to each other, a
  malformed `[features]` table, and unknown keys in
  `workpull.toml`. The refusal is the generic
  `malformed workpull.toml` and names nothing. Action:
  if the first command after pulling refuses that way,
  diff your config against the list above and fix the
  declaration that matches; a valid config is
  unchanged and needs nothing.

### Added

- Workpull ships as tagged releases (#64, tagged
  releases). A client pulls a named version —
  `git fetch --tags`, then check out the tag, for
  example `v0.2.0` — instead of a moving branch, and
  reads that version's section in this file as its
  release notes; the GitHub release for the tag
  carries the same block. Versions run `v0.2.0`,
  `v0.2.1`, and so on, with a breaking change bumping
  the minor. Action: move to pulling tags; the
  adopter pointer branch retires once the adopter is
  on tags. See `design/043-tagged-releases.md`.
- The board state is a data model a client renders
  its own view from (#62, board data model).
  `workpull board --format json` prints one JSON
  document carrying everything Workpull tracks or
  derives: states with limits, hard caps,
  collapsible, counts, sub-state counts, tickets,
  policies, and slack figures; lanes with limits,
  totals, and dedicated capacity slices; breaches
  named distinctly — over hard cap, below lower
  limit, lane over slice, lane over limit — with
  borrowing inside the declared slack named by the
  borrowed figure, never as a breach; and the
  render time. A feature the board does
  not declare is absent, never fabricated. The
  HTML board stays the default output and is
  deprecated: it will be deleted once everyone has
  moved to rendering from the data model, so new
  tooling reads the JSON. Action: none unless
  adopting; no backend change, the model reads the
  same hooks as the HTML board. See
  `design/042-board-data-model.md`.
- Columns can carry their own policies (#52, column
  policies). A `[policies]` table in `workpull.toml`
  names, per column, the criteria a ticket must meet
  to enter, start work in, finish in, and leave the
  column; describe carries them through and the board
  shows them in a second header row, one cell per
  column. This step only tracks policies: nothing is
  tagged mechanical or judgment, and nothing refuses
  a transition on them. Action: none unless adopting;
  a partial or inconsistent table refuses where the
  config is read. See `design/041-column-policies.md`.
- A lost claim token no longer locks a ticket forever
  (#29, lost claim token). `workpull release <ticket>`
  ends the claim without the token: the backend clears
  it, the ticket returns to wait in its state, and the
  lost token can never act again. Release refuses an
  unclaimed ticket. Action: wire `RELEASE_HOOK` to use
  the `release` command — with the GitHub adapter,
  `RELEASE_HOOK="<python> <path>/release.py"`. See
  `design/039-lost-claim-token.md`.
- Dedicated lane capacity with shared slack is on the
  mainline, gated by declaration (#42, dedicated lane
  capacity; #57, capacities mainline). A board may
  declare `[lane_capacities]` — each lane's dedicated
  slice of every working column, slices summing to the
  column's WIP limit — plus a `[slack]` table of excess
  capacity on top of each limit that any lane past its
  slice can borrow, in place of `[lane_limits]`. The
  expedite lane stands outside the slices. Action:
  none. A board that does not declare slices keeps lane
  totals exactly as before; declare slices and slack
  together to adopt it. See
  `design/027-dedicated-lane-capacity.md`.
- Enter and exit times are recorded, and
  `workpull times <ticket>` reads a ticket's intervals
  back (#43, enter/exit times). Core stamps mutating
  hook calls with `WORKPULL_TIMESTAMP`, except
  `prioritize` and `set-lane`, which are not stamped;
  the
  GitHub adapter stores the history in the ticket's
  record and answers from it. Action: wire
  `GET_TIMES_HOOK` to use the `times` command — with
  the GitHub adapter,
  `GET_TIMES_HOOK="<python> <path>/get_times.py"`. A
  custom backend records the stamp its own way or
  ignores it; history starts at each ticket's next
  transition and cannot be backfilled. See
  `design/029-enter-exit-times.md`.
- The board page shows how long each ticket has been
  in its column (#54, board age in column), as a
  compact floored age — `<1m`, `5m`, `3h`, `2d`, `3w` —
  with the exact entry time in the hover title.
  Action: none with the GitHub adapter, which derives
  the entry from recorded history. A custom list-state
  hook may add the optional `entered` timestamp to a
  ticket entry; omitting it renders the ticket without
  an age, as before.
- Infinite-limit board columns collapse to their
  header and expand again in the browser (#59,
  collapse infinite-limit columns), and the choice
  persists across regenerations. Action: none. A
  custom `--css` stylesheet that wants the collapsed
  look styles the `collapsible`, `collapse-toggle`,
  and `collapsed` classes; without those rules the
  toggle still works and the column stays full width.
- A temporary feature toggle is a boolean in one
  `[features]` table in `workpull.toml`, passed through
  describe (#58, declaration is the feature gate).
  Absent or `false` is dark; an empty table is refused.
- A backend is configured once, in one file, instead
  of one env var per hook (#2, single backend config).
  `workpull-hooks.toml` in the working directory
  carries a `[hooks]` table mapping the eighteen
  command names to hook commands;
  `WORKPULL_HOOKS_CONFIG` names a different path. An
  env var still wins over the file for its command, and
  a missing file means env-only, so existing setups
  keep working byte-identical. Action: none unless
  adopting — copy the template from the GitHub
  adapter README into `workpull-hooks.toml` and drop
  the env vars. A malformed file refuses before any
  hook runs, naming the offending command. See
  `design/040-single-backend-config.md`.
  Action: none unless a toggle is declared for your
  board.
- Columns can declare a lower limit as well as their
  upper WIP limit (#56, lower limits). A
  `[lower_limits]` table in `workpull.toml`, naming
  only the columns to watch — typically Options and
  Backlog — is a replenishment signal, never a gate:
  nothing refuses because a column is below it.
  `count <state>` appends `below_lower_limit = true`
  or `false` for a watched column, and the board
  header of a column below its lower limit is tinted
  and reads `below lower limit N`. A partial or
  inconsistent declaration — an undeclared state, a
  negative or non-integer entry, an empty table, or
  a lower limit above the WIP limit — refuses where
  the config is read. Action: none unless adopting;
  a board declaring no lower limits is unchanged.
  See `design/037-lower-limits.md`.
- Work items can carry a type distinct from their
  route (#53, work item type). A `types` list in
  `workpull.toml` — `types = ["Bug", "Feature"]` —
  is passed through describe; `adopt` then takes
  the type as a third argument, required and
  checked against the declaration, and the GitHub
  adapter stores it as a `workpull-type:` label.
  `workpull get-type <ticket>` reads it back, the
  board shows it beside the ticket id, and `times`
  carries it above the intervals, so measurement
  groups by type. A ticket adopted before types
  were declared is untyped and renders as before.
  Action: none unless adopting; a board declaring
  no types is unchanged, and adopt refuses a type
  argument there. To adopt types, declare the list,
  wire `GET_TYPE_HOOK` with the GitHub adapter
  (`GET_TYPE_HOOK="<python> <path>/get_type.py"`),
  and pass the type at adopt from then on. See
  `design/038-work-item-types.md`.

### Changed

- A refusal over an unrecognized key in a hook answer
  now names the key (#50, unknown keys named):
  `; unknown key: 'extra'`, or several sorted. Only
  key names print, never values. Action: none, unless
  tooling matches refusal text exactly — those messages
  gained the suffix where an unknown key is present,
  and are otherwise unchanged.
- A hook failure refusal now names the hook and its
  exit code and carries the hook's stderr, or says the
  hook wrote nothing to stderr (#51, silent hook
  failure): `DESCRIBE_HOOK failed with exit code 3:`
  followed by the stderr, or `hook wrote nothing to
  stderr` when it is empty. A claim token presented to
  a hook is redacted from that stderr, and the claim
  hook's stderr is withheld whole, because it may
  carry the token it minted. Action: none, unless
  scripts match exact refusal text — every
  hook-failure message changed shape.

### Fixed

- De-escalating a ticket out of the expedite lane
  respects the state limit (#55, de-escalation
  refusal). In a working state at its cap — the limit,
  plus slack under lane capacities — `set-lane` out of
  expedite now refuses, because the move raises the
  counted WIP by one; before, it could push the state
  over its limit. Action: none.
