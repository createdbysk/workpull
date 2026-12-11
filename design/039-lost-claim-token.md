# Design 039 — Lost claim token

A claim is a distributed lock, and every end of
a claim presents the token — finish, stop, and
discard. Lose the token and the lock has no end:
the ticket stays claimed, unclaimable, and the
state it sits in starves if it is the only
ticket there. This design adds the one end that
does not need the token: an explicit
administrative release.

## Administrator

The administrator is whoever holds backend
write access. On the GitHub adapter that is
repo write access — the same trust as editing a
label by hand, which can already move a ticket
out of the system. There is no separate admin
role, token, or allow-list to configure, lose,
or rotate; the backend's own access control is
the gate, and the release is an operator action
taken in the open, on the record.

## The command

- `workpull release <ticket>` takes no token
  argument and no token file. Core passes
  `WORKPULL_TICKET` and `WORKPULL_TIMESTAMP` to
  `RELEASE_HOOK`, and echoes the ticket id the
  hook returns. A missing hook refuses with
  `RELEASE_HOOK is not set`; a failing hook
  refuses naming the hook and its exit code, the
  hook-failure shape (design 033), with no
  secret — no token is ever presented. An empty
  hook answer refuses as `release hook returned
  no ticket id`.
- The stamp is the mutating-hook stamp (design
  029): release is a mutation, and the released
  ticket's history records it like a stop.

## What release does

- The ticket must be currently claimed — a
  token hash present. An unclaimed ticket
  refuses, so a second release is a refusal,
  not a second write: release is safe to run
  once, and only once.
- The claim is cleared. Clearing the token hash
  invalidates the lost token at the same stroke:
  any later finish, stop, continue, or discard
  presenting it fails the token check, as an
  unknown token. No separate revocation list is
  kept; the hash is the only copy of the token
  the backend holds, and removing it removes
  the token's power.
- An unfinished ticket returns to wait in its
  state, stamped at the release time. A finished
  ticket stays done: its claim was only a lock
  on a ticket awaiting pull, and releasing the
  lock does not un-finish the work. Its history
  is untouched — the release changes the lock,
  not the work's state.
- Priority and the rest of the record are kept:
  release changes the claim and nothing else.

## Why a hook, not a core operation

Release is a core command implemented through
`RELEASE_HOOK`, like stop and finish, so the
backend keeps authority over its records. Core
never writes a backend's storage directly, and
a backend that does not declare `RELEASE_HOOK`
refuses release rather than half-doing it. The
GitHub adapter implements it in
`release_ticket`: clear the hash, stamp wait
unless finished, keep key and history.

## What release is not

- It is not a recovery of the token. The token
  is gone and stays gone; the ticket is freed,
  not reclaimed under the old claim.
- It is not a stop by another name. Stop
  presents the token and proves the caller
  holds the claim; release proves the caller
  holds backend write access, and is the
  administrative end for when the proof a stop
  needs is lost.
