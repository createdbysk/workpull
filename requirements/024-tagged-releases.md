# Requirement 024 — Tagged releases

## Requirement

A client can pull a named Workpull version and read
that version's release notes as one block. Nobody has
to track a moving branch or reconstruct what changed
since their last pull.

## Why

Deployment by pulling a branch made every operator
diff a rolling Unreleased list against memory. An
operator a week behind reads entries they may already
run beside entries they have never seen, with no line
between them. A named version draws that line: what
you run, what you would pull, and the notes for
exactly the distance between them.

## What changes

- Versions are tags on the `0.2` line — `v0.2.0`,
  `v0.2.1`, and so on — with a breaking change
  bumping the minor. The first tag is `v0.2.0`, with
  no backfill.
- `CHANGELOG.md` sections become versions: cutting a
  release moves Unreleased under the version heading
  and opens a fresh Unreleased. The standing rule
  from requirement 017 is unchanged — every landing
  writes its own entry.
- Each tag has a GitHub release whose notes are that
  version's changelog block, extracted by
  `python scripts/dev.py release-notes <version>`
  rather than retyped.
- The release procedure — version decision, changelog
  cut, notes extraction, tag and GitHub release
  creation in the web interface, telling the adopter —
  is documented in `CONTRIBUTING.md`. The adopter
  pointer branch retires once the adopter pulls tags.

## Success and failure

- Success: an operator names the version they run,
  pulls a newer tag, and reads exactly the sections
  between them, taking every stated action before the
  new code meets their board.
- Failure: a release ships whose notes do not match
  its changelog section, or an operator still has to
  ask what changed since their last pull because no
  version line was drawn.

## Companion documents

- Design: `design/043-tagged-releases.md`
- Implementation:
  `implementation/024-tagged-releases.md`
