# Requirement 020 — Lost claim token

## Requirement

A lost claim token does not permanently lock a
ticket. An operator who loses the token — the
claim file deleted, or a session restarted
without it — can release the ticket by an
explicit administrative action, and the lost
token can never act again.

## Why

A claim is a distributed lock whose lifetime is
the in-work interval, and it ends on finish,
stop, or discard — all of which present the
token. When the token is gone, none of those
ends can run, and the ticket sits claimed
forever: no new claim can take it, and the
state it sits in cannot be claimed at all if it
is the only ticket there. The lock needs an
administrative end that does not need the token
it exists to replace.

## What changes

- `workpull release <ticket>` ends a claim
  without a token argument. It refuses unless
  the ticket is currently claimed, clears the
  claim, and returns the ticket to wait in its
  state.
- The release is a core command through a new
  hook, `RELEASE_HOOK`, so backends keep
  authority over their records; a backend that
  does not declare it refuses release.
- The released ticket's history records the
  release, stamped like a stop.
- Clearing the claim invalidates the lost
  token: any later finish, stop, continue, or
  discard presenting it refuses as an unknown
  token.
- The administrator is whoever holds backend
  write access — the same trust as editing a
  label by hand. There is no separate admin
  role, token, or allow-list.

## Success and failure

- Success: a ticket whose token is lost is
  released once, claimable again, its history
  shows the release, and the old token refuses
  everywhere.
- Failure: a release writes when the ticket is
  unclaimed, a released ticket stays locked, a
  lost token still acts, or release needs the
  token it is meant to replace.

## Companion documents

- Design: `design/039-lost-claim-token.md`
- Implementation: `implementation/020-lost-claim-token.md`
