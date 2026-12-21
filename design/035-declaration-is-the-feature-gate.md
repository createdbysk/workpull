# Design 035 — Declaration is the feature gate

A feature ships dark unless it is declared in the
board configuration or the describe output. There is
no flag service, no environment-variable toggle, and
no side branch holding a feature back: the
declaration in config is the gate, and removing the
declaration turns the feature off.

## The rule

- Undeclared means dark. Swimlanes, the default
  lane, the expedite lane (design 025), dedicated
  lane capacity and slack (designs 027, 047), and
  routes
  (design 026) each run only when declared. A board
  that declares none of them gets the plain pull
  system, and no code path for an undeclared feature
  executes.
- The declaration carries the feature's
  configuration with it. Slices, column slack, lane
  slack modes, lane limits, and routes are declared
  as the numbers, modes, and lists
  the feature runs on, not as a boolean beside
  configuration stored elsewhere. A boolean cannot
  say how much slack a column or a lane has, or
  which pool a lane borrows from; the declaration
  can.
- A partial or inconsistent declaration is refused,
  never half-applied. Slack without slices, a lane
  with no slack mode declared, slices
  that do not sum to the limit, an expedite lane
  that is also the default lane, a default route
  with no routes: each refuses where it is read,
  naming the problem where the contract names keys
  (design 031). A declaration that cannot take
  effect as written is a configuration error, not a
  feature quietly staying dark.
- An unknown key is refused the same way. A typo in
  a declaration is indistinguishable from a feature
  the reader does not know, and both refuse rather
  than silently doing nothing.

## Temporary toggles

- A feature with no config shape of its own — a
  behavior change with nothing to declare — gates
  on a boolean in one table:

  ```toml
  [features]
  new_pull_order = true
  ```

- The backend declares `[features]` in
  `workpull.toml`; the adapter passes it through
  describe, and core validates and renders it:
  a table of booleans, at least one entry, feature
  names under the same name rules as states
  (letters, digits, space, hyphen, underscore, no
  leading or trailing space), so the rendered
  describe output always reparses. An empty
  table declares nothing and is refused; omit the
  key instead. A feature absent from the table, or
  declared `false`, is dark.
- A toggle is temporary debt. Its removal ticket is
  filed the day the toggle lands, and the toggle,
  the dark code path, and the declaration come out
  together when the feature is validated or
  abandoned. A toggle with no removal ticket is a
  permanent branch in the code wearing a config
  costume.
- Permanent configuration is not a toggle. Lanes,
  capacities, and routes are board design choices
  with both settings supported indefinitely; they
  need no removal ticket, because neither setting is
  the temporary one.

## Where refusal happens

- Core validates the whole describe document on
  every read (`validate_describe`): unknown keys,
  missing companions, sums, and membership are
  refused before any command acts on the view.
- The GitHub adapter validates `workpull.toml` on
  every config read, including its adapter-private
  keys: unknown keys, routes declared without a
  default route, a default route with no routes or
  naming none, an empty routes table, a route that
  is not a list, names an undeclared state, repeats
  a state, or does not run from the first state to
  the last, a `github_project` that is not a
  positive integer, a default or expedite lane
  beside no swimlanes or naming no declared
  swimlane, and a malformed `[features]` table —
  including a feature name outside the state-name
  rules — all refuse as malformed configuration on
  the first operation that reads the config, not
  only where the feature happens to be exercised.
- Adapter-private keys (`routes`, `default_route`,
  `github_project`) never reach core; `[features]`
  does, because core is where a toggle is read.

## Choices log

- Declaration over a flag platform: Workpull is a
  local CLI deployed by pulling a branch. A flag
  service adds a network dependency and a server to
  toggle what a config edit already toggles, and a
  boolean cannot carry the configuration the
  features here run on.
- Declaration over a side branch: a feature held on
  a branch taxes every landing with merge-forward
  syncs and lets the branch drift from the code it
  will join. Merged behind its declaration, the
  feature is inert for boards that do not declare
  it, tested with the rest of the suite, and
  removed by revert if validation fails it.
- Refuse at read time, not at use time: a
  declaration refused only where exercised lets a
  board run for weeks on a configuration that never
  took effect. The first operation that reads the
  config is the cheapest place to learn the
  declaration is wrong.
- Design number 035: 033 is held by the silent-hook
  work in flight and 034 is board age in column, so
  this design takes the next number.
