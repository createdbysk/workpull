# Design 031 — Unknown keys are named

Every exact-shape validation of a hook answer
already knows the set of keys it allows. The
refusal appends the keys outside that set, sorted,
so the operator sees the typo instead of guessing
which key the shape rejected.

## The naming

- One suffix shape everywhere:
  `; unknown key: 'extra'` for one key,
  `; unknown keys: 'alpha', 'zeta'` for several,
  sorted by key name so the order is deterministic
  regardless of the answer's key order.
- The suffix appends to the existing refusal
  message. A refusal with no unknown key — a
  missing key, a wrong type, a bad value — reads
  exactly as before.
- Only key names are printed, never values, so a
  claim answer's token cannot leak through the
  naming.

## Where it applies

- Describe: the top-level keys, and the entry keys
  of `wip_limits`, `lane_limits`, `lane_capacities`,
  `slack`, `lane_slack`, and each state's capacity
  slices and slack modes, read
  against the declared states, working states, and
  lanes.
- Claim-ticket: keys beside `ticket` and `token`.
- Count: keys beside `count` and `lanes`, and
  lanes-breakdown entries beside the declared
  swimlanes. A breakdown on a board with no
  swimlanes names `lanes` itself. The naming does
  not depend on the values beside the keys: an
  unknown key is named even when its value is
  also invalid.
- List-state and list-done: keys beside `tickets`,
  and list-state entry keys beside `id`, `substate`,
  and `lane` when swimlanes are declared.
- Get-times: keys beside `intervals`, and interval
  entry keys beside `state`, `substate`, `entered`,
  and `exited`.

Plain-text hook answers — get-state, get-lane —
have no keys and are untouched.
