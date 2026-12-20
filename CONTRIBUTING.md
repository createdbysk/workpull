# Contributing

Workpull is developed on the `0.2` line and released
as tags on it — `v0.2.0`, `v0.2.1`, and so on, a
breaking change bumping the minor. Contributions
target `0.2`. Work on a branch, never directly on
main. Main is protected: changes only via pull
request, rebase only, no squash, no merge commits.

## Propose the work first

Open an issue before building. An issue describes
the outcome wanted — what an operator or a client
can do once the work lands, and why — not the
mechanism. Mechanism is settled in discussion on
the issue, after the outcome is agreed. A change
with no issue behind it has no agreed outcome to
review against.

## AI contributions

AI can contribute code. Discussions are human:
issues, pull-request discussion, and review
conversation are written by the person taking part
in them. Where AI writes words that are posted —
a commit message, a document, a release note —
the words are disclosed as
`written by AI on behalf of <name>`, naming the
human contributor
they are written for.

## Set up

Workpull needs Python 3.12. Find an interpreter —
`python`, `python3`, or `py -3.12` — and run:

```bash
<interpreter> scripts/dev.py setup
```

This creates a venv and installs the package with
its dev dependencies. There is no supported system
install; after setup, use the venv Python.

## Make the change

Tests come first. Write a failing test for the
behavior, then the code that passes it; a line
whose removal leaves the suite green is a line the
change does not need. Assertions are exact —
exact output, exact refusal wording, exact rendered
documents — not substring checks that pass on
nearly-right behavior. Cases that share a when and
a then and differ only in their given are one
parametrized test, each case named. Coverage of
the `workpull` package is 100%, and stays there.

A feature lands with its documents in the same
change, following the house pattern: a design
document in `design/`, a requirement in
`requirements/`, and an implementation note in
`implementation/`, each numbered next in its
series. The user-facing skill,
`.agents/skills/workpull/SKILL.md`, walks through
any new operator-visible behavior end to end, and
the README describes it where an operator reads
about that area. Prose states the current state:
no dates, no diary, no roadmap.

Before a pull request, all four gates pass:

```bash
python scripts/dev.py test
python scripts/dev.py coverage
python scripts/dev.py lint
python scripts/dev.py type
```

`test` runs the suite, `coverage` fails under
100% on the `workpull` package, the GitHub adapter,
and the dev tasks, `lint` runs
pymarkdown on the documents and Ruff and Black on
the Python, and `type` runs pyrefly.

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
