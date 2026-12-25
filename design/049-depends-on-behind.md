# Design 049 — Pull asks what B depends on that is behind B

Ticket B depends on ticket A. B stands ahead of A.
A worker pulls B, B cannot finish, and B holds a
slot A needs (issue 69). The fix asks one question
at pull time and stores nothing.

## The model

- Workpull establishes nothing. Core holds no
  depends-on data, offers no command to name what
  a ticket depends on, and judges no position.
- Core asks the backend one question per ticket it
  would pull: what does this ticket depend on that
  is behind it? The hook is
  `DEPENDS_ON_BEHIND_HOOK`, or `depends-on-behind`
  in the hooks config. Context is
  `WORKPULL_TICKET` and `WORKPULL_TO_STATE`.
- The backend answers `behind = [...]` in TOML.
  Each name is what the ticket depends on that is
  behind it. An empty list moves the ticket. A
  name refuses that ticket, names each blocker on
  stderr, and pull continues with other tickets.
- Not behind includes same place and off the
  board. The backend judges position and holds
  what each ticket depends on.
- An absent hook asks nothing. Pull and finish
  auto-pull run exactly as before. The hook is
  the declaration and the gate.
- Finish auto-pull asks the same question. A
  refusal surfaces on stderr and finish still
  succeeds: the finished ticket stands done, and
  the refused ticket stays where it stands.
- A hook failure refuses in the standard shape:
  hook name, exit code, stderr. A malformed
  answer refuses with exit 2 and names unknown
  keys.

## Choices

- One question, backend-owned answer. Core never
  learns what a ticket depends on in full, only
  what stands behind it at pull time.
- Refuse that ticket and continue. One blocked
  ticket does not jam slots other tickets can
  fill. Each refusal surfaces once per pull walk.
- The GitHub adapter ships no script for this
  hook. It holds no depends-on data today, and a
  script that always answers an empty list would
  claim a check it never made. A board on the
  adapter wires its own hook when it holds
  depends-on data.
