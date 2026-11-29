# Workpull

Workpull is a backend-agnostic, pluggable pull system. Pull work,
claim it, finish it, then pull again. The backend defines its own
states and transitions. Workpull never assumes them.

## Current scope

The CLI has twelve commands: `describe`, `claim-ticket`,
`adopt`, `prioritize`, `get-state`, `count`, `can-transition`,
`transition`, `release`, `discard`, `pull`, and `set-lane`.
`describe` returns a backend's states and transitions as
TOML. `pull` sweeps the whole board, moving waiting tickets
into open slots, downstream first. Do not invent commands
beyond these.

## Install

```bash
git clone https://github.com/createdbysk/workpull.git
```

Find a Python 3.12 interpreter, in order `python`, `python3`,
`py -3.12`, and run `<interpreter> scripts/dev.py setup`.

This creates a venv and installs dev dependencies. There is no
supported system install. After setup, use the venv Python.
The entry point is the `workpull` command, installed in the venv.
Plugins and adapters in this repo are examples for a checkout,
not installed package contents.

## Describe, with the mock

```bash
DESCRIBE_HOOK="python adapters/mock_describe.py" \
  workpull describe
```

Output:

```toml
states = ["Backlog", "Done"]

[transitions]
"Backlog" = "Done"

[wip_limits]
Backlog = inf
```

## Describe, with the GitHub issues mock

```bash
DESCRIBE_HOOK="python plugins/github/describe.py" \
  workpull describe
```

Output:

```toml
states = ["Open", "Closed"]

[transitions]
"Open" = "Closed"

[wip_limits]
Open = inf
```

The GitHub mock validates the shape of the describe contract.
GitHub's issue states are schema, not data, so it needs no
network call and no token, and it is not a live backend adapter.

## Add a backend

Write a hook command and set it in the environment, for example
`DESCRIBE_HOOK`. Hook commands are in canonical POSIX form, on
every platform: POSIX quoting, forward slashes for paths.
The hook's stdout must be TOML with
`states`, a non-empty list of unique state names, a `[transitions]`
table mapping each transition state to a later state in that list,
and a `[wip_limits]` table with one entry per non-terminal state:
a positive integer for a finite limit, or `inf` for unlimited.
It may also carry a `swimlanes` list, a `default_lane`, and
a `[lane_limits]` table with one `work` and `wait` limit per
lane; see `design/022-swimlanes.md`.
Terminal states are not listed; they are unlimited by definition.
State names use letters, digits, space, hyphen, or underscore
only. A state with no outgoing transition is terminal.
An empty transitions table means every state is terminal.
Hooks are operator-trusted code: they run with no shell, their
output is parsed and schema-validated, never evaluated, and
printed output must still be treated as untrusted text by the
consumer.

## Develop

```bash
python scripts/dev.py test
python scripts/dev.py lint
python scripts/dev.py type
python scripts/dev.py coverage
```

See `AGENTS.md` for the full workflow.

## License

Apache-2.0. See `LICENSE`.
