# Requirement 014 — A failed hook is never silent

## Requirement

When a hook exits non-zero and Workpull refuses on it, the
refusal names the hook and its exit code, and carries what
the hook wrote to stderr. When the hook wrote nothing, the
refusal says so.

## Why

A hook that dies quietly — a crash before its first print, a
missing interpreter, a timeout — left the operator with an
exit code and nothing to act on: not which hook failed, not
why. The operator then debugs Workpull instead of the hook.

## What changes

- Every hook-failure refusal has one shape: the hook's
  environment variable name, the exit code, and the hook's
  stderr, or an explicit statement that stderr was empty.
  Whitespace-only stderr counts as empty.
- The hook's exit code is preserved as Workpull's exit code.
- A claim token never appears in the refusal. On hooks that
  are presented the token, the token is redacted from the
  hook's stderr. The claim hook mints the token, so its
  stderr is withheld whole, with the reason stated: it may
  carry a token Workpull has never seen.
- Two probes keep their contract, because there a non-zero
  exit is an answer, not a failure: get-state during adopt
  (the ticket is not in the system yet) and get-lane (the
  ticket reports no lane). Neither refuses, so neither
  speaks.
