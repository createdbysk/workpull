# Design 017 — Component test with a mock backend

## Why

- The fake-hook tests prove each command in isolation.
  They do not prove the state after a run. A fake returns
  the count the test hands it, so a finish test can
  pass even if the ticket never moves.
- A component test sets up an initial state in a mock
  backend, runs Workpull commands against it through
  the CLI runner, and asserts the final state. The
  backend holds the state, not the test.
- The scenarios guard API-level invariants: command
  outcomes, claim order, and state as the commands
  present it, on boards that represent real runs.
  The mock's internal encodings are not guarded:
  they are the equipment's own bookkeeping, not
  the contract the commands answer to.
- The scenarios specify the three-sub-state model of
  design 023: wait, in work, and done under one limit
  per state, finish and continue and stop inside a
  state, and movement between states only by pull.

## Mock backend

- The mock backend lives in `tests/test_component.py`,
  next to the test that uses it, like the mock hook
  writers in the other test files. It is test support,
  not a backend, so it is not in `plugins/` or
  `adapters/`.
- It is one script, `mock_backend.py`, written into
  the isolated filesystem by `write_mock_backend`, with
  its state in `mock_backend_state.json` beside it.
  Every hook invocation is a subprocess, through the
  real `run_hook`, so the test proves the real hook
  path, not a fake.
- The script dispatches on its first argument, one
  name per hook: `describe`, `count`, `get-state`,
  `claim-ticket`, `finish`, `continue`, `stop`,
  `system-move`, `list-done`, `discard`, `adopt`,
  `prioritize`. Each hook command is the script
  plus its name, in canonical POSIX form.
- State is JSON, one file, read and written on every
  invocation, so state survives across hook calls:

  ```json
  {"tickets": [
    {"ticket": "ticket-1", "state": "Backlog",
     "priority": "a0", "token": null, "finished": false}
  ],
   "unadopted": ["ticket-9"]}
  ```

- The state also lists backend tickets not yet
  adopted into Workpull, and counts the adopt keys
  it has issued, so an adopted ticket's key comes
  after every key ever issued, even a key whose
  ticket was later discarded. The count is backend
  bookkeeping, not part of the asserted state.

- A ticket has a state, a priority key, a claim
  token or null, and a finished flag. Sub-state is
  derived: finished means done, claimed or not;
  not finished with a token means in work; not
  finished with no token means wait. A done ticket
  counts in its own state's total, so pulling it
  into the next state opens a slot in the state it
  left.
- Priority keys are strings, never floats, in priority
  order, first is highest. A key is a letter followed
  by digits, and the letter counts the digits: a0 to
  a9, then b10 to b99, then c100, so plain string
  order is priority order at any count. The mock issues a
  deterministic token per claim, `token-<ticket id>`
  for the ticket claimed, so the test can assert it
  and a token binds one claim to one ticket. A real
  backend decides its own token guarantees; the
  mock's token shape is a test simplification, stated
  here.
- The mock's describe is Backlog, In Progress, In
  Work, Done, with Backlog to In Progress, In
  Progress to Done, and one WIP limit per state:
  Backlog inf, In Progress 3, In Work 3, Done inf.
  The cascade tests use their own chained view
  instead: Backlog to In Progress, In Progress to
  In Work, In Work to Done, with the same limits.
  `write_mock_backend_with_describe` takes
  the view explicitly; `write_mock_backend` is the
  same helper with the default view.

## Hooks

- `DESCRIBE_HOOK`, no env, prints the describe view.
- `COUNT_HOOK`, `WORKPULL_STATE` only, prints
  `count` for that state, counted from the state
  file: every ticket whose state is that state,
  across wait, in work, and done.
- `GET_STATE_HOOK`, `WORKPULL_TICKET` only, prints
  the ticket's state. Sub-state is never reported.
- `CLAIM_TICKET_HOOK`, `WORKPULL_STATE` only, picks
  the top unclaimed ticket in that state among wait
  and done tickets, by priority, issues a token,
  stores it, prints TOML `ticket` and `token`. No
  unclaimed ticket in wait or done means exit 1,
  and no claim.
- `FINISH_HOOK`, `WORKPULL_TICKET`,
  `WORKPULL_TOKEN`, validates the token against the
  claim, marks the ticket finished, ends the claim,
  and prints the ticket id. A token that does not
  match, or a ticket not in work, means exit 1, and
  no move.
- `CONTINUE_HOOK`, `WORKPULL_TICKET`,
  `WORKPULL_TOKEN`, validates the token against the
  claim, clears the finished flag, and prints the
  ticket id. The claim stays. A token that does not
  match, or a ticket not done, means exit 1, and no
  move.
- `STOP_HOOK`, `WORKPULL_TICKET`, `WORKPULL_TOKEN`,
  validates the token against the claim, ends the
  claim, and prints the ticket id. The ticket keeps
  its state and its priority, unfinished. A token
  that does not match means exit 1, and the claim
  stands.
- `SYSTEM_MOVE_HOOK`, `WORKPULL_TICKET`,
  `WORKPULL_TO_STATE`, no token, moves a done
  ticket into the to-state's wait: the ticket's
  state becomes the to-state and its finished flag
  clears. The system is the mover. A ticket not
  done, a ticket with a claim, or a to-state that
  is not the transition target of the ticket's
  state in the describe view means exit 1, and
  no move.
- `LIST_DONE_HOOK`, `WORKPULL_STATE` only, prints
  TOML `tickets = [...]`, the unclaimed done
  tickets in that state in priority order, first
  is highest. A claimed done ticket is not a pull
  candidate and is not listed. An empty list means
  no unclaimed ticket is done there.
- `DISCARD_HOOK`, `WORKPULL_TICKET`,
  `WORKPULL_TOKEN`, validates the token against the
  claim, removes the ticket from the backend
  entirely — no state, no priority, no claim — and
  prints the ticket id. The token is invalid
  afterwards. A token that does not match means
  exit 1, and no discard.
- `ADOPT_HOOK`, `WORKPULL_TICKET` only, adopts a
  backend ticket that is not in Workpull yet:
  assigns the first state in the describe view and
  the next priority key after every key ever
  issued, unfinished and unclaimed, and prints the
  ticket id. A ticket already in the system means
  exit 1, and no adoption.
- `PRIORITIZE_HOOK`, `WORKPULL_TICKET`,
  `WORKPULL_AFTER`, moves the ticket to just after
  the after ticket, or to the top for
  `WORKPULL_TOP`, and prints the ticket id. The
  mock rebalances the keys in the new order,
  starting from a0: keys are backend-owned, so the
  order is the contract, not the key values. An
  unknown ticket or after ticket means exit 1, and
  no move.

## Scenario 1: finish with capacity pulls immediately

- Initial state: ticket-1 in Backlog, priority a0,
  unclaimed, unfinished; ticket-2 and ticket-3 in
  In Progress, priorities a0 and a1, unclaimed,
  unfinished. In Progress is 2 of 3.
- Commands, through the CLI runner: claim-ticket
  Backlog, then finish ticket-1 with the token the
  claim returned.
- Final state, asserted three ways: get-state
  ticket-1 is In Progress; count In Progress is 3;
  the state file has ticket-1 in In Progress,
  unfinished, with no token — pulled into wait.
- The get-state and count assertions prove the final
  state through the CLI. The state file assertion
  proves it directly, including that the claim ended
  and the ticket was pulled, not left done.

## Scenario 2: finish with no capacity stays done

- Initial state: ticket-1 in Backlog, priority a0,
  unclaimed, unfinished; ticket-2, ticket-3, and
  ticket-4 in In Progress, priorities a0, a1, and
  a2, unclaimed, unfinished. In Progress is 3 of 3.
- Commands, through the CLI runner: claim-ticket
  Backlog, then finish ticket-1 with the token the
  claim returned.
- Final state, asserted three ways: get-state
  ticket-1 is Backlog, its own state; count Backlog
  is 1 and count In Progress is 3; the state file
  has ticket-1 in Backlog, finished, with no token.
- Scenario 1 and Scenario 2 are one parametrized
  test, capacity_available and no_capacity_at_limit,
  sharing WHEN and THEN and differing only in GIVEN.

## Scenario 3: finish with another ticket's token

- Initial state: ticket-1 and ticket-2 in Backlog,
  priorities a0 and a1, unclaimed, unfinished;
  ticket-3 in In Progress, priority a0, unclaimed,
  unfinished.
- Commands, through the CLI runner: claim-ticket
  Backlog twice, then finish ticket-2 with
  ticket-1's token.
- Final state: the finish exits 1 with empty
  output, and the state file is unchanged, both
  tickets still in Backlog holding their own tokens,
  unfinished.

## Scenario 4: get-state of a done ticket returns its state

- Initial state: ticket-1 in Backlog, priority a0,
  unclaimed, finished.
- Command, through the CLI runner: get-state ticket-1.
- Final state: get-state returns Backlog, the state
  the ticket is in. Sub-state is implementation
  detail and is never reported.

## Scenario 5: mock backend rejects extra WORKPULL_ env

- Initial state, per hook: a state where the hook
  would succeed if the env were accepted, so only
  the env check can make it fail. Describe and count
  use an empty state; get-state and claim-ticket use
  ticket-1 in Backlog; finish and stop use ticket-1
  in Backlog holding token-ticket-1; continue uses
  ticket-1 in Backlog, finished, holding
  token-ticket-1; system-move uses ticket-1 in
  Backlog, finished, with In Progress as the
  to-state; list-done uses ticket-1 in Backlog,
  finished; discard uses ticket-1 in
  Backlog holding token-ticket-1; adopt uses
  ticket-9 not yet adopted; prioritize uses
  ticket-1 and ticket-2 in Backlog.
- Probe, one per hook, parametrized over the twelve
  hook names: run `mock_backend.py <hook>` directly,
  with the hook's correct env plus
  `WORKPULL_EXTRA=1`.
- Final state: the probe exits 1 with empty stdout,
  for every hook.

## Scenario 6: finish pulls, cascade pulls one more

- Initial state: ticket-1 in Backlog, priority a0,
  unclaimed, unfinished; ticket-2 in In Progress,
  priority a0, unclaimed, unfinished; ticket-3 in
  Backlog, priority a0, unclaimed, finished;
  ticket-4 in Backlog, priority a1, unclaimed,
  finished.
- Commands, through the CLI runner: claim-ticket
  In Progress, then finish ticket-2 with the token
  the claim returned.
- Final state, asserted three ways: get-state
  ticket-3 is In Progress, and get-state ticket-2
  is Done; count In Progress is 1, and count Done
  is 1; the state file has ticket-3 in In Progress,
  unfinished, with no token, and ticket-4 still in
  Backlog, finished, priority and token unchanged.
  The finish pulls ticket-2 into Done, and the
  cascade pulls the highest-priority done ticket
  from Backlog into the opened slot, then stops:
  Backlog has no predecessor.
- A second case covers the same finish with
  `LIST_DONE_HOOK` unset: the finish succeeds and
  the immediate pull moves ticket-2 into Done, but
  no cascade runs, so ticket-3 stays done in
  Backlog. The two cases are one parametrized
  test, sharing WHEN and THEN and differing only
  in GIVEN.

## Scenario 7: count includes every sub-state

- Initial state: ticket-1 in Backlog, priority a0,
  unclaimed, finished; ticket-2 in Backlog,
  priority a1, holding token-ticket-2, unfinished;
  ticket-3 in Backlog, priority a2, unclaimed,
  unfinished; ticket-4 in In Progress, priority
  a0, unclaimed, unfinished.
- Commands, through the CLI runner: count Backlog,
  then count In Progress.
- Final state: count Backlog is 3, and count
  In Progress is 1. Done, in work, and wait tickets
  all count in their state's one number.

## Scenario 8: three-step cascade

- Initial state, under the chained view: ticket-1
  in Backlog, priority a0, unclaimed, unfinished;
  ticket-2 in In Work, priority a0, unclaimed,
  unfinished; ticket-3 in In Progress, priority
  a0, unclaimed, finished; ticket-4 in Backlog,
  priority a0, unclaimed, finished.
- Commands, through the CLI runner: claim-ticket
  In Work, then finish ticket-2 with the token
  the claim returned.
- Final state, asserted three ways: get-state
  ticket-3 is In Work, get-state ticket-4 is
  In Progress, and get-state ticket-2 is Done;
  count In Work is 1, count In Progress is 1,
  count Done is 1, and count Backlog is 1; the
  state file has ticket-3 in In Work, ticket-4
  in In Progress, and ticket-2 in Done, each
  unfinished, with no token.
  The finish pulls ticket-2 into Done; that opens
  In Work, and the cascade pulls ticket-3 into
  In Work, and that opens In Progress, and the
  cascade pulls ticket-4 into In Progress, one
  step backwards at a time. Backlog has no
  predecessor, so the cascade stops there.

## Scenario 9: cascade stops at the second pull's capacity gate

- Initial state, under the chained view: ticket-1
  in Backlog, priority a0, unclaimed, unfinished;
  ticket-2 in In Work, priority a0, unclaimed,
  unfinished; ticket-3 in In Progress, priority
  a0, unclaimed, finished; ticket-4 in Backlog,
  priority a0, unclaimed, finished; ticket-6,
  ticket-7, and ticket-8 in In Progress,
  priorities a0, a1, and a2, unclaimed,
  unfinished, so In Progress is at its limit
  even after ticket-3 leaves: ticket-6, ticket-7,
  and ticket-8 fill it.
- Commands, through the CLI runner: claim-ticket
  In Work, then finish ticket-2 with the token
  the claim returned.
- Final state, asserted three ways: get-state
  ticket-3 is In Work, get-state ticket-4 is
  Backlog, and get-state ticket-2 is Done;
  count In Work is 1, count In Progress is 3,
  and count Done is 1; the state file has
  ticket-3 in In Work, unfinished, ticket-4
  still in Backlog, finished, and ticket-2 in
  Done, unfinished, with no token. The finish
  and the first pull stand even though the
  second pull did not happen: a stop at the
  second pull's capacity gate leaves earlier
  moves applied, nothing is rolled back.

## Scenario 10: discard removes a claimed ticket

- Initial state: ticket-1 in Backlog, priority a0,
  unclaimed, unfinished; ticket-2 and ticket-3 in
  In Progress, priorities a0 and a1, unclaimed,
  unfinished.
- Commands, through the CLI runner: claim-ticket
  Backlog, then discard ticket-1 with the token the
  claim returned.
- Final state, asserted three ways: get-state
  ticket-1 exits 1, because the ticket is gone;
  count Backlog is 0, and count In Progress is 2;
  the state file holds only ticket-2 and ticket-3.
  The discarded ticket counts against no state's
  WIP.

## Scenario 11: token invalid after discard

- Initial state: ticket-1 in Backlog, priority a0,
  unclaimed, unfinished; ticket-2 in In Progress,
  priority a0, unclaimed, unfinished.
- Commands, through the CLI runner: claim-ticket
  Backlog, discard ticket-1 with its token, then
  stop, finish, and discard again, each
  presenting the same token.
- Final state: each of the three later commands
  exits 1 with empty output, and the state file
  holds only ticket-2. Discard ends the claim, and
  the token buys nothing afterwards.

## Scenario 12: discard with another ticket's token

- Initial state: ticket-1 and ticket-2 in Backlog,
  priorities a0 and a1, unclaimed, unfinished;
  ticket-3 in In Progress, priority a0, unclaimed,
  unfinished.
- Commands, through the CLI runner: claim-ticket
  Backlog twice, then discard ticket-1 with
  ticket-2's token.
- Final state: the discard exits 1 with empty
  output, and the state file is unchanged, both
  tickets still in Backlog holding their own
  tokens. This is Scenario 3's shape, for discard.

## Scenario 13: discard of a ticket with no claim

- Initial state: ticket-1 in Backlog, priority a0,
  unclaimed, unfinished.
- Command, through the CLI runner: discard
  ticket-1 with token-ticket-1.
- Final state: the discard exits 1 with empty
  output, and the state file is unchanged. There
  is no claim to discard, so the token matches
  nothing. Only a ticket with a claim can be
  discarded.

## Scenario 14: stop ends the claim, ticket claimed again

- Initial state: ticket-1 in Backlog, priority a0,
  unclaimed, unfinished; ticket-2 in In Progress,
  priority a0, unclaimed, unfinished.
- Commands, through the CLI runner: claim-ticket
  Backlog, stop ticket-1 with the token the claim
  returned, finish ticket-1 with the same token,
  claim-ticket Backlog again, then get-state
  ticket-1.
- Final state: the stop exits 0 and prints
  ticket-1; the finish exits 1, because the claim
  is gone and its token buys nothing; the second
  claim returns ticket-1 with a token, and
  get-state returns Backlog; the state file has
  ticket-1 in Backlog, priority a0, unfinished,
  holding the second claim's token, its state and
  priority untouched by the stop. The mock issues
  `token-<ticket id>` per claim, so the second
  token is the same string; the scenario proves
  the fresh claim, not a new string.

## Scenario 15: stop with another ticket's token

- Initial state and commands are Scenario 12's,
  with stop in place of discard.
- Final state: the stop exits 1 with empty
  output, and the state file is unchanged, both
  tickets still in Backlog holding their own
  tokens. A token stops only its own claim.

## Scenario 16: adopt assigns first state and lowest priority

- Initial state: ticket-1 and ticket-2 in Backlog,
  priorities a0 and a1, unclaimed, unfinished;
  ticket-3 exists in the backend, not yet adopted.
- Commands, through the CLI runner: adopt
  ticket-3, then claim-ticket Backlog three times.
- Final state: adopt prints ticket-3; the claims
  return ticket-1, ticket-2, and ticket-3, in that
  order — adoption order is priority order, and
  the adopted ticket is last; the state file has
  ticket-3 in Backlog, priority a2, unfinished,
  and no ticket left unadopted.

## Scenario 17: adopt rejects a ticket already in the system

- Two cases, one parametrized test: ticket-1
  already adopted, in Backlog; ticket-1 already in
  progress, in In Progress.
- Command, through the CLI runner: adopt ticket-1.
- Final state: the adopt exits 1 with empty
  output, and the state file is unchanged. Adopt
  only takes a ticket that is not in the system
  yet.

## Scenario 18: prioritize reorders tickets

- Two cases, one parametrized test, sharing WHEN
  and THEN and differing only in GIVEN: move
  ticket-1 to just after ticket-3, the last
  ticket; move ticket-3 to the top, with
  `WORKPULL_TOP`. Both start from ticket-1,
  ticket-2, and ticket-3 in Backlog, priorities
  a0, a1, and a2, unclaimed, unfinished.
- Commands, through the CLI runner: prioritize,
  then claim-ticket Backlog.
- Final state: the claim returns the new top
  ticket — ticket-2 in the first case, ticket-3
  in the second — and the state file shows the
  new order in the priority keys, rebalanced to
  a0, a1, a2. Priority order is one order across
  states; the move carries no state change.

## Scenario 19: prioritize with an unknown after ticket

- Initial state: ticket-1 and ticket-2 in Backlog,
  priorities a0 and a1, unclaimed, unfinished.
- Command, through the CLI runner: prioritize
  ticket-1 after ticket-9.
- Final state: the prioritize exits 1 with empty
  output, and the state file is unchanged. The
  backend validates the after ticket.

## Scenario 20: describe prints the mock backend's view

- Initial state: no tickets.
- Command, through the CLI runner: describe.
- Final state: the CLI prints the mock's view,
  normalized: the four states, Backlog to
  In Progress and In Progress to Done, and the
  one WIP limit per state.

## Scenario 21: stop of a ticket with no claim

- Initial state: ticket-1 in Backlog, priority a0,
  unclaimed, unfinished.
- Command, through the CLI runner: stop
  ticket-1 with token-ticket-1.
- Final state: the stop exits 1 with empty
  output, and the state file is unchanged. There
  is no claim to stop, so the token matches
  nothing. This is Scenario 13's shape, for stop.

## Scenario 22: adopt with many tickets, adopted ticket is last

- Initial state: ticket-1 to ticket-11 in Backlog,
  priorities a0 to a9 and b10, unclaimed,
  unfinished; ticket-12 exists in the backend,
  not yet adopted.
- Commands, through the CLI runner: adopt
  ticket-12, then claim-ticket Backlog twelve
  times.
- Final state: the claims return ticket-1 to
  ticket-12, in that order; the state file has
  ticket-12 in Backlog, priority b11, unfinished,
  and no ticket left unadopted. The adopted ticket
  is claimed last, so the lowest-priority rule
  holds past the single-digit keys.

## Scenario 23: adopt two tickets, keys increase in adoption order

- Initial state: ticket-1 in Backlog, priority
  a0, unclaimed, unfinished; ticket-2 and ticket-3
  exist in the backend, not yet adopted.
- Commands, through the CLI runner: adopt
  ticket-2, adopt ticket-3, then claim-ticket
  Backlog three times.
- Final state: the claims return ticket-1,
  ticket-2, and ticket-3, in that order; the
  state file has ticket-2 at priority a1 and
  ticket-3 at priority a2, both unfinished, and
  no ticket left unadopted. The adopt counter
  moves on with each adoption, so each issued key
  is strictly after the one before it.

## Scenario 24: adopt after discarding the highest key

- Initial state: ticket-1 and ticket-2 in
  Backlog, priorities a0 and a1, unclaimed,
  unfinished; ticket-3 exists in the backend, not
  yet adopted.
- Commands, through the CLI runner: claim-ticket
  Backlog twice, discard ticket-2 with its token,
  adopt ticket-3, then claim-ticket Backlog.
- Final state: the claim returns ticket-3; the
  state file has ticket-1 in Backlog, priority
  a0, unfinished, holding its claim token,
  ticket-3 in Backlog, priority a2, unfinished,
  holding the last claim's token, and no ticket
  left unadopted. The issued key comes after a1,
  the highest key ever issued, even though its
  ticket was discarded: the counter counts keys
  issued, not keys in use.

## Scenario 25: fabricated token against a claimed ticket

- Initial state: ticket-1 in Backlog, priority a0,
  unclaimed, unfinished; ticket-2 in In Progress,
  priority a0, unclaimed, unfinished.
- Commands, through the CLI runner: claim-ticket
  Backlog, so a holder holds ticket-1's claim, then
  finish ticket-1, stop ticket-1, and discard
  ticket-1, each presenting the fabricated token
  `forged-token`. The mock issues only
  `token-<ticket id>`, so `forged-token` is a
  string it never issues to anyone.
- Final state: each of the three commands exits 1
  with empty output, and the state file is
  unchanged by them: ticket-1 is still in Backlog,
  unfinished, still holding its claim. A closing
  stop with the holder's real token exits 0 and
  prints ticket-1, and the state file has ticket-1
  in Backlog, unfinished, with no token. The claim
  stood through the attempts, and the real token
  still works.

## Scenario 26: fabricated token against an unclaimed ticket

- Initial state: ticket-1 in Backlog, priority a0,
  unclaimed, unfinished; ticket-2 in In Progress,
  priority a0, unclaimed, unfinished.
- Commands, through the CLI runner: finish
  ticket-1, stop ticket-1, and discard ticket-1,
  each presenting the fabricated token
  `forged-token`.
- Final state: each of the three commands exits 1
  with empty output, and the state file is
  unchanged: ticket-1 is still in Backlog,
  unfinished, with no token. A closing claim-ticket
  returns ticket-1 with its token. The attempts
  created no claim, and the ticket was left
  claimable.
- Scenarios 25 and 26 are one parametrized test,
  ticket_claimed and ticket_unclaimed, sharing
  WHEN and THEN and differing only in GIVEN, in
  whether a holder claims the ticket first, and
  in the closing command the claim state makes
  possible.

## Scenario 27: pull sweep drains a chained board

- Initial state, with the chained describe view:
  ticket-1 in Backlog, priority a0, unfinished;
  ticket-2 in In Progress, priority a0, finished;
  ticket-3 in Backlog, priority a1, finished;
  ticket-4 in In Progress, priority a1, finished;
  ticket-5 in In Work, priority a0, finished;
  ticket-6 in In Progress, priority a2,
  unfinished. In Progress is at its limit of 3:
  ticket-2, ticket-4, and ticket-6.
- Command, through the CLI runner: pull.
- Final state: the command exits 0 and prints
  ticket-5, ticket-2, ticket-4, ticket-3, one per
  line, in the order moved. Downstream states are
  served first: Done pulls ticket-5 from In Work,
  then In Work pulls ticket-2 and ticket-4 from
  In Progress, and only then does In Progress —
  its total dropped by those moves — pull
  ticket-3 from Backlog. The state file has
  ticket-1 in Backlog, ticket-2 and ticket-4 in
  In Work, ticket-3 and ticket-6 in In Progress,
  ticket-5 in Done, and no ticket finished.

## Scenario 28: pull sweep at the limit moves nothing

- Initial state: ticket-1, ticket-2, and ticket-3
  in In Progress, priorities a0, a1, and a2,
  unfinished, so In Progress is at its limit of 3;
  ticket-4 in Backlog, priority a0, finished.
- Command, through the CLI runner: pull.
- Final state: the command exits 0 and prints
  nothing, and the state file is unchanged. The
  only done ticket's next state is at its limit,
  so no slot opens for it, and no other state has
  a done ticket to pull.
- Scenarios 27, 28, and 32 are one parametrized
  test over the board: the same pull command, on
  one board it drains, one it cannot move, and
  two where the only or the top done ticket is
  claimed.

## Scenario 29: continue returns a done ticket to work

- Initial state, under the chained view: ticket-1
  in In Progress, priority a0, unclaimed, finished;
  ticket-2 in In Progress, priority a1, unclaimed,
  unfinished; ticket-3, ticket-4, and ticket-5 in
  In Work, priorities a0, a1, and a2, unclaimed,
  unfinished, so In Work is at its limit of 3 and
  a finish in In Progress pulls nothing.
- Commands, through the CLI runner: claim-ticket
  In Progress, continue ticket-1 with the token
  the claim returned, then finish ticket-1 with
  the same token.
- Final state: the claim returns ticket-1, the
  top unclaimed ticket, done tickets included;
  the continue exits 0 and prints ticket-1; the
  finish exits 0 and prints ticket-1; the state
  file has ticket-1 in In Progress, finished,
  with no token, and every other ticket
  unchanged. The claim taken before continue is
  the claim finish ends: continue keeps the
  claim, and finish after continue works with
  the same token.

## Scenario 30: continue without a claim fails

- Initial state: ticket-1 in In Progress, priority
  a0, unclaimed, finished.
- Command, through the CLI runner: continue
  ticket-1 with token-ticket-1.
- Final state: the continue exits 1 with empty
  output, and the state file is unchanged. There
  is no claim to continue under, so the token
  matches nothing. Continue requires a fresh
  claim first.

## Scenario 31: finish in a terminal state stays done

- Initial state: ticket-1 in Done, priority a0,
  unclaimed, unfinished.
- Commands, through the CLI runner: claim-ticket
  Done, then finish ticket-1 with the token the
  claim returned.
- Final state: the finish exits 0 and prints
  ticket-1; get-state ticket-1 is Done; count
  Done is 1; the state file has ticket-1 in Done,
  finished, with no token. A terminal state has
  no next state, so no pull is attempted and the
  ticket stays done where it is.

## Scenario 32: pull skips a claimed done ticket

- Two cases, in the parametrized pull test with
  Scenarios 27 and 28, sharing WHEN and THEN and
  differing only in GIVEN.
- Case one: ticket-1 in Backlog, priority a0,
  finished, holding token-ticket-1; ticket-2 in
  Backlog, priority a1, finished, unclaimed.
- Case two: ticket-1 in Backlog, priority a0,
  finished, holding token-ticket-1, and no other
  ticket.
- Command, through the CLI runner: pull.
- Final state: in case one the pull prints
  ticket-2, and the state file has ticket-2 in
  In Progress, unfinished, and ticket-1 still in
  Backlog, finished, holding its claim; in case
  two the pull prints nothing and the state file
  is unchanged. A claimed done ticket is not a
  pull candidate: the claim is the lock, and the
  system does not move locked tickets.

## Scenario 33: claim picks by priority across sub-states, wait first

- Initial state: ticket-1 in In Progress,
  priority a0, unclaimed, unfinished; ticket-2
  in In Progress, priority a1, unclaimed,
  finished.
- Command, through the CLI runner: claim-ticket
  In Progress.
- Final state: the claim returns ticket-1, the
  higher-priority wait ticket, and the state
  file has ticket-1 holding its claim token and
  ticket-2 still done and unclaimed. Priority,
  not sub-state, is the claim key: Scenario 29
  pins a done ticket claimed first at the
  higher priority, and this scenario pins the
  reverse.

## Scenario 34: discard opens a slot, no cascade

- Initial state: ticket-1 in In Progress,
  priority a0, holding token-ticket-1,
  unfinished; ticket-2 and ticket-3 in
  In Progress, priorities a1 and a2, unclaimed,
  unfinished, so In Progress is at its limit of
  3; ticket-4 in Backlog, priority a0,
  unclaimed, finished.
- Command, through the CLI runner: discard
  ticket-1 with token-ticket-1.
- Final state, asserted three ways: get-state
  ticket-4 is Backlog; count In Progress is 2;
  the state file holds ticket-2 and ticket-3 in
  In Progress and ticket-4 still in Backlog,
  finished. The discard opened a slot in
  In Progress, and no pull filled it: discard
  does not trigger the cascade, and the pull
  sweep covers slots opened outside finish.

## Visual board

- A read-only board over the mock backend state file
  would help this test: one page, states as columns,
  tickets by sub-state, WIP counts, claims, and
  priority order, before and after the run. No
  editing, no auth, no backend of its own.
- It is not built in this step. The component test
  comes first, and the board follows only if reading
  the state file proves hard to see.

## What it does not do

- No new production code beyond the stubs the
  scenarios run against, and no implementation of
  the new model in this step.
- The cascade is in the mock's scenarios: the
  chain pulls backwards while each pull moves a
  ticket. The `pull` command is covered by
  Scenarios 27 and 28, not by a scenario per
  state or per move.
- No command is left without a scenario: the
  scenarios run count, get-state, claim-ticket,
  finish, continue, stop, system-move, list-done,
  discard, adopt, prioritize, pull, and describe.
  Scenarios 1 to 9 cover finish, the immediate
  pull, the cascade, and the count. Scenarios 10
  to 15 and 21 cover discard and stop, including
  their no-claim failures. Scenarios 16 to 19
  and 22 to 24 cover adopt and prioritize,
  including adoption on fuller boards: the
  adopted ticket is claimed last, claim order
  follows adoption order across two adoptions,
  and an adoption after a discard still lands
  last. Scenarios 25 and 26 cover a fabricated
  token, a string the backend never issued,
  against a claimed ticket and an unclaimed one:
  finish, stop, and discard all fail, and the
  board's claim state is untouched. Scenarios 27
  and 28 add pull: a sweep that drains a chained
  board toward Done in one run, in
  downstream-first order, and a sweep that moves
  nothing when the only done ticket's next state
  is at its limit. Scenarios 29 and 30 cover
  continue: a done ticket claimed, continued,
  and finished again under one claim, and a
  continue with no claim refused. Scenario 31
  covers finish in a terminal state. Scenario 32
  covers pull with a claimed done ticket on the
  board: the unclaimed done ticket is pulled
  instead, and nothing moves when the claimed
  ticket is the only candidate. Scenario 33
  covers claim picking a higher-priority wait
  ticket over a lower-priority done ticket, the
  reverse of Scenario 29's claim. Scenario 34
  covers discard opening a slot in a full state
  without triggering the cascade.
- No real backend. The mock is test support only.
