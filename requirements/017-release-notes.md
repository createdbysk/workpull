# Requirement 017 — Release notes

## Requirement

An operator pulling a new version can read what
changed, what breaks, and what action their config or
tooling needs, without reading commit history. The
notes stay current because every landing writes its
own entry.

## Why

Workpull is deployed by pulling a branch, and landings
now include breaking CLI changes and config-validation
tightening. An operator who pulls blind learns about a
break from a refused command. The author of a change
knows its operator impact at landing time; nobody
reconstructs it as reliably later.

## What changes

- `CHANGELOG.md` exists at the repo root with one
  Unreleased section, entries grouped by operator
  impact: Breaking / Action required, Added, Changed,
  Fixed. No version numbers are invented.
- Unreleased is backfilled with the mainline landings
  an existing operator may not have pulled yet, each
  verified against its design document.
- The standing rule — every landing adds its
  Unreleased entry in the same change, stating the
  operator action or explicitly none — is documented
  where contributors land work.

## Success and failure

- Success: before pulling, an operator reads
  Unreleased and knows every action the pull needs;
  after pulling, no refusal is a surprise the notes
  did not name.
- Failure: a landing changes operator-visible
  behavior with no entry, and the next operator meets
  the change as a break instead of a note.

## Companion documents

- Design: `design/036-release-notes.md`
- Implementation:
  `implementation/017-release-notes.md`
