# Contributing

Work on a branch, never directly on main. Main is protected:
changes only via pull request, rebase only, no squash, no merge
commits.

Before a pull request:

```bash
python scripts/dev.py test
python scripts/dev.py coverage
python scripts/dev.py lint
python scripts/dev.py type
```

A pull request also needs an independent review, by a reviewer
with no prior context for the work, before merge. That review
is a gate, not a courtesy check.

Every landing that changes operator-visible behavior —
commands, config, hooks, refusals, rendered output — adds
its entry to the Unreleased section of `CHANGELOG.md` in
the same change, grouped by operator impact and stating
the exact operator action, or explicitly that none is
needed. Release notes are written at landing time, not
reconstructed later.

## Cutting a release

Releases are tags on the `0.2` line: `v0.2.0`, `v0.2.1`,
and so on. A release containing a breaking change bumps
the minor instead — `v0.3.0` — and the branch question is
revisited then. Cut a release per landing batch worth
announcing, not per commit: roughly when you would
otherwise tell an operator to pull now.

1. Decide the version: patch bump, or minor if anything
   in Unreleased sits under Breaking / Action required.
2. In `CHANGELOG.md`, rename the Unreleased heading to
   the version — `## [0.2.1]` — and open a fresh empty
   `## Unreleased` above it. Land that change on `0.2`
   like any other, review included. Note the SHA of
   the commit that lands the cut: that commit, and
   only that commit, is what the tag targets in
   step 4.
3. Print the version's notes and check them:
   `python scripts/dev.py release-notes 0.2.1`. The
   command refuses a changelog whose shape a release
   cannot depend on: no Unreleased section, Unreleased
   not first, or a duplicated or empty section for the
   version being released.
4. Create the tag and the GitHub release. The GitHub
   connector cannot push tags, so this step runs in the
   GitHub web interface: Releases, then Draft a new
   release, tag `v0.2.1` targeting the changelog-cut
   commit from step 2 — enter its SHA as the target,
   never the current `0.2` head. A landing between
   the cut and this step belongs to the next version;
   targeting the head would smuggle unreleased code
   into this one. Title `v0.2.1`, notes pasted from
   step 3. Publish.
5. Tell the adopter the version is out. The adopter
   pointer branch (`42-dedicated-lane-capacity`) is
   pushed with each `0.2` landing only until the
   adopter is pulling tags; once they are, the pointer
   retires.

See `AGENTS.md` for the full workflow.
