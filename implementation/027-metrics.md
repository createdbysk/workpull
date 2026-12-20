# Implementation 027 — Metrics

## Files

- `workpull/cli.py`: `list-intervals` joins
  `HOOK_COMMANDS` as `LIST_INTERVALS_HOOK`, so the
  hooks config resolves it like every other command.
  `validate_list_intervals` checks the answer against
  describe and the render time: exact shape with
  unknown keys named, unique ticket ids, declared
  state/lane/type only, timestamp shape, no future
  stamps, entered never backwards, no overlaps, open
  interval last. `format_metrics` computes lead time
  with nearest-rank percentiles, zero-filled daily
  throughput and cumulative flow, aging, per-state
  totals, and by-type/by-lane breakdowns in
  declaration order; `metrics` wires describe, the
  hook, validation, and the JSON document together
  as a read-only command.
- `plugins/github_adapter/github_backend.py`:
  interval derivation from record history is shared
  with `get_times` in `_intervals`.
  `list_intervals` answers every adopted ticket with
  recorded history, closed included, sorted by
  ticket number, lane from the lane label or the
  default lane, type from the type label when types
  are declared; `run_list_intervals` renders the
  TOML answer. `list_intervals.py` is the hook
  script.
- `tests/test_metrics.py` (new): exact document for
  a board with lanes and types, empty board, missing
  hook, hook failure, malformed-answer refusal class,
  nearest-rank percentiles, terminal-first and gap
  edges, adapter listing/rendering/empty/failure.
- `tests/test_hooks_config.py`: the hook surface is
  twenty-one commands. `tests/test_mutation_hooks.py`:
  `metrics` joins the read-only cases.
  `tests/test_entry_points.py`: the list-intervals
  script joins the hook scripts.
- `.agents/skills/workpull/SKILL.md`: a workflow step
  walks wiring the hook and reading the document end
  to end; the read-only command list and current
  scope name `metrics`.
- `README.md`: the command list, the hook list, and
  a metrics paragraph beside the board.
- `plugins/github_adapter/README.md`: the hook table
  and history notes name `list-intervals`.
- `CHANGELOG.md`: Unreleased entry under Added.

## Notes

- Reconstruction limits, stated plainly: a ticket
  adopted before history recording existed has no
  intervals until its next transition and is absent
  from the answer until then; after that its history
  starts mid-life, so its lead time and per-state
  totals understate and nothing marks the truncation.
  Discard strips the record, so discarded tickets
  never appear. Lane is the current lane label only;
  set-lane is not stamped, so breakdowns group by
  current lane, not the lane work was done in.
- History naming a state the board no longer
  declares refuses the whole document: metrics are
  computed against the current declaration. Renaming
  a state strands old history until the backend
  answers intervals under declared states.
- The daily series run from the first interval's
  UTC day to today; a long-lived board answers a
  long series. No window argument exists yet.
