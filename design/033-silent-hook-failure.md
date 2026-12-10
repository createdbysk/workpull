# Design 033 — A failed hook is never silent

Meets requirement 014. One helper, `_raise_hook_failure`,
owns every hook-failure refusal in core, so the shape
cannot drift hook by hook.

## The refusal

- Stderr present:
  `DESCRIBE_HOOK failed with exit code 3:` on one line,
  then the hook's stderr, stripped of surrounding
  whitespace, verbatim otherwise.
- Stderr empty or whitespace-only:
  `DESCRIBE_HOOK failed with exit code 3: hook wrote
  nothing to stderr`.
- The hook is named by its environment variable, the name
  the operator set and can grep their environment for.
- Workpull exits with the hook's exit code, as before.
- A hook that fails to run at all — bad command, missing
  executable, timeout — already returns a synthetic
  failure with the reason on stderr; the refusal now
  carries that reason under the hook's name instead of
  dropping it.

## Token safety

- Hooks presented the claim token — finish, stop,
  continue, discard, set-lane — may echo it to stderr in
  a crash or a debug print. Core knows the token, so it
  redacts every exact occurrence to `[redacted]` before
  printing. The rest of the stderr survives: the operator
  keeps the diagnostic.
- The claim hook mints the token. On failure its stderr
  may carry a token core has never seen, so there is
  nothing exact to redact. Its stderr is withheld whole
  and the refusal says why:
  `CLAIM_TICKET_HOOK failed with exit code 3: hook stderr
  withheld because it may contain the claim token`.
  Empty stderr still says empty; nothing is withheld
  that was never written.

## Probes are not failures

Two hook calls read a non-zero exit as an answer, not a
failure, and keep that contract: get-state during adopt,
where failure means the ticket is not in the system yet
and adopt proceeds at the first state; and get-lane,
where failure means the ticket reports no lane and the
caller decides. Neither refuses, so neither prints.
Every other hook invocation — describe, adopt,
claim-ticket, prioritize, discard, count, get-state,
get-times, list-done, list-state, system-move, set-lane,
finish, continue, stop — refuses through the one helper.
