# Implementation 030 — Pull asks what B depends on that is behind B

`HOOK_COMMANDS` in `workpull/cli.py` gains
`depends-on-behind`, resolved from
`DEPENDS_ON_BEHIND_HOOK` or the hooks config like
every hook. `_depends_on_behind` asks once per
ticket core would move, after capacity, lane, and
slice gates pass, in all three pull paths: plain,
expedite at the limit, and swimlane.
`validate_depends_on_behind` pins the exact answer
shape, `behind` alone, a list of non-empty
strings, and names unknown keys. A non-empty
answer records the ticket in a refused set the
pull walk carries, echoes the refusal once, and
the candidate loop continues. Finish runs the same
walk, so auto-pull asks and surfaces refusals the
same way.

The GitHub adapter gains no script. Its README
states the hook stays backend-owned until the
adapter holds depends-on data.

Tests: `tests/test_depends_on_behind.py` pins both
scenarios, refusal with pull continuing, multiple
blockers, absent-hook silence, hook failure shape,
malformed answers, the hooks-config name, and
finish auto-pull. `tests/test_hooks_config.py`
counts twenty-two hook commands.
