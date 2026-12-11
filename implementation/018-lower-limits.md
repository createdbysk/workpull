# Implementation 018 — Lower limits

## Files

- `workpull/cli.py`: `lower_limits` joins the
  describe contract. `validate_describe` refuses a
  non-table, an empty table, an entry naming an
  undeclared state (named, design 031), a negative,
  boolean, non-integer, or infinite entry, and an
  entry above the state's WIP limit.
  `format_describe` renders the table in state
  order after `[wip_limits]`. `_below_lower_limit`
  decides the signal for `count` — one appended
  `below_lower_limit = true/false` line for a state
  with a declared lower limit — and for the board
  header, which gains the `below-lower-limit` class
  and `below lower limit N` beside the count. The
  default stylesheet gains the tint rule only when
  lower limits are declared and no custom `--css`
  is given, so undeclared boards render unchanged.
- `plugins/github_adapter/github_backend.py`:
  `lower_limits` is a known config key, validated
  whole at config read time (same shapes as core,
  refused as malformed configuration), and passed
  through describe after `[wip_limits]`, entries
  sorted by state name.
- `tests/test_lower_limits.py` (new): describe
  declaration and refusal shapes, count signal
  below/at/absent, board header signal, adapter
  pass-through and refusal shapes.
- `tests/test_describe.py`, `tests/test_swimlanes.py`,
  `tests/test_lane_capacities.py`: the unknown-key
  refusal message now lists `lower_limits`.
- `.agents/skills/workpull/SKILL.md`: workflow step
  walking through declaring lower limits and
  reading the signal.
- `README.md`: the describe contract paragraph
  names the optional table.
- `CHANGELOG.md`: Unreleased entry under Added.

## Notes

- No gate reads the lower limit; claim, pull,
  adopt, finish, and set-lane are untouched.
- A lower limit of zero never signals: no count is
  below zero.
