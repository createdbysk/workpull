# Implementation 017 — Release notes

## Files

- `CHANGELOG.md` (new, repo root): Unreleased section
  grouped Breaking / Action required, Added, Changed,
  Fixed. Backfilled from the design documents:
  claim token by file (design 030) and declaration
  validation tightening (design 035) under Breaking;
  dedicated lane capacity and slack (design 027),
  enter/exit times (design 029), board age in column
  (design 034), board column collapse (design 032),
  and the `[features]` toggle table (design 035)
  under Added; unknown keys named (design 031) under
  Changed; the de-escalation refusal (design 025)
  under Fixed.
- `scripts/dev.py`: `CHANGELOG.md` added to
  `LINT_FILES`, so markdown lint covers it.
- `CONTRIBUTING.md` and `README.md` (Develop section):
  the standing rule — every landing adds its
  Unreleased entry in the same change, stating the
  operator action or explicitly none.
- `.agents/skills/workpull/SKILL.md`: the same rule as
  a Rules bullet, so an agent landing a change meets
  it in the skill it already follows.

## Notes

- No code behavior changes. The only executable edit
  is the lint file list.
- Ticket references in entries pair the number with
  its plain-English descriptor, as everywhere else an
  operator reads.
