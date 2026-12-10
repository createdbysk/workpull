# Implementation 013 — Collapse infinite-limit board columns

## Core

- `workpull/cli.py`, in the board rendering of design 028.
  A column collapses when `_state_cap(state, view)` is
  infinite, the same cap the header renders.
- `_board_header_row` renders an infinite-limit header
  with the `collapsible` class, `data-state`, and the
  `collapse-toggle` button (`aria-expanded`, `aria-label`,
  text `-`) before the state name. Finite headers are
  unchanged.
- `_board_cell` takes the state and a collapsible flag;
  a collapsible cell renders
  `<td class="collapsible" data-state="...">`, one per
  swimlane row. `_board_lane_row` computes the flag per
  state from the cap.
- `COLLAPSE_SCRIPT` is a static string constant, appended
  by `render_board` before `</body>` only when some state
  has an infinite cap. It interpolates nothing: state
  names are read from `data-state` and compared as
  `dataset` values. It toggles the `collapsed` class on
  the column's cells, maintains `aria-expanded` and the
  button text, and persists the choice in `localStorage`
  under `workpull-board-collapsed:<state>`, catching
  storage failures.
- `DEFAULT_STYLE` gains the toggle margin, the collapsed
  width, and the rule hiding sub-state groups in a
  collapsed cell. `--css` still replaces the whole style;
  the script is embedded regardless of the stylesheet.
- State names entering attributes are escaped with
  `html.escape(..., quote=True)`.

## Tests

- `tests/test_board.py`: the exact-page assertions (happy
  path, laneless, ticket-id escaping, custom CSS, lane
  capacities) pin the toggle button, the collapsible
  cells across swimlane rows, the default style rules,
  and the script block. A board with all finite limits
  pins the absence of button, collapsible cells, and
  script.
