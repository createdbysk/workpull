# Implementation 024 — Tagged releases

## Files

- `CHANGELOG.md`: the standing Unreleased content
  becomes the `[0.2.0]` section, wording intact, with
  a fresh empty Unreleased above it; the tagged
  releases entry sits inside `[0.2.0]`, so the first
  tagged release announces tags. The intro now states the version
  contract: cutting a release moves Unreleased under
  the version heading, each version is tagged
  `v<version>`, and its section is the release notes.
- `scripts/dev.py`: `release-notes <version>`
  subcommand prints one version's changelog block
  exactly as written — bare or `v`-prefixed version,
  or `unreleased` to preview the next cut — and
  refuses, exit 1 with the reason named, a malformed
  version, a missing or duplicated Unreleased
  section, Unreleased not first, a version with no
  section, a duplicated version section, an empty
  version section, or a `--changelog` file that does
  not exist. An empty Unreleased is allowed: it is
  the state right after a cut. `--changelog` names a different
  file; the default is the repo `CHANGELOG.md`.
  Stdlib only, like the rest of the script.
- `tests/test_release_notes.py` (new): exact-output
  tests for extraction and every refusal, stdout and
  stderr pinned separately, plus the repo changelog
  itself serving `[0.2.0]` — that one test asserts
  substrings only, since the repo changelog grows
  with every landing.
- `.pymarkdown.json`: MD024 set to siblings-only, so
  the operator-impact group headings — Added, Changed,
  Fixed — may repeat under each version section while
  duplicates among siblings still refuse.
- `CONTRIBUTING.md`: the release procedure end to
  end — version decision, changelog cut, notes
  extraction, tag and GitHub release creation in the
  web interface (the connector cannot push tags),
  telling the adopter, and the pointer branch
  retiring once the adopter pulls tags.
- `README.md`: Install now pulls a named tag and
  points at the changelog sections and GitHub
  releases for notes; Develop points at the release
  procedure.
- `.agents/skills/workpull/SKILL.md`: a Rules bullet
  on obtaining and identifying a version — fetch
  tags, check out the tag, read the sections between
  versions before updating.

## Notes

- No CLI behavior changes; the only code is the
  developer-script subcommand and its tests.
- The `v0.2.0` tag and its GitHub release are created
  in the web interface after this change lands,
  targeting the commit that lands the changelog cut
  specifically — its SHA entered as the target, never
  the current `0.2` head — with notes from
  `python scripts/dev.py release-notes 0.2.0`.
- Ticket references pair the number with its
  plain-English descriptor, as everywhere else an
  operator reads.
