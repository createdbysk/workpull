# Design 025 — Expedite class of service

Superseded in part by
`design/027-dedicated-lane-capacity.md`: when a
board declares `lane_capacities`, the expedite
lane has no slice entries and its limit-1 rule
is computed from counts rather than read from a
`lane_limits` entry. The exemption, the count
exclusion, and the outside-the-sums rule are
unchanged.

An expedite ticket is pulled ahead of ordinary
work and is not held back by the limits that
govern ordinary work. Expedite is a swimlane:
one declared lane is the expedite lane, with
limit 1, standing outside the lane-sum equality,
exempt from state WIP limits. When someone looks
at the board the numbers make sense: total WIP
excludes expedite.

## Describe

- `expedite_lane` is an optional top-level key
  naming one declared swimlane. Absent means no
  expedite lane, and every rule works as in
  design 023.
- Validation: `expedite_lane` requires
  swimlanes, names a declared swimlane, and is
  never the default lane. Its `lane_limits`
  entry is exactly 1. The sum equality excludes
  it: the other lanes' limits sum to the working
  states' limits.
- The normalized rendering prints
  `expedite_lane` after `default_lane`.

## Selection

- Expedite is P0: at every selection point, an
  expedite ticket is taken before ordinary work
  in the same state.
- Claim ordering is the backend's: the claim
  hook picks an unclaimed expedite ticket before
  ordinary ones, priority order within each
  class. Core's claim command is unchanged; the
  ordering is the hook contract.
- Pull ordering is the backend's: `LIST_DONE_HOOK`
  lists expedite tickets before ordinary ones,
  priority order within each class. Core's walk
  is unchanged in shape: it walks the list in
  order and moves the first candidate that
  passes the gates. Core never reorders.
- The claimed-done lock is unchanged: a claimed
  done ticket is not a pull candidate, expedite
  included. The claim is the lock, and the
  system does not move locked tickets. An
  expedite ticket claimed in done sub-state
  waits for its claim to end like any other.

## Capacity

- An expedite candidate is exempt from the state
  WIP limit at every pull: the sweep, the
  cascade, and the immediate pull on finish. The
  state gate is per candidate: an ordinary
  candidate ahead of it in the list is still
  blocked by a full state, and the expedite
  candidate behind it moves.
- Adopt in progress into the expedite lane is
  exempt from the matching state's limit the
  same way.
- The lane-total gate is unchanged: entering
  the working states needs the expedite lane
  total below its limit of 1, so at most one
  expedite ticket is in the working states at a
  time. A pull within the working states needs
  no lane room, as for every lane.
- A pull into a terminal state is exempt too:
  the exemption is from state WIP limits,
  without exception. Core fetches a candidate's
  lane for a terminal target only when the
  state gate would otherwise block, to test
  expedite membership; with room in the state,
  the first candidate moves and no lane is
  fetched, as in design 023.
- Set-lane into the expedite lane needs the
  expedite total below 1; the state limit does
  not bind it, because escalation lowers the
  counted WIP. Set-lane out of the expedite
  lane (de-escalation) needs the target lane's
  room and, in a working state, room under the
  state limit — the hard cap, limit plus column
  slack plus lane-mode amounts, under lane
  capacities (designs 027, 047):
  the count excludes expedite tickets, so
  de-escalation raises the counted WIP by one,
  and a state at its cap refuses it. In a
  non-working state no capacity check binds
  de-escalation, as for every set-lane.

## Count

- The state count excludes expedite-lane
  tickets. The lanes breakdown includes the
  expedite lane's slice. This is a deliberate
  exception to design 023's "count is the total
  tickets in the state": total WIP excludes
  expedite, and the breakdown still shows where
  the expedite ticket is.
- Ordinary capacity decisions compare the
  expedite-excluding count against the state
  limit, so an expedite ticket in a state does
  not consume an ordinary slot.

## GitHub adapter

- Count excludes expedite-lane issues from the
  state total and counts them in the expedite
  slice. Claim and list-done order expedite
  first, then priority key. Get-state and
  get-lane are unchanged.
- `expedite_lane` is a core describe key, so the
  describe hook prints it: verbatim with the
  rest of the configuration, and rendered when
  `github_project` is present.
- The dogfood board declares an Expedite lane
  with limit 1.

## What it does not do

- No new command and no new hook. Expedite is
  a lane, and every lane mechanism — adopt
  naming it, set-lane into it, lane totals —
  already exists.
- No preemption: a claimed ordinary ticket
  keeps its claim. Expedite jumps selection,
  not work in hand.
- No expedite without swimlanes: the expedite
  lane is a swimlane, and a board with no lanes
  has no expedite class.

## Choices

- The expedite lane is declared by name, with
  `expedite_lane`, not by a magic lane name: the
  declaration is explicit, and validation keeps
  the shape honest.
- The expedite lane must not be the default
  lane: the default lane is pre-work only and
  its tickets cannot leave the first state,
  which contradicts an expedite ticket's pull
  ahead. The combination is refused rather
  than given a reading.
- Precedence lives in the backend's ordering,
  not in core: claim and list-done already
  return backend-ordered candidates, so
  expedite-first is an ordering contract and
  core's walk stays one rule — first candidate
  that passes the gates.
- The state gate is per candidate, not per
  pull: a full state blocks ordinary candidates
  and lets an expedite candidate behind them
  move, which is what pulled-ahead means when
  the backend's order and the gates disagree.
- For a terminal target, core fetches the lane
  only when the state gate blocks: the common
  path keeps design 023's no-lane-fetch
  property, and the fetch exists only to test
  the exemption.
- The sum-mismatch message names the exclusion
  when an expedite lane is declared, so the
  numbers in the message are the numbers the
  operator must make agree.

## What this supersedes

- Design 023: the count contract (count
  excludes expedite tickets), the sum equality
  (the expedite lane stands outside it), and
  selection order (claim and list-done take
  expedite tickets first).
- Design 021: the adopt capacity gate skips
  the state limit for an adoption naming the
  expedite lane.
- Design 020: the adapter's count, claim, and
  list-done ordering honor the expedite lane.
- Designs 022 and 023: set-lane's capacity
  check gains the de-escalation state-limit
  refusal above; every other set-lane check is
  as they state it.
