# Requirement 026 — Lane policies

## Requirement

Every lane can carry its own policies, in addition
to column policies: the criteria a ticket must meet
to enter the lane, to stay in it, and to leave it.
This step adds only a place to track them.
Workpull's job is to let the backend declare
policies per lane and to read them back. Workpull
does not specify any policy content, does not tag
criteria, and does not enforce policies on adopt or
set-lane — those evolve based on use.

## Why

Lane policies live today in a team's head or in a
document away from the board, so the rule a lane
runs by — what qualifies for expedite, how the
standard lane orders its queue — is not visible
where the work is. Putting the policies on the
board, beside the lane they govern, makes them
readable at the moment a ticket is adopted or moved
between lanes — before anything is built to enforce
them, which needs judgment no mechanical check can
supply.

## What changes

- Describe carries an optional `lane_policies`
  table, declaration-gated: undeclared means
  current behavior byte-identical.
- A partial or inconsistent declaration — lane
  policies beside no swimlanes, naming an
  undeclared lane, a value that is not a list, an
  empty list, a non-string or empty policy, or an
  empty table — refuses at config/describe read
  time.
- The HTML board shows each lane's policies in its
  lane header cell; the board data model carries
  them on the lane entries.
- The GitHub adapter accepts a `lane_policies`
  table in `workpull.toml` and passes it through
  describe.

## Success and failure

- Success: an operator declares a lane's policies
  in config and reads them back on the board beside
  that lane, and a board declaring none renders
  exactly as before.
- Failure: policies are silently dropped, a
  malformed declaration is silently ignored, or a
  policy's text is rendered as markup instead of
  escaped text.

## Companion documents

- Design: `design/045-lane-policies.md`
- Implementation: `implementation/026-lane-policies.md`
