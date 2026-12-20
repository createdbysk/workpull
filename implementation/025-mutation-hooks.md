# Implementation 025 — Pre- and post-mutation hooks

## Files

- `workpull/cli.py`: `HOOK_COMMANDS` gains
  `pre-mutation` and `post-mutation`, so both hooks
  resolve through the same env-over-file rule and the
  same hooks-config validation as the existing
  eighteen. `_pre_mutation` and `_post_mutation` run
  the hooks with `WORKPULL_COMMAND`,
  `WORKPULL_TIMESTAMP`, and `WORKPULL_TICKET` where
  the command names a ticket; hook stdout is
  discarded. Each mutating command calls
  `_pre_mutation` after its validation reads and
  before its state-changing backend hook, and
  `_post_mutation` after the mutation and the
  command's own output. `prioritize` and `set_lane`
  take the clock now, for the stamp. The
  hook-failure naming shape (design 033) is factored
  into `_echo_hook_failure`; `_raise_hook_failure`
  keeps its behavior, and the post-mutation report
  reuses the shape without raising. `run_hook` no
  longer inherits ambient values for any presented
  context name (`WORKPULL_COMMAND`,
  `WORKPULL_TIMESTAMP`, `WORKPULL_TICKET`,
  `WORKPULL_TOKEN`, `WORKPULL_STATE`,
  `WORKPULL_LANE`, `WORKPULL_TYPE`,
  `WORKPULL_AFTER`, `WORKPULL_TO_STATE`): context is
  presented, never ambient, so a token cannot leak
  into a hook core did not present it to.
  Configuration such as `WORKPULL_HOOKS_CONFIG`
  still passes through.
- `tests/test_mutation_hooks.py` (new): parametrized
  over all ten mutating commands and all six
  read-only commands — pre before the mutation hook,
  post last, exactly once each, exact context env,
  hook stdout discarded; pre failure refuses with
  the mutation hook and post hook never running;
  post failure keeps exit success with the failure
  reported and a held token redacted; a failed
  mutation fires no post hook. Plus absent hooks as
  no-op, resolution from `workpull-hooks.toml`,
  empty-stderr naming on both hooks, pre-hook token
  redaction, ambient presented context never
  inherited by a real hook, and `finish` firing once
  around its automatic pull.
- `tests/test_hooks_config.py`: the config surface
  is twenty commands now; the all-commands cases
  cover `pre-mutation` and `post-mutation` with the
  rest.
- `README.md`: both hooks in the command list, and a
  paragraph on notification, context, and failure
  semantics.
- `.agents/skills/workpull/SKILL.md`: a workflow step
  walking the feature end to end — wiring both
  hooks, the context variables, which commands fire
  them, and what each failure means.
- `CHANGELOG.md`: the entry under Unreleased, Added.

## Notes

- No adapter change: the hooks are core-side, and no
  backend declares or answers them.
- A `pull` that moves nothing still fires its pair,
  and `finish` fires one pair named `finish` around
  the mark-done and its automatic pull together:
  once per user command, never per internal step.
- Validation reads may precede the pre hook; no
  state-changing backend call does. A command refused
  by validation fires neither hook.
