# Requirement 012 — Unknown keys are named

## Requirement

When a hook answer carries a key Workpull does not
recognize, the refusal names that key. When several
keys are unknown, the refusal names all of them, in
a deterministic order.

## Why

An operator whose describe output has a typo'd key
gets a refusal that does not say which key is wrong,
so the typo cannot be found from the error. The
error must point at the offending key.

## What is named

- The unknown keys in any hook answer whose shape
  Workpull validates exactly: describe and its
  tables, claim-ticket, count and its lanes
  breakdown, list-state, list-done, and get-times.
- Only key names are named, never values.

## Success and failure

- Success is unchanged: a well-shaped answer is
  accepted exactly as before.
- Failure is unchanged apart from the naming: the
  same answers are refused, with the same exit
  code, and a refusal with no unknown key reads
  exactly as before.

## Companion documents

- Design: `design/031-unknown-keys-named.md`
- Implementation: `implementation/012-unknown-keys-named.md`
