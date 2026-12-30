# Implementation 031 — Lane limits independent of per-column limits

`validate_describe` in `workpull/cli.py` drops the
sum equality, the mutual exclusion of
`lane_limits` and `lane_capacities`, and the
finite working-state requirement on lane-limits
boards. Lane entries validate through
`_limit_error` with `inf` allowed; the expedite
lane must still declare 1. `lane_limits` is
required with swimlanes and no capacities, and
optional beside capacities as the ceiling.

The ceiling binds at every door into a lane's
working-state total: pull from outside the working
states, adopt in progress, and set-lane within a
working state, in both regimes. Slice room still
binds first on capacities boards. `_lane_limit`
answers the declared limit, or the slice sum (1
for expedite) on a capacities board declaring
none. `format_describe` renders `inf`;
the board model renders it as `"inf"` and
breaches a lane over a declared limit in both
regimes. The GitHub adapter already passes both
tables through describe unchanged.

Tests: `tests/test_lane_limits.py` pins the four
scenarios, declaration shapes, the capacities
ceiling over slice room, and the board model.
The sum-mismatch, lane-inf, and
both-tables-together refusal cases leave
`tests/test_swimlanes.py`, `tests/test_expedite.py`,
and `tests/test_lane_capacities.py`.
