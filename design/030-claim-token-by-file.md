# Design 030 — Claim token by file

Supersedes in part `design/005-claim.md` and
`design/015-claim-token.md`: the claim TOML no longer prints
to stdout, and the token is no longer a CLI argument. The
claim itself — a backend-issued bearer token, presented
unchanged to hooks through `WORKPULL_TOKEN` — is unchanged.

## Claim ticket

- `claim-ticket <state> <claim-file>`. The claim file
  argument is required. There is no `-` stdout escape hatch:
  stdout is the leak being closed, so `-` is refused.
- The claim file must not exist yet. It is created with
  `O_CREAT | O_EXCL` at mode 600 before the hook runs, so a
  live claim file is never truncated or overwritten, and the
  token lands in an owner-only file the moment it exists.
  Plain `click.File("w")` does none of that — it truncates,
  creates at the umask default, and treats `-` as stdout —
  so the argument type is a custom Click parameter type
  that opens the file this way. Each claim takes a fresh path; the
  caller deletes the file when the claim ends.
- On success the hook's claim TOML is written to the claim
  file with surrounding whitespace stripped and exactly one
  trailing newline, and stdout carries only the ticket id.
- On any failure before the claim is written — missing hook,
  failing hook, invalid hook output — the created file is
  removed, so the same path can be retried. An existing file
  or an uncreatable path refuses before the hook runs, so no
  claim is made that the caller cannot hold.
- If writing or closing the claim file fails after the
  backend claimed the ticket, the error names the ticket
  and the failure. The token is not printed as a fallback: printing
  it would put a live credential in the transcript the
  failure is reported in.

## Presenting the token

- `finish`, `stop`, `continue`, and `discard` take
  `<ticket> <token-file>`; `set-lane` takes
  `<ticket> <lane> <token-file>`. The token file argument is
  a Click `File`, so `-` reads stdin.
- The file holds either the claim TOML `claim-ticket` wrote
  — ticket and token, and the ticket must match the command's
  ticket, so the wrong claim file refuses before any hook
  runs — or the raw token alone, for a caller that keeps
  tokens its own way. Surrounding whitespace is stripped; the
  token itself is presented unchanged.
- An empty token file, a claim file for another ticket, a
  malformed claim file (a `ticket` or `token` key without
  exactly the claim shape, including syntactically malformed
  claim-shaped content and a `claim` table), and non-UTF-8
  content all refuse with exit 2 before any hook runs.
- Core still passes the token to the executing hook only
  through `WORKPULL_TOKEN`. That channel is core-to-hook,
  never user-visible, and is unchanged.

## What it does not do

- Workpull still does not store claims, issue tokens, or
  validate tokens against the backend. The ticket match on a
  claim file is a file-shape check, not token validation: the
  backend still decides what makes a token good.
- It does not police the token file's permissions on the way
  in, or what the caller pipes through stdin. It closes the
  channels Workpull itself controls: stdout and argv.
