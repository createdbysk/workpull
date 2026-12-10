# Design 038 — Work item types

A work item carries a type distinct from its route.
Two types can share one route — a bug and a feature
can travel the same states — and measurement must
disambiguate them, so type is its own declared
dimension, beside lane (where work sits) and route
(which states it passes through).

## Declaration

- `types` is an optional list in describe output,
  and in `workpull.toml` on the GitHub adapter,
  passed through describe: `types = ["Bug",
  "Feature"]`. Undeclared means dark (design 035):
  adopt takes no type, the board and times carry
  none, and output is byte-identical to a board
  without it.
- The list is non-empty, unique, and each name
  follows the state-name rules: letters, digits,
  space, hyphen, underscore, no leading or trailing
  space. An empty list, a duplicate, a non-string,
  or a name outside the rules refuses where the
  declaration is read: core in `validate_describe`
  on every describe read, naming the problem; the
  adapter as malformed configuration on the first
  operation that reads the config.
- Describe renders the list after `states`.

## Setting and reading the type

- The type is set at adopt, and only there:
  `workpull adopt <ticket> <lane> <type>`. When
  types are declared the argument is required and
  must name a declared type; an unknown type is
  refused by name. When no types are declared the
  argument is refused, so a type is never carried
  by a board that does not declare the dimension.
  Core passes the type to the adopt hook as
  `WORKPULL_TYPE`, only when one is named.
- `workpull get-type <ticket>` reads the type back
  through the get-type hook (`GET_TYPE_HOOK`). On a
  board declaring no types it refuses before the
  hook runs. A hook answer naming no declared type
  refuses, naming it.
- There is no set-type command. The type is what
  the work is, decided when it enters the system;
  changing it later would rewrite the measurement
  history the type exists to keep. A mistyped
  ticket is discarded and re-adopted, or the
  operator repairs the backend record by hand.

## Board and times carry the type

- A list-state entry may carry `type`, naming a
  declared type, when describe declares types; a
  board with no types takes no `type` key, and the
  refusal names it. The board renders the type
  beside the ticket id, in a `type` span a custom
  `--css` stylesheet may restyle.
- A get-times answer may carry `type` at the top
  level under the same rule, and `times` renders
  it above the intervals, so later metrics group
  intervals by type without a second lookup.
- A ticket adopted before types were declared
  carries no type: its board entry and times
  answer omit the key and render as before, and
  `get-type` on it fails at the hook. Legacy work
  is untyped, never guessed into a type; every
  ticket adopted under the declaration is typed.

## GitHub adapter

- A type is a label named `workpull-type:` plus
  the type name, mirroring the lane and route
  labels. Adopt applies the named type's label; an
  issue already carrying that label keeps it, one
  carrying a different type label is refused, and
  on a board with no types declared an issue
  carrying a type label is refused.
- The get-type hook prints the type on the label;
  no label fails. List-state and get-times emit
  the type from the label when types are declared
  and the issue carries one.
- Discard keeps the type label, unlike the state,
  lane, and route labels: those name board
  membership, which discard ends; the type names
  what the work was, and a re-adopted issue must
  agree with it.

## Choices log

- Required at adopt when declared, not optional
  with a default: a default type would silently
  misclassify the work measurement exists to
  separate, the same reason adopt requires a lane
  by name. Untyped is only the legacy state.
- List, not table: a type carries no configuration
  of its own, so the declaration is the names
  alone, as swimlanes are.
- Type optional in board and times answers, not
  required: requiring it would make every legacy
  ticket unreadable the day types are declared.
  Present-but-undeclared still refuses, so the
  dimension stays exact going forward.
