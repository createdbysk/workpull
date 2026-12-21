# Design 047 — Per-lane slack modes

Each column has two forms of slack: column slack
only a lane in `column` mode may borrow, and lane
slack only that lane can borrow (issue 67). Shared slack alone jams: slack
set aside for one lane's burst is consumed by other
lanes borrowing first, and the lane it was meant for
finds the pool empty. Dedicated slices (design 027)
already stop a lane taking another lane's seat; slack
now gets the same treatment.

## The model

- Every non-expedite lane in every working state
  declares a slack mode in `[lane_slack]`:
  `none` (no slack; the slice is its limit),
  `column` (borrows the column slack), or `lane`
  with a non-zero `amount` (its own slack, only it
  can borrow). The expedite lane declares no mode:
  it has no slice and consumes no slack.
- A lane borrows from exactly one pool. A lane with
  its own slack does not get to use the column's
  slack: no double dips. When its own slack is
  spent it refuses, even while column slack sits
  unused, and other lanes cannot consume its slack.
- Declaration is required on a capacities board:
  an undeclared mode refuses where the config is
  read, naming the lane and the column, in core's
  describe validation and in the adapter's config
  validation. `lane` with amount zero refuses;
  `none` is how zero is said.
- The state's hard cap is its WIP limit plus its
  column slack plus the lane-mode amounts. Borrowed
  figures split by pool: `slack_borrowed` counts
  column-mode excess over slices, and
  `lane_slack_borrowed` counts lane-mode excess.
  Borrowing inside a declared pool is not a breach.
  Breaches name a `none` lane over its slice
  (`lane_over_slice`), a `lane` lane over slice plus
  amount (`lane_over_lane_slack`), and column-mode
  borrowing past the column slack
  (`column_slack_overborrowed`).
- The board data model carries each lane's mode,
  amount, and borrowed seats per working state;
  the HTML board shows the mode in the lane header.

This is a breaking declaration change: a capacities
board that declares no `[lane_slack]` refuses until
every lane declares a mode in every working state.
