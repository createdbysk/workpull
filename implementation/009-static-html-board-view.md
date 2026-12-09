# Implementation 009 — Static HTML board view

## Core

- `workpull board [--css FILE]` in `workpull/cli.py`. The
  command prints the page to stdout; `--css` names a
  file whose contents replace the default style.
- `board` fetches the describe view, then per state in
  describe order the count (`_fetch_counts`) and the
  ticket list (`_fetch_list_state`), then the lane
  totals (`_lane_totals`) when swimlanes are declared.
- `LIST_STATE_HOOK` answers one state at a time, with
  `WORKPULL_STATE` naming it. `validate_list_state`
  checks the answer: exactly `tickets`, a list of
  tables with exactly `id`, `substate`, and `lane`
  when swimlanes are declared, or exactly `id` and
  `substate` when they are not; no duplicate ids.
- `render_board` is pure: view, per-state counts,
  per-state ticket lists, lane totals, CSS text. An
  empty CSS text means the default style. It returns
  the page as one string; the command echoes it.
- `StateTicket` is a `NamedTuple` of ticket, substate,
  lane. A laneless board fills the lane with the
  `WORKPULL_NO_LANE` sentinel.
- All hook-derived values are escaped with
  `html.escape` before they enter the page.

## Adapter

- `list_state` in `plugins/github_adapter/github_backend.py`
  lists the adopted tickets in a state, grouped by
  sub-state, expedite first then priority key within
  each group. `run_list_state` renders the `[[tickets]]`
  tables; `plugins/github_adapter/list_state.py` is the
  thin hook script. The README hook list names it.

## Tests

- `tests/test_board.py`: help, happy path with exact
  page output, laneless board, missing and failing
  hook, invalid TOML, parametrized invalid list-state
  answers, lane on a laneless board, ticket-id
  escaping, custom CSS.
- `tests/test_github_adapter.py`: list-state grouping,
  ordering, lanes, finished-and-claimed rendering,
  the `run_list_state` TOML output.
- `tests/test_workpull_cli.py`: the top-level help
  lists `board`.
