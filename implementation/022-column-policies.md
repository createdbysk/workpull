# Implementation 022 — Column policies

## Files

- `workpull/cli.py`: `policies` joins the
  describe contract. `validate_describe` refuses a
  non-table, an empty table, an entry naming an
  undeclared state (named, design 031), a value
  that is not a list, an empty list, and a
  non-string or blank policy entry.
  `format_describe` renders the table in state
  order after `[lower_limits]`, policy strings
  JSON-escaped into TOML basic strings.
  `_board_policies_row` renders one cell per
  column, each policy an escaped list item, and
  `render_board` adds the row to the header only
  when policies are declared, so undeclared boards
  render unchanged.
- `plugins/github_adapter/github_backend.py`:
  `policies` is a known config key, validated
  whole at config read time (same shapes as core,
  refused as malformed configuration), and passed
  through describe after `[lower_limits]`, entries
  sorted by state name.
- `tests/test_column_policies.py` (new): describe
  declaration and refusal shapes, board policies
  row present/absent/escaped, adapter pass-through
  and refusal shapes.
- `tests/test_describe.py`, `tests/test_swimlanes.py`,
  `tests/test_lane_capacities.py`: the unknown-key
  refusal message now lists `policies`.
- `.agents/skills/workpull/SKILL.md`: workflow step
  walking through declaring policies and reading
  them on the board.
- `README.md`: the describe contract paragraph
  names the optional table.
- `CHANGELOG.md`: Unreleased entry under Added.

## Notes

- No command reads the policies; claim, pull,
  adopt, finish, and set-lane are untouched.
  Enforcement and tagging criteria mechanical or
  judgment are later steps (design 041).
- Policy strings are free text; only shape is
  validated, never meaning.
