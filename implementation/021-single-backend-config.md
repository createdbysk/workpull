# Implementation 021 — Single backend config

## Files

- `workpull/cli.py`: `HOOK_COMMANDS` (eighteen
  command names to env vars), `HOOKS_CONFIG_FILENAME`
  (`workpull-hooks.toml`), `_load_hooks_config`, and
  `_hook_command`. `_load_hooks_config` reads the
  override path or the default file, returns `{}` for
  a missing default file, and refuses exit 2 with
  `invalid hooks config: ...` for a missing override
  path, an unreadable file, invalid TOML, an unknown
  top-level key, a non-table `[hooks]`, an unknown
  command key, a non-string value, or an empty value.
  `_hook_command` loads (and so validates) the config
  on every resolution, then returns the env var when
  set, else the config entry, else `None`. Every
  hook lookup site — all twenty-five, including the
  `DESCRIBE_HOOK` presence checks in `count` and
  `get_times`, and the direct `os.environ` subscript
  in `_fetch_pull_candidates`, which now refuses
  `LIST_DONE_HOOK is not set` instead of raising —
  resolves through `_hook_command`. The module
  docstring now says hook commands come from env or
  `workpull-hooks.toml`.
- `tests/test_hooks_config.py` (new): 53 cases —
  describe and count through the config file, env
  wins, missing file means env-only, malformed TOML
  and each malformed shape refusing before any hook
  runs, the override path honored and a missing one
  refusing, an empty `[hooks]` table, every command
  resolving from the file, env winning for every
  command, and the eighteen-command surface pinned.
- `plugins/github_adapter/README.md`: the hook list
  is now a `workpull-hooks.toml` template, with the
  env-var list kept as the per-command override.
- `README.md`: the Add-a-backend section leads with
  the config file and keeps the env vars as overrides.
- `.agents/skills/workpull/SKILL.md`: a Rules bullet
  and a workflow step for the config file.
- `CHANGELOG.md`: Unreleased/Added entry, action
  none unless adopting.

## Gates

- pytest 1008 passed (955 baseline + 53).
- Coverage 100% on the `workpull` package.
- Lint clean, pyrefly 0 errors.
