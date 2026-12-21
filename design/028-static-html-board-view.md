# Design 028 — Static HTML board view

`workpull board` renders the board as a standalone HTML page,
from hook output only. Core knows no backend: it reads describe,
count, and one new hook, and renders what they answer.

## Command

- `board [--css FILE]` prints the page to stdout. The shell
  redirects it to a file; the command takes no output
  argument.
- `--css` names a readable file whose contents replace the
  embedded default `<style>` block. Omitted, the page
  carries the default style. The CSS is the operator's
  own file, not hook output, so it is embedded as-is.
- `board` requires `LIST_STATE_HOOK`. A missing hook, a
  failing hook, and a malformed hook answer all fail the
  command with no page, following the existing commands'
  failure shape.

## The list-state hook

No existing hook enumerates the tickets in a state: count
answers numbers only, list-done answers done candidates
for another state, and get-state answers one ticket at a
time with no way to learn which tickets exist. The board
needs the tickets themselves, so this design adds one
hook:

- `LIST_STATE_HOOK`, with `WORKPULL_STATE` naming the
  state. The hook answers TOML:

  ```toml
  [[tickets]]
  id = "42"
  substate = "done"
  lane = "Standard"
  entered = "2026-12-08T09:00:00.000000Z"
  ```

- `tickets` is a list of tables, possibly empty. Each
  table has `id`, `substate`, and `lane` when
  describe declares swimlanes, or `id` and
  `substate` when it does not, and may carry
  `entered`, the timestamp the ticket entered the
  state (design 034).
- `id` is a non-empty string. `substate` is one of
  `wait`, `in_work`, `done`. `lane`, when present,
  names a declared swimlane.
- No ticket id appears twice in one state's answer.
- Within a sub-state, tickets are in priority order,
  highest first; the backend knows priority, core
  preserves the order it is given.
- Core validates the answer with `validate_list_state`
  and refuses it, exit 2, on any breach: a missing or
  extra key, a wrong type, an unknown sub-state, a
  lane outside describe, a lane present on a laneless
  board, a missing lane on a laned board, a duplicate
  id. The count is never cross-checked against the
  list: count excludes expedite-lane tickets, the
  list includes them, so the two numbers may differ
  by design.

## Rendering

- `render_board` is pure: it takes the describe view,
  the per-state counts, the per-state ticket lists,
  and the CSS text, and returns the page. An empty CSS
  text means the default style.
- States are columns in describe order; swimlanes are
  rows in describe order. A board with no swimlanes
  renders one row and no row-header column.
- A state header shows the state's WIP count and limit
  as `count/limit`, `inf` for unlimited. Under lane
  capacities (designs 027, 047) the limit shown is
  the state's hard cap, its WIP limit plus its
  column slack plus the lane-mode amounts. A
  lane header shows the lane's total across the working
  states and its limit as `total/limit`; under lane
  capacities the lane's limit is the sum of its slices
  over the working states, and the expedite lane,
  which has no slice, counts against 1.
- A column is at its limit when the state's count is
  not below its finite limit (its hard cap under lane
  capacities), the same rule the capacity gates use. A
  row is at its limit when the lane's working-state
  total is not below its limit. At-limit headers carry
  the `at-limit` class.
- Within a cell, tickets are grouped by sub-state in
  `wait`, `in_work`, `done` order; a sub-state with no
  tickets in the cell is omitted. Ticket ids render
  as text, in the order the hook gave them.
- Every value from hook output is HTML-escaped before
  it enters the page. State and lane names are
  charset-validated by describe, ticket ids are not,
  so the escaping is what makes an id safe to print.
- A column whose cap is infinite collapses to its
  header and expands again in the browser, choice
  remembered across generated pages; finite columns
  render as above. Design 032 carries the contract.
- A ticket whose entry carries `entered` shows its
  age in the column beside its id. Design 034
  carries the contract.

## Adapter

- `LIST_STATE_HOOK` points at `list_state.py`, backed
  by `list_state` in the adapter: the adopted tickets
  in the named state, from the open issues, each with
  its sub-state and lane.
- Sub-state derives from the record, the same two
  facts the three-sub-state model derives it from:
  finished means done, otherwise a stored token hash
  means in work, otherwise wait. A finished ticket
  that is also claimed renders as done; the claim is
  a lock on it, not a sub-state of its own.
- Lane is the lane label, or the default lane when
  the issue carries none, as count does. An issue
  with no lane and no default lane fails the hook.
- Order within a sub-state is expedite first, then
  priority key, as list-done orders its answer.
- Closed tickets are invisible to this hook, as
  they are to count and list-done: the adapter
  closes an issue when it enters the terminal
  state, and the open-issues listing never sees it
  again. The terminal column therefore shows only
  open adopted tickets. That is the adapter's
  established closed-ticket behavior, not a board
  rule, and changing it belongs to that design,
  not this one.

## Choices log

- Stdout, not a file argument: every other command
  prints to stdout, and the shell already writes
  files. One less argument to learn.
- A `--css` file, not a template file: the layout is
  fixed by the requirement (columns, rows, sub-state
  groups), only the styling varies, so a stylesheet
  is the whole customization surface.
- Lane inline in the list answer, not a `GET_LANE_HOOK`
  call per ticket: one hook call per state renders
  the whole board, instead of one call per ticket.
- No cross-check of the list against count: the two
  numbers count different things once an expedite
  lane is declared, so a check would refuse correct
  answers.
- Design number 028, not 027: design 027 names the
  dedicated-lane-capacity design on its own branch;
  this design takes the next free number so the two
  never collide at merge time.
