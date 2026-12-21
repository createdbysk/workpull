# Implementation 016 — Declaration is the feature gate

## Audit

Core describe validation already refused the whole
class on the describe surface: unknown keys named
(design 031), companion keys required together
(column slack and lane slack modes with
capacities, lane limits with swimlanes),
sums checked, lane membership checked. The gaps
were on the adapter side and in the toggle
mechanism the rule names:

- `default_route` declared with no `routes`, or an
  empty `[routes]` table, was silently ignored.
- `github_project` of the wrong type passed
  describe and refused only when a ticket entered
  In Progress.
- `default_lane` or `expedite_lane` beside no
  swimlanes, naming no declared swimlane, or equal
  to each other rendered through describe and
  refused only in core, while adapter operations
  that read the config directly acted on the raw
  values.
- `[features]` was an unknown key: the temporary
  toggle the rule prescribes had no mechanism.

## Core

- `workpull/cli.py`. `validate_describe` accepts an
  optional `features` table: at least one entry,
  every name under the state-name rules, every
  value boolean, refused otherwise
  (`features must be a table`, `features must
  declare at least one feature`, `invalid feature
  name: '<name>'`, `invalid feature:
  '<name>' -> <value>`). The unknown-key message
  lists `features` among the keys describe may
  contain.
- `format_describe` renders `[features]` after the
  lane tables, names sorted, values `true`/`false`,
  names quoted like state names.

## Adapter

- `plugins/github_adapter/github_backend.py`.
  `_validate_config` runs inside `_config_view`, so
  every operation that reads `workpull.toml`
  validates the declaration first: unknown
  top-level keys; default and expedite lanes
  requiring swimlanes, naming a declared swimlane,
  and differing from each other; `github_project`
  a positive integer; routes validated whole by
  `_validated_routes` — a non-empty table when
  present, every route a list of declared states
  with no repeats running from the first state to
  the last, and `default_route` required with
  routes and naming a declared route; `features`
  a non-empty table of booleans with names under
  the state-name rules. Every refusal is
  `malformed workpull.toml`, the adapter's
  existing config error.
- `_render_describe` treats `features` as a known
  key and renders it, names sorted, after `[slack]`;
  adapter-private keys still never reach core.

## Tests

- `tests/test_describe.py`: parametrized features
  cases — declared features render sorted, a
  non-table refuses, an empty table refuses, a
  non-boolean value refuses naming the feature.
  Existing unknown-key expectations gain `features`
  in the may-contain list, here and in
  `tests/test_lane_capacities.py` and
  `tests/test_swimlanes.py`.
- `tests/test_github_adapter.py`: parametrized
  partial-declaration cases refuse at describe;
  features pass through describe sorted. Two
  existing tests pinned lazy validation — a
  malformed `github_project` failing only on entry
  to In Progress, a malformed `expedite_lane` not
  blocking adopt — and now pin refusal at config
  read time instead.
