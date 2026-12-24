# Design 048 — Adopt ranks the ticket at once

A ticket can travel the board unranked and strand at
a later stage (issue 68). The GitHub adapter assigns
a priority key at adopt. The core contract never
required a rank, so a backend adopt hook can leave a
ticket with no place in line. Core now closes the
gap for every backend.

## The model

- Adopt runs the adopt hook, then core calls the
  prioritize hook with `WORKPULL_AFTER` set to
  `WORKPULL_BOTTOM`. The ticket ranks below every
  ticket already in line.
- `WORKPULL_BOTTOM` joins `WORKPULL_TOP` as a
  sentinel a product owner can also name in
  `prioritize` by hand.
- A board with no prioritize hook refuses adopt
  before any mutation, naming `PRIORITIZE_HOOK`.
  No ticket lands half-adopted for want of a rank.
- A prioritize hook failure after the adopt hook
  surfaces with the hook name, its exit code, and
  its stderr. The ticket stands adopted; the
  product owner ranks it with `prioritize` once
  the backend recovers.
- The GitHub adapter computes a key below every
  open ticket and distinct from every closed
  ticket key, so a closed ticket adopted into the
  terminal state holds a rank no other ticket
  holds.
- Priority stays backend-owned. Core never sees a
  rank value; it only orders the two hook calls.

## Choices

- Core calls prioritize instead of a new adopt-hook
  answer shape. Every backend with a prioritize
  hook gains the guarantee with no new hook.
- Rank lands below the line, never above it. A new
  ticket takes its turn; `prioritize` moves it up
  at the product owner's word.
