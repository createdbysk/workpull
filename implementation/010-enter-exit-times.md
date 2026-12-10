# Implementation 010 — Enter and exit times

## Core

- `workpull times <ticket>` in `workpull/cli.py`
  prints the ticket's intervals as normalized TOML
  to stdout; an empty history prints
  `intervals = []`.
- The clock is a `Clock` callable returning the
  stamp string, wired in the `cli` group beside
  `run_hook` (`ctx.obj["clock"]`), defaulting to
  `_utc_now`. Tests inject a fixed clock and assert
  the exact stamp each mutating hook receives.
- Mutating commands pass `WORKPULL_TIMESTAMP` in
  the hook environment: `adopt`, `claim_ticket`,
  `finish`, `stop`, `continue_ticket`, `discard`,
  and `_system_move` (reached through the pull
  walk, so pull and finish stamp each move). The
  clock is read per hook call, not per command.
- `GET_TIMES_HOOK` answers one ticket at a time,
  with `WORKPULL_TICKET` naming it.
  `validate_times` checks the answer: exactly
  `intervals`, a list of tables with `state`,
  `substate`, `entered`, and `exited` only when
  closed; substate in `wait`, `in_work`, `done`;
  timestamps in the stamp shape and real dates;
  `exited` never before `entered`.
- `TicketInterval` is a `NamedTuple` of state,
  substate, entered, exited. `format_times` renders
  validated intervals; state names and timestamps
  match their validated shapes, so double-quoting
  needs no escaping.

## Adapter

- `HistoryEntry` is a `NamedTuple` of state,
  substate, entered; `Record` carries `history`, a
  tuple of entries, defaulting empty so records
  written before history existed parse unchanged.
  `_record_block` renders one `[[history]]` table
  per entry after the scalar keys; `parse_record`
  validates entries strictly and refuses a
  malformed history as a malformed record.
- Each mutating operation takes the stamp as `at`
  and appends its entry through `_entered` in the
  same record write as the transition: adopt
  (target state, wait), claim (in work, unless the
  ticket is finished), stop (wait), finish (done),
  continue (in work), system-move (destination,
  wait). Discard takes the stamp and stores
  nothing: the record is stripped whole.
- `get_times` derives `Interval` tuples from the
  entries: each entry exits at the next entry's
  `entered`; the last is open. `run_get_times`
  renders them as the get-times TOML answer.
- The `run_*` entry points for mutating hooks read
  the stamp through `_require_timestamp`, which
  refuses a missing or malformed
  `WORKPULL_TIMESTAMP` before any write.
- `plugins/github_adapter/get_times.py` is the hook
  script, beside the other hook scripts.
