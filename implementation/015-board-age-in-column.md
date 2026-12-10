# Implementation 015 — Board age in column

## Core

- `workpull/cli.py`. `StateTicket` gains
  `entered: str | None`, defaulting to `None`.
- `validate_list_state` allows the optional `entered`
  key beside the required entry keys and refuses a
  present `entered` that is not a timestamp in the
  stamp shape (`invalid list-state output: invalid
  entered`), reusing `_is_timestamp` from design 029.
  The unknown-key suffix (design 031) counts `entered`
  as known.
- `_fetch_list_state` carries `entry.get("entered")`
  into the `StateTicket`.
- `_format_age(entered, now)` floors the difference
  to one unit — `<1m`, minutes, hours, days, weeks —
  clamping a future entry to `<1m`. `_board_ticket`
  renders the id alone when `entered` is `None`, else
  the id and `<span class="age" title="entered ...">`
  with the age, both escaped.
- `render_board` and `_board_lane_row`/`_board_cell`
  take `now`, the one render-time reading; `board`
  reads the injected clock once and passes it down.
  `board_command` hands `board` the clock from the
  composition root, the same clock that stamps
  mutating hooks.
- `DEFAULT_STYLE` gains `.age { color: #666; }`.

## Adapter

- `plugins/github_adapter/github_backend.py`.
  `StateTicket` gains `entered: str | None`, default
  `None`. `_entered_state_at(record, state)` walks
  the record history backwards over the contiguous
  run in the state and answers its first entry time,
  or `None` when the history is empty or ends in
  another state. `list_state` fills it per ticket;
  `run_list_state` prints `entered` after `lane`
  when present.

## Tests

- `tests/test_board.py`: the board fixture injects a
  fixed clock. `test_board_shows_age_in_column` pins
  the exact page for ages across every unit, the
  future-entry clamp, and the no-entry ticket.
  Invalid `entered` values join the parametrized
  invalid list-state cases. Existing exact pages gain
  only the `.age` style rule.
- `tests/test_github_adapter.py`: list-state
  expectations for adopted tickets carry their entry
  time; `test_list_state_reports_when_ticket_entered_the_state`
  pins the contiguous-run derivation, the no-history
  ticket, and the history/label disagreement.
