# Implementation 026 — Lane policies

## Files

- `workpull/cli.py`: `lane_policies` joins the
  describe contract. The policies-table shape check
  is shared with column policies in
  `_policies_error`, keyed by state or by lane;
  `validate_describe` refuses lane policies beside
  no swimlanes, a non-table, an empty table, an
  entry naming an undeclared lane (named, design
  031), a value that is not a list, an empty list,
  and a non-string or blank policy entry.
  `format_describe` renders the table in lane order
  after `[policies]`, policy strings JSON-escaped
  into TOML basic strings. `_board_lane_row` renders
  a lane's policies as an escaped `lane-policies`
  list in its header cell, only when declared, so
  undeclared boards render unchanged.
  `format_board_model` carries `policies` on the
  lane entries that declare them, absent otherwise.
- `plugins/github_adapter/github_backend.py`:
  `lane_policies` is a known config key, validated
  whole at config read time beside `policies` (same
  shapes as core, refused as malformed
  configuration), and passed through describe after
  `[policies]`, entries sorted by lane name. The
  describe hook is the only adapter change; no
  other adapter behavior reads lane policies.
- `tests/test_lane_policies.py` (new): describe
  declaration and refusal shapes, board lane-header
  policies present/absent/escaped and beside column
  policies, data-model lane entries, adapter
  pass-through and refusal shapes.
- `tests/test_describe.py`, `tests/test_swimlanes.py`,
  `tests/test_lane_capacities.py`: the unknown-key
  refusal message now lists `lane_policies`.
- `.agents/skills/workpull/SKILL.md`: the policies
  workflow step walks through declaring lane
  policies beside column policies and reading them
  back.
- `README.md`: the describe contract paragraph and
  the board paragraph name the optional table.
- `CHANGELOG.md`: Unreleased entry under Added.

## Notes

- No command reads the policies; adopt, set-lane,
  claim, pull, and finish are untouched. Enforcement
  and tagging criteria mechanical or judgment are
  later steps (design 045).
- Policy strings are free text; only shape is
  validated, never meaning.
