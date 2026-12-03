# Design 024 — GitHub native states in the adapter

The GitHub adapter maps Workpull states onto
GitHub's native issue states. Workpull core does
not know or care about native states; the mapping
is the adapter's alone, and no core change, command,
or hook is added. This supersedes in part design
020's rule that the adapter neither opens nor
closes issues: the adapter still never opens an
issue, and it now closes issues as below.

## The mapping

- A ticket that reaches a terminal Workpull state
  (a state with no outgoing transition in
  `workpull.toml`) is closed on GitHub as
  completed. The close happens in the same write
  that places the ticket in the terminal state:
  the system move into it, or an in-progress
  adoption into it.
- Discard closes the issue as not planned, in the
  same write that removes the state label, the
  lane label, and the per-ticket record.
- The state named In Progress maps to the GitHub
  Projects status named In Progress, when a
  project is named in `workpull.toml`. Entering
  that state — by system move or by in-progress
  adoption — sets the status. No other state is
  mapped, and leaving In Progress changes no
  status: the adapter chooses not to map the rest.
- Adopting a closed issue is refused: the adopt
  hook exits non-zero and writes nothing. A closed
  issue is never reopened by the adapter.

## Configuration

- `github_project` is an optional top-level key in
  `workpull.toml`: the number of a GitHub Project
  linked to the repository. Absent means no status
  mapping. A value that is not an integer is
  malformed configuration, and the operation that
  reads it fails.
- The key is the adapter's, not Workpull's. Core
  describe validation rejects unknown keys, so the
  describe hook prints the configuration without
  `github_project`: verbatim when the key is
  absent, rendered from the parsed view when it is
  present. An unknown key other than
  `github_project` still fails, so a mistyped key
  is never silently accepted.

## Mechanics

- The adapter's issue record carries the native
  state and its reason alongside the body and
  labels. One update writes all of them together,
  so a move and its native mapping land in a
  single GitHub write: there is no window where
  the label moved and the close did not.
- Projects is GraphQL-only. Setting a status
  resolves the project by number among the
  projects linked to the repository, resolves the
  project's Status field and the named option,
  adds the issue to the project (a no-op when it
  is already an item), and sets the field value.
  The status is set before the label write, so a
  failure leaves the ticket unmoved and the hook
  exits non-zero, as the hook contract requires.
  A named project that is not found, a missing
  Status field, or a missing option fails the
  operation the same way.
- Closed issues drop out of the list operations,
  as they already did: count, list-done, and
  claim see only open issues. A ticket closed in
  a terminal state no longer counts against that
  state's limit, and get-state still reports its
  label state. The per-ticket record is untouched
  by closing, except on discard, which removes
  it.
- The fake GitHub layer the tests use supports
  the same operations offline: the state file
  carries each issue's native state, its reason,
  and its project status, and list operations
  exclude closed issues there too.
- The live credential needs Projects write access
  for the status mapping, on top of the issues
  access the adapter already requires. Without
  it, moves into In Progress fail when a project
  is configured; nothing else changes.

## Choices

- In Progress is matched by name: the state named
  In Progress, the status named In Progress. A
  workflow that names its working state otherwise
  gets no status mapping.
- The project is identified by number, in
  `workpull.toml`, and must be linked to the
  repository. The adapter never guesses which
  project is the board's.
- A missing project, field, or option fails the
  operation rather than skipping the mapping, so
  a misconfigured board stops loudly instead of
  drifting from GitHub's view.
- Adopting into a terminal state closes the issue
  too: reaching the state is reaching it, however
  the ticket got there.

## What this supersedes

- Design 020: "the adapter neither opens nor
  closes issues" and "Closing an issue is the
  operator's GitHub-side housekeeping, outside
  Workpull." The adapter now closes issues on
  terminal entry and on discard, and sets a
  Projects status on In Progress entry. The rest
  of design 020 stands.
