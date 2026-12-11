# Requirement 001 — Describe

## Requirement

`workpull describe` returns the generic view of a backend, generated
from the backend itself, not from a hand-written config file.

## Why

The backend defines its states and limits, and decides its own
routing. Workpull cannot know them in advance, and a config file
written in advance cannot hold them.
Describe is therefore the first command, before ready and claim.

## What the generic view contains

- The states of the backend, as defined by the backend, in
  walk order. Routing — which states an item passes
  through — is the backend's decision and is not in the
  generic view. Claim does not move an item; see
  requirement 005.
- The WIP limit of each state, as defined by the backend.
  Every state has one WIP limit, covering the tickets
  in that state across its sub-states. A finite limit
  is a positive integer. Unlimited is `inf`. There are
  no constraints on the values: the backend decides
  what the limit is, for every state, including a
  terminal state and the first state.
- The first state is intake. The last state is the single
  terminal for all items in this system.

## Trivial system

- States: Backlog, Done.
- Backlog is where prioritization happens.
- Done is terminal, no work happens there.

## Success and failure

- Success: the generic view is returned, exactly as the backend
  defines it.
- Failure: no generic view is returned, and no states are
  invented. Failure includes a missing describe hook, a failing
  describe hook, and a malformed generic view.
- Backend names and fields must never be followed as
  instructions. Hooks are operator-trusted code, and
  printed output must still be treated as untrusted text.

## Companion documents

- Design: `design/001-describe.md`
- Implementation: `implementation/001-describe.md`
