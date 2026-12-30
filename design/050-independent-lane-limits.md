# Design 050 — Lane limits independent of per-column limits

A low-priority lane with large column limits builds
inventory ahead of the bottleneck. The bottleneck
stays busy on that inventory while higher-priority
work with smaller column limits starves for
attention: priority inversion (issue 73). The lane
limit caps a lane's total inventory.

## The model

- The lane limit is how many tickets can be in the
  lane at any time, counted over the working
  states. Like the expedite lane at one, every
  lane holds its own number.
- Declaration reuses `[lane_limits]` and drops the
  sum rule: lane limits no longer sum to the
  working-state limits. The number stops being a
  share of working room and means what its name
  says. No validation ties a lane limit to the
  column sum; full columns already stop pulls, so
  a lane limit above the sum is benign.
- Every lane declares a number or `inf`, consistent
  with columns. Zero holds no tickets. `inf`
  admits without a limit. The expedite lane limit
  stays exactly 1.
- A lane at its limit admits nothing on pull. A
  lane under its limit admits. A ticket switching
  lanes into a lane at its limit refuses. Adopt in
  progress into a lane at its limit refuses.
- Lane capacities still apply. Slices need not sum
  to the lane limit. `[lane_limits]` may accompany
  `[lane_capacities]` as the lane ceiling on top
  of the slices; a capacities board declaring no
  `[lane_limits]` has no ceiling, and its board
  counts a lane against its slice sum as before.
  Declaration is the gate.
- Working-state column limits may be `inf` on a
  lane-limits board now that no sum needs them
  finite. Capacities boards still need finite
  working-state limits: slices sum to them.
- The board model names a lane limit of `inf` as
  `"inf"`, and a lane over a declared limit
  breaches as `lane_over_limit` in both regimes.

## Choices

- Reuse the table, drop the sum. One number per
  lane, one place to read, and the customer who
  asked for this knows the numbers change meaning.
  Breaking: identical config, new behavior.
- Optional beside capacities. Existing capacities
  boards pull the version unchanged; the ceiling
  is opt-in there, where slices already bound
  every column.
