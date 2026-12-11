# Implementation 019 — Work item types

## Files

- `workpull/cli.py`: `types` joins the describe
  contract. `validate_describe` refuses a non-list,
  an empty list, duplicates, and names outside the
  state-name rules; `format_describe` renders the
  list after `states`. `adopt` takes an optional
  type argument, required and checked against the
  declaration when types are declared, refused
  when they are not, and passes it to the adopt
  hook as `WORKPULL_TYPE` only when named.
  `get-type` refuses on an untyped board before
  the hook runs, then validates the hook's answer
  against the declared types. List-state entries
  may carry `type` naming a declared type when
  types are declared — the key is unknown, and
  named, on an untyped board — and the board
  renders it in a `type` span beside the ticket
  id. Get-times answers may carry `type` under
  the same rule, rendered above the intervals;
  `times` fetches describe when its hook is set,
  as `count` does, so the key is checked wherever
  describe is available.
- `plugins/github_adapter/github_backend.py`:
  `types` is a known config key, validated whole
  at config read time (same shapes as core,
  refused as malformed configuration), and passed
  through describe after `states`. Adopt applies
  the `workpull-type:` label with the lane/route
  agreement rules; `get_type` reads it back;
  list-state and get-times emit it when types are
  declared and the issue carries one. Discard
  keeps the type label.
- `plugins/github_adapter/get_type.py` (new): the
  get-type hook script.
- `tests/test_work_item_types.py` (new): describe
  declaration and refusal shapes, adopt type
  required/unknown/undeclared, get-type, board
  type rendering and refusals, times carrying
  type, adapter pass-through, label agreement,
  and hook-runner emission.
- `tests/test_describe.py`, `tests/test_swimlanes.py`,
  `tests/test_lane_capacities.py`: the unknown-key
  refusal message now lists `types`.
- `tests/test_github_adapter.py`: existing adopt
  calls pass the new type argument as `None`.
- `.agents/skills/workpull/SKILL.md`: workflow step
  walking through declaring types, adopting with
  one, and reading it back.
- `README.md`: the describe contract paragraph
  names the optional list.
- `plugins/github_adapter/README.md`: the get-type
  hook and the type label.
- `CHANGELOG.md`: Unreleased entry under Added.

## Notes

- No set-type command: the type is set at adopt
  only, so measurement history is never rewritten.
- A ticket adopted before types were declared is
  untyped: board and times omit the key, and
  `get-type` fails at the hook.
