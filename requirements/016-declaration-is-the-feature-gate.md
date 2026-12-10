# Requirement 016 — Declaration is the feature gate

## Requirement

A feature is off unless the board declares it.
Declaring it in the board configuration turns it on
with its configuration; removing the declaration
turns it off. No feature needs a side branch, a
flag service, or an environment variable to stay
dark while it is validated.

## Why

Holding a feature on a branch taxes every other
landing with merge-forward work and lets the branch
drift from the code it eventually joins. A flag
platform adds a server and a network dependency to
a local tool, and a boolean cannot carry the
configuration — slices, slack, routes — that the
features here run on. The declaration already
carries it.

## What changes

- Every gated feature — swimlanes, default and
  expedite lanes, dedicated capacity and slack,
  routes — runs only when declared, exactly as
  today, and that is now the stated rule rather
  than a pattern each feature happens to follow.
- A partial or inconsistent declaration refuses
  where the configuration is read, on the first
  operation, instead of staying silently dark or
  failing only where the feature is exercised. An
  unknown key in the configuration refuses the
  same way: a typo is a configuration error, not a
  feature that never turned on.
- A feature with no configuration shape gates on a
  boolean in one `[features]` table in the board
  configuration, passed through describe. Absent
  or `false` is dark. The toggle's removal ticket
  is filed the day the toggle lands.
- Permanent board design choices — lanes,
  capacities, routes — are configuration, not
  toggles, and carry no removal obligation.

## Success and failure

- Success: a new feature merges to the mainline
  inert, a board turns it on by declaring it, and
  validation happens on the declaring board while
  every other board is untouched.
- Failure: a declaration that cannot take effect
  as written refuses loudly at read time, and
  nothing runs half-configured.

## Companion documents

- Design: `design/035-declaration-is-the-feature-gate.md`
- Implementation:
  `implementation/016-declaration-is-the-feature-gate.md`
