# Workpull

Workpull is a backend-agnostic, pluggable pull system. Pull work,
claim it, finish it, then pull again. The backend defines its own
states and limits, and decides its own routing.
Workpull never assumes them.

## Current scope

The CLI has seventeen commands: `describe`, `claim-ticket`,
`adopt`, `prioritize`, `get-state`, `get-type`, `count`, `finish`,
`continue`, `stop`, `discard`, `pull`, `set-lane`,
`board`, `times`, `metrics`, and `release`.
`describe` returns a backend's states and limits as
TOML. `pull` walks the whole board backwards, moving
finished tickets into open slots; which tickets may
enter a state is the backend's routing. Do not invent commands
beyond these. Adopt ranks the ticket at once, below
every ticket already in line: core calls the
prioritize hook with `WORKPULL_BOTTOM` after the
adopt hook, so no ticket travels the board unranked
(design 048). A board with no prioritize hook
refuses adopt before any mutation.

## Install

Workpull ships as tagged releases on the `0.2` line —
`v0.2.0`, `v0.2.1`, and so on, a breaking change
bumping the minor. Pull a named version, not a moving
branch:

```bash
git clone https://github.com/createdbysk/workpull.git
cd workpull
git fetch --tags
git checkout v0.2.0
```

Each version's notes — what breaks, what is new, what
action a board needs — are its section in
`CHANGELOG.md`, and the GitHub release for the tag
carries the same block. Read the sections between the
version you run and the version you pull before
updating.

Find a Python 3.12 interpreter, in order `python`, `python3`,
`py -3.12`, and run `<interpreter> scripts/dev.py setup`.

This creates a venv and installs dev dependencies. There is no
supported system install. After setup, use the venv Python.
The entry point is the `workpull` command, installed in the venv.
Plugins and adapters in this repo are examples for a checkout,
not installed package contents.

## Describe, with the mock

```bash
DESCRIBE_HOOK="python adapters/mock_describe.py" \
  workpull describe
```

Output:

```toml
states = ["Backlog", "Done"]

[wip_limits]
"Backlog" = inf
"Done" = inf
```

## Describe, with the GitHub issues mock

```bash
DESCRIBE_HOOK="python plugins/github/describe.py" \
  workpull describe
```

Output:

```toml
states = ["Open", "Closed"]

[wip_limits]
"Open" = inf
"Closed" = inf
```

The GitHub mock validates the shape of the describe contract.
GitHub's issue states are schema, not data, so it needs no
network call and no token, and it is not a live backend adapter.

## Claim a ticket

```bash
workpull claim-ticket Backlog claim.toml
workpull finish <ticket> claim.toml
```

`claim-ticket` writes the claim TOML, ticket and token, to
the claim file — a new file, created mode 600 — and prints
only the ticket id. The token is a bearer credential while
the claim lives, so it never appears in stdout or argv:
`finish`, `stop`, `continue`, `discard`, and `set-lane`
read it from the claim file (or a raw token file, or `-`
for stdin), never from a command-line argument. Delete the
claim file when the claim ends.

## Add a backend

Configure a backend once, in `workpull-hooks.toml` in
the working directory, with one `[hooks]` table mapping
command names to hook commands — `describe`, `adopt`,
`claim-ticket`, `prioritize`, `discard`, `count`,
`get-state`, `get-times`, `list-intervals`, `list-done`,
`list-state`,
`system-move`, `set-lane`, `finish`, `continue`,
`stop`, `get-lane`, `get-type`, `release`,
`pre-mutation`, `post-mutation`, and
`depends-on-behind`.
`WORKPULL_HOOKS_CONFIG` names a different path. An
env var, for example `DESCRIBE_HOOK`, still wins over
the file for its command, so existing setups keep
working; a missing file means env-only. A malformed
file refuses before any hook runs, naming the
offending command. See
`design/040-single-backend-config.md`. Hook commands
are in canonical POSIX form, on every platform: POSIX
quoting, forward slashes for paths.
The hook's stdout must be TOML with
`states`, a non-empty list of unique state names in walk
order, and a `[wip_limits]` table with one entry per state:
a positive integer for a finite limit, or `inf` for unlimited.
It may also carry a `swimlanes` list, a `default_lane`,
an `expedite_lane`, and
a `[lane_limits]` table with one limit per lane —
tickets in the lane at any time, independent of
the per-column limits, `inf` for no limit — and,
optionally alongside it, `[lane_capacities]`
tables giving each lane a dedicated slice of every
working state — the slices in a state summing to
its limit — plus a `[slack]` table of column slack
on top of each working state's limit, and a
`[lane_slack]` table declaring each lane's slack
mode in each working state — `none`, `column`
(borrows the column slack), or `lane` with a
non-zero amount (its own slack, only it can borrow;
no double dips) — and a `[lower_limits]` table
naming columns to watch: a
lower limit is a replenishment signal, never a gate,
shown by `count` and the board header when a column
falls below it, and a `types` list naming the work
item types: a ticket's type is set at adopt, distinct
from its route, and read back by `get-type`, the
board, and `times`, a `[policies]` table naming
each column's policies: free text the board shows
in a second header row, tracked and never enforced,
and a `[lane_policies]` table naming each lane's
policies the same way, shown in the lane header;
see `design/023-three-substate-model.md`,
`design/025-expedite.md`,
`design/026-backend-decided-routing.md`,
`design/027-dedicated-lane-capacity.md`,
`design/037-lower-limits.md`,
`design/038-work-item-types.md`,
`design/040-single-backend-config.md`,
`design/041-column-policies.md`, and
`design/045-lane-policies.md`, and
`design/047-lane-slack-modes.md`, and
`design/050-independent-lane-limits.md`. A claim whose
token is lost is released, without the token, by
`release`, through `RELEASE_HOOK`; see
`design/039-lost-claim-token.md`.
Declaration is the feature gate: a feature is off
unless the board declares it, the declaration carries
its configuration, and a partial or inconsistent
declaration is refused where the config is read. A
temporary toggle for a feature with no config shape
is a boolean in a `[features]` table, passed through
describe; see
`design/035-declaration-is-the-feature-gate.md`.
State names use letters, digits, space, hyphen, or underscore
only. The first state is intake and the last state is
the single terminal for all tickets. Routing — which
states a ticket passes through — is the backend's
decision and never reaches Workpull.
Hooks are operator-trusted code: they run with no shell, their
output is parsed and schema-validated, never evaluated, and
printed output must still be treated as untrusted text by the
consumer.
When a hook exits non-zero, the refusal names the hook and
its exit code and carries its stderr, or says the hook wrote
nothing; a claim token is redacted from that stderr, and the
claim hook's stderr is withheld whole.
Two hooks notify instead of answering: a client is
told once before a board change lands and once after
it has landed, through `PRE_MUTATION_HOOK` and
`POST_MUTATION_HOOK` — or `pre-mutation` and
`post-mutation` in the config file. Every mutating
command fires the pair once; read-only commands fire
neither. Context is `WORKPULL_COMMAND`,
`WORKPULL_TIMESTAMP`, and `WORKPULL_TICKET` where the
command names a ticket; a claim token never reaches
either hook, and hook stdout is discarded. A
pre-mutation failure refuses the command and the
board does not change. A post-mutation failure is
reported on stderr and the command still succeeds —
the change already landed. Wire the post hook to a
re-render and the board view stays current; see
`design/044-mutation-hooks.md`.
One optional hook answers a question at pull time:
what does this ticket depend on that is behind it?
Wire `DEPENDS_ON_BEHIND_HOOK`, or
`depends-on-behind` in the config file. Core asks
once per ticket it would pull, with
`WORKPULL_TICKET` and `WORKPULL_TO_STATE`. The
backend answers `behind = [...]` in TOML. An empty
list moves the ticket. A name refuses that ticket,
names each blocker on stderr, and pull continues
with other tickets; finish auto-pull asks the same
question and surfaces the same refusal. Workpull
holds no depends-on data and judges no position:
the backend holds what a ticket depends on, where
each ticket stands, and the answer. Not behind
includes same place and off the board; the backend
judges. A board with no such hook pulls exactly as
before; see `design/049-depends-on-behind.md`.

## The board

`workpull board --format json` prints the board state as
one JSON document: everything Workpull tracks or derives —
states with limits, hard caps, collapsible, counts,
sub-state counts, tickets, policies, and slack figures;
lanes with limits, totals, dedicated capacity slices,
and policies;
breaches named distinctly; the render time. A client
builds its own front-end view from the model and never
recomputes a figure core already knows. A feature the
board does not declare is absent from the model, never
fabricated. Under lane capacities a lane's `limit` is its
total dedicated capacity and `at_limit` means at or over
that capacity — a borrowing signal, not a breach;
borrowing inside a declared slack pool is named by
the borrowed figures, split by pool, and breaches
name a lane past its slice with no slack, past its
own slack, or column borrowing past the column
slack. A state's `count`
excludes expedite-lane tickets, while its sub-state
counts and ticket list include them, so the sub-state
counts can sum to more than `count`. See
`design/042-board-data-model.md`.

`workpull board` prints a static HTML page, and
`--format html` names that output explicitly. The HTML
board is deprecated: it is not customizable beyond a
stylesheet (`--css`), and it will be deleted once
everyone has moved to rendering from the data model.
New tooling reads the JSON model.

`workpull metrics` prints flow metrics as one JSON
document: lead time per completed ticket with
nearest-rank percentiles, throughput per UTC day,
cumulative flow per state per day, aging open
tickets, and per-state time totals, with breakdowns
by type and by lane where tickets carry them. Core
computes from every ticket's intervals, which the
backend answers through the `list-intervals` hook
(`LIST_INTERVALS_HOOK`); metrics is opt-in by wiring
that hook, and unwired it refuses naming the hook. A
client renders the charts; there is no HTML
dashboard in core. See `design/046-metrics.md`.

## Develop

```bash
python scripts/dev.py test
python scripts/dev.py lint
python scripts/dev.py type
python scripts/dev.py coverage
```

Contributing — proposing work, the AI contribution
rule, test discipline, and how changes land — is in
[`CONTRIBUTING.md`](CONTRIBUTING.md). See `AGENTS.md`
for the full workflow. Every landing
that changes operator-visible behavior adds its entry
to the Unreleased section of `CHANGELOG.md` in the
same change, stating the operator action or explicitly
none; an operator pulling a new version reads
`CHANGELOG.md` first. Cutting a tagged release is
documented in `CONTRIBUTING.md`.

## License

Apache-2.0. See `LICENSE`.
