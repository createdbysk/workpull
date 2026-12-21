# Implementation 028 — Per-lane slack modes

## Files

- `workpull/cli.py`: `lane_slack` joins the describe
  contract, required exactly when `lane_capacities`
  is declared. Validation requires one entry per
  working state and per non-expedite lane, mode in
  `none`/`column`/`lane`, amount present and
  non-zero exactly in `lane` mode; an undeclared
  mode names the lane and state. `_slice_room`
  honors the mode: slice room first, then the one
  pool the mode names. `_borrowed_seats` counts
  column-mode excess only; `_lane_slack_borrowed`
  counts lane-mode excess. `_state_cap` adds the
  lane-mode amounts. `count` reports both borrowed
  figures; the board model carries per-lane mode,
  amount, and borrowed seats plus the new breach
  kinds; the HTML lane header shows the mode.
  Every capacity gate — pull, finish's automatic
  pull, adopt in progress, set-lane including
  expedite de-escalation — goes through
  `_slice_room` and `_state_cap`, so modes hold on
  every path.
- `plugins/github_adapter/github_backend.py`:
  `lane_slack` is a known config key, validated in
  `_validate_lane_slack` at config read with the
  same shape discipline, and rendered into describe.
- `tests/test_lane_slack.py`: the ticket scenarios
  through pull, describe refusals, count, board
  model and HTML, and adapter refusals and render.
  Existing capacities fixtures declare `column`
  mode everywhere, preserving their assertions.
