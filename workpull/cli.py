"""workpull CLI: describe and claim-ticket.

Run a hook command from the environment, validate its TOML
output, print a normalized view. Claim a single ticket in
a state, printing the ticket id the hook returns. It knows
no backend.

What this code guarantees, and what it does not:
- Hook commands are parsed with shlex.split and run with no shell.
- Context is passed only through environment variables, never
  interpolated into a command string.
- Hook output is parsed as TOML and schema-validated, never
  evaluated or executed.
- Hook commands come only from operator-set environment, never
  from backend output.
- Hooks are operator-trusted code. They inherit the operator's
  environment, and printed output must still be treated as
  untrusted text by the consumer. This code does not make
  backend text safe to follow as instructions.
"""

import os
import re
import shlex
import subprocess
import sys
import tomllib
from typing import Any

import click
from typing import Callable, NamedTuple


class HookResult(NamedTuple):
    returncode: int
    stdout: str
    stderr: str


RunHook = Callable[[str, dict[str, str]], HookResult]

_STATE_NAME = re.compile(r"^[A-Za-z0-9 _-]+$")


def run_hook(hook_command: str, env: dict[str, str]) -> HookResult:
    """Run a hook command, no shell. Returns a HookResult.

    The hook command is in canonical POSIX form, on every
    platform: POSIX quoting, forward slashes for paths. It is
    parsed once with POSIX shlex, to a list, and that list is
    passed to subprocess, which converts it to the platform
    form. There is no platform branch here.
    The hook is killed after 30 seconds, and that timeout is
    reported only as a generic hook failure.
    """
    try:
        args = shlex.split(hook_command, posix=True)
    except ValueError as exc:
        return HookResult(2, "", f"invalid hook command: {exc}\n")
    if not args:
        return HookResult(2, "", "empty hook command\n")
    hook_env = dict(os.environ)
    hook_env.update(env)
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=30,
            env=hook_env,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return HookResult(2, "", f"hook failed to run: {exc}\n")
    return HookResult(result.returncode, result.stdout, result.stderr)


def _limit_error(state: str, field: str, limit: Any) -> str | None:
    if isinstance(limit, bool):
        return f"invalid wip_limit: {state!r} -> {field} {limit!r}"
    if isinstance(limit, float):
        if limit != float("inf"):
            return f"invalid wip_limit: {state!r} -> {field} {limit!r}"
        return None
    if not isinstance(limit, int) or limit < 1:
        return f"invalid wip_limit: {state!r} -> {field} {limit!r}"
    return None


def validate_describe(view: dict[str, Any]) -> str | None:
    """Validate a parsed describe document. Returns an error string or None.

    Contract, for hook authors:
    - states: non-empty list, unique, each name letters, digits,
      space, hyphen, or underscore only, with no leading or
      trailing whitespace, and not whitespace-only. Slash, colon,
      dot, and other characters are not allowed.
    - swimlanes (optional): non-empty list of unique lane names
      under the same name rules as states. No swimlanes key means
      no lanes.
    - default_lane (optional): one of the declared swimlanes.
      A ticket with no lane of its own is in the default lane.
    - transitions: table mapping a state to a later state in the states
      list, by list position. A self-loop, or a target at or
      before the source, is rejected. An empty transitions table is
      allowed, and means every state is terminal.
    - wip_limits: table with exactly one entry per state.
      Each entry is an inline table with exactly work and
      wait, each a positive integer, or inf for unlimited.
      There is no other constraint on the values: the backend
      decides them, for every state.
    - lane_limits: present exactly when swimlanes is present.
      A table with exactly one entry per declared lane, each
      an inline table with exactly work and wait, each a
      positive integer. A working state is a state that is
      neither the first state nor terminal (no outgoing
      transition). When swimlanes are declared, lane limits
      and working-state limits are finite, and the working
      states' work limits sum to the lanes' work limits,
      and likewise for wait. First-state and terminal limits
      may be inf and are excluded from the sums. With no
      working state the sums do not apply.
    """
    if not {"states", "transitions", "wip_limits"} <= set(view) or not set(view) <= {
        "states",
        "transitions",
        "wip_limits",
        "swimlanes",
        "default_lane",
        "lane_limits",
    }:
        return (
            "describe output must contain states, transitions, and "
            "wip_limits, and may contain swimlanes, default_lane, "
            "and lane_limits"
        )
    states = view["states"]
    transitions = view["transitions"]
    if not isinstance(states, list) or not states:
        return "states must be a non-empty list"
    for state in states:
        if not isinstance(state, str):
            return f"invalid state name: {state!r}"
    if len(states) != len(set(states)):
        return "states must be unique"
    for state in states:
        if not _STATE_NAME.match(state) or state != state.strip() or not state.strip():
            return f"invalid state name: {state!r}"
    swimlanes = view.get("swimlanes", [])
    if "swimlanes" in view:
        if not isinstance(swimlanes, list) or not swimlanes:
            return "swimlanes must be a non-empty list"
        for lane in swimlanes:
            if not isinstance(lane, str):
                return f"invalid swimlane name: {lane!r}"
        if len(swimlanes) != len(set(swimlanes)):
            return "swimlanes must be unique"
        for lane in swimlanes:
            if not _STATE_NAME.match(lane) or lane != lane.strip() or not lane.strip():
                return f"invalid swimlane name: {lane!r}"
    if "default_lane" in view:
        if "swimlanes" not in view:
            return "default_lane requires swimlanes"
        default_lane = view["default_lane"]
        if not isinstance(default_lane, str):
            return f"invalid default_lane: {default_lane!r}"
        if default_lane not in swimlanes:
            return f"default_lane is not in swimlanes: {default_lane!r}"
    if "lane_limits" in view and "swimlanes" not in view:
        return "lane_limits requires swimlanes"
    if "swimlanes" in view and "lane_limits" not in view:
        return "lane_limits is required when swimlanes are declared"
    if not isinstance(transitions, dict):
        return "transitions must be a table"
    order = {state: index for index, state in enumerate(states)}
    for source, target in transitions.items():
        if not isinstance(source, str) or not isinstance(target, str):
            return f"invalid transition: {source!r} -> {target!r}"
        if source not in order:
            return f"transition source not in states: {source!r}"
        if target not in order:
            return f"transition target not in states: {target!r}"
        if order[target] <= order[source]:
            return (
                f"transition target must be later than source: {source!r} -> {target!r}"
            )
    wip_limits = view["wip_limits"]
    if not isinstance(wip_limits, dict):
        return "wip_limits must be a table"
    if set(wip_limits) != set(states):
        return "wip_limits must contain exactly one entry per state"
    for state, limits in wip_limits.items():
        if not isinstance(limits, dict):
            return f"invalid wip_limits: {state!r} -> {limits!r}"
        if set(limits) != {"work", "wait"}:
            return f"wip_limits for {state!r} must contain exactly work and wait"
        for field in ("work", "wait"):
            error = _limit_error(state, field, limits[field])
            if error is not None:
                return error
    if "swimlanes" in view:
        lane_limits = view["lane_limits"]
        if not isinstance(lane_limits, dict):
            return "lane_limits must be a table"
        if set(lane_limits) != set(swimlanes):
            return "lane_limits must contain exactly one entry per swimlane"
        for lane in swimlanes:
            entry = lane_limits[lane]
            if not isinstance(entry, dict):
                return f"invalid lane_limits: {lane!r} -> {entry!r}"
            if set(entry) != {"work", "wait"}:
                return f"lane_limits for {lane!r} must contain exactly work and wait"
            for field in ("work", "wait"):
                error = _limit_error(lane, field, entry[field])
                if error is not None:
                    return error
                if entry[field] == float("inf"):
                    return (
                        "wip_limit must be finite when swimlanes are "
                        f"declared: {lane!r} -> {field}"
                    )
        working_states = _working_states(view)
        for state in working_states:
            for field in ("work", "wait"):
                if wip_limits[state][field] == float("inf"):
                    return (
                        "wip_limit must be finite when swimlanes are "
                        f"declared: {state!r} -> {field}"
                    )
        if working_states:
            for field in ("work", "wait"):
                lane_sum = sum(lane_limits[lane][field] for lane in swimlanes)
                state_sum = sum(wip_limits[state][field] for state in working_states)
                if lane_sum != state_sum:
                    return (
                        f"sum of lane {field} limits ({lane_sum}) must equal "
                        f"sum of working-state {field} limits ({state_sum})"
                    )
    return None


def _working_states(view: dict[str, Any]) -> list[str]:
    # A working state is neither the first state in describe
    # order nor terminal. A terminal state has no outgoing
    # transition, so it is absent from the transitions table.
    return [state for state in view["states"][1:] if state in view["transitions"]]


def format_describe(view: dict[str, Any]) -> str:
    """Render a validated view in normalized TOML, no raw hook text.

    State names are validated to letters, digits, space, hyphen,
    and underscore only, so double-quoting them needs no escaping.
    """
    quoted = ", ".join(f'"{state}"' for state in view["states"])
    lines = [f"states = [{quoted}]"]
    if "swimlanes" in view:
        quoted_lanes = ", ".join(f'"{lane}"' for lane in view["swimlanes"])
        lines.append(f"swimlanes = [{quoted_lanes}]")
    if "default_lane" in view:
        lines.append(f'default_lane = "{view["default_lane"]}"')
    lines.append("")
    lines.append("[transitions]")
    for source in view["states"]:
        if source in view["transitions"]:
            lines.append(f'"{source}" = "{view["transitions"][source]}"')
    lines.append("")
    lines.append("[wip_limits]")
    for state in view["states"]:
        limits = view["wip_limits"][state]
        work = "inf" if limits["work"] == float("inf") else str(limits["work"])
        wait = "inf" if limits["wait"] == float("inf") else str(limits["wait"])
        lines.append(f'"{state}" = {{work = {work}, wait = {wait}}}')
    if "swimlanes" in view:
        lines.append("")
        lines.append("[lane_limits]")
        for lane in view["swimlanes"]:
            lane_limits = view["lane_limits"][lane]
            lines.append(
                f'"{lane}" = {{work = {lane_limits["work"]}, '
                f'wait = {lane_limits["wait"]}}}'
            )
    return "\n".join(lines)


def claim_ticket(state: str, run_hook_fn: RunHook) -> None:
    """Claim a single ticket in a state."""
    hook = os.environ.get("CLAIM_TICKET_HOOK")
    if not hook:
        click.echo("CLAIM_TICKET_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_STATE": state})
    if result.returncode != 0:
        raise click.exceptions.Exit(result.returncode)
    try:
        claim = tomllib.loads(result.stdout)
    except tomllib.TOMLDecodeError as exc:
        click.echo(f"claim-ticket hook output is not valid TOML: {exc}", err=True)
        raise click.exceptions.Exit(2)
    if (
        not isinstance(claim, dict)
        or set(claim) != {"ticket", "token"}
        or not isinstance(claim["ticket"], str)
        or not claim["ticket"]
        or not isinstance(claim["token"], str)
        or not claim["token"]
    ):
        click.echo("invalid claim-ticket output: expected ticket and token", err=True)
        raise click.exceptions.Exit(2)
    click.echo(result.stdout.strip())


def describe(run_hook_fn: RunHook) -> None:
    """Describe a backend's states and transitions."""
    hook = os.environ.get("DESCRIBE_HOOK")
    if not hook:
        click.echo("DESCRIBE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {})
    if result.returncode != 0:
        if result.stderr:
            click.echo(result.stderr, err=True, nl=False)
        else:
            click.echo("describe hook failed", err=True)
        raise click.exceptions.Exit(result.returncode or 1)
    try:
        view = tomllib.loads(result.stdout)
    except tomllib.TOMLDecodeError as exc:
        click.echo(f"describe hook output is not valid TOML: {exc}", err=True)
        raise click.exceptions.Exit(2)
    error = validate_describe(view)
    if error:
        click.echo(f"invalid describe output: {error}", err=True)
        raise click.exceptions.Exit(2)
    click.echo(format_describe(view))


@click.group()
@click.version_option("0.1.0", prog_name="workpull")
@click.pass_context
def cli(ctx: click.Context) -> None:
    """Workpull: describe a backend's states and transitions.

    Composition root: this is where the real run_hook is
    wired in. A caller that already supplied a run_hook,
    in ctx.obj, keeps it, so tests can inject a fake.
    """
    if ctx.obj is None:
        empty_obj: dict[str, RunHook] = {}
        ctx.obj = empty_obj
    ctx.obj.setdefault("run_hook", run_hook)


def _adopt_target_state(ticket: str, run_hook_fn: RunHook) -> str | None:
    """The state an in-progress ticket enters, or None for first-state adopt."""
    get_state_hook = os.environ.get("GET_STATE_HOOK")
    if not get_state_hook:
        return None
    result = run_hook_fn(get_state_hook, {"WORKPULL_TICKET": ticket})
    if result.returncode != 0:
        return None
    state = result.stdout.strip()
    if not state:
        click.echo("get-state hook returned no state", err=True)
        raise click.exceptions.Exit(2)
    view = _fetch_describe_view(run_hook_fn)
    if state not in view["wip_limits"]:
        click.echo(f"adopt refused: {state!r} is not in describe", err=True)
        raise click.exceptions.Exit(2)
    if state == view["states"][0]:
        return None
    counts = _fetch_counts(state, view, run_hook_fn)
    if not counts.work < view["wip_limits"][state]["work"]:
        click.echo(f"adopt refused: {state!r} is at its work limit", err=True)
        raise click.exceptions.Exit(2)
    if "swimlanes" in view:
        lane = _fetch_lane(ticket, view, run_hook_fn)
        if lane is None:
            click.echo("adopt refused: ticket reports no lane", err=True)
            raise click.exceptions.Exit(2)
        if lane == view.get("default_lane"):
            click.echo(
                "adopt refused: ticket cannot start in the default lane", err=True
            )
            raise click.exceptions.Exit(2)
        if state in _working_states(view):
            totals = _lane_totals(view, {state: counts}, run_hook_fn)
            if not totals[lane].work < _lane_limit(view, lane, "work"):
                click.echo(
                    f"adopt refused: lane {lane!r} is at its work limit",
                    err=True,
                )
                raise click.exceptions.Exit(2)
    return state


def adopt(ticket: str, run_hook_fn: RunHook) -> None:
    """Adopt a ticket."""
    hook = os.environ.get("ADOPT_HOOK")
    if not hook:
        click.echo("ADOPT_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    to_state = _adopt_target_state(ticket, run_hook_fn)
    hook_env = {"WORKPULL_TICKET": ticket}
    if to_state is not None:
        hook_env["WORKPULL_TO_STATE"] = to_state
    result = run_hook_fn(hook, hook_env)
    if result.returncode != 0:
        raise click.exceptions.Exit(result.returncode)
    ticket_id = result.stdout.strip()
    if not ticket_id:
        click.echo("adopt hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)
    click.echo(ticket_id)


def prioritize(ticket: str, after: str, run_hook_fn: RunHook) -> None:
    """Move a ticket to a new priority."""
    hook = os.environ.get("PRIORITIZE_HOOK")
    if not hook:
        click.echo("PRIORITIZE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_TICKET": ticket, "WORKPULL_AFTER": after})
    if result.returncode != 0:
        raise click.exceptions.Exit(result.returncode)
    ticket_id = result.stdout.strip()
    if not ticket_id:
        click.echo("prioritize hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)
    click.echo(ticket_id)


def release(ticket: str, token: str, run_hook_fn: RunHook) -> None:
    """Release a ticket's claim."""
    hook = os.environ.get("RELEASE_HOOK")
    if not hook:
        click.echo("RELEASE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_TICKET": ticket, "WORKPULL_TOKEN": token})
    if result.returncode != 0:
        raise click.exceptions.Exit(result.returncode)
    ticket_id = result.stdout.strip()
    if not ticket_id:
        click.echo("release hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)
    click.echo(ticket_id)


def discard(ticket: str, token: str, run_hook_fn: RunHook) -> None:
    """Discard a ticket."""
    hook = os.environ.get("DISCARD_HOOK")
    if not hook:
        click.echo("DISCARD_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_TICKET": ticket, "WORKPULL_TOKEN": token})
    if result.returncode != 0:
        raise click.exceptions.Exit(result.returncode)
    ticket_id = result.stdout.strip()
    if not ticket_id:
        click.echo("discard hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)
    click.echo(ticket_id)


def _is_count_value(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value >= 0


def validate_count(counts: dict[str, Any], view: dict[str, Any]) -> str | None:
    """Validate a parsed count document. Returns an error string or None.

    Contract, for hook authors: wait and work for one state,
    each a non-negative integer, plus a lanes breakdown of
    per-lane wait and work counts within that state when
    describe declares swimlanes. The breakdown names exactly
    the declared swimlanes and is that state's slice of each
    lane; the lane limit binds the sum of the slices over
    the working states, which core computes. Shape is
    validated; the numbers are the backend's, and no sum
    against the totals is checked. An empty view means no
    describe was fetched, and only the shape is validated.
    The document is always a dict: tomllib.loads returns a
    dict for every input, so no non-dict check is needed.
    """
    if set(counts) not in ({"wait", "work"}, {"wait", "work", "lanes"}) or not all(
        _is_count_value(counts[field]) for field in ("wait", "work")
    ):
        return "invalid count output: expected wait and work counts"
    if "lanes" in counts:
        lanes = counts["lanes"]
        if not isinstance(lanes, dict) or any(
            not isinstance(entry, dict)
            or set(entry) != {"wait", "work"}
            or not all(_is_count_value(entry[field]) for field in ("wait", "work"))
            for entry in lanes.values()
        ):
            return "invalid count output: invalid lanes breakdown"
    if view:
        if "swimlanes" in view:
            if "lanes" not in counts or set(counts["lanes"]) != set(view["swimlanes"]):
                return "invalid count output: invalid lanes breakdown"
        elif "lanes" in counts:
            return "invalid count output: invalid lanes breakdown"
    return None


def count(state: str, run_hook_fn: RunHook) -> None:
    """Count tickets in a state."""
    # Describe is fetched only when its hook is set, so a
    # setup with no describe hook keeps counting exactly
    # as before, shape only; the required-or-rejected
    # lanes rule is enforced wherever counts feed a
    # capacity decision, where describe is already fetched.
    view = _fetch_describe_view(run_hook_fn) if os.environ.get("DESCRIBE_HOOK") else {}
    hook = os.environ.get("COUNT_HOOK")
    if not hook:
        click.echo("COUNT_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_STATE": state})
    if result.returncode != 0:
        raise click.exceptions.Exit(result.returncode)
    try:
        counts = tomllib.loads(result.stdout)
    except tomllib.TOMLDecodeError as exc:
        click.echo(f"count hook output is not valid TOML: {exc}", err=True)
        raise click.exceptions.Exit(2)
    error = validate_count(counts, view)
    if error:
        click.echo(error, err=True)
        raise click.exceptions.Exit(2)
    click.echo(result.stdout.strip())


def get_state(ticket: str, run_hook_fn: RunHook) -> None:
    """Get a ticket's current state."""
    hook = os.environ.get("GET_STATE_HOOK")
    if not hook:
        click.echo("GET_STATE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_TICKET": ticket})
    if result.returncode != 0:
        raise click.exceptions.Exit(result.returncode)
    state = result.stdout.strip()
    if not state:
        click.echo("get-state hook returned no state", err=True)
        raise click.exceptions.Exit(2)
    click.echo(state)


def _fetch_current_state(ticket: str, run_hook_fn: RunHook) -> str:
    hook = os.environ.get("GET_STATE_HOOK")
    if not hook:
        click.echo("GET_STATE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_TICKET": ticket})
    if result.returncode != 0:
        raise click.exceptions.Exit(result.returncode)
    state = result.stdout.strip()
    if not state:
        click.echo("get-state hook returned no state", err=True)
        raise click.exceptions.Exit(2)
    return state


def _fetch_describe_view(run_hook_fn: RunHook) -> dict[str, Any]:
    hook = os.environ.get("DESCRIBE_HOOK")
    if not hook:
        click.echo("DESCRIBE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {})
    if result.returncode != 0:
        raise click.exceptions.Exit(result.returncode)
    try:
        view = tomllib.loads(result.stdout)
    except tomllib.TOMLDecodeError as exc:
        click.echo(f"describe hook output is not valid TOML: {exc}", err=True)
        raise click.exceptions.Exit(2)
    error = validate_describe(view)
    if error:
        click.echo(f"invalid describe output: {error}", err=True)
        raise click.exceptions.Exit(2)
    return view


class LaneCounts(NamedTuple):
    wait: int
    work: int


class StateCounts(NamedTuple):
    wait: int
    work: int
    lanes: dict[str, LaneCounts]


class TransitionCheck(NamedTuple):
    allowed: bool
    view: dict[str, Any]
    work_count: int
    current_state: str
    lane: str
    lane_work_room: bool
    refusal: str


def _fetch_lane(ticket: str, view: dict[str, Any], run_hook_fn: RunHook) -> str | None:
    # Caller guarantees describe declares swimlanes: the
    # hook is called only then, so a lane-free backend
    # never sees it. A non-zero exit means the ticket
    # reports no lane; the caller decides what that means.
    hook = os.environ.get("GET_LANE_HOOK")
    if not hook:
        click.echo("GET_LANE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_TICKET": ticket})
    if result.returncode != 0:
        return None
    lane = result.stdout.strip()
    if not lane:
        click.echo("get-lane hook returned no lane", err=True)
        raise click.exceptions.Exit(2)
    if lane not in view["swimlanes"]:
        click.echo(f"get-lane hook returned a lane not in describe: {lane!r}", err=True)
        raise click.exceptions.Exit(2)
    return lane


def _lane_limit(view: dict[str, Any], lane: str, field: str) -> int:
    return view["lane_limits"][lane][field]


def _lane_totals(
    view: dict[str, Any],
    known_counts: dict[str, StateCounts],
    run_hook_fn: RunHook,
) -> dict[str, LaneCounts]:
    # Caller guarantees describe declares swimlanes. A lane
    # total is the sum of the lane's per-state counts over
    # the working states; counts already fetched for a
    # working state are reused, the rest are fetched here.
    totals = {lane: LaneCounts(wait=0, work=0) for lane in view["swimlanes"]}
    for state in _working_states(view):
        counts = known_counts.get(state)
        if counts is None:
            counts = _fetch_counts(state, view, run_hook_fn)
        for lane in view["swimlanes"]:
            totals[lane] = LaneCounts(
                wait=totals[lane].wait + counts.lanes[lane].wait,
                work=totals[lane].work + counts.lanes[lane].work,
            )
    return totals


def _predecessors(view: dict[str, Any], state: str) -> list[str]:
    return [
        source for source in view["states"] if view["transitions"].get(source) == state
    ]


def _fetch_counts(
    to_state: str, view: dict[str, Any], run_hook_fn: RunHook
) -> StateCounts:
    hook = os.environ.get("COUNT_HOOK")
    if not hook:
        click.echo("COUNT_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_STATE": to_state})
    if result.returncode != 0:
        raise click.exceptions.Exit(result.returncode)
    try:
        counts = tomllib.loads(result.stdout)
    except tomllib.TOMLDecodeError as exc:
        click.echo(f"count hook output is not valid TOML: {exc}", err=True)
        raise click.exceptions.Exit(2)
    error = validate_count(counts, view)
    if error:
        click.echo(error, err=True)
        raise click.exceptions.Exit(2)
    lanes = {
        lane: LaneCounts(wait=entry["wait"], work=entry["work"])
        for lane, entry in counts.get("lanes", {}).items()
    }
    return StateCounts(wait=counts["wait"], work=counts["work"], lanes=lanes)


def _check_transition(
    ticket: str, to_state: str, run_hook_fn: RunHook
) -> TransitionCheck:
    current_state = _fetch_current_state(ticket, run_hook_fn)
    view = _fetch_describe_view(run_hook_fn)
    if to_state not in view["wip_limits"]:
        return TransitionCheck(
            allowed=False,
            view=view,
            work_count=0,
            current_state=current_state,
            lane="",
            lane_work_room=True,
            refusal="transition is not allowed",
        )
    counts = _fetch_counts(to_state, view, run_hook_fn)
    reachable = view["transitions"].get(current_state) == to_state
    if not reachable:
        return TransitionCheck(
            allowed=False,
            view=view,
            work_count=counts.work,
            current_state=current_state,
            lane="",
            lane_work_room=True,
            refusal="transition is not allowed",
        )
    wait_limit = view["wip_limits"][to_state]["wait"]
    if not counts.wait < wait_limit:
        return TransitionCheck(
            allowed=False,
            view=view,
            work_count=counts.work,
            current_state=current_state,
            lane="",
            lane_work_room=True,
            refusal=(f"transition is not allowed: {to_state!r} is at its wait limit"),
        )
    lane = ""
    lane_work_room = True
    if "swimlanes" in view:
        working_states = _working_states(view)
        needs_lane = to_state in working_states or (
            current_state == view["states"][0] and "default_lane" in view
        )
        if needs_lane:
            reported_lane = _fetch_lane(ticket, view, run_hook_fn)
            if reported_lane is None:
                return TransitionCheck(
                    allowed=False,
                    view=view,
                    work_count=counts.work,
                    current_state=current_state,
                    lane="",
                    lane_work_room=True,
                    refusal="transition is not allowed: ticket reports no lane",
                )
            lane = reported_lane
            if current_state == view["states"][0] and lane == view.get("default_lane"):
                return TransitionCheck(
                    allowed=False,
                    view=view,
                    work_count=counts.work,
                    current_state=current_state,
                    lane=lane,
                    lane_work_room=True,
                    refusal=(
                        "transition is not allowed: ticket cannot start in "
                        "the default lane"
                    ),
                )
            if to_state in working_states:
                totals = _lane_totals(view, {to_state: counts}, run_hook_fn)
                if not totals[lane].wait < _lane_limit(view, lane, "wait"):
                    return TransitionCheck(
                        allowed=False,
                        view=view,
                        work_count=counts.work,
                        current_state=current_state,
                        lane=lane,
                        lane_work_room=True,
                        refusal=(
                            f"transition is not allowed: lane {lane!r} is at "
                            "its wait limit"
                        ),
                    )
                lane_work_room = current_state in working_states or (
                    totals[lane].work < _lane_limit(view, lane, "work")
                )
    return TransitionCheck(
        allowed=True,
        view=view,
        work_count=counts.work,
        current_state=current_state,
        lane=lane,
        lane_work_room=lane_work_room,
        refusal="",
    )


def can_transition(ticket: str, to_state: str, run_hook_fn: RunHook) -> None:
    """Check whether a ticket can move to a state."""
    check = _check_transition(ticket, to_state, run_hook_fn)
    click.echo("true" if check.allowed else "false")


def _system_move(ticket: str, to_state: str, run_hook_fn: RunHook) -> None:
    # Callers check capacity first, in the state and in
    # the ticket's lane; this only runs the hook.
    hook = os.environ.get("SYSTEM_MOVE_HOOK")
    if not hook:
        click.echo("SYSTEM_MOVE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(
        hook, {"WORKPULL_TICKET": ticket, "WORKPULL_TO_STATE": to_state}
    )
    if result.returncode != 0:
        raise click.exceptions.Exit(result.returncode)
    if not result.stdout.strip():
        click.echo("system move hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)


def validate_list_waiting(waiting: dict[str, Any]) -> str | None:
    """Validate a parsed list-waiting document. Returns an error string or None.

    Contract, for hook authors: exactly tickets, a list of
    non-empty strings, in priority order, first is highest.
    The document is always a dict: tomllib.loads returns a
    dict for every input, so no non-dict check is needed.
    """
    if (
        set(waiting) != {"tickets"}
        or not isinstance(waiting["tickets"], list)
        or any(
            not isinstance(ticket, str) or not ticket for ticket in waiting["tickets"]
        )
    ):
        return "invalid list-waiting output: expected tickets"
    return None


def _fetch_waiting_tickets(state: str, run_hook_fn: RunHook) -> list[str]:
    # Caller guarantees LIST_WAITING_HOOK is set: an unset
    # hook means Event 10 is not configured, and the pull
    # is skipped before this is called.
    hook = os.environ["LIST_WAITING_HOOK"]
    result = run_hook_fn(hook, {"WORKPULL_STATE": state})
    if result.returncode != 0:
        raise click.exceptions.Exit(result.returncode)
    try:
        waiting = tomllib.loads(result.stdout)
    except tomllib.TOMLDecodeError as exc:
        click.echo(f"list-waiting hook output is not valid TOML: {exc}", err=True)
        raise click.exceptions.Exit(2)
    error = validate_list_waiting(waiting)
    if error:
        click.echo(error, err=True)
        raise click.exceptions.Exit(2)
    return waiting["tickets"]


def _pull_one_waiting_ticket_into_opened_slot(
    old_state: str, view: dict[str, Any], run_hook_fn: RunHook
) -> str | None:
    # No list hook means no pull is attempted, so a transition
    # without Event 10 configured keeps its old behaviour.
    if not os.environ.get("LIST_WAITING_HOOK"):
        return None
    counts = _fetch_counts(old_state, view, run_hook_fn)
    work_limit = view["wip_limits"][old_state]["work"]
    if not counts.work < work_limit:
        return None
    waiting = _fetch_waiting_tickets(old_state, run_hook_fn)
    if not waiting:
        return None
    working_states = _working_states(view)
    if "swimlanes" not in view or old_state not in working_states:
        _system_move(waiting[0], old_state, run_hook_fn)
        return waiting[0]
    totals = _lane_totals(view, {old_state: counts}, run_hook_fn)
    predecessors = _predecessors(view, old_state)
    already_counted = bool(predecessors) and all(
        predecessor in working_states for predecessor in predecessors
    )
    for candidate in waiting:
        lane = _fetch_lane(candidate, view, run_hook_fn)
        if lane is None:
            continue
        if already_counted or totals[lane].work < _lane_limit(view, lane, "work"):
            _system_move(candidate, old_state, run_hook_fn)
            return candidate
    return None


def _pull_waiting_tickets_backwards(
    filled_state: str, view: dict[str, Any], run_hook_fn: RunHook
) -> None:
    # The loop cannot run away: a predecessor is always
    # earlier in the states list, because describe only
    # allows a transition to a later state, so the walk
    # never revisits a state and ends at the first state.
    # Each step also moves one waiting ticket out of wait,
    # so the waiting tickets bound the steps too.
    state = filled_state
    while True:
        pulled_ticket = _pull_one_waiting_ticket_into_opened_slot(
            state, view, run_hook_fn
        )
        if pulled_ticket is None:
            return
        predecessor = _predecessor_state(state, view)
        if predecessor is None:
            return
        state = predecessor


def _predecessor_state(state: str, view: dict[str, Any]) -> str | None:
    # First predecessor in states order: two states can
    # transition to the same target, and the choice is
    # documented in design 016, not hidden in the code.
    for source in view["states"]:
        if view["transitions"].get(source) == state:
            return source
    return None


def transition(ticket: str, to_state: str, token: str, run_hook_fn: RunHook) -> None:
    """Move a ticket to a wait state."""
    check = _check_transition(ticket, to_state, run_hook_fn)
    if not check.allowed:
        click.echo(check.refusal, err=True)
        raise click.exceptions.Exit(2)
    hook = os.environ.get("TRANSITION_HOOK")
    if not hook:
        click.echo("TRANSITION_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(
        hook,
        {
            "WORKPULL_TICKET": ticket,
            "WORKPULL_TO_STATE": to_state,
            "WORKPULL_TOKEN": token,
        },
    )
    if result.returncode != 0:
        raise click.exceptions.Exit(result.returncode)
    ticket_id = result.stdout.strip()
    if not ticket_id:
        click.echo("transition hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)
    work_limit = check.view["wip_limits"][to_state]["work"]
    if check.work_count < work_limit and check.lane_work_room:
        _system_move(ticket_id, to_state, run_hook_fn)
    _pull_waiting_tickets_backwards(check.current_state, check.view, run_hook_fn)
    click.echo(ticket_id)


def pull(run_hook_fn: RunHook) -> None:
    """Pull waiting tickets into open slots."""
    view = _fetch_describe_view(run_hook_fn)
    # Reverse describe order: a state is visited before
    # every state that can feed it, so a slot a pull
    # opens in an earlier state is filled when the
    # sweep reaches that state, in the same run. Each
    # state loops until its fresh count reaches its
    # work limit or its wait empties; the per-move
    # step is the cascade's, unchanged.
    for state in reversed(view["states"]):
        while True:
            ticket = _pull_one_waiting_ticket_into_opened_slot(state, view, run_hook_fn)
            if ticket is None:
                break
            click.echo(ticket)


@cli.command(name="pull")
@click.pass_context
def pull_command(ctx: click.Context) -> None:
    """Pull waiting tickets into open slots."""
    pull(ctx.obj["run_hook"])


@cli.command(name="adopt")
@click.argument("ticket")
@click.pass_context
def adopt_command(ctx: click.Context, ticket: str) -> None:
    """Adopt a ticket."""
    adopt(ticket, ctx.obj["run_hook"])


@cli.command(name="claim-ticket")
@click.argument("state")
@click.pass_context
def claim_ticket_command(ctx: click.Context, state: str) -> None:
    """Claim a single ticket in a state."""
    claim_ticket(state, ctx.obj["run_hook"])


@cli.command(name="prioritize")
@click.argument("ticket")
@click.argument("after")
@click.pass_context
def prioritize_command(ctx: click.Context, ticket: str, after: str) -> None:
    """Move a ticket to a new priority."""
    prioritize(ticket, after, ctx.obj["run_hook"])


@cli.command(name="release")
@click.argument("ticket")
@click.argument("token")
@click.pass_context
def release_command(ctx: click.Context, ticket: str, token: str) -> None:
    """Release a ticket's claim."""
    release(ticket, token, ctx.obj["run_hook"])


@cli.command(name="discard")
@click.argument("ticket")
@click.argument("token")
@click.pass_context
def discard_command(ctx: click.Context, ticket: str, token: str) -> None:
    """Discard a ticket."""
    discard(ticket, token, ctx.obj["run_hook"])


@cli.command(name="count")
@click.argument("state")
@click.pass_context
def count_command(ctx: click.Context, state: str) -> None:
    """Count tickets in a state."""
    count(state, ctx.obj["run_hook"])


@cli.command(name="get-state")
@click.argument("ticket")
@click.pass_context
def get_state_command(ctx: click.Context, ticket: str) -> None:
    """Get a ticket's current state."""
    get_state(ticket, ctx.obj["run_hook"])


@cli.command(name="can-transition")
@click.argument("ticket")
@click.argument("to_state")
@click.pass_context
def can_transition_command(ctx: click.Context, ticket: str, to_state: str) -> None:
    """Check whether a ticket can move to a state."""
    can_transition(ticket, to_state, ctx.obj["run_hook"])


@cli.command(name="transition")
@click.argument("ticket")
@click.argument("to_state")
@click.argument("token")
@click.pass_context
def transition_command(
    ctx: click.Context, ticket: str, to_state: str, token: str
) -> None:
    """Move a ticket to a wait state."""
    transition(ticket, to_state, token, ctx.obj["run_hook"])


def set_lane(ticket: str, lane: str, token: str, run_hook_fn: RunHook) -> None:
    """Set a ticket's lane."""
    current_state = _fetch_current_state(ticket, run_hook_fn)
    view = _fetch_describe_view(run_hook_fn)
    if lane not in view.get("swimlanes", []):
        click.echo(f"set-lane refused: {lane!r} is not a declared swimlane", err=True)
        raise click.exceptions.Exit(2)
    if current_state not in view["wip_limits"]:
        click.echo(f"set-lane refused: {current_state!r} is not in describe", err=True)
        raise click.exceptions.Exit(2)
    current_lane = _fetch_lane(ticket, view, run_hook_fn)
    if current_lane != lane:
        # A started ticket is one past the first state:
        # that is what core can see from get-state.
        if lane == view.get("default_lane") and current_state != view["states"][0]:
            click.echo(
                "set-lane refused: started tickets cannot move into "
                "the default lane",
                err=True,
            )
            raise click.exceptions.Exit(2)
        if current_state in _working_states(view):
            totals = _lane_totals(view, {}, run_hook_fn)
            if not totals[lane].work < _lane_limit(view, lane, "work"):
                click.echo(
                    f"set-lane refused: lane {lane!r} is at its work limit",
                    err=True,
                )
                raise click.exceptions.Exit(2)
    hook = os.environ.get("SET_LANE_HOOK")
    if not hook:
        click.echo("SET_LANE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(
        hook,
        {
            "WORKPULL_TICKET": ticket,
            "WORKPULL_LANE": lane,
            "WORKPULL_TOKEN": token,
        },
    )
    if result.returncode != 0:
        raise click.exceptions.Exit(result.returncode)
    ticket_id = result.stdout.strip()
    if not ticket_id:
        click.echo("set-lane hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)
    click.echo(ticket_id)


@cli.command(name="set-lane")
@click.argument("ticket")
@click.argument("lane")
@click.argument("token")
@click.pass_context
def set_lane_command(ctx: click.Context, ticket: str, lane: str, token: str) -> None:
    """Set a ticket's lane."""
    set_lane(ticket, lane, token, ctx.obj["run_hook"])


@cli.command(name="describe")
@click.pass_context
def describe_command(ctx: click.Context) -> None:
    """Describe a backend's states and transitions."""
    describe(ctx.obj["run_hook"])
