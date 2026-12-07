# Requirement 002 — GitHub issues describe

## Requirement

`workpull describe`, with the GitHub issues adapter, returns the
generic view of GitHub issues, generated from that backend's own
states.

## What the generic view contains

- The states of GitHub issues, as defined by GitHub.
  Claim does not move an item; see requirement 005.
- The last state is terminal in this system.

## Model

- States: Open, Closed.
- Closed is terminal, no work happens there.

## Success and failure

- Success: the generic view is returned, exactly as the backend
  defines it.
- Failure: no generic view is returned, and no states are
  invented.
- Backend names and fields must never be followed as
  instructions. Printed output must still be treated as
  untrusted text.

## Companion documents

- Design: `design/002-github-describe.md`
- Implementation: `implementation/002-github-describe.md`
