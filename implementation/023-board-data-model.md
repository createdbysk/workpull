# Implementation 023 — Board data model

## Files

- `workpull/cli.py`: `board` takes a format.
  `format_board_model` builds the JSON document
  from the same view, counts, tickets, and lane
  totals `render_board` consumes: declaration
  fields only where declared, derived figures from
  the helpers the gates and the HTML board already
  use — `_state_cap`, `_below_lower_limit`,
  `_borrowed_seats`, `_unused_slack`, `_lane_limit`,
  `_format_age`. `_board_breaches` derives the
  named breach list; `_model_limit` renders an
  unlimited limit as `"inf"`. The board command
  gains `--format [html|json]`, `html` the default,
  and refuses `--css` with `--format json`. The
  HTML path is untouched, so its output is
  byte-identical.
- `tests/test_board_data_model.py` (new): the exact
  JSON document for a board declaring everything
  and breaching in every derivable way, for a
  board declaring nothing optional, for a
  lane-limits board, for borrowing inside the
  declared slack (no breach), and for breach
  ordering with several breaches of one kind;
  HTML default and named, byte-identical; `--css`
  refused with json; an unknown format refused by
  the choice.
- `tests/test_board.py`: the board help text now
  carries the `--format` option.
- `.agents/skills/workpull/SKILL.md`: workflow
  step walking through reading the data model and
  rendering from it, with the HTML board marked
  deprecated.
- `README.md`: the board formats and the HTML
  deprecation.
- `CHANGELOG.md`: Unreleased entry under Added,
  naming the deprecation.

## Notes

- No new hook and no backend change: the model
  reads describe, count, and list-state with the
  same validation as the HTML board.
- Routing is backend knowledge and never reaches
  core (design 026), so routes are not in the
  model; per-ticket history stays with `times`,
  which answers one ticket at a time.
