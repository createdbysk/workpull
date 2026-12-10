# Design 036 — Release notes

`CHANGELOG.md` at the repo root is the operator's
record of what a pull changes. An operator pulling a
new version reads it instead of commit history: what
breaks, what is new, and what action their config or
tooling needs.

## The file

- One `Unreleased` section at the top holds every
  entry not yet cut into a release. There are no
  version numbers yet, and none are invented here;
  when versioning exists, a release renames Unreleased
  and opens a fresh one above it.
- Entries group by operator impact, in this order:
  Breaking / Action required, Added, Changed, Fixed.
  A group with no entries is omitted.
- Each entry states the outcome in plain English
  first, then the ticket reference, then the exact
  operator action — or explicitly that none is
  needed. An entry that leaves the reader guessing
  whether their board must change has failed.
- Entries describe operator-visible behavior only:
  commands, config, hooks, refusals, rendered output.
  Internal refactors with no operator surface get no
  entry.

## The standing rule

- Every landing adds its Unreleased entry in the same
  change that makes it true. Release notes written
  later, from memory or commit history, miss the
  breaking edge the author knew at landing time.
- A landing with no operator surface needs no entry;
  that judgment is the author's, checked in review
  like any other.
- The rule is stated where contributors land work:
  `CONTRIBUTING.md`, the README's Develop section, and
  the user-facing skill, so an agent landing a change
  meets it before the push, not after.

## Backfill

- Unreleased opens backfilled with the mainline
  landings an existing operator may not have pulled
  yet: claim token by file, declaration validation
  tightening, dedicated lane capacity and slack,
  enter/exit times, board age in column, board column
  collapse, the `[features]` toggle table, unknown
  keys named, and the de-escalation refusal. Each
  entry is verified against its design document, not
  reconstructed from memory.
- Older landings every operator already runs — the
  three-substate model, swimlanes, expedite, routing,
  the board view itself — get no entry. The changelog
  starts where an operator's next pull starts, not at
  the beginning of the project.

## Lint

- `CHANGELOG.md` joins the markdown lint set in
  `scripts/dev.py`, so the file an operator reads
  first is held to the same standard as the rest of
  the docs.
