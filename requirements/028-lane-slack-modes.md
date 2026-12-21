# Requirement 028 — Per-lane slack modes

## Requirement

As the operator of a board with dedicated lane
capacity, I need slack I can declare for one lane in
a column, so that when that lane bursts it borrows
from its own slack, and no other lane can consume
the slack I set aside for it and jam the system.

Each column has two forms of slack: column slack
only a lane in `column` mode may borrow, and lane
slack only that lane can borrow. Each lane in each working column
declares a slack mode — `none`, `lane` with a
non-zero amount, or `column`. A lane with its own
slack does not get to use the column's slack. No
double dips.

## Scenarios

Slack mode decides the pool: column slack 1; lane A
mode `lane` amount 1, lane B mode `column`, lane C
mode `none`; each at its slice. A pulls on its own
slack, B pulls on the column's, C refuses.

A lane with its own slack spent refuses while column
slack sits unused.

An undeclared slack mode on a capacities board
refuses at config read, naming the lane and column.

`lane` mode with amount zero refuses; `none` is how
zero is said.
