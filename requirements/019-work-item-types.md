# Requirement 019 — Work item types

## Requirement

Work items carry a type distinct from their route.
Two work item types can share one route;
measurement must disambiguate type from route, so
type is its own declared dimension. Types are
declared in config and describe, a ticket's type
is set at adopt and readable thereafter, the board
view shows the type, and times and board data
carry the type so later metrics can group by it.

## Why

Route says which states work passes through, not
what the work is. Bugs and features on the same
route have different lead-time shapes, and a
metrics view that cannot separate them averages
the two into a number that describes neither.
Type must be recorded where the work enters, or
the separation can never be recovered later.

## What changes

- Describe carries an optional `types` list,
  declaration-gated: undeclared means current
  behavior byte-identical.
- A partial or inconsistent declaration — empty,
  duplicate, or a name outside the state-name
  rules — refuses at config/describe read time.
- `adopt` takes the type when types are declared
  (required, checked against the declaration) and
  refuses one when they are not. `get-type` reads
  a ticket's type back.
- Board entries and times answers carry the type;
  a ticket adopted before types were declared
  carries none and renders as before.
- The GitHub adapter accepts `types` in
  `workpull.toml`, passes it through describe, and
  stores the type as a `workpull-type:` label.

## Success and failure

- Success: every ticket adopted under a declared
  type list is typed, its type is readable on the
  board, from `get-type`, and with its times, and
  an untyped board is unchanged.
- Failure: a ticket enters untyped or mistyped
  without a refusal, type is inferred from route
  or lane, or declaring types breaks the reading
  of tickets adopted before the declaration.

## Companion documents

- Design: `design/038-work-item-types.md`
- Implementation: `implementation/019-work-item-types.md`
