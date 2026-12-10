# Requirement 011 — Claim token by file

## Requirement

Claim tokens travel by file, never by stdout or argv. A claim
token is a bearer credential while its claim lives: whoever
holds it can finish, stop, continue, discard, or re-lane the
claimed ticket. It must not appear in stdout, argv, logs, or
transcripts.

## What changes

- `claim-ticket` writes the claim — ticket and token — to a
  file the caller names, and prints only the ticket id.
- The commands that present a token (`finish`, `stop`,
  `continue`, `discard`, `set-lane`) read it from a file, or
  from stdin, never from a command-line argument.
- A claim file Workpull creates is readable only by its owner
  (mode 600 where the platform has file modes).
- The hook side is unchanged: core passes the token to hooks
  through the `WORKPULL_TOKEN` environment variable, which is
  core-to-hook and not user-visible.

## Success and failure

- Success: the token exists only in the claim file, in stdin
  when the caller pipes it, and in the hook environment.
- Failure: no claim is made or presented with a token that
  leaked on the way. In particular, `claim-ticket` offers no
  stdout escape hatch for the claim file.

## Companion documents

- Design: `design/030-claim-token-by-file.md`
- Implementation: `implementation/011-claim-token-by-file.md`
