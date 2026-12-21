# Implementation 012 — Unknown keys are named

## Core

- `_unknown_keys_suffix(keys, allowed)` in
  `workpull/cli.py` returns the naming suffix for
  the keys outside the allowed set, sorted, or the
  empty string when there are none.
- Each exact-shape refusal appends the suffix:
  `validate_describe` (top level, `wip_limits`,
  `lane_limits`, `lane_capacities`, `slack`,
  `lane_slack`, capacity slices, and slack modes),
  `claim_ticket`,
  `validate_count` (top level and lanes breakdown),
  `validate_list_state` (document and entries),
  `validate_list_done`, and `validate_times`
  (document and interval entries).
- No validation outcome changes: the same answers
  pass and fail, and a refusal naming no unknown
  key is byte-identical to before.
