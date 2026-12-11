# Design 040 — Single backend config

An operator configures a backend once and every hook
command resolves from that config, instead of exporting
a hook env var per command by hand. The issue title
says sixteen env vars; the live surface is eighteen
commands — describe, adopt, claim-ticket, prioritize,
discard, count, get-state, get-times, list-done,
list-state, system-move, set-lane, finish, continue,
stop, get-lane, get-type, release — because get-type
and release landed after the issue was written. All
eighteen are covered; the count in the title is
stale, not the scope.

## The file

One file, `workpull-hooks.toml`, in the current
directory, with one `[hooks]` table mapping command
names to hook commands:

```toml
[hooks]
describe = "python plugins/github_adapter/describe.py"
adopt = "python plugins/github_adapter/adopt.py"
```

One format only: the `[hooks]` table in that file.
`workpull.toml` is the backend's own config — states,
limits, lanes, routes — and core never reads it, so
a `[hooks]` section there is not supported and would
be a second format to keep in sync. `WORKPULL_HOOKS_CONFIG`
names a different path, for operators who keep the
file elsewhere.

## Resolution

Env var wins over the file, per command: an operator
who already exports `DESCRIBE_HOOK` keeps working
byte-identical, and can move commands to the file one
at a time. A missing default file means env-only,
unchanged — there is no required migration. The file
is read from the current directory at resolution time,
on every resolution, so a malformed file refuses
before any hook runs even when the env var would have
supplied the hook being run, and so an edited file is
picked up by the next command without a restart.

Hook commands keep their existing form: canonical
POSIX, parsed with shlex, run with no shell. The
file changes where a command string comes from, not
what a command string is. The file is operator
configuration, read as data and parsed as TOML like
every other hook answer; it is never executed, and
its values are never interpolated into a command
string.

## Malformed config

A malformed file refuses with exit 2, naming the
offending command, before any hook runs:

- not valid TOML: the refusal names the file.
- a top-level key other than `hooks`: the refusal
  names the key.
- `[hooks]` not a table: the refusal says so.
- a key that is not one of the eighteen commands:
  the refusal names the key.
- a value that is not a string, or is empty or
  whitespace-only: the refusal names the command.

An empty `[hooks]` table is valid and means env-only.
`WORKPULL_HOOKS_CONFIG` naming a file that does not
exist refuses, naming the path: the operator pointed
at it, so silence would hide a typo. A missing
default file is the only missing file that is
silence, because a missing default file is the
operator who never adopted the config.

## What does not change

- The env vars keep their names and their meaning;
  the refusal `<ENV_VAR> is not set` is unchanged
  when neither env nor file supplies the hook.
- Hook failure refusals (design 033) are unchanged:
  they name the env var and the exit code, because
  the env var is still the hook's name in the
  refusal, whether the command string came from
  env or file.
- No command gains a `--hooks-config` flag: the
  override is one env var, and the default path is
  one filename, so there is nothing per-command to
  configure.
