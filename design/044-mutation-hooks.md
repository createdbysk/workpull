# Design 044 — Pre- and post-mutation hooks

Workpull already knows which command causes the board
to change, so a client is notified around that change
instead of polling or guessing. The board data model
(design 042) is what a client renders; these hooks are
how it knows to re-render.

## The hooks

- Two optional hooks, resolved like every other hook
  (design 040): `PRE_MUTATION_HOOK` and
  `POST_MUTATION_HOOK` env vars, or `pre-mutation` and
  `post-mutation` entries in the `[hooks]` table of
  `workpull-hooks.toml`. An env var wins over the file
  for its hook. An absent hook is a no-op, and a board
  wiring neither behaves exactly as before.
- They are notification, not a query. Context travels
  in `WORKPULL_*` env only, never interpolated into
  the hook command: `WORKPULL_COMMAND` names the
  user's command, `WORKPULL_TIMESTAMP` is the same
  ISO 8601 UTC stamp core gives mutating hooks
  (design 029), and `WORKPULL_TICKET` names the ticket
  where the command names one. It is absent for
  `pull` and for `claim-ticket`, where no ticket is
  chosen yet.
- A claim token never reaches either hook — not in
  its environment, argv, stdout, or stderr. A token in
  a mutation hook's failure stderr is redacted where
  core holds the token: the presented claim token, or
  the one `claim-ticket` just minted. Ambient
  `WORKPULL_TOKEN` and `WORKPULL_TICKET` in the
  operator's environment are not inherited by any
  hook; context is presented, never ambient.
- Hook stdout is discarded, so a noisy hook cannot
  corrupt command output scripts parse —
  `claim-ticket` prints only the ticket id, whatever
  the hooks print.

## Which commands fire them

- Mutating commands: `adopt`, `prioritize`,
  `claim-ticket`, `stop`, `finish`, `continue`,
  `discard`, `pull`, `set-lane`, and `release`.
- Read-only commands never fire either hook:
  `describe`, `count`, `get-state`, `board`, `times`,
  and `get-type`.
- Once per user command, not once per internal step:
  `finish` fires one pair named `finish`, around the
  mark-done and its automatic pull together. A `pull`
  that moves nothing still fires its pair; the command
  ran, and a client re-rendering on it reads the same
  board.

## Ordering and failure

- The pre-mutation hook runs after the command's
  validation reads — describe, counts, lane — and
  before any state-changing backend hook. A malformed
  declaration or a refused validation still refuses
  first, before either hook. No state-changing backend
  call precedes the pre hook.
- A pre-mutation failure refuses the command before
  any backend mutation hook runs, in the established
  hook-failure shape (design 033): the refusal names
  `PRE_MUTATION_HOOK` and the exit code, carries its
  stderr or says the hook wrote nothing, and preserves
  the exit code. The board did not change.
- The post-mutation hook runs after the mutation has
  fully succeeded, including `finish`'s automatic
  pull, and after the command's own output. If the
  mutation itself refuses or fails, no post hook runs.
- A post-mutation failure does not un-happen the
  change. It is reported on stderr in the same naming
  shape — `POST_MUTATION_HOOK`, exit code, stderr —
  and the command still succeeds, so no retry of a
  completed change is invited. A client that missed
  the notification re-renders on the next one, or
  reads the model fresh.

## The adapter

- No adapter change: the hooks are core-side. A
  backend neither declares nor answers them, and the
  GitHub adapter's hook surface is unchanged.
