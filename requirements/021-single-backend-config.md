# Requirement 021 — Single backend config

## Requirement

An operator configures a backend once and every hook
command resolves from that config, instead of
exporting a hook env var per command by hand.

## Why

Eighteen hook env vars is eighteen chances to
misspell, forget, or export in the wrong shell, and
eighteen lines in every wrapper script and every
operator's setup notes. One file in the working
directory carries the whole backend wiring, and a
wrapper script shrinks to a working directory and a
command.

## What changes

- `workpull-hooks.toml` in the current directory,
  with a `[hooks]` table mapping the eighteen
  command names to hook commands. `WORKPULL_HOOKS_CONFIG`
  names a different path.
- Env vars still win over the file, per command, so
  existing operators keep working byte-identical;
  a missing default file means env-only.
- A malformed file refuses before any hook runs,
  naming the offending command.
- The GitHub adapter ships a hook-command template
  in its README, so an operator copies one block
  instead of eighteen env vars.

## Non-goals

- No `[hooks]` section in `workpull.toml`: that file
  is the backend's config, and core never reads it.
- No per-command flag, no second format, no
  migration of existing env-var setups.
