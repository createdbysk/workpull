# Design 009 — Adopt

Superseded in part by `design/023-three-substate-model.md`:
adopt lands in wait, and the capacity gate compares
the single limit.

Superseded in part by issue #36: adopt takes a
required lane argument, and the hook interface
carries `WORKPULL_LANE` naming the lane the ticket
enters in.

## Command

- `adopt <ticket>`
- Ticket id only, no state. Adopt goes to the first
  state, or to the state matching the ticket's
  progress when the ticket is already in progress
  (design 021). Priority has no relationship to
  state.

## Hook interface

- The adopt hook is an environment variable, not a
  CLI parameter: `ADOPT_HOOK` holds the command to
  run.
- That command is in canonical POSIX form, on every
  platform: POSIX quoting, forward slashes for paths.
  The CLI parses it once with POSIX shlex, to a list,
  and passes that list to subprocess, which converts it
  to the platform form. There is no platform branch in
  the CLI for hook parsing.
- The CLI runs that command with no shell.
- Context is passed to a hook only through environment
  variables, never by interpolating values into the
  command string: `WORKPULL_TICKET`, and on an
  in-progress adoption only, `WORKPULL_TO_STATE`
  naming the matching state (design 021).
- Hook commands come only from environment set by the
  operator, never from backend output, a ticket, or a
  backend-controlled file.
- The backend hook, on Workpull's instruction, assigns
  the ticket the state compatible with Workpull, the
  first state or the matching state Workpull names,
  and assigns its initial priority. Workpull does not
  compute the key, and does not assign the state
  itself.

## Adopt contract

- Priority is a Workpull concept, not a backend
  concept. Not all backend tickets will end up in
  Workpull, so the backend does not assign priority
  on creation. Workpull adopts a ticket first.
- The backend assigns a priority to a newly adopted
  ticket after the maximum key among the tickets
  currently adopted, so adoption order among live
  tickets is priority order until a prioritize move
  changes it.
- The first ticket adopted gets the first priority
  key. Each later ticket adopted gets a key after
  the maximum key among currently adopted tickets,
  in adoption order, with no neighbours needed for
  the first ticket.

## Adopt result

- Hook exit 0 means adopted. The CLI exits 0 and prints
  the ticket id, and nothing else, for the Unix pipeline.
- Hook exit non-zero means not adopted. The CLI preserves
  that exit code, and prints no ticket id. That covers
  a ticket already adopted and a race, as a hook
  failure.
- Hook exit 0 with empty stdout means not adopted. Exit
  0 means adopted with one ticket id, so a hook that
  exits 0 and prints nothing breaks that contract. The
  CLI exits 2, and prints no ticket id.
- A missing adopt hook means no adoption. The CLI exits
  2, and no adoption is invented.
- The CLI does not validate a ticket. The backend
  validates it. A ticket already in progress is
  adopted into its matching state subject to that
  state's capacity, or refused when the state is at
  its work limit (design 021).

## What it does not do

- No create. Workpull does not create backend tickets.
- No move after adoption. A ticket adopted in
  progress enters in its matching state directly
  (design 021); adopt never adopts into the first
  state and then moves the ticket.
- No wait entry on adopt. A matching state at its
  work limit refuses the adoption (design 021).
- No prioritize. Adopt only assigns the initial
  priority, it does not move a ticket relative to
  others.
