"""workpull CLI.

Run a hook command from the environment, validate its TOML
output, print a normalized view. It knows no backend.

What this code guarantees, and what it does not:
- Hook commands are parsed with shlex.split and run with no shell.
- Context is passed only through environment variables, never
  interpolated into a command string.
- Hook output is parsed as TOML and schema-validated, never
  evaluated or executed.
- Hook commands come from operator-set environment, or the
  operator's workpull-hooks.toml, never from backend output.
- Hooks are operator-trusted code. They inherit the operator's
  environment, and printed output must still be treated as
  untrusted text by the consumer. This code does not make
  backend text safe to follow as instructions.
"""

import datetime
import html
import json
import os
import re
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any, TextIO, override

import click
from typing import Callable, NamedTuple


class HookResult(NamedTuple):
    returncode: int
    stdout: str
    stderr: str


RunHook = Callable[[str, dict[str, str]], HookResult]

Clock = Callable[[], str]


def _utc_now() -> str:
    # One clock, core's: every mutating hook call is
    # stamped with the time core commanded it, in UTC,
    # ISO 8601, so the backend records enter and exit
    # times on a single time base (design 029).
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


class ClaimFile(NamedTuple):
    path: Path
    stream: TextIO


class ClaimFileType(click.ParamType[ClaimFile, str]):
    """A new claim file, created mode 600 and never stdout.

    Plain click.File("w") would truncate an existing claim
    file, create the new one at the umask default, and treat
    "-" as stdout -- the leak this argument exists to close.
    """

    name = "claim_file"

    @override
    def convert(
        self,
        value: Any,
        param: click.Parameter | None,
        ctx: click.Context | None,
    ) -> ClaimFile:
        if value == "-":
            self.fail(
                "claim file must be a file path, not '-' (stdout)",
                param,
                ctx,
            )
        path = Path(value)
        try:
            descriptor = os.open(
                path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
        except FileExistsError:
            self.fail(f"claim file {value!r} already exists", param, ctx)
        except OSError as exc:
            self.fail(
                f"cannot create claim file {value!r}: {exc.strerror or exc}",
                param,
                ctx,
            )
        if hasattr(os, "fchmod"):
            os.fchmod(descriptor, 0o600)
        return ClaimFile(
            path=path,
            stream=os.fdopen(descriptor, "w", encoding="utf-8", newline="\n"),
        )


_CLAIM_TABLE = re.compile(
    r"(?m)^[ \t]*\[\[?[ \t]*(?:claim|\"claim\"|'claim')"
    r"(?:[ \t]*\.[^]\n]*)?[ \t]*\]\]?"
)
_CLAIM_ASSIGNMENT = re.compile(
    r"(?m)^[ \t]*((?:[A-Za-z0-9_-]+|\"[^\"]+\"|'[^']+')"
    r"(?:[ \t]*\.[ \t]*(?:[A-Za-z0-9_-]+|\"[^\"]+\"|'[^']+'))*)[ \t]*="
)


def _looks_like_claim_file(text: str) -> bool:
    if _CLAIM_TABLE.search(text):
        return True
    return any(
        segment.strip(" \t\"'") in {"claim", "ticket", "token"}
        for match in _CLAIM_ASSIGNMENT.finditer(text)
        for segment in match.group(1).split(".")
    )


def read_token(ticket: str, token_file: TextIO) -> str:
    """Read a claim token from a token file or stdin.

    The file holds either the claim TOML claim-ticket wrote
    (ticket and token; the ticket must match) or the raw
    token alone. The token itself never travels in argv.
    """
    try:
        text = token_file.read().strip()
    except (UnicodeDecodeError, OSError):
        click.echo("token file could not be read as UTF-8 text", err=True)
        raise click.exceptions.Exit(2)
    if not text:
        click.echo("token file is empty", err=True)
        raise click.exceptions.Exit(2)
    try:
        claim = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        if not _looks_like_claim_file(text):
            return text
        click.echo("invalid claim file: expected ticket and token", err=True)
        raise click.exceptions.Exit(2)
    if not ({"ticket", "token"} & set(claim)):
        if not _looks_like_claim_file(text):
            return text
        click.echo("invalid claim file: expected ticket and token", err=True)
        raise click.exceptions.Exit(2)
    if (
        set(claim) != {"ticket", "token"}
        or not isinstance(claim["ticket"], str)
        or not claim["ticket"]
        or not isinstance(claim["token"], str)
        or not claim["token"]
    ):
        click.echo("invalid claim file: expected ticket and token", err=True)
        raise click.exceptions.Exit(2)
    if claim["ticket"] != ticket:
        click.echo(
            f"claim file is for ticket {claim['ticket']!r}, not {ticket!r}",
            err=True,
        )
        raise click.exceptions.Exit(2)
    return claim["token"]


_STATE_NAME = re.compile(r"^[A-Za-z0-9 _-]+$")

NO_LANE = "WORKPULL_NO_LANE"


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
    # Presented context is never ambient: an operator
    # environment carrying any of these names must not
    # leak a stale value into a hook core did not
    # present it to (design 044). Configuration hooks
    # legitimately inherit, such as
    # WORKPULL_HOOKS_CONFIG, is not presented context.
    for name in (
        "WORKPULL_AFTER",
        "WORKPULL_COMMAND",
        "WORKPULL_LANE",
        "WORKPULL_STATE",
        "WORKPULL_TICKET",
        "WORKPULL_TIMESTAMP",
        "WORKPULL_TO_STATE",
        "WORKPULL_TOKEN",
        "WORKPULL_TYPE",
    ):
        hook_env.pop(name, None)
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


HOOK_COMMANDS: dict[str, str] = {
    "describe": "DESCRIBE_HOOK",
    "adopt": "ADOPT_HOOK",
    "claim-ticket": "CLAIM_TICKET_HOOK",
    "prioritize": "PRIORITIZE_HOOK",
    "discard": "DISCARD_HOOK",
    "count": "COUNT_HOOK",
    "get-state": "GET_STATE_HOOK",
    "get-times": "GET_TIMES_HOOK",
    "list-intervals": "LIST_INTERVALS_HOOK",
    "list-done": "LIST_DONE_HOOK",
    "list-state": "LIST_STATE_HOOK",
    "system-move": "SYSTEM_MOVE_HOOK",
    "set-lane": "SET_LANE_HOOK",
    "finish": "FINISH_HOOK",
    "continue": "CONTINUE_HOOK",
    "stop": "STOP_HOOK",
    "get-lane": "GET_LANE_HOOK",
    "get-type": "GET_TYPE_HOOK",
    "release": "RELEASE_HOOK",
    "pre-mutation": "PRE_MUTATION_HOOK",
    "post-mutation": "POST_MUTATION_HOOK",
    "depends-on-behind": "DEPENDS_ON_BEHIND_HOOK",
}

HOOKS_CONFIG_FILENAME = "workpull-hooks.toml"


def _load_hooks_config() -> dict[str, str]:
    """Load the single backend config, if one exists.

    The file is workpull-hooks.toml in the current
    directory, or the path named by WORKPULL_HOOKS_CONFIG.
    A missing default file means env-only, unchanged; a
    missing override path refuses, because the operator
    pointed at it. A malformed file refuses before any
    hook runs, naming the offending command, so a bad
    config never half-runs a board operation.
    """
    override = os.environ.get("WORKPULL_HOOKS_CONFIG")
    path = Path(override) if override else Path(HOOKS_CONFIG_FILENAME)
    if not path.exists():
        if override:
            click.echo(f"invalid hooks config: {path} does not exist", err=True)
            raise click.exceptions.Exit(2)
        return {}
    try:
        text = path.read_text()
    except OSError as exc:
        click.echo(f"invalid hooks config: cannot read {path}: {exc}", err=True)
        raise click.exceptions.Exit(2)
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        click.echo(
            f"invalid hooks config: {path} is not valid TOML: {exc}",
            err=True,
        )
        raise click.exceptions.Exit(2)
    for key in sorted(set(doc) - {"hooks"}):
        click.echo(f"invalid hooks config: unknown key: '{key}'", err=True)
        raise click.exceptions.Exit(2)
    hooks = doc.get("hooks", {})
    if not isinstance(hooks, dict):
        click.echo("invalid hooks config: [hooks] must be a table", err=True)
        raise click.exceptions.Exit(2)
    for name in sorted(hooks):
        if name not in HOOK_COMMANDS:
            click.echo(
                f"invalid hooks config: unknown command: '{name}'",
                err=True,
            )
            raise click.exceptions.Exit(2)
        value = hooks[name]
        if not isinstance(value, str):
            click.echo(
                f"invalid hooks config: hook for '{name}' " "must be a string",
                err=True,
            )
            raise click.exceptions.Exit(2)
        if not value.strip():
            click.echo(
                f"invalid hooks config: hook for '{name}' " "must not be empty",
                err=True,
            )
            raise click.exceptions.Exit(2)
    return dict(hooks)


def _hook_command(command: str) -> str | None:
    """Resolve one hook command: env var wins, then the
    single backend config, then unset.

    The config is loaded on every resolution, so a
    malformed file refuses before any hook runs even
    when the env var would have supplied this hook.
    """
    config = _load_hooks_config()
    hook = os.environ.get(HOOK_COMMANDS[command])
    if hook:
        return hook
    return config.get(command)


def _echo_hook_failure(
    name: str,
    result: HookResult,
    secret: str | None,
    withhold_stderr: bool,
) -> None:
    # The established naming shape (design 033): the
    # hook's env var, the exit code, and its stderr.
    # Empty or whitespace-only stderr is said out loud.
    # A secret is redacted from the stderr; withheld
    # stderr is named as withheld, never printed.
    stderr = result.stderr.strip()
    if not stderr:
        click.echo(
            f"{name} failed with exit code {result.returncode}: "
            "hook wrote nothing to stderr",
            err=True,
        )
    elif withhold_stderr:
        click.echo(
            f"{name} failed with exit code {result.returncode}: "
            "hook stderr withheld because it may contain "
            "the claim token",
            err=True,
        )
    else:
        if secret:
            stderr = stderr.replace(secret, "[redacted]")
        click.echo(
            f"{name} failed with exit code {result.returncode}:\n{stderr}",
            err=True,
        )


def _raise_hook_failure(
    name: str,
    result: HookResult,
    secret: str | None = None,
    withhold_stderr: bool = False,
) -> None:
    """Refuse a failed hook, never silently (design 033).

    The refusal names the hook's env var and the exit
    code, and carries the hook's stderr. A secret
    the hook was presented is redacted from its stderr;
    the claim hook mints the token, so its stderr is
    withheld whole: it may carry a token core has
    never seen. The hook's exit code is preserved.
    """
    _echo_hook_failure(name, result, secret, withhold_stderr)
    raise click.exceptions.Exit(result.returncode)


def _mutation_hook_result(
    name: str,
    command: str,
    ticket: str | None,
    run_hook_fn: RunHook,
    clock: Clock,
) -> HookResult | None:
    # Notification, not a query (design 044): context
    # travels in WORKPULL_* env only, the hook's stdout
    # is discarded so a noisy hook cannot corrupt
    # command output scripts parse, and a claim token
    # is never part of the context. An absent hook is
    # a no-op. WORKPULL_TICKET is absent when the
    # command names no ticket: pull, and claim-ticket
    # before a ticket is chosen.
    hook = _hook_command(name)
    if not hook:
        return None
    env = {"WORKPULL_COMMAND": command, "WORKPULL_TIMESTAMP": clock()}
    if ticket is not None:
        env["WORKPULL_TICKET"] = ticket
    return run_hook_fn(hook, env)


def _pre_mutation(
    command: str,
    ticket: str | None,
    secret: str | None,
    run_hook_fn: RunHook,
    clock: Clock,
) -> None:
    """Notify before a board change lands (design 044).

    Runs after the command's validation reads and
    before any state-changing backend hook. A failure
    refuses the command in the established shape, and
    the board did not change.
    """
    result = _mutation_hook_result("pre-mutation", command, ticket, run_hook_fn, clock)
    if result is not None and result.returncode != 0:
        _raise_hook_failure("PRE_MUTATION_HOOK", result, secret=secret)


def _post_mutation(
    command: str,
    ticket: str | None,
    secret: str | None,
    run_hook_fn: RunHook,
    clock: Clock,
) -> None:
    """Notify after a board change has landed (design 044).

    Runs once per user command, after the mutation has
    fully succeeded. A failure does not un-happen the
    change: it is reported on stderr in the established
    shape and the command still succeeds, so no retry
    of a completed change is invited.
    """
    result = _mutation_hook_result("post-mutation", command, ticket, run_hook_fn, clock)
    if result is not None and result.returncode != 0:
        _echo_hook_failure("POST_MUTATION_HOOK", result, secret, False)


def _limit_error(name: str, limit: Any, minimum: int, allow_inf: bool) -> str | None:
    if isinstance(limit, bool):
        return f"invalid wip_limit: {name!r} -> {limit!r}"
    if isinstance(limit, float):
        if allow_inf and limit == float("inf"):
            return None
        return f"invalid wip_limit: {name!r} -> {limit!r}"
    if not isinstance(limit, int) or limit < minimum:
        return f"invalid wip_limit: {name!r} -> {limit!r}"
    return None


def _unknown_keys_suffix(keys: set[str], allowed: set[str]) -> str:
    unknown = sorted(keys - allowed)
    if not unknown:
        return ""
    named = ", ".join(repr(key) for key in unknown)
    noun = "key" if len(unknown) == 1 else "keys"
    return f"; unknown {noun}: {named}"


def _policies_error(
    table: Any, key: str, names: list[str], noun: str, entry_noun: str
) -> str | None:
    # The shared shape of a policies table (designs 041
    # and 045): at least one entry, each naming a
    # declared column or lane, each a non-empty list of
    # non-empty policy strings. Absence is no policies.
    if not isinstance(table, dict):
        return f"{key} must be a table"
    if not table:
        return f"{key} must declare at least one {noun}"
    if not set(table) <= set(names):
        return f"{key} must contain only declared {noun}s" + (
            _unknown_keys_suffix(set(table), set(names))
        )
    for name in names:
        if name not in table:
            continue
        entries = table[name]
        if not isinstance(entries, list):
            return f"{key} for {name!r} must be a list"
        if not entries:
            return f"{key} for {name!r} must declare at least one policy"
        for entry in entries:
            if not isinstance(entry, str) or not entry.strip():
                return f"invalid {entry_noun} for {name!r}: {entry!r}"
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
    - expedite_lane (optional): one of the declared swimlanes,
      never the default lane. The expedite lane's limit is
      exactly 1, and it stands outside the sum equality: the
      other lanes' limits sum to the working states' limits.
      An expedite ticket is exempt from state WIP limits and
      does not count in a state's count (design 025).
    - wip_limits: table with exactly one entry per state.
      Each entry is a single value: a positive integer, or
      inf for unlimited. There is no other constraint on
      the values: the backend decides them, for every state.
      The states list is in walk and display order: the
      first state is intake, the last state is the single
      terminal for all tickets, and routing between them
      is the backend's own knowledge, never described
      (design 026).
    - lane_limits: present exactly when swimlanes is present
      and lane_capacities is absent. A table with exactly
      one entry per declared lane, each a single
      non-negative integer; zero is allowed, and inf is
      rejected. A working state is a state that is neither
      the first state nor the last state. When swimlanes
      are declared, lane limits and working-state limits
      are finite, and the working states' limits sum to
      the lanes' limits, the expedite lane excluded when
      one is declared. First-state and last-state limits
      may be inf and are excluded from the sum. With no
      working state the sum does not apply.
    - lane_capacities (optional, design 027): dedicated
      per-lane capacity per working state, in place of
      lane_limits. A table with exactly one entry per
      working state, each a table with exactly one entry
      per non-expedite swimlane, each entry a single
      non-negative integer; zero is allowed, and inf is
      rejected. The slices in a working state sum to
      that state's wip limit, which is therefore finite:
      the limit is the state's dedicated WIP, what the
      lanes add up to. A lane's total is the sum of its
      slices; there is no separate lane-total cap.
      lane_limits and lane_capacities must not both be
      declared.
    - slack (optional): column slack, excess capacity
      on top of the slices, present exactly when
      lane_capacities is present. A table with exactly
      one entry per working state, each a single
      non-negative integer; zero is allowed, and inf
      is rejected. Column slack is burst capacity any
      lane in column mode may borrow (designs 027,
      047).
    - lane_slack (optional): present exactly when
      lane_capacities is present. A table with exactly
      one entry per working state, each a table with
      exactly one entry per non-expedite swimlane,
      each entry a table declaring that lane's slack
      mode in that state: mode "none" (no slack),
      mode "column" (borrows the column slack), or
      mode "lane" with a non-zero integer amount (its
      own slack, only it can borrow). Every lane
      declares a mode in every working state; the
      expedite lane declares none. A lane borrows
      from exactly one pool: its own in lane mode,
      the column's in column mode, none in none mode
      (design 047). The state's hard cap is its wip
      limit plus its column slack plus the lane-mode
      amounts.
    - lower_limits (optional, design 037): a table
      with at least one entry, each naming a declared
      state, each a single non-negative integer not
      above that state's wip limit; inf is rejected.
      A lower limit is a replenishment signal, never
      a gate: nothing refuses because a state is
      below it. States absent from the table, and a
      lower limit of zero, carry no signal.
    - types (optional, design 038): non-empty list of
      unique work item type names under the same name
      rules as states. A type is its own dimension,
      distinct from the route a ticket follows: two
      types can share one route, and measurement
      groups by type. No types key means tickets
      carry no type.
    - features (optional, design 035): a table of
      temporary toggles for features with no config
      shape of their own, each value a boolean.
      Feature names follow the same name rules as
      states. A feature not declared here, or
      declared false, is dark. An empty table
      declares nothing and is refused: omit the key
      instead.
    - policies (optional, design 041): a table
      with at least one entry, each naming a
      declared state, each a non-empty list of
      non-empty policy strings. Policies are a
      place to track what a column requires: they
      are carried and shown, never enforced. States
      absent from the table carry no policies.
    - lane_policies (optional, design 045): the
      same table keyed by lane instead of state,
      present only when swimlanes are declared.
      Lanes absent from the table carry no
      policies.
    """
    allowed_keys = {
        "states",
        "wip_limits",
        "swimlanes",
        "default_lane",
        "expedite_lane",
        "lane_limits",
        "slack",
        "lane_capacities",
        "lane_slack",
        "features",
        "lower_limits",
        "types",
        "policies",
        "lane_policies",
    }
    if not {"states", "wip_limits"} <= set(view) or not set(view) <= allowed_keys:
        return (
            "describe output must contain states and wip_limits, "
            "and may contain swimlanes, default_lane, "
            "expedite_lane, lane_limits, slack, "
            "lane_capacities, lane_slack, features, lower_limits, "
            "types, "
            "policies, and lane_policies"
        ) + _unknown_keys_suffix(set(view), allowed_keys)
    states = view["states"]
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
    if "features" in view:
        features = view["features"]
        if not isinstance(features, dict):
            return "features must be a table"
        if not features:
            return "features must declare at least one feature"
        for name in sorted(features):
            if not _STATE_NAME.match(name) or name != name.strip() or not name.strip():
                return f"invalid feature name: {name!r}"
            if not isinstance(features[name], bool):
                return f"invalid feature: {name!r} -> {features[name]!r}"
    if "types" in view:
        types = view["types"]
        if not isinstance(types, list) or not types:
            return "types must be a non-empty list"
        for work_type in types:
            if not isinstance(work_type, str):
                return f"invalid type name: {work_type!r}"
        if len(types) != len(set(types)):
            return "types must be unique"
        for work_type in types:
            if (
                not _STATE_NAME.match(work_type)
                or work_type != work_type.strip()
                or not work_type.strip()
            ):
                return f"invalid type name: {work_type!r}"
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
    if "expedite_lane" in view:
        if "swimlanes" not in view:
            return "expedite_lane requires swimlanes"
        expedite_lane = view["expedite_lane"]
        if not isinstance(expedite_lane, str):
            return f"invalid expedite_lane: {expedite_lane!r}"
        if expedite_lane not in swimlanes:
            return f"expedite_lane is not in swimlanes: {expedite_lane!r}"
        if expedite_lane == view.get("default_lane"):
            return "expedite_lane must not be the default lane"
    if "slack" in view and "swimlanes" not in view:
        return "slack requires swimlanes"
    if "lane_capacities" in view and "swimlanes" not in view:
        return "lane_capacities requires swimlanes"
    if "slack" in view and "lane_capacities" not in view:
        return "slack requires lane_capacities"
    if "lane_capacities" in view and "slack" not in view:
        return "slack is required when lane_capacities are declared"
    if "lane_slack" in view and "swimlanes" not in view:
        return "lane_slack requires swimlanes"
    if "lane_slack" in view and "lane_capacities" not in view:
        return "lane_slack requires lane_capacities"
    if "lane_limits" in view and "lane_capacities" in view:
        return "lane_limits and lane_capacities must not both be declared"
    if "lane_limits" in view and "swimlanes" not in view:
        return "lane_limits requires swimlanes"
    if "lane_policies" in view and "swimlanes" not in view:
        return "lane_policies requires swimlanes"
    if (
        "swimlanes" in view
        and "lane_limits" not in view
        and "lane_capacities" not in view
    ):
        return "lane_limits is required when swimlanes are declared"
    wip_limits = view["wip_limits"]
    if not isinstance(wip_limits, dict):
        return "wip_limits must be a table"
    if set(wip_limits) != set(states):
        return "wip_limits must contain exactly one entry per state" + (
            _unknown_keys_suffix(set(wip_limits), set(states))
        )
    for state, limit in wip_limits.items():
        error = _limit_error(state, limit, 1, True)
        if error is not None:
            return error
    if "lower_limits" in view:
        lower_limits = view["lower_limits"]
        if not isinstance(lower_limits, dict):
            return "lower_limits must be a table"
        if not lower_limits:
            return "lower_limits must declare at least one state"
        if not set(lower_limits) <= set(states):
            return "lower_limits must contain only declared states" + (
                _unknown_keys_suffix(set(lower_limits), set(states))
            )
        for state in states:
            if state not in lower_limits:
                continue
            entry = lower_limits[state]
            if entry == float("inf"):
                return f"lower limit must be finite: {state!r}"
            if isinstance(entry, bool) or not isinstance(entry, int) or entry < 0:
                return f"invalid lower limit: {state!r} -> {entry!r}"
            if entry > wip_limits[state]:
                return (
                    f"lower limit for {state!r} ({entry}) must not "
                    f"exceed its wip limit ({wip_limits[state]})"
                )
    if "policies" in view:
        error = _policies_error(view["policies"], "policies", states, "state", "policy")
        if error is not None:
            return error
    if "lane_policies" in view:
        error = _policies_error(
            view["lane_policies"], "lane_policies", swimlanes, "lane", "lane policy"
        )
        if error is not None:
            return error
    if "swimlanes" in view:
        expedite_lane = view.get("expedite_lane")
        working_states = _working_states(view)
        if "lane_capacities" in view:
            for state in working_states:
                if wip_limits[state] == float("inf"):
                    return (
                        "wip_limit must be finite when swimlanes are "
                        f"declared: {state!r}"
                    )
            capacities = view["lane_capacities"]
            if not isinstance(capacities, dict):
                return "lane_capacities must be a table"
            if set(capacities) != set(working_states):
                return (
                    "lane_capacities must contain exactly one "
                    "entry per working state"
                ) + _unknown_keys_suffix(set(capacities), set(working_states))
            slack = view["slack"]
            if not isinstance(slack, dict):
                return "slack must be a table"
            if set(slack) != set(working_states):
                return "slack must contain exactly one entry per working state" + (
                    _unknown_keys_suffix(set(slack), set(working_states))
                )
            if "lane_slack" not in view:
                return "lane_slack is required when lane_capacities are declared"
            lane_slack = view["lane_slack"]
            if not isinstance(lane_slack, dict):
                return "lane_slack must be a table"
            if set(lane_slack) != set(working_states):
                return (
                    "lane_slack must contain exactly one entry " "per working state"
                ) + _unknown_keys_suffix(set(lane_slack), set(working_states))
            sliced_lanes = [lane for lane in swimlanes if lane != expedite_lane]
            for state in working_states:
                slices = capacities[state]
                if not isinstance(slices, dict):
                    return f"lane capacities for {state!r} must be a table"
                if set(slices) != set(sliced_lanes):
                    return (
                        f"lane capacities for {state!r} must contain "
                        "exactly one entry per swimlane"
                    ) + _unknown_keys_suffix(set(slices), set(sliced_lanes))
                for lane in sliced_lanes:
                    entry = slices[lane]
                    if entry == float("inf"):
                        return (
                            f"lane capacity must be finite: " f"{state!r} -> {lane!r}"
                        )
                    if (
                        isinstance(entry, bool)
                        or not isinstance(entry, int)
                        or entry < 0
                    ):
                        return (
                            f"invalid lane capacity: "
                            f"{state!r} -> {lane!r} -> {entry!r}"
                        )
                slack_entry = slack[state]
                if slack_entry == float("inf"):
                    return f"slack must be finite: {state!r}"
                if (
                    isinstance(slack_entry, bool)
                    or not isinstance(slack_entry, int)
                    or slack_entry < 0
                ):
                    return f"invalid slack: {state!r} -> {slack_entry!r}"
                modes = lane_slack[state]
                if not isinstance(modes, dict):
                    return f"lane slack for {state!r} must be a table"
                for lane in sliced_lanes:
                    if lane not in modes:
                        return (
                            f"lane {lane!r} must declare a slack " f"mode in {state!r}"
                        )
                if set(modes) != set(sliced_lanes):
                    return (
                        f"lane slack for {state!r} must contain "
                        "exactly one entry per swimlane"
                    ) + _unknown_keys_suffix(set(modes), set(sliced_lanes))
                for lane in sliced_lanes:
                    entry = modes[lane]
                    if not isinstance(entry, dict) or entry.get("mode") not in (
                        "none",
                        "column",
                        "lane",
                    ):
                        return (
                            f"invalid lane slack: {state!r} -> "
                            f"{lane!r} -> {entry!r}"
                        )
                    if entry["mode"] == "lane":
                        if set(entry) != {"mode", "amount"}:
                            return (
                                f"invalid lane slack: {state!r} -> "
                                f"{lane!r} -> {entry!r}"
                            )
                        amount = entry["amount"]
                        if amount == float("inf"):
                            return (
                                f"lane slack amount must be finite: "
                                f"{state!r} -> {lane!r}"
                            )
                        if isinstance(amount, bool) or not isinstance(amount, int):
                            return (
                                f"invalid lane slack: {state!r} -> "
                                f"{lane!r} -> {entry!r}"
                            )
                        if amount == 0:
                            return (
                                "lane slack amount must be non-zero: "
                                f"{state!r} -> {lane!r}"
                            )
                        if amount < 0:
                            return (
                                f"invalid lane slack: {state!r} -> "
                                f"{lane!r} -> {entry!r}"
                            )
                    elif set(entry) != {"mode"}:
                        return (
                            f"invalid lane slack: {state!r} -> "
                            f"{lane!r} -> {entry!r}"
                        )
                slice_sum = sum(slices[lane] for lane in sliced_lanes)
                if slice_sum != wip_limits[state]:
                    return (
                        f"sum of lane capacities in {state!r} "
                        f"({slice_sum}) must equal the state's wip "
                        f"limit ({wip_limits[state]})"
                    )
            return None
        lane_limits = view["lane_limits"]
        if not isinstance(lane_limits, dict):
            return "lane_limits must be a table"
        if set(lane_limits) != set(swimlanes):
            return "lane_limits must contain exactly one entry per swimlane" + (
                _unknown_keys_suffix(set(lane_limits), set(swimlanes))
            )
        for lane in swimlanes:
            entry = lane_limits[lane]
            if entry == float("inf"):
                return (
                    "wip_limit must be finite when swimlanes are " f"declared: {lane!r}"
                )
            error = _limit_error(lane, entry, 0, False)
            if error is not None:
                return error
        if expedite_lane is not None and lane_limits[expedite_lane] != 1:
            return f"expedite lane limit must be 1: {expedite_lane!r}"
        for state in working_states:
            if wip_limits[state] == float("inf"):
                return (
                    "wip_limit must be finite when swimlanes are "
                    f"declared: {state!r}"
                )
        if working_states:
            lane_sum = sum(
                lane_limits[lane] for lane in swimlanes if lane != expedite_lane
            )
            state_sum = sum(wip_limits[state] for state in working_states)
            if lane_sum != state_sum:
                if expedite_lane is not None:
                    return (
                        "sum of lane limits excluding the expedite lane "
                        f"({lane_sum}) must equal sum of working-state "
                        f"limits ({state_sum})"
                    )
                return (
                    f"sum of lane limits ({lane_sum}) must equal "
                    f"sum of working-state limits ({state_sum})"
                )
    return None


def _working_states(view: dict[str, Any]) -> list[str]:
    # A working state is neither the first state in describe
    # order nor the last. The first state is intake and the
    # last state is the single terminal for all tickets.
    return view["states"][1:-1]


def _state_cap(state: str, view: dict[str, Any]) -> float:
    # The hard cap on a state's count: its wip limit, plus
    # its column slack and the lane-mode amounts under
    # lane capacities, where slack is excess capacity
    # declared on top of the dedicated WIP the slices sum
    # to (designs 027, 047). Slices bind in the
    # working states only, so other states keep their
    # declared limit.
    limit = view["wip_limits"][state]
    if "lane_capacities" in view and state in _working_states(view):
        lane_amounts = sum(
            entry["amount"]
            for entry in view["lane_slack"][state].values()
            if entry["mode"] == "lane"
        )
        return limit + view["slack"][state] + lane_amounts
    return limit


def _below_lower_limit(state: str, count: int, view: dict[str, Any]) -> int | None:
    # The declared lower limit a state is below, or
    # None: no lower_limits table, no entry for the
    # state, or the count has reached it. A lower
    # limit is a replenishment signal, never a gate
    # (design 037); this only decides the signal.
    lower = view.get("lower_limits", {}).get(state)
    if lower is None or not count < lower:
        return None
    return lower


def format_describe(view: dict[str, Any]) -> str:
    """Render a validated view in normalized TOML, no raw hook text.

    State, lane, and feature names are validated to letters,
    digits, space, hyphen, and underscore only, so
    double-quoting them needs no escaping.
    """
    quoted = ", ".join(f'"{state}"' for state in view["states"])
    lines = [f"states = [{quoted}]"]
    if "types" in view:
        quoted_types = ", ".join(f'"{work_type}"' for work_type in view["types"])
        lines.append(f"types = [{quoted_types}]")
    if "swimlanes" in view:
        quoted_lanes = ", ".join(f'"{lane}"' for lane in view["swimlanes"])
        lines.append(f"swimlanes = [{quoted_lanes}]")
    if "default_lane" in view:
        lines.append(f'default_lane = "{view["default_lane"]}"')
    if "expedite_lane" in view:
        lines.append(f'expedite_lane = "{view["expedite_lane"]}"')
    lines.append("")
    lines.append("[wip_limits]")
    for state in view["states"]:
        limit = view["wip_limits"][state]
        rendered = "inf" if limit == float("inf") else str(limit)
        lines.append(f'"{state}" = {rendered}')
    if "lower_limits" in view:
        lines.append("")
        lines.append("[lower_limits]")
        for state in view["states"]:
            if state in view["lower_limits"]:
                lines.append(f'"{state}" = {view["lower_limits"][state]}')
    if "policies" in view:
        lines.append("")
        lines.append("[policies]")
        for state in view["states"]:
            if state in view["policies"]:
                rendered = ", ".join(
                    json.dumps(entry) for entry in view["policies"][state]
                )
                lines.append(f'"{state}" = [{rendered}]')
    if "lane_policies" in view:
        lines.append("")
        lines.append("[lane_policies]")
        for lane in view["swimlanes"]:
            if lane in view["lane_policies"]:
                rendered = ", ".join(
                    json.dumps(entry) for entry in view["lane_policies"][lane]
                )
                lines.append(f'"{lane}" = [{rendered}]')
    if "lane_capacities" in view:
        expedite_lane = view.get("expedite_lane")
        sliced_lanes = [lane for lane in view["swimlanes"] if lane != expedite_lane]
        for state in _working_states(view):
            lines.append("")
            lines.append(f'[lane_capacities."{state}"]')
            for lane in sliced_lanes:
                lines.append(f'"{lane}" = {view["lane_capacities"][state][lane]}')
        if not _working_states(view):
            lines.append("")
            lines.append("[lane_capacities]")
        lines.append("")
        lines.append("[slack]")
        for state in _working_states(view):
            lines.append(f'"{state}" = {view["slack"][state]}')
        for state in _working_states(view):
            for lane in sliced_lanes:
                entry = view["lane_slack"][state][lane]
                lines.append("")
                lines.append(f'[lane_slack."{state}"."{lane}"]')
                lines.append(f'mode = "{entry["mode"]}"')
                if entry["mode"] == "lane":
                    lines.append(f'amount = {entry["amount"]}')
    elif "swimlanes" in view:
        lines.append("")
        lines.append("[lane_limits]")
        for lane in view["swimlanes"]:
            lines.append(f'"{lane}" = {view["lane_limits"][lane]}')
    if "features" in view:
        lines.append("")
        lines.append("[features]")
        for name in sorted(view["features"]):
            rendered = "true" if view["features"][name] else "false"
            lines.append(f'"{name}" = {rendered}')
    return "\n".join(lines)


def _close_claim_file_quietly(claim_file: ClaimFile) -> None:
    try:
        claim_file.stream.close()
    except OSError:
        pass


def claim_ticket(
    state: str, claim_file: ClaimFile, run_hook_fn: RunHook, clock: Clock
) -> None:
    """Claim a single ticket in a state.

    The claim TOML (ticket and token) goes to the claim
    file; stdout carries only the ticket id. The token is a
    bearer credential while the claim lives, so it never
    appears in stdout, argv, logs, or transcripts.
    """
    try:
        hook = _hook_command("claim-ticket")
        if not hook:
            click.echo("CLAIM_TICKET_HOOK is not set", err=True)
            raise click.exceptions.Exit(2)
        _pre_mutation("claim-ticket", None, None, run_hook_fn, clock)
        result = run_hook_fn(
            hook, {"WORKPULL_STATE": state, "WORKPULL_TIMESTAMP": clock()}
        )
        if result.returncode != 0:
            _raise_hook_failure("CLAIM_TICKET_HOOK", result, withhold_stderr=True)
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
            click.echo(
                "invalid claim-ticket output: expected ticket and token"
                + _unknown_keys_suffix(set(claim), {"ticket", "token"}),
                err=True,
            )
            raise click.exceptions.Exit(2)
    except click.exceptions.Exit:
        _close_claim_file_quietly(claim_file)
        claim_file.path.unlink(missing_ok=True)
        raise
    try:
        claim_file.stream.write(result.stdout.strip() + "\n")
        claim_file.stream.flush()
        claim_file.stream.close()
    except OSError as exc:
        _close_claim_file_quietly(claim_file)
        click.echo(
            f"claim succeeded for ticket {claim['ticket']!r} but writing "
            f"the claim file failed: {exc.strerror or exc}",
            err=True,
        )
        raise click.exceptions.Exit(2)
    click.echo(claim["ticket"])
    _post_mutation("claim-ticket", None, claim["token"], run_hook_fn, clock)


def describe(run_hook_fn: RunHook) -> None:
    """Describe a backend's states and limits."""
    hook = _hook_command("describe")
    if not hook:
        click.echo("DESCRIBE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {})
    if result.returncode != 0:
        _raise_hook_failure("DESCRIBE_HOOK", result)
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
    """Workpull: describe a backend's states and limits.

    Composition root: this is where the real run_hook is
    wired in. A caller that already supplied a run_hook,
    in ctx.obj, keeps it, so tests can inject a fake.
    """
    if ctx.obj is None:
        empty_obj: dict[str, Any] = {}
        ctx.obj = empty_obj
    ctx.obj.setdefault("run_hook", run_hook)
    ctx.obj.setdefault("clock", _utc_now)


def _validate_adopt_type(work_type: str | None, view: dict[str, Any]) -> None:
    # Type is set at adopt, and only there (design
    # 038): declared types make the argument required
    # and checked against the declaration; no declared
    # types make it refused, so a type is never carried
    # by a board that does not declare the dimension.
    if "types" in view:
        if work_type is None:
            click.echo(
                "adopt refused: a type is required when describe " "declares types",
                err=True,
            )
            raise click.exceptions.Exit(2)
        if work_type not in view["types"]:
            click.echo(
                f"adopt refused: {work_type!r} is not a declared type",
                err=True,
            )
            raise click.exceptions.Exit(2)
    elif work_type is not None:
        click.echo(
            "adopt refused: type must be omitted when describe " "declares no types",
            err=True,
        )
        raise click.exceptions.Exit(2)


def _validate_adopt_lane(lane: str, view: dict[str, Any]) -> None:
    if "swimlanes" in view:
        if lane not in view["swimlanes"]:
            click.echo(f"adopt refused: {lane!r} is not a declared swimlane", err=True)
            raise click.exceptions.Exit(2)
    elif lane != NO_LANE:
        click.echo(
            "adopt refused: lane must be WORKPULL_NO_LANE when "
            "describe declares no swimlanes",
            err=True,
        )
        raise click.exceptions.Exit(2)


def _adopt_target_state(
    ticket: str, lane: str, view: dict[str, Any], run_hook_fn: RunHook
) -> str | None:
    """The state an in-progress ticket enters, or None for first-state adopt."""
    get_state_hook = _hook_command("get-state")
    if not get_state_hook:
        return None
    result = run_hook_fn(get_state_hook, {"WORKPULL_TICKET": ticket})
    if result.returncode != 0:
        return None
    state = result.stdout.strip()
    if not state:
        click.echo("get-state hook returned no state", err=True)
        raise click.exceptions.Exit(2)
    if state not in view["wip_limits"]:
        click.echo(f"adopt refused: {state!r} is not in describe", err=True)
        raise click.exceptions.Exit(2)
    if state == view["states"][0]:
        return None
    counts = _fetch_counts(state, view, run_hook_fn)
    if lane != view.get("expedite_lane") and not counts.count < _state_cap(state, view):
        click.echo(f"adopt refused: {state!r} is at its limit", err=True)
        raise click.exceptions.Exit(2)
    if "swimlanes" in view and state in _working_states(view):
        if lane == view.get("default_lane"):
            click.echo(
                "adopt refused: ticket cannot start in the default lane", err=True
            )
            raise click.exceptions.Exit(2)
        if "lane_capacities" in view and lane != view.get("expedite_lane"):
            if not _slice_room(state, lane, counts, view):
                click.echo(
                    f"adopt refused: lane {lane!r} has no room in {state!r}",
                    err=True,
                )
                raise click.exceptions.Exit(2)
        else:
            totals = _lane_totals(view, {state: counts}, run_hook_fn)
            lane_limit = 1 if "lane_capacities" in view else view["lane_limits"][lane]
            if not totals[lane] < lane_limit:
                click.echo(
                    f"adopt refused: lane {lane!r} is at its limit",
                    err=True,
                )
                raise click.exceptions.Exit(2)
    return state


def adopt(
    ticket: str,
    lane: str,
    work_type: str | None,
    run_hook_fn: RunHook,
    clock: Clock,
) -> None:
    """Adopt a ticket."""
    hook = _hook_command("adopt")
    if not hook:
        click.echo("ADOPT_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    view = _fetch_describe_view(run_hook_fn)
    _validate_adopt_lane(lane, view)
    _validate_adopt_type(work_type, view)
    to_state = _adopt_target_state(ticket, lane, view, run_hook_fn)
    # Adopt ranks the ticket at once (design 048): core
    # calls the prioritize hook with WORKPULL_BOTTOM
    # after the adopt hook, so no ticket travels the
    # board unranked. Refuse before any mutation when
    # the board sets no prioritize hook.
    prioritize_hook = _hook_command("prioritize")
    if not prioritize_hook:
        click.echo("PRIORITIZE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    hook_env = {
        "WORKPULL_TICKET": ticket,
        "WORKPULL_LANE": lane,
        "WORKPULL_TIMESTAMP": clock(),
    }
    if work_type is not None:
        hook_env["WORKPULL_TYPE"] = work_type
    if to_state is not None:
        hook_env["WORKPULL_TO_STATE"] = to_state
    _pre_mutation("adopt", ticket, None, run_hook_fn, clock)
    result = run_hook_fn(hook, hook_env)
    if result.returncode != 0:
        _raise_hook_failure("ADOPT_HOOK", result)
    ticket_id = result.stdout.strip()
    if not ticket_id:
        click.echo("adopt hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)
    rank_result = run_hook_fn(
        prioritize_hook,
        {"WORKPULL_TICKET": ticket, "WORKPULL_AFTER": "WORKPULL_BOTTOM"},
    )
    if rank_result.returncode != 0:
        _raise_hook_failure("PRIORITIZE_HOOK", rank_result)
    if not rank_result.stdout.strip():
        click.echo("prioritize hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)
    click.echo(ticket_id)
    _post_mutation("adopt", ticket, None, run_hook_fn, clock)


def prioritize(ticket: str, after: str, run_hook_fn: RunHook, clock: Clock) -> None:
    """Move a ticket to a new priority."""
    hook = _hook_command("prioritize")
    if not hook:
        click.echo("PRIORITIZE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    _pre_mutation("prioritize", ticket, None, run_hook_fn, clock)
    result = run_hook_fn(hook, {"WORKPULL_TICKET": ticket, "WORKPULL_AFTER": after})
    if result.returncode != 0:
        _raise_hook_failure("PRIORITIZE_HOOK", result)
    ticket_id = result.stdout.strip()
    if not ticket_id:
        click.echo("prioritize hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)
    click.echo(ticket_id)
    _post_mutation("prioritize", ticket, None, run_hook_fn, clock)


def discard(
    ticket: str, token_file: TextIO, run_hook_fn: RunHook, clock: Clock
) -> None:
    """Discard a ticket."""
    token = read_token(ticket, token_file)
    hook = _hook_command("discard")
    if not hook:
        click.echo("DISCARD_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    _pre_mutation("discard", ticket, token, run_hook_fn, clock)
    result = run_hook_fn(
        hook,
        {
            "WORKPULL_TICKET": ticket,
            "WORKPULL_TOKEN": token,
            "WORKPULL_TIMESTAMP": clock(),
        },
    )
    if result.returncode != 0:
        _raise_hook_failure("DISCARD_HOOK", result, secret=token)
    ticket_id = result.stdout.strip()
    if not ticket_id:
        click.echo("discard hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)
    click.echo(ticket_id)
    _post_mutation("discard", ticket, token, run_hook_fn, clock)


def _is_count_value(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value >= 0


def validate_count(counts: dict[str, Any], view: dict[str, Any]) -> str | None:
    """Validate a parsed count document. Returns an error string or None.

    Contract, for hook authors: count for one state, a
    non-negative integer: the tickets in that state,
    expedite-lane tickets excluded when an expedite lane
    is declared (design 025). Plus a lanes breakdown of
    per-lane counts within that state when describe
    declares swimlanes, the expedite lane's count
    included. The breakdown names exactly the declared
    swimlanes. With lane_limits, the lane limit binds
    the sum of a lane's counts over the working states,
    which core computes. With lane_capacities there is
    no lane limit: core reads a lane's count in a
    working state against its capacity slice there and
    derives the seats borrowed from each slack pool
    from counts over the slices, split by mode
    (designs 027, 047). Shape is
    validated; the numbers are the backend's, and no
    sum against the total is checked.
    An empty view means no describe was fetched, and only
    the shape is validated. The document is always a
    dict: tomllib.loads returns a dict for every input,
    so no non-dict check is needed.
    """
    if set(counts) not in ({"count"}, {"count", "lanes"}) or not _is_count_value(
        counts["count"]
    ):
        return "invalid count output: expected count" + _unknown_keys_suffix(
            set(counts), {"count", "lanes"}
        )
    breakdown_suffix = ""
    if view and "lanes" in counts:
        if "swimlanes" in view:
            if isinstance(counts["lanes"], dict):
                breakdown_suffix = _unknown_keys_suffix(
                    set(counts["lanes"]), set(view["swimlanes"])
                )
        else:
            breakdown_suffix = _unknown_keys_suffix({"lanes"}, set())
    if "lanes" in counts:
        lanes = counts["lanes"]
        if not isinstance(lanes, dict) or any(
            not _is_count_value(entry) for entry in lanes.values()
        ):
            return "invalid count output: invalid lanes breakdown" + breakdown_suffix
    if view:
        if "swimlanes" in view:
            if "lanes" not in counts:
                return "invalid count output: invalid lanes breakdown"
            if set(counts["lanes"]) != set(view["swimlanes"]):
                return (
                    "invalid count output: invalid lanes breakdown" + breakdown_suffix
                )
        elif "lanes" in counts:
            return "invalid count output: invalid lanes breakdown" + breakdown_suffix
    return None


def count(state: str, run_hook_fn: RunHook) -> None:
    """Count tickets in a state."""
    # Describe is fetched only when its hook is set, so a
    # setup with no describe hook keeps counting exactly
    # as before, shape only; the required-or-rejected
    # lanes rule is enforced wherever counts feed a
    # capacity decision, where describe is already fetched.
    view = _fetch_describe_view(run_hook_fn) if _hook_command("describe") else {}
    hook = _hook_command("count")
    if not hook:
        click.echo("COUNT_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_STATE": state})
    if result.returncode != 0:
        _raise_hook_failure("COUNT_HOOK", result)
    try:
        counts = tomllib.loads(result.stdout)
    except tomllib.TOMLDecodeError as exc:
        click.echo(f"count hook output is not valid TOML: {exc}", err=True)
        raise click.exceptions.Exit(2)
    error = validate_count(counts, view)
    if error:
        click.echo(error, err=True)
        raise click.exceptions.Exit(2)
    if "lane_capacities" in view:
        # Under capacities core renders the count: the
        # backend's numbers, plus the seats borrowed from
        # each slack pool, derived from the breakdown
        # against describe and split by mode — the
        # slack-usage readout for tuning the reservation
        # (designs 027, 047). Slices bind in the working
        # states only, so the borrowed figures appear
        # there only.
        state_counts = StateCounts(count=counts["count"], lanes=counts.get("lanes", {}))
        entries = ", ".join(
            f'"{lane}" = {state_counts.lanes[lane]}' for lane in view["swimlanes"]
        )
        lines = [f"count = {state_counts.count}", f"lanes = {{{entries}}}"]
        if state in _working_states(view):
            borrowed = _borrowed_seats(state, state_counts, view)
            lines.append(f"slack_borrowed = {borrowed}")
            lines.append(
                f"lane_slack_borrowed = "
                f"{_lane_slack_borrowed(state, state_counts, view)}"
            )
        if state in view.get("lower_limits", {}):
            below = _below_lower_limit(state, state_counts.count, view)
            lines.append(f"below_lower_limit = {'true' if below else 'false'}")
        click.echo("\n".join(lines))
        return
    if state in view.get("lower_limits", {}):
        # The signal rides after the backend's own
        # count output, derived from describe: true
        # exactly when the count is below the state's
        # declared lower limit (design 037).
        below = _below_lower_limit(state, counts["count"], view)
        click.echo(
            result.stdout.strip()
            + f"\nbelow_lower_limit = {'true' if below else 'false'}"
        )
        return
    click.echo(result.stdout.strip())


def get_state(ticket: str, run_hook_fn: RunHook) -> None:
    """Get a ticket's current state."""
    hook = _hook_command("get-state")
    if not hook:
        click.echo("GET_STATE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_TICKET": ticket})
    if result.returncode != 0:
        _raise_hook_failure("GET_STATE_HOOK", result)
    state = result.stdout.strip()
    if not state:
        click.echo("get-state hook returned no state", err=True)
        raise click.exceptions.Exit(2)
    click.echo(state)


def get_type(ticket: str, run_hook_fn: RunHook) -> None:
    """Get a ticket's work item type."""
    view = _fetch_describe_view(run_hook_fn)
    if "types" not in view:
        click.echo("get-type refused: describe declares no types", err=True)
        raise click.exceptions.Exit(2)
    hook = _hook_command("get-type")
    if not hook:
        click.echo("GET_TYPE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_TICKET": ticket})
    if result.returncode != 0:
        _raise_hook_failure("GET_TYPE_HOOK", result)
    work_type = result.stdout.strip()
    if not work_type:
        click.echo("get-type hook returned no type", err=True)
        raise click.exceptions.Exit(2)
    if work_type not in view["types"]:
        click.echo(
            f"get-type hook returned a type not in describe: {work_type!r}",
            err=True,
        )
        raise click.exceptions.Exit(2)
    click.echo(work_type)


def _fetch_current_state(ticket: str, run_hook_fn: RunHook) -> str:
    hook = _hook_command("get-state")
    if not hook:
        click.echo("GET_STATE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_TICKET": ticket})
    if result.returncode != 0:
        _raise_hook_failure("GET_STATE_HOOK", result)
    state = result.stdout.strip()
    if not state:
        click.echo("get-state hook returned no state", err=True)
        raise click.exceptions.Exit(2)
    return state


def _fetch_describe_view(run_hook_fn: RunHook) -> dict[str, Any]:
    hook = _hook_command("describe")
    if not hook:
        click.echo("DESCRIBE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {})
    if result.returncode != 0:
        _raise_hook_failure("DESCRIBE_HOOK", result)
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


class StateCounts(NamedTuple):
    count: int
    lanes: dict[str, int]


class StateTicket(NamedTuple):
    ticket: str
    substate: str
    lane: str
    entered: str | None = None
    work_type: str | None = None


def _fetch_lane(ticket: str, view: dict[str, Any], run_hook_fn: RunHook) -> str | None:
    # Caller guarantees describe declares swimlanes: the
    # hook is called only then, so a lane-free backend
    # never sees it. A non-zero exit means the ticket
    # reports no lane; the caller decides what that means.
    hook = _hook_command("get-lane")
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


def _borrowed_seats(state: str, counts: StateCounts, view: dict[str, Any]) -> int:
    # Caller guarantees describe declares lane capacities
    # and the state is a working state. A column-mode lane
    # over its slice borrows the excess from the column
    # slack; borrowed seats are that excess summed over
    # the column-mode lanes (design 047).
    slices = view["lane_capacities"][state]
    modes = view["lane_slack"][state]
    return sum(
        max(0, counts.lanes[lane] - slices[lane])
        for lane in slices
        if modes[lane]["mode"] == "column"
    )


def _lane_slack_borrowed(state: str, counts: StateCounts, view: dict[str, Any]) -> int:
    # Seats lane-mode lanes borrow from their own slack:
    # each such lane's excess over its slice, summed.
    slices = view["lane_capacities"][state]
    modes = view["lane_slack"][state]
    return sum(
        max(0, counts.lanes[lane] - slices[lane])
        for lane in slices
        if modes[lane]["mode"] == "lane"
    )


def _unused_slack(state: str, counts: StateCounts, view: dict[str, Any]) -> int:
    # Caller guarantees describe declares lane capacities.
    # Unused column slack in a state is the column slack
    # minus the seats column-mode lanes already borrow
    # there (design 047).
    return view["slack"][state] - _borrowed_seats(state, counts, view)


def _slice_room(
    state: str, lane: str, counts: StateCounts, view: dict[str, Any]
) -> bool:
    # Caller guarantees describe declares lane capacities
    # and the lane is not the expedite lane, which has no
    # slice. A lane has room in a state when its own slice
    # is not full, or when the one pool its slack mode
    # names has room: its own amount in lane mode, unused
    # column slack in column mode, never in none mode
    # (designs 027, 047). No double dips.
    if counts.lanes[lane] < view["lane_capacities"][state][lane]:
        return True
    entry = view["lane_slack"][state][lane]
    if entry["mode"] == "none":
        return False
    if entry["mode"] == "lane":
        return (
            counts.lanes[lane] < view["lane_capacities"][state][lane] + entry["amount"]
        )
    return _unused_slack(state, counts, view) > 0


def _lane_totals(
    view: dict[str, Any],
    known_counts: dict[str, StateCounts],
    run_hook_fn: RunHook,
) -> dict[str, int]:
    # Caller guarantees describe declares swimlanes. A lane
    # total is the sum of the lane's per-state counts over
    # the working states; counts already fetched for a
    # working state are reused, the rest are fetched here.
    totals = {lane: 0 for lane in view["swimlanes"]}
    for state in _working_states(view):
        counts = known_counts.get(state)
        if counts is None:
            counts = _fetch_counts(state, view, run_hook_fn)
        for lane in view["swimlanes"]:
            totals[lane] += counts.lanes[lane]
    return totals


def _fetch_counts(
    to_state: str, view: dict[str, Any], run_hook_fn: RunHook
) -> StateCounts:
    hook = _hook_command("count")
    if not hook:
        click.echo("COUNT_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_STATE": to_state})
    if result.returncode != 0:
        _raise_hook_failure("COUNT_HOOK", result)
    try:
        counts = tomllib.loads(result.stdout)
    except tomllib.TOMLDecodeError as exc:
        click.echo(f"count hook output is not valid TOML: {exc}", err=True)
        raise click.exceptions.Exit(2)
    error = validate_count(counts, view)
    if error:
        click.echo(error, err=True)
        raise click.exceptions.Exit(2)
    return StateCounts(count=counts["count"], lanes=counts.get("lanes", {}))


def validate_list_state(doc: dict[str, Any], view: dict[str, Any]) -> str | None:
    """Validate a parsed list-state document. Returns an error string or None.

    Contract, for hook authors: exactly tickets, a list of
    tables, each one ticket in the named state. Each table
    has id, a non-empty string, substate, one of
    wait, in_work, done, and lane when describe declares
    swimlanes, naming a declared swimlane; a board with
    no swimlanes takes no lane key. An entry may also
    carry entered, the timestamp the ticket entered
    this state, in the stamp shape of design 029; a
    backend with no recorded entry omits it and the
    ticket renders without an age (design 034). When
    describe declares types, an entry may carry type,
    naming a declared type; a ticket adopted before
    types were declared carries none and renders
    without one. A board with no types takes no type
    key (design 038). No
    ticket id appears
    twice in one state's answer. Within a sub-state the
    tickets are in priority order, highest first; core
    preserves the order it is given. The count is never
    cross-checked against the list: count excludes
    expedite-lane tickets, the list includes them.
    """
    if set(doc) != {"tickets"} or not isinstance(doc["tickets"], list):
        return "invalid list-state output: expected tickets" + (
            _unknown_keys_suffix(set(doc), {"tickets"})
        )
    seen: set[str] = set()
    for entry in doc["tickets"]:
        if not isinstance(entry, dict):
            return "invalid list-state output: expected tickets"
        if "swimlanes" in view:
            required_entry_keys = {"id", "substate", "lane"}
            expected_entry_keys = "id, substate, lane"
        else:
            required_entry_keys = {"id", "substate"}
            expected_entry_keys = "id, substate"
        allowed_entry_keys = required_entry_keys | {"entered"}
        if "types" in view:
            allowed_entry_keys = allowed_entry_keys | {"type"}
        if not required_entry_keys <= set(entry) <= allowed_entry_keys:
            return (
                f"invalid list-state output: expected {expected_entry_keys}"
            ) + _unknown_keys_suffix(set(entry), allowed_entry_keys)
        if not isinstance(entry["id"], str) or not entry["id"]:
            return "invalid list-state output: invalid ticket id"
        if entry["substate"] not in ("wait", "in_work", "done"):
            return "invalid list-state output: invalid substate"
        if "swimlanes" in view and entry["lane"] not in view["swimlanes"]:
            return "invalid list-state output: invalid lane"
        if "entered" in entry and not _is_timestamp(entry["entered"]):
            return "invalid list-state output: invalid entered"
        if "type" in entry and entry["type"] not in view.get("types", []):
            return "invalid list-state output: invalid type"
        if entry["id"] in seen:
            return "invalid list-state output: duplicate ticket id"
        seen.add(entry["id"])
    return None


def _fetch_list_state(
    state: str, view: dict[str, Any], run_hook_fn: RunHook
) -> list[StateTicket]:
    hook = _hook_command("list-state")
    if not hook:
        click.echo("LIST_STATE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_STATE": state})
    if result.returncode != 0:
        _raise_hook_failure("LIST_STATE_HOOK", result)
    try:
        doc = tomllib.loads(result.stdout)
    except tomllib.TOMLDecodeError as exc:
        click.echo(f"list-state hook output is not valid TOML: {exc}", err=True)
        raise click.exceptions.Exit(2)
    error = validate_list_state(doc, view)
    if error:
        click.echo(error, err=True)
        raise click.exceptions.Exit(2)
    tickets: list[StateTicket] = []
    for entry in doc["tickets"]:
        tickets.append(
            StateTicket(
                ticket=entry["id"],
                substate=entry["substate"],
                lane=entry.get("lane", NO_LANE),
                entered=entry.get("entered"),
                work_type=entry.get("type"),
            )
        )
    return tickets


DEFAULT_STYLE = """table.board { border-collapse: collapse; }
table.board th, table.board td { border: 1px solid #888; padding: 4px; vertical-align: top; }
th.at-limit { background: #f8d7da; }
.substate-name { font-weight: bold; }
.substate ul { margin: 0; padding-left: 16px; }
.collapse-toggle { margin-right: 4px; }
th.collapsed, td.collapsed { width: 1%; }
td.collapsed .substate { display: none; }
.age { color: #666; }"""

# Collapse/expand for infinite-limit columns (design
# 032). Static text: no hook value is interpolated
# into the script; it reads the state name from the
# header cell's data-state attribute and compares
# dataset values, so no name is ever spliced into a
# selector or a string literal. The choice persists
# in localStorage keyed by state name. Without
# JavaScript every column renders expanded.
COLLAPSE_SCRIPT = """<script>
(function () {
  var buttons = document.querySelectorAll(".collapse-toggle");
  function setCollapsed(state, collapsed) {
    document.querySelectorAll("[data-state]").forEach(function (cell) {
      if (cell.dataset.state === state) {
        cell.classList.toggle("collapsed", collapsed);
      }
    });
  }
  buttons.forEach(function (button) {
    var state = button.closest("th").dataset.state;
    var key = "workpull-board-collapsed:" + state;
    function apply(collapsed) {
      setCollapsed(state, collapsed);
      button.setAttribute("aria-expanded", String(!collapsed));
      button.textContent = collapsed ? "+" : "-";
    }
    var stored = null;
    try {
      stored = window.localStorage.getItem(key);
    } catch (error) {
      stored = null;
    }
    apply(stored === "collapsed");
    button.addEventListener("click", function () {
      var collapsed = button.getAttribute("aria-expanded") === "true";
      apply(collapsed);
      try {
        window.localStorage.setItem(key, collapsed ? "collapsed" : "expanded");
      } catch (error) {}
    });
  });
})();
</script>"""

_SUBSTATE_NAMES = {"wait": "wait", "in_work": "in work", "done": "done"}
_SUBSTATE_CLASSES = {"wait": "wait", "in_work": "in-work", "done": "done"}


def _lane_limit(view: dict[str, Any], lane: str) -> int:
    # The number a lane's working-state total counts
    # against on the board: its declared lane limit, or
    # under lane capacities the sum of its slices over
    # the working states (design 027). The expedite lane
    # has no slice; its limit is 1.
    if "lane_limits" in view:
        return view["lane_limits"][lane]
    if lane == view.get("expedite_lane"):
        return 1
    return sum(view["lane_capacities"][state][lane] for state in _working_states(view))


def _board_header_row(view: dict[str, Any], counts: dict[str, StateCounts]) -> str:
    cells = []
    if "swimlanes" in view:
        cells.append('<th class="corner"></th>')
    for state in view["states"]:
        # The header counts against the state's hard cap:
        # its wip limit, plus its column slack and the
        # lane-mode amounts under lane capacities (designs
        # 027, 047), the same cap the capacity gates use.
        cap = _state_cap(state, view)
        rendered = "inf" if cap == float("inf") else str(cap)
        at_limit = cap != float("inf") and not counts[state].count < cap
        cls = "state at-limit" if at_limit else "state"
        # Below its declared lower limit the header
        # carries the replenishment signal (design
        # 037): a marker class and the limit named,
        # so a starving column reads at a glance. At
        # or above the lower limit, and on boards
        # declaring none, the header is unchanged.
        below = _below_lower_limit(state, counts[state].count, view)
        if below is not None:
            cls += " below-lower-limit"
        signal = (
            f' <span class="lower-limit">below lower limit {below}</span>'
            if below is not None
            else ""
        )
        # A column with no finite cap collapses to its
        # header (design 032): the header cell and every
        # body cell in the column carry the state name
        # in data-state, and the header carries the
        # toggle button. Finite columns are unchanged.
        if cap == float("inf"):
            escaped = html.escape(state, quote=True)
            cells.append(
                f'<th class="{cls} collapsible" data-state="{escaped}">'
                '<button type="button" class="collapse-toggle" '
                'aria-expanded="true" '
                f'aria-label="Collapse or expand the {escaped} column">-</button>'
                f"{html.escape(state)} "
                f'<span class="wip">{counts[state].count}/{rendered}</span>'
                f"{signal}</th>"
            )
        else:
            cells.append(
                f'<th class="{cls}">{html.escape(state)} '
                f'<span class="wip">{counts[state].count}/{rendered}</span>'
                f"{signal}</th>"
            )
    return "<tr>" + "".join(cells) + "</tr>"


def _format_age(entered: str, now: str) -> str:
    # Compact age in the column, one unit, floored:
    # stale work reads at a glance and the exact entry
    # time rides in the title attribute (design 034).
    # A future entry is clock skew between the stamping
    # core and this render; it clamps to the smallest
    # age rather than rendering a negative one.
    seconds = max(
        0,
        int(
            (
                datetime.datetime.fromisoformat(now.replace("Z", "+00:00"))
                - datetime.datetime.fromisoformat(entered.replace("Z", "+00:00"))
            ).total_seconds()
        ),
    )
    if seconds < 60:
        return "<1m"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h"
    if seconds < 604800:
        return f"{seconds // 86400}d"
    return f"{seconds // 604800}w"


def _board_ticket(ticket: StateTicket, now: str) -> str:
    # The type rides beside the id (design 038), so
    # the board reads by type as well as by column;
    # the age follows it. A ticket with neither
    # renders as its id alone, as before.
    parts = [html.escape(ticket.ticket)]
    if ticket.work_type is not None:
        parts.append(f'<span class="type">{html.escape(ticket.work_type)}</span>')
    if ticket.entered is not None:
        age = _format_age(ticket.entered, now)
        parts.append(
            f'<span class="age" '
            f'title="entered {html.escape(ticket.entered, quote=True)}">'
            f"{html.escape(age)}</span>"
        )
    return "<li>" + " ".join(parts) + "</li>"


def _board_cell(
    tickets_in_state: list[StateTicket],
    lane: str,
    state: str,
    collapsible: bool,
    now: str,
) -> str:
    groups = []
    for substate in ("wait", "in_work", "done"):
        tickets = [
            ticket
            for ticket in tickets_in_state
            if ticket.substate == substate and ticket.lane == lane
        ]
        if not tickets:
            continue
        items = "".join(_board_ticket(ticket, now) for ticket in tickets)
        groups.append(
            f'<div class="substate {_SUBSTATE_CLASSES[substate]}">'
            f'<span class="substate-name">{_SUBSTATE_NAMES[substate]}</span>'
            f"<ul>{items}</ul></div>"
        )
    if collapsible:
        escaped = html.escape(state, quote=True)
        return (
            f'<td class="collapsible" data-state="{escaped}">'
            + "".join(groups)
            + "</td>"
        )
    return "<td>" + "".join(groups) + "</td>"


def _board_lane_row(
    view: dict[str, Any],
    tickets: dict[str, list[StateTicket]],
    lane_totals: dict[str, int],
    lane: str,
    now: str,
) -> str:
    cells = []
    if lane != NO_LANE:
        limit = _lane_limit(view, lane)
        at_limit = not lane_totals[lane] < limit
        cls = "lane at-limit" if at_limit else "lane"
        # The lane's policies ride in its header cell
        # (design 045), where the lane is read; a lane
        # with none renders exactly as before. Policy
        # text is hook output and is escaped like every
        # other value on the page.
        entries = view.get("lane_policies", {}).get(lane, [])
        policies = ""
        if entries:
            items = "".join(f"<li>{html.escape(entry)}</li>" for entry in entries)
            policies = f'<ul class="lane-policies">{items}</ul>'
        slack_span = ""
        if "lane_capacities" in view and lane != view.get("expedite_lane"):
            parts = []
            for state in _working_states(view):
                mode_entry = view["lane_slack"][state][lane]
                if mode_entry["mode"] == "lane":
                    parts.append(f"{html.escape(state)} lane {mode_entry['amount']}")
                else:
                    parts.append(f"{html.escape(state)} {mode_entry['mode']}")
            slack_span = f'<span class="lane-slack">slack: {"; ".join(parts)}</span>'
        cells.append(
            f'<th class="{cls}">{html.escape(lane)} '
            f'<span class="wip">{lane_totals[lane]}/{limit}</span>'
            f"{slack_span}{policies}</th>"
        )
    for state in view["states"]:
        collapsible = _state_cap(state, view) == float("inf")
        cells.append(_board_cell(tickets[state], lane, state, collapsible, now))
    return "<tr>" + "".join(cells) + "</tr>"


def _board_policies_row(view: dict[str, Any]) -> str:
    # A second header row carrying each column's
    # policies (design 041): the place policies are
    # read. A column with none renders an empty cell,
    # so the row lines up with the header above it.
    # Policy text is hook output and is escaped like
    # every other value on the page.
    cells = []
    if "swimlanes" in view:
        cells.append('<th class="corner"></th>')
    for state in view["states"]:
        entries = view.get("policies", {}).get(state, [])
        if entries:
            items = "".join(f"<li>{html.escape(entry)}</li>" for entry in entries)
            cells.append(f'<td class="policies"><ul>{items}</ul></td>')
        else:
            cells.append('<td class="policies"></td>')
    return "<tr>" + "".join(cells) + "</tr>"


def render_board(
    view: dict[str, Any],
    counts: dict[str, StateCounts],
    tickets: dict[str, list[StateTicket]],
    lane_totals: dict[str, int],
    css: str,
    now: str,
) -> str:
    """Render the board as a standalone HTML page.

    An empty css means the default style. Every value
    from hook output is HTML-escaped before it enters
    the page; the CSS is the operator's own file, not
    hook output, so it is embedded as-is. Now is the
    render time, one reading for every age on the
    page (design 034).
    """
    style = css if css else DEFAULT_STYLE
    if not css and "lower_limits" in view:
        style += "\nth.below-lower-limit { background: #fff3cd; }"
    if not css and "types" in view:
        style += "\n.type { color: #555; }"
    # The policies row rides along only when policies
    # are declared; an undeclared board is exactly the
    # page it was before (design 041).
    header_rows = [_board_header_row(view, counts)]
    if "policies" in view:
        header_rows.append(_board_policies_row(view))
    lines = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        "<title>Workpull board</title>",
        "<style>",
        style,
        "</style>",
        "</head>",
        "<body>",
        '<table class="board">',
        "<thead>",
        *header_rows,
        "</thead>",
        "<tbody>",
    ]
    lanes = view.get("swimlanes", [NO_LANE])
    for lane in lanes:
        lines.append(_board_lane_row(view, tickets, lane_totals, lane, now))
    lines += ["</tbody>", "</table>"]
    # The collapse script rides along only when a
    # column can collapse; an all-finite board is
    # exactly the page it was before (design 032).
    if any(_state_cap(state, view) == float("inf") for state in view["states"]):
        lines.append(COLLAPSE_SCRIPT)
    lines += ["</body>", "</html>"]
    return "\n".join(lines)


def _model_limit(limit: float) -> int | str:
    # JSON has no infinity, so an unlimited limit
    # renders as the string describe renders it with:
    # "inf" (design 042).
    return "inf" if limit == float("inf") else int(limit)


def _board_breaches(
    view: dict[str, Any],
    counts: dict[str, StateCounts],
    lane_totals: dict[str, int],
) -> list[dict[str, Any]]:
    # Every breach core can derive from the declaration
    # and the live counts, named distinctly as data
    # (designs 042, 047), so a client renders them
    # instead of recomputing: a state over its hard cap,
    # a state below its lower limit, a lane past the
    # pool its slack mode names — a none-mode lane over
    # its slice, a lane-mode lane over slice plus
    # amount, column-mode borrowing past the column
    # slack — and a lane over its limit. Breaches are
    # pool-exact, whatever the state's hard cap says:
    # borrowing inside a declared pool is not a breach
    # at any grain, named by the borrowed figures split
    # by pool, and a lane past its pool breaches even
    # in a state inside its hard cap. The
    # lane limit is a real cap only under
    # lane_limits; under lane capacities a lane's
    # total over its slice sum is borrowing, already
    # named per state, except the expedite lane,
    # which has no slice and a limit of one in both
    # regimes.
    breaches: list[dict[str, Any]] = []
    for state in view["states"]:
        cap = _state_cap(state, view)
        if cap != float("inf") and counts[state].count > cap:
            breaches.append(
                {
                    "kind": "over_hard_cap",
                    "state": state,
                    "count": counts[state].count,
                    "hard_cap": _model_limit(cap),
                }
            )
        below = _below_lower_limit(state, counts[state].count, view)
        if below is not None:
            breaches.append(
                {
                    "kind": "below_lower_limit",
                    "state": state,
                    "count": counts[state].count,
                    "lower_limit": below,
                }
            )
    if "lane_capacities" in view:
        for state in _working_states(view):
            for lane in view["swimlanes"]:
                if lane == view.get("expedite_lane"):
                    continue
                slice_ = view["lane_capacities"][state][lane]
                entry = view["lane_slack"][state][lane]
                count = counts[state].lanes[lane]
                if entry["mode"] == "none" and count > slice_:
                    breaches.append(
                        {
                            "kind": "lane_over_slice",
                            "state": state,
                            "lane": lane,
                            "count": count,
                            "slice": slice_,
                        }
                    )
                elif entry["mode"] == "lane" and count > slice_ + entry["amount"]:
                    breaches.append(
                        {
                            "kind": "lane_over_lane_slack",
                            "state": state,
                            "lane": lane,
                            "count": count,
                            "slice": slice_,
                            "amount": entry["amount"],
                        }
                    )
            borrowed = _borrowed_seats(state, counts[state], view)
            if borrowed > view["slack"][state]:
                breaches.append(
                    {
                        "kind": "column_slack_overborrowed",
                        "state": state,
                        "borrowed": borrowed,
                        "slack": view["slack"][state],
                    }
                )
    if "swimlanes" in view:
        for lane in view["swimlanes"]:
            if "lane_capacities" in view and lane != view.get("expedite_lane"):
                continue
            limit = _lane_limit(view, lane)
            if lane_totals[lane] > limit:
                breaches.append(
                    {
                        "kind": "lane_over_limit",
                        "lane": lane,
                        "total": lane_totals[lane],
                        "limit": limit,
                    }
                )
    return breaches


def format_board_model(
    view: dict[str, Any],
    counts: dict[str, StateCounts],
    tickets: dict[str, list[StateTicket]],
    lane_totals: dict[str, int],
    now: str,
) -> str:
    """Render the board as a JSON data model (design 042).

    Everything core tracks or derives: the declaration
    describe carries and the live counts, tickets, and
    derived figures — hard caps, at-limit, borrowed
    slack, below-lower-limit, breaches — so a client
    builds its own view without recomputing or going
    without. A feature the board does not declare is
    absent, never fabricated, the way describe and
    count omit it. Now is the render time, one reading
    for every age in the model, and rides in the model
    as generated_at.
    """
    model: dict[str, Any] = {"generated_at": now}
    if "types" in view:
        model["types"] = view["types"]
    if "default_lane" in view:
        model["default_lane"] = view["default_lane"]
    if "expedite_lane" in view:
        model["expedite_lane"] = view["expedite_lane"]
    if "features" in view:
        model["features"] = {
            name: view["features"][name] for name in sorted(view["features"])
        }
    states: list[dict[str, Any]] = []
    for state in view["states"]:
        cap = _state_cap(state, view)
        entry: dict[str, Any] = {
            "name": state,
            "working": state in _working_states(view),
            "wip_limit": _model_limit(view["wip_limits"][state]),
            "hard_cap": _model_limit(cap),
            "collapsible": cap == float("inf"),
            "count": counts[state].count,
            "at_limit": cap != float("inf") and not counts[state].count < cap,
            "substate_counts": {
                substate: sum(
                    1 for ticket in tickets[state] if ticket.substate == substate
                )
                for substate in ("wait", "in_work", "done")
            },
        }
        if state in view.get("lower_limits", {}):
            entry["lower_limit"] = view["lower_limits"][state]
            entry["below_lower_limit"] = (
                _below_lower_limit(state, counts[state].count, view) is not None
            )
        if state in view.get("policies", {}):
            entry["policies"] = view["policies"][state]
        if "swimlanes" in view:
            entry["lanes"] = {
                lane: counts[state].lanes[lane] for lane in view["swimlanes"]
            }
        if "lane_capacities" in view and state in _working_states(view):
            entry["slack"] = view["slack"][state]
            entry["slack_borrowed"] = _borrowed_seats(state, counts[state], view)
            entry["slack_unused"] = _unused_slack(state, counts[state], view)
            entry["lane_slack_borrowed"] = _lane_slack_borrowed(
                state, counts[state], view
            )
        state_tickets: list[dict[str, Any]] = []
        for ticket in tickets[state]:
            ticket_entry: dict[str, Any] = {
                "id": ticket.ticket,
                "substate": ticket.substate,
            }
            if "swimlanes" in view:
                ticket_entry["lane"] = ticket.lane
            if ticket.work_type is not None:
                ticket_entry["type"] = ticket.work_type
            if ticket.entered is not None:
                ticket_entry["entered"] = ticket.entered
                ticket_entry["age"] = _format_age(ticket.entered, now)
            state_tickets.append(ticket_entry)
        entry["tickets"] = state_tickets
        states.append(entry)
    model["states"] = states
    if "swimlanes" in view:
        lanes: list[dict[str, Any]] = []
        for lane in view["swimlanes"]:
            limit = _lane_limit(view, lane)
            lane_entry: dict[str, Any] = {
                "name": lane,
                "limit": limit,
                "total": lane_totals[lane],
                "at_limit": not lane_totals[lane] < limit,
                "default": lane == view.get("default_lane"),
                "expedite": lane == view.get("expedite_lane"),
            }
            if "lane_capacities" in view and lane != view.get("expedite_lane"):
                lane_entry["capacities"] = {
                    state: view["lane_capacities"][state][lane]
                    for state in _working_states(view)
                }
            if "lane_capacities" in view and lane != view.get("expedite_lane"):
                slack_by_state: dict[str, Any] = {}
                lane_entry["slack"] = slack_by_state
                for state in _working_states(view):
                    mode_entry = view["lane_slack"][state][lane]
                    slack_entry: dict[str, Any] = {"mode": mode_entry["mode"]}
                    if mode_entry["mode"] == "lane":
                        slack_entry["amount"] = mode_entry["amount"]
                    slack_entry["borrowed"] = max(
                        0,
                        counts[state].lanes[lane]
                        - view["lane_capacities"][state][lane],
                    )
                    slack_by_state[state] = slack_entry
            if lane in view.get("lane_policies", {}):
                lane_entry["policies"] = view["lane_policies"][lane]
            lanes.append(lane_entry)
        model["lanes"] = lanes
    model["breaches"] = _board_breaches(view, counts, lane_totals)
    return json.dumps(model, indent=2)


def board(css: str, board_format: str, run_hook_fn: RunHook, clock: Clock) -> None:
    """Render the board: HTML, or the JSON data model."""
    view = _fetch_describe_view(run_hook_fn)
    counts: dict[str, StateCounts] = {}
    tickets: dict[str, list[StateTicket]] = {}
    for state in view["states"]:
        counts[state] = _fetch_counts(state, view, run_hook_fn)
        tickets[state] = _fetch_list_state(state, view, run_hook_fn)
    lane_totals = _lane_totals(view, counts, run_hook_fn) if "swimlanes" in view else {}
    if board_format == "json":
        click.echo(format_board_model(view, counts, tickets, lane_totals, clock()))
        return
    click.echo(render_board(view, counts, tickets, lane_totals, css, clock()))


def _system_move(
    ticket: str, to_state: str, run_hook_fn: RunHook, clock: Clock
) -> None:
    # Callers check capacity first, in the state and in
    # the ticket's lane; this only runs the hook.
    hook = _hook_command("system-move")
    if not hook:
        click.echo("SYSTEM_MOVE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(
        hook,
        {
            "WORKPULL_TICKET": ticket,
            "WORKPULL_TO_STATE": to_state,
            "WORKPULL_TIMESTAMP": clock(),
        },
    )
    if result.returncode != 0:
        _raise_hook_failure("SYSTEM_MOVE_HOOK", result)
    if not result.stdout.strip():
        click.echo("system move hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)


def validate_list_done(done: dict[str, Any]) -> str | None:
    """Validate a parsed list-done document. Returns an error string or None.

    Contract, for hook authors: exactly tickets, a list of
    non-empty strings, in priority order, first is highest.
    The tickets are the candidates to pull into the state
    named by WORKPULL_STATE: done, unclaimed tickets whose
    route, as the backend decides it, leads to that state
    (design 026).
    The document is always a dict: tomllib.loads returns a
    dict for every input, so no non-dict check is needed.
    """
    if (
        set(done) != {"tickets"}
        or not isinstance(done["tickets"], list)
        or any(not isinstance(ticket, str) or not ticket for ticket in done["tickets"])
    ):
        return "invalid list-done output: expected tickets" + (
            _unknown_keys_suffix(set(done), {"tickets"})
        )
    return None


def _fetch_pull_candidates(state: str, run_hook_fn: RunHook) -> list[str]:
    # Caller guarantees LIST_DONE_HOOK is set: an unset
    # hook means the pull walk is not configured, and
    # the pull is skipped before this is called. The
    # hook answers the candidates to pull into the
    # named state, from wherever the backend's routing
    # places them (design 026).
    hook = _hook_command("list-done")
    if not hook:
        click.echo("LIST_DONE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_STATE": state})
    if result.returncode != 0:
        _raise_hook_failure("LIST_DONE_HOOK", result)
    try:
        done = tomllib.loads(result.stdout)
    except tomllib.TOMLDecodeError as exc:
        click.echo(f"list-done hook output is not valid TOML: {exc}", err=True)
        raise click.exceptions.Exit(2)
    error = validate_list_done(done)
    if error:
        click.echo(error, err=True)
        raise click.exceptions.Exit(2)
    return done["tickets"]


def validate_depends_on_behind(answer: dict[str, Any]) -> str | None:
    """Validate a depends-on-behind answer (design 049).

    Contract, for hook authors: exactly behind, a list
    of non-empty strings. Each name is what the ticket
    depends on that is behind it, as the backend judges
    position. An empty list says nothing stands behind
    it and the ticket moves.
    """
    if (
        set(answer) != {"behind"}
        or not isinstance(answer["behind"], list)
        or any(not isinstance(name, str) or not name for name in answer["behind"])
    ):
        return "invalid depends-on-behind output: expected behind" + (
            _unknown_keys_suffix(set(answer), {"behind"})
        )
    return None


def _depends_on_behind(
    ticket: str, to_state: str, run_hook_fn: RunHook, refused: set[str]
) -> bool:
    # One question per ticket core would pull (design
    # 049): what does it depend on that is behind it?
    # Workpull establishes nothing and judges no
    # position; the backend holds what a ticket depends
    # on and answers names or nothing. An absent hook
    # asks nothing and pull runs as before. A name
    # refuses that ticket, names each blocker once per
    # walk, and pull continues with other tickets.
    if ticket in refused:
        return True
    hook = _hook_command("depends-on-behind")
    if not hook:
        return False
    result = run_hook_fn(
        hook, {"WORKPULL_TICKET": ticket, "WORKPULL_TO_STATE": to_state}
    )
    if result.returncode != 0:
        _raise_hook_failure("DEPENDS_ON_BEHIND_HOOK", result)
    try:
        answer = tomllib.loads(result.stdout)
    except tomllib.TOMLDecodeError as exc:
        click.echo(f"depends-on-behind hook output is not valid TOML: {exc}", err=True)
        raise click.exceptions.Exit(2)
    error = validate_depends_on_behind(answer)
    if error:
        click.echo(error, err=True)
        raise click.exceptions.Exit(2)
    behind: list[str] = answer["behind"]
    if not behind:
        return False
    refused.add(ticket)
    if len(behind) == 1:
        click.echo(
            f"pull refused for {ticket}: {ticket} depends on "
            f"{behind[0]}, and {behind[0]} is behind {ticket}",
            err=True,
        )
    else:
        click.echo(
            f"pull refused for {ticket}: {ticket} depends on "
            f"{', '.join(behind)}, and each is behind {ticket}",
            err=True,
        )
    return True


def _pull_one_candidate_into(
    state: str,
    view: dict[str, Any],
    run_hook_fn: RunHook,
    clock: Clock,
    refused: set[str],
) -> str | None:
    # No list hook means no pull is attempted, so the
    # walk moves nothing and finish keeps only its
    # mark-done.
    if not _hook_command("list-done"):
        return None
    counts = _fetch_counts(state, view, run_hook_fn)
    expedite_lane = view.get("expedite_lane")
    if expedite_lane is None and not counts.count < _state_cap(state, view):
        return None
    candidates = _fetch_pull_candidates(state, run_hook_fn)
    if not candidates:
        return None
    working_states = _working_states(view)
    if "swimlanes" not in view or state not in working_states:
        if expedite_lane is None or counts.count < _state_cap(state, view):
            for candidate in candidates:
                if _depends_on_behind(candidate, state, run_hook_fn, refused):
                    continue
                _system_move(candidate, state, run_hook_fn, clock)
                return candidate
            return None
        # The state is at its limit and an expedite lane
        # is declared: only an expedite candidate may
        # still move, so the lane is fetched to test
        # membership. Without the limit in the way, the
        # first candidate moves and no lane is fetched.
        for candidate in candidates:
            if _fetch_lane(candidate, view, run_hook_fn) == expedite_lane:
                if _depends_on_behind(candidate, state, run_hook_fn, refused):
                    continue
                _system_move(candidate, state, run_hook_fn, clock)
                return candidate
        return None
    totals: dict[str, int] | None = None
    for candidate in candidates:
        lane = _fetch_lane(candidate, view, run_hook_fn)
        if lane is None:
            continue
        if lane != expedite_lane and not counts.count < _state_cap(state, view):
            continue
        # The lane gates depend on where the candidate
        # sits: under lane totals, entering the working
        # states needs lane room and moving within them
        # does not; under lane capacities, every move
        # into a working state needs slice room there
        # (design 027). Only a candidate in the first
        # state is blocked by the default lane. Core
        # reads the candidate's state beside its lane;
        # the routing that offered the candidate stays
        # the backend's.
        source_state = _fetch_current_state(candidate, run_hook_fn)
        if source_state == view["states"][0] and lane == view.get("default_lane"):
            continue
        if "lane_capacities" in view:
            if lane == expedite_lane:
                if source_state not in working_states:
                    if totals is None:
                        totals = _lane_totals(view, {state: counts}, run_hook_fn)
                    if not totals[lane] < 1:
                        continue
            elif not _slice_room(state, lane, counts, view):
                continue
        elif source_state not in working_states:
            if totals is None:
                totals = _lane_totals(view, {state: counts}, run_hook_fn)
            if not totals[lane] < view["lane_limits"][lane]:
                continue
        if _depends_on_behind(candidate, state, run_hook_fn, refused):
            continue
        _system_move(candidate, state, run_hook_fn, clock)
        return candidate
    return None


def _pull_walk(
    view: dict[str, Any], run_hook_fn: RunHook, clock: Clock, echo_moves: bool
) -> None:
    # One backwards walk for pull and finish: visit
    # every state in reverse describe order, terminal
    # first, and at each state pull candidates until
    # none moves. A move takes a done ticket and puts
    # it in wait, so no ticket moves twice in a walk
    # and the done tickets at the walk's start bound
    # the moves, whatever the backend's routing.
    refused: set[str] = set()
    for state in reversed(view["states"]):
        while True:
            moved = _pull_one_candidate_into(state, view, run_hook_fn, clock, refused)
            if moved is None:
                break
            if echo_moves:
                click.echo(moved)


def pull(run_hook_fn: RunHook, clock: Clock) -> None:
    """Pull done tickets into open slots."""
    view = _fetch_describe_view(run_hook_fn)
    _pre_mutation("pull", None, None, run_hook_fn, clock)
    _pull_walk(view, run_hook_fn, clock, True)
    _post_mutation("pull", None, None, run_hook_fn, clock)


@cli.command(name="pull")
@click.pass_context
def pull_command(ctx: click.Context) -> None:
    """Pull done tickets into open slots."""
    pull(ctx.obj["run_hook"], ctx.obj["clock"])


@cli.command(name="adopt")
@click.argument("ticket")
@click.argument("lane")
@click.argument("work_type", required=False, default=None)
@click.pass_context
def adopt_command(
    ctx: click.Context, ticket: str, lane: str, work_type: str | None
) -> None:
    """Adopt a ticket.

    WORK_TYPE is the ticket's work item type, required
    when describe declares types and refused when it
    declares none (design 038).
    """
    adopt(ticket, lane, work_type, ctx.obj["run_hook"], ctx.obj["clock"])


@cli.command(name="claim-ticket")
@click.argument("state")
@click.argument("claim_file", type=ClaimFileType())
@click.pass_context
def claim_ticket_command(ctx: click.Context, state: str, claim_file: ClaimFile) -> None:
    """Claim a single ticket in a state.

    The claim TOML, ticket and token, is written to
    CLAIM_FILE, a new file created mode 600; only the
    ticket id is printed. CLAIM_FILE must not exist yet
    and must not be '-': the token never goes to stdout.
    """
    claim_ticket(state, claim_file, ctx.obj["run_hook"], ctx.obj["clock"])


@cli.command(name="prioritize")
@click.argument("ticket")
@click.argument("after")
@click.pass_context
def prioritize_command(ctx: click.Context, ticket: str, after: str) -> None:
    """Move a ticket to a new priority."""
    prioritize(ticket, after, ctx.obj["run_hook"], ctx.obj["clock"])


@cli.command(name="discard")
@click.argument("ticket")
@click.argument("token_file", type=click.File("r", encoding="utf-8"))
@click.pass_context
def discard_command(ctx: click.Context, ticket: str, token_file: TextIO) -> None:
    """Discard a ticket.

    TOKEN_FILE holds the claim TOML claim-ticket wrote,
    or the raw token alone; '-' reads it from stdin. The
    token never travels in argv.
    """
    discard(ticket, token_file, ctx.obj["run_hook"], ctx.obj["clock"])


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


@cli.command(name="get-type")
@click.argument("ticket")
@click.pass_context
def get_type_command(ctx: click.Context, ticket: str) -> None:
    """Get a ticket's work item type."""
    get_type(ticket, ctx.obj["run_hook"])


def set_lane(
    ticket: str,
    lane: str,
    token_file: TextIO,
    run_hook_fn: RunHook,
    clock: Clock,
) -> None:
    """Set a ticket's lane."""
    token = read_token(ticket, token_file)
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
            counts = _fetch_counts(current_state, view, run_hook_fn)
            # The state count excludes expedite tickets
            # (design 025), so de-escalating out of the
            # expedite lane raises the counted WIP by one
            # and needs room under the state cap — the
            # hard cap, limit plus column slack plus
            # lane-mode amounts, under lane capacities
            # (designs 027, 047) — not only room in
            # the target lane.
            if current_lane == view.get("expedite_lane") and not (
                counts.count < _state_cap(current_state, view)
            ):
                click.echo(
                    f"set-lane refused: {current_state!r} is at its limit",
                    err=True,
                )
                raise click.exceptions.Exit(2)
            if "lane_capacities" in view and lane != view.get("expedite_lane"):
                if not _slice_room(current_state, lane, counts, view):
                    click.echo(
                        f"set-lane refused: lane {lane!r} has no room "
                        f"in {current_state!r}",
                        err=True,
                    )
                    raise click.exceptions.Exit(2)
            else:
                totals = _lane_totals(view, {current_state: counts}, run_hook_fn)
                lane_limit = (
                    1 if "lane_capacities" in view else view["lane_limits"][lane]
                )
                if not totals[lane] < lane_limit:
                    click.echo(
                        f"set-lane refused: lane {lane!r} is at its limit",
                        err=True,
                    )
                    raise click.exceptions.Exit(2)
    hook = _hook_command("set-lane")
    if not hook:
        click.echo("SET_LANE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    _pre_mutation("set-lane", ticket, token, run_hook_fn, clock)
    result = run_hook_fn(
        hook,
        {
            "WORKPULL_TICKET": ticket,
            "WORKPULL_LANE": lane,
            "WORKPULL_TOKEN": token,
        },
    )
    if result.returncode != 0:
        _raise_hook_failure("SET_LANE_HOOK", result, secret=token)
    ticket_id = result.stdout.strip()
    if not ticket_id:
        click.echo("set-lane hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)
    click.echo(ticket_id)
    _post_mutation("set-lane", ticket, token, run_hook_fn, clock)


@cli.command(name="set-lane")
@click.argument("ticket")
@click.argument("lane")
@click.argument("token_file", type=click.File("r", encoding="utf-8"))
@click.pass_context
def set_lane_command(
    ctx: click.Context, ticket: str, lane: str, token_file: TextIO
) -> None:
    """Set a ticket's lane.

    TOKEN_FILE holds the claim TOML claim-ticket wrote,
    or the raw token alone; '-' reads it from stdin. The
    token never travels in argv.
    """
    set_lane(ticket, lane, token_file, ctx.obj["run_hook"], ctx.obj["clock"])


def finish(ticket: str, token_file: TextIO, run_hook_fn: RunHook, clock: Clock) -> None:
    """Finish work on a ticket."""
    token = read_token(ticket, token_file)
    view = _fetch_describe_view(run_hook_fn)
    hook = _hook_command("finish")
    if not hook:
        click.echo("FINISH_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    _pre_mutation("finish", ticket, token, run_hook_fn, clock)
    result = run_hook_fn(
        hook,
        {
            "WORKPULL_TICKET": ticket,
            "WORKPULL_TOKEN": token,
            "WORKPULL_TIMESTAMP": clock(),
        },
    )
    if result.returncode != 0:
        _raise_hook_failure("FINISH_HOOK", result, secret=token)
    ticket_id = result.stdout.strip()
    if not ticket_id:
        click.echo("finish hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)
    # Finish runs pull: the same backwards walk the
    # pull command runs, silently. The finished ticket
    # moves when the walk reaches the state its route
    # leads to, as the backend answers it.
    _pull_walk(view, run_hook_fn, clock, False)
    click.echo(ticket_id)
    _post_mutation("finish", ticket, token, run_hook_fn, clock)


@cli.command(name="finish")
@click.argument("ticket")
@click.argument("token_file", type=click.File("r", encoding="utf-8"))
@click.pass_context
def finish_command(ctx: click.Context, ticket: str, token_file: TextIO) -> None:
    """Finish work on a ticket.

    TOKEN_FILE holds the claim TOML claim-ticket wrote,
    or the raw token alone; '-' reads it from stdin. The
    token never travels in argv.
    """
    finish(ticket, token_file, ctx.obj["run_hook"], ctx.obj["clock"])


def continue_ticket(
    ticket: str, token_file: TextIO, run_hook_fn: RunHook, clock: Clock
) -> None:
    """Continue work on a ticket."""
    token = read_token(ticket, token_file)
    hook = _hook_command("continue")
    if not hook:
        click.echo("CONTINUE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    _pre_mutation("continue", ticket, token, run_hook_fn, clock)
    result = run_hook_fn(
        hook,
        {
            "WORKPULL_TICKET": ticket,
            "WORKPULL_TOKEN": token,
            "WORKPULL_TIMESTAMP": clock(),
        },
    )
    if result.returncode != 0:
        _raise_hook_failure("CONTINUE_HOOK", result, secret=token)
    ticket_id = result.stdout.strip()
    if not ticket_id:
        click.echo("continue hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)
    click.echo(ticket_id)
    _post_mutation("continue", ticket, token, run_hook_fn, clock)


@cli.command(name="continue")
@click.argument("ticket")
@click.argument("token_file", type=click.File("r", encoding="utf-8"))
@click.pass_context
def continue_command(ctx: click.Context, ticket: str, token_file: TextIO) -> None:
    """Continue work on a ticket.

    TOKEN_FILE holds the claim TOML claim-ticket wrote,
    or the raw token alone; '-' reads it from stdin. The
    token never travels in argv.
    """
    continue_ticket(ticket, token_file, ctx.obj["run_hook"], ctx.obj["clock"])


def stop(ticket: str, token_file: TextIO, run_hook_fn: RunHook, clock: Clock) -> None:
    """Stop work on a ticket."""
    token = read_token(ticket, token_file)
    hook = _hook_command("stop")
    if not hook:
        click.echo("STOP_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    _pre_mutation("stop", ticket, token, run_hook_fn, clock)
    result = run_hook_fn(
        hook,
        {
            "WORKPULL_TICKET": ticket,
            "WORKPULL_TOKEN": token,
            "WORKPULL_TIMESTAMP": clock(),
        },
    )
    if result.returncode != 0:
        _raise_hook_failure("STOP_HOOK", result, secret=token)
    ticket_id = result.stdout.strip()
    if not ticket_id:
        click.echo("stop hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)
    click.echo(ticket_id)
    _post_mutation("stop", ticket, token, run_hook_fn, clock)


@cli.command(name="stop")
@click.argument("ticket")
@click.argument("token_file", type=click.File("r", encoding="utf-8"))
@click.pass_context
def stop_command(ctx: click.Context, ticket: str, token_file: TextIO) -> None:
    """Stop work on a ticket.

    TOKEN_FILE holds the claim TOML claim-ticket wrote,
    or the raw token alone; '-' reads it from stdin. The
    token never travels in argv.
    """
    stop(ticket, token_file, ctx.obj["run_hook"], ctx.obj["clock"])


def release(ticket: str, run_hook_fn: RunHook, clock: Clock) -> None:
    """Release a ticket whose claim token is lost.

    No token is presented: the claim ends by
    administrative action, and the backend clears
    it. The lost token can never act again.
    """
    hook = _hook_command("release")
    if not hook:
        click.echo("RELEASE_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    _pre_mutation("release", ticket, None, run_hook_fn, clock)
    result = run_hook_fn(
        hook,
        {
            "WORKPULL_TICKET": ticket,
            "WORKPULL_TIMESTAMP": clock(),
        },
    )
    if result.returncode != 0:
        _raise_hook_failure("RELEASE_HOOK", result)
    ticket_id = result.stdout.strip()
    if not ticket_id:
        click.echo("release hook returned no ticket id", err=True)
        raise click.exceptions.Exit(2)
    click.echo(ticket_id)
    _post_mutation("release", ticket, None, run_hook_fn, clock)


@cli.command(name="release")
@click.argument("ticket")
@click.pass_context
def release_command(ctx: click.Context, ticket: str) -> None:
    """Release a ticket whose claim token is lost.

    The claim ends without the token: the backend
    clears the claim and the ticket returns to
    wait in its state. The lost token can never
    act again. Only an operator with backend
    write access releases a ticket.
    """
    release(ticket, ctx.obj["run_hook"], ctx.obj["clock"])


@cli.command(name="describe")
@click.pass_context
def describe_command(ctx: click.Context) -> None:
    """Describe a backend's states and limits."""
    describe(ctx.obj["run_hook"])


_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")


def _is_timestamp(value: Any) -> bool:
    # A timestamp is a string in ISO 8601 UTC, the shape
    # core stamps mutating hooks with (design 029). A
    # TOML datetime is not a string and is refused: one
    # format everywhere, env, record, and answer.
    if not isinstance(value, str) or not _TIMESTAMP.match(value):
        return False
    try:
        datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


class TicketInterval(NamedTuple):
    state: str
    substate: str
    entered: str
    exited: str | None


def validate_times(doc: dict[str, Any], view: dict[str, Any]) -> str | None:
    """Validate a parsed get-times document. Returns an error string or None.

    Contract, for hook authors: exactly intervals, a list
    of tables in the order the ticket lived them. Each
    table has state, substate, and entered, and exited
    when the interval has closed; the open interval, the
    one the ticket sits in now, has no exited. State is
    a state name in the describe shape; it is not checked
    against the current describe, because history can
    name a state the board no longer declares. Substate
    is one of wait, in_work, done. Entered and exited are
    ISO 8601 UTC timestamp strings with microseconds,
    entered never runs backwards from one interval to
    the next, only the last interval may be open, and
    exited is never before entered. Whether intervals
    touch end to start is not checked. Queue time is
    the wait intervals, touch time the in_work
    intervals, and
    finished-but-not-pulled time the done intervals
    (design 029). Whether a discarded ticket's intervals
    are answered at all is the backend's choice. When
    describe declares types, the document may carry
    type, naming a declared type, so measurement can
    group intervals by type; a ticket adopted before
    types were declared carries none. A board with no
    types takes no type key (design 038). An empty
    view means no describe was fetched, and only the
    shape is validated, as count does.
    """
    allowed_keys = {"intervals"}
    if not view or "types" in view:
        allowed_keys = {"intervals", "type"}
    if not {"intervals"} <= set(doc) <= allowed_keys or not isinstance(
        doc["intervals"], list
    ):
        return "invalid get-times output: expected intervals" + (
            _unknown_keys_suffix(set(doc), allowed_keys)
        )
    if "type" in doc:
        work_type = doc["type"]
        if not isinstance(work_type, str) or (
            view and work_type not in view.get("types", [])
        ):
            return "invalid get-times output: invalid type"
    previous_entered: str | None = None
    for index, entry in enumerate(doc["intervals"]):
        if not isinstance(entry, dict) or set(entry) not in (
            {"state", "substate", "entered"},
            {"state", "substate", "entered", "exited"},
        ):
            suffix = ""
            if isinstance(entry, dict):
                suffix = _unknown_keys_suffix(
                    set(entry), {"state", "substate", "entered", "exited"}
                )
            return (
                "invalid get-times output: expected state, substate, entered" + suffix
            )
        if not isinstance(entry["state"], str) or not _STATE_NAME.match(entry["state"]):
            return "invalid get-times output: invalid state"
        if entry["substate"] not in ("wait", "in_work", "done"):
            return "invalid get-times output: invalid substate"
        if not _is_timestamp(entry["entered"]):
            return "invalid get-times output: invalid entered"
        # The stamp shape is fixed width, so string
        # order is chronological order.
        if previous_entered is not None and entry["entered"] < previous_entered:
            return "invalid get-times output: entered runs backwards"
        previous_entered = entry["entered"]
        if "exited" not in entry and index != len(doc["intervals"]) - 1:
            return "invalid get-times output: open interval is not last"
        if "exited" in entry and (
            not _is_timestamp(entry["exited"])
            or datetime.datetime.fromisoformat(entry["exited"].replace("Z", "+00:00"))
            < datetime.datetime.fromisoformat(entry["entered"].replace("Z", "+00:00"))
        ):
            return "invalid get-times output: invalid exited"
    return None


def format_times(intervals: list[TicketInterval], work_type: str | None) -> str:
    """Render validated intervals in normalized TOML, no raw hook text.

    State names match the describe name shape and
    timestamps match the timestamp shape, so
    double-quoting them needs no escaping.
    """
    lines: list[str] = []
    if work_type is not None:
        lines.append(f'type = "{work_type}"')
        lines.append("")
    if not intervals:
        lines.append("intervals = []")
        return "\n".join(lines)
    for interval in intervals:
        lines.append("[[intervals]]")
        lines.append(f'state = "{interval.state}"')
        lines.append(f'substate = "{interval.substate}"')
        lines.append(f'entered = "{interval.entered}"')
        if interval.exited is not None:
            lines.append(f'exited = "{interval.exited}"')
    return "\n".join(lines)


def times(ticket: str, run_hook_fn: RunHook) -> None:
    """Show a ticket's enter and exit times per state and sub-state."""
    # Describe is fetched only when its hook is set, as
    # count does: the type key is checked against the
    # declared types wherever describe is available.
    view = _fetch_describe_view(run_hook_fn) if _hook_command("describe") else {}
    hook = _hook_command("get-times")
    if not hook:
        click.echo("GET_TIMES_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {"WORKPULL_TICKET": ticket})
    if result.returncode != 0:
        _raise_hook_failure("GET_TIMES_HOOK", result)
    try:
        doc = tomllib.loads(result.stdout)
    except tomllib.TOMLDecodeError as exc:
        click.echo(f"get-times hook output is not valid TOML: {exc}", err=True)
        raise click.exceptions.Exit(2)
    error = validate_times(doc, view)
    if error:
        click.echo(error, err=True)
        raise click.exceptions.Exit(2)
    intervals = [
        TicketInterval(
            state=entry["state"],
            substate=entry["substate"],
            entered=entry["entered"],
            exited=entry.get("exited"),
        )
        for entry in doc["intervals"]
    ]
    click.echo(format_times(intervals, doc.get("type")))


@cli.command(name="times")
@click.argument("ticket")
@click.pass_context
def times_command(ctx: click.Context, ticket: str) -> None:
    """Show a ticket's enter and exit times per state and sub-state."""
    times(ticket, ctx.obj["run_hook"])


class MetricsTicket(NamedTuple):
    ticket: str
    lane: str | None
    work_type: str | None
    intervals: tuple[TicketInterval, ...]


def validate_list_intervals(
    doc: dict[str, Any], view: dict[str, Any], now: str
) -> str | None:
    """Validate a parsed list-intervals document.

    Contract, for hook authors: exactly tickets, a list
    of tables, one per ticket with recorded intervals.
    Each table has id, a non-empty string unique in the
    answer, intervals, a non-empty list of interval
    tables in the order the ticket lived them, and lane
    and type where the backend has them: lane names a
    declared swimlane and type a declared type, and a
    board declaring neither dimension takes neither
    key. Each interval has state, naming a state in
    describe, substate, one of wait, in_work, done, and
    entered, with exited when the interval has closed;
    the open interval, the one the ticket sits in now,
    has no exited and is last. Timestamps are ISO 8601
    UTC with microseconds, never in the future, entered
    never runs backwards, exited is never before
    entered, and intervals never overlap. Whether
    intervals touch end to start is not checked: a gap
    is time in no state. Unlike get-times, history
    naming a state describe no longer declares refuses:
    metrics are computed against the current board, and
    an undeclared state has no place in them (design
    046).
    """
    if set(doc) != {"tickets"} or not isinstance(doc["tickets"], list):
        return "invalid list-intervals output: expected tickets" + (
            _unknown_keys_suffix(set(doc), {"tickets"})
        )
    seen: set[str] = set()
    for entry in doc["tickets"]:
        if not isinstance(entry, dict):
            return "invalid list-intervals output: expected tickets"
        allowed_keys = {"id", "intervals", "lane", "type"}
        if not {"id", "intervals"} <= set(entry) <= allowed_keys:
            return "invalid list-intervals output: expected id, intervals" + (
                _unknown_keys_suffix(set(entry), allowed_keys)
            )
        if not isinstance(entry["id"], str) or not entry["id"]:
            return "invalid list-intervals output: invalid id"
        if entry["id"] in seen:
            return f"invalid list-intervals output: duplicate ticket: {entry['id']!r}"
        seen.add(entry["id"])
        if "lane" in entry and entry["lane"] not in view.get("swimlanes", []):
            return "invalid list-intervals output: invalid lane"
        if "type" in entry and entry["type"] not in view.get("types", []):
            return "invalid list-intervals output: invalid type"
        if not isinstance(entry["intervals"], list) or not entry["intervals"]:
            return "invalid list-intervals output: expected intervals"
        previous_entered: str | None = None
        previous_exited: str | None = None
        for index, interval in enumerate(entry["intervals"]):
            if not isinstance(interval, dict) or set(interval) not in (
                {"state", "substate", "entered"},
                {"state", "substate", "entered", "exited"},
            ):
                suffix = ""
                if isinstance(interval, dict):
                    suffix = _unknown_keys_suffix(
                        set(interval),
                        {"state", "substate", "entered", "exited"},
                    )
                return (
                    "invalid list-intervals output: expected state, "
                    "substate, entered" + suffix
                )
            if interval["state"] not in view["states"]:
                return "invalid list-intervals output: invalid state"
            if interval["substate"] not in ("wait", "in_work", "done"):
                return "invalid list-intervals output: invalid substate"
            if not _is_timestamp(interval["entered"]):
                return "invalid list-intervals output: invalid entered"
            if interval["entered"] > now:
                return "invalid list-intervals output: entered is in the future"
            if previous_entered is not None and interval["entered"] < previous_entered:
                return "invalid list-intervals output: entered runs backwards"
            if previous_exited is not None and interval["entered"] < previous_exited:
                return "invalid list-intervals output: intervals overlap"
            previous_entered = interval["entered"]
            previous_exited = interval.get("exited")
            if "exited" not in interval and index != len(entry["intervals"]) - 1:
                return "invalid list-intervals output: open interval is not last"
            if "exited" in interval:
                if not _is_timestamp(interval["exited"]) or (
                    interval["exited"] < interval["entered"]
                ):
                    return "invalid list-intervals output: invalid exited"
                if interval["exited"] > now:
                    return "invalid list-intervals output: exited is in the future"
    return None


def _parse_timestamp(value: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


def _duration_seconds(start: str, end: str) -> int | float:
    seconds = (_parse_timestamp(end) - _parse_timestamp(start)).total_seconds()
    return int(seconds) if seconds.is_integer() else seconds


def _lead_summary(values: list[int | float]) -> dict[str, Any]:
    # Percentiles are nearest-rank, no interpolation:
    # the value at rank ceil(p/100 * count) in sorted
    # order, so every percentile is a lead time a
    # ticket actually had. No completed ticket means
    # no percentiles key, never a fabricated zero.
    summary: dict[str, Any] = {"count": len(values)}
    if values:
        ordered = sorted(values)
        summary["percentiles"] = {
            f"p{percent}": ordered[-(-percent * len(ordered) // 100) - 1]
            for percent in (50, 85, 95)
        }
    return summary


def _metrics_days(tickets: list[MetricsTicket], now: str) -> list[datetime.date]:
    if not tickets:
        return []
    first = min(
        _parse_timestamp(interval.entered).date()
        for ticket in tickets
        for interval in ticket.intervals
    )
    last = _parse_timestamp(now).date()
    return [
        first + datetime.timedelta(days=offset)
        for offset in range((last - first).days + 1)
    ]


def _throughput_series(
    tickets: list[MetricsTicket],
    days: list[datetime.date],
    terminal: str,
) -> list[dict[str, Any]]:
    # Throughput counts entries into the terminal
    # state per UTC day, zero-filled over the whole
    # series so a client charts it without gap logic.
    counts = {day: 0 for day in days}
    for ticket in tickets:
        for interval in ticket.intervals:
            if interval.state == terminal:
                counts[_parse_timestamp(interval.entered).date()] += 1
    return [{"date": day.isoformat(), "count": counts[day]} for day in days]


def format_metrics(view: dict[str, Any], tickets: list[MetricsTicket], now: str) -> str:
    """Render flow metrics as a JSON document (design 046).

    Core computes from the intervals and the describe
    declaration; a client renders. Lead time is first
    entry into a working state to first entry into the
    terminal state after it; a ticket that never
    started has no lead time, and an open ticket ages
    instead. Cumulative flow counts, per UTC day, the
    tickets in each state at day end; the current day
    counts at generated_at. Per-state time totals
    closed intervals and the open interval to now.
    Breakdowns by type and by lane appear only where
    tickets carry the dimension, in declaration order.
    """
    working = _working_states(view)
    terminal = view["states"][-1]
    days = _metrics_days(tickets, now)
    lead_tickets: list[dict[str, Any]] = []
    lead_values: list[int | float] = []
    aging: list[dict[str, Any]] = []
    for ticket in tickets:
        started = next(
            (
                interval.entered
                for interval in ticket.intervals
                if interval.state in working
            ),
            None,
        )
        completed = (
            next(
                (
                    interval.entered
                    for interval in ticket.intervals
                    if interval.state == terminal and interval.entered >= started
                ),
                None,
            )
            if started is not None
            else None
        )
        if started is not None and completed is not None:
            lead = _duration_seconds(started, completed)
            lead_values.append(lead)
            entry: dict[str, Any] = {
                "id": ticket.ticket,
                "started_at": started,
                "completed_at": completed,
                "lead_time_seconds": lead,
            }
            if ticket.lane is not None:
                entry["lane"] = ticket.lane
            if ticket.work_type is not None:
                entry["type"] = ticket.work_type
            lead_tickets.append(entry)
        last = ticket.intervals[-1]
        if last.exited is None and last.state != terminal:
            entered = last.entered
            for index in range(len(ticket.intervals) - 2, -1, -1):
                interval = ticket.intervals[index]
                if (
                    interval.state != last.state
                    or interval.exited != ticket.intervals[index + 1].entered
                ):
                    break
                entered = interval.entered
            aging_entry: dict[str, Any] = {
                "id": ticket.ticket,
                "state": last.state,
                "substate": last.substate,
                "entered": entered,
                "age_seconds": _duration_seconds(entered, now),
            }
            if ticket.lane is not None:
                aging_entry["lane"] = ticket.lane
            if ticket.work_type is not None:
                aging_entry["type"] = ticket.work_type
            aging.append(aging_entry)
    lead_tickets.sort(key=lambda entry: (entry["completed_at"], entry["id"]))
    aging.sort(key=lambda entry: (-entry["age_seconds"], entry["id"]))
    cumulative_flow: list[dict[str, Any]] = []
    for day in days:
        boundary = datetime.datetime.combine(
            day + datetime.timedelta(days=1),
            datetime.time.min,
            tzinfo=datetime.timezone.utc,
        )
        if day == _parse_timestamp(now).date():
            boundary = _parse_timestamp(now) + datetime.timedelta(microseconds=1)
        counts = {state: 0 for state in view["states"]}
        for ticket in tickets:
            for interval in ticket.intervals:
                if _parse_timestamp(interval.entered) < boundary and (
                    interval.exited is None
                    or _parse_timestamp(interval.exited) >= boundary
                ):
                    counts[interval.state] += 1
        cumulative_flow.append({"date": day.isoformat(), "counts": counts})
    per_state_time: list[dict[str, Any]] = []
    for state in view["states"]:
        total: int | float = 0
        holders: set[str] = set()
        for ticket in tickets:
            for interval in ticket.intervals:
                if interval.state != state:
                    continue
                holders.add(ticket.ticket)
                total += _duration_seconds(interval.entered, interval.exited or now)
        per_state_time.append(
            {"state": state, "total_seconds": total, "tickets": len(holders)}
        )
    lead_time = _lead_summary(lead_values)
    lead_time["tickets"] = lead_tickets
    model: dict[str, Any] = {
        "generated_at": now,
        "states": view["states"],
        "working_states": working,
        "terminal_state": terminal,
        "lead_time": lead_time,
        "throughput": _throughput_series(tickets, days, terminal),
        "cumulative_flow": cumulative_flow,
        "aging": aging,
        "per_state_time": per_state_time,
    }
    for key, declared, attribute in (
        ("by_type", view.get("types", []), "work_type"),
        ("by_lane", view.get("swimlanes", []), "lane"),
    ):
        groups: list[dict[str, Any]] = []
        for name in declared:
            members = [
                ticket for ticket in tickets if getattr(ticket, attribute) == name
            ]
            if not members:
                continue
            values = [
                entry["lead_time_seconds"]
                for entry in lead_tickets
                if entry.get("type" if key == "by_type" else "lane") == name
            ]
            groups.append(
                {
                    "type" if key == "by_type" else "lane": name,
                    "lead_time": _lead_summary(values),
                    "throughput": _throughput_series(members, days, terminal),
                }
            )
        if groups:
            model[key] = groups
    return json.dumps(model, indent=2)


def metrics(run_hook_fn: RunHook, clock: Clock) -> None:
    """Print flow metrics as one JSON document."""
    view = _fetch_describe_view(run_hook_fn)
    hook = _hook_command("list-intervals")
    if not hook:
        click.echo("LIST_INTERVALS_HOOK is not set", err=True)
        raise click.exceptions.Exit(2)
    result = run_hook_fn(hook, {})
    if result.returncode != 0:
        _raise_hook_failure("LIST_INTERVALS_HOOK", result)
    try:
        doc = tomllib.loads(result.stdout)
    except tomllib.TOMLDecodeError as exc:
        click.echo(f"list-intervals hook output is not valid TOML: {exc}", err=True)
        raise click.exceptions.Exit(2)
    now = clock()
    error = validate_list_intervals(doc, view, now)
    if error:
        click.echo(error, err=True)
        raise click.exceptions.Exit(2)
    tickets = [
        MetricsTicket(
            ticket=entry["id"],
            lane=entry.get("lane"),
            work_type=entry.get("type"),
            intervals=tuple(
                TicketInterval(
                    state=interval["state"],
                    substate=interval["substate"],
                    entered=interval["entered"],
                    exited=interval.get("exited"),
                )
                for interval in entry["intervals"]
            ),
        )
        for entry in doc["tickets"]
    ]
    click.echo(format_metrics(view, tickets, now))


@cli.command(name="metrics")
@click.pass_context
def metrics_command(ctx: click.Context) -> None:
    """Print flow metrics as one JSON document."""
    metrics(ctx.obj["run_hook"], ctx.obj["clock"])


@cli.command(name="board")
@click.option(
    "--format",
    "board_format",
    type=click.Choice(["html", "json"]),
    default="html",
    help=(
        "html renders the static page (deprecated); "
        "json prints the board data model a client "
        "renders its own view from."
    ),
)
@click.option(
    "--css",
    type=click.Path(exists=True, dir_okay=False, readable=True),
    default=None,
    help="Use the file's contents as the page's style, instead of the default.",
)
@click.pass_context
def board_command(ctx: click.Context, board_format: str, css: str | None) -> None:
    """Render the board as HTML, or as a JSON data model."""
    if board_format == "json" and css is not None:
        click.echo("--css applies to the html format only", err=True)
        raise click.exceptions.Exit(2)
    try:
        style = Path(css).read_text(encoding="utf-8") if css is not None else ""
    except UnicodeDecodeError:
        click.echo(f"css file {css!r} is not valid UTF-8", err=True)
        raise click.exceptions.Exit(2)
    board(style, board_format, ctx.obj["run_hook"], ctx.obj["clock"])
