# Design 043 — Tagged releases

Workpull ships as tagged releases, so a client pulls a
named version instead of a moving branch and reads that
version's notes as one block instead of diffing a
rolling list. This extends design 036: the changelog
gains versions, and each version gains a tag.

## Versions

- Tags sit on the `0.2` line: `v0.2.0`, `v0.2.1`, and
  so on. The first tag is `v0.2.0`; earlier history is
  not backfilled with versions nobody pulled by name.
- A release containing a breaking change bumps the
  minor — `v0.3.0`. What counts as breaking is already
  decided at landing time: an entry under Breaking /
  Action required in the section being cut.
- Cadence is per landing batch worth announcing, not
  per commit: a release is cut when an operator would
  otherwise be told to pull now.

## The changelog

- `CHANGELOG.md` keeps one Unreleased section first.
  Cutting a release renames Unreleased to the version
  heading — `## [0.2.1]` — and opens a fresh empty
  Unreleased above it. Entries keep the grouping and
  shape design 036 set: operator impact groups,
  outcome first, ticket reference, exact operator
  action or explicitly none.
- A version section is the release record: immutable
  once tagged, except to correct an error in the notes
  themselves. New entries land in Unreleased, never in
  a released section.
- An operator updating reads every section between the
  version they run and the version they pull. That
  reading replaces diffing Unreleased against what
  they remember pulling.

## The release

- Each tag has a GitHub release carrying that
  version's changelog block as its notes, so the tag,
  the notes, and the code are one artifact a client
  can point at.
- The notes block is extracted, not retyped:
  `python scripts/dev.py release-notes <version>`
  prints the version's section exactly as written and
  refuses a changelog whose shape a release cannot
  depend on — no Unreleased section, Unreleased not
  first, a duplicated or empty section for the
  version being released, or a version with no
  section.
- Tag and GitHub release creation runs in the GitHub
  web interface, because the GitHub connector cannot
  push tags. Everything before that step — the
  changelog cut, the notes extraction — is in the
  repo, so the manual step stays small and repeatable.
  The procedure lives in `CONTRIBUTING.md`.

## The adopter pointer

- The adopter pointer branch exists so one operator is
  not disrupted while the mainline moves. Once that
  operator pulls tags, the pointer has no job and
  retires. Until then it is pushed with each `0.2`
  landing as before; a release does not change that.
