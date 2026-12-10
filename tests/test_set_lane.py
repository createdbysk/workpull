"""Tests for workpull set-lane, through Click's runner."""

import os
from pathlib import Path
from typing import NamedTuple, TypedDict

import contextlib

import pytest
from click.testing import CliRunner, Result
from collections.abc import Callable

from workpull.cli import HookResult, cli

IsolatedFilesystem = Callable[[], contextlib.AbstractContextManager[str]]
HookCommand = Callable[[str], str]
NormalizeHelp = Callable[[str], str]


class HelpOutcome(TypedDict, total=False):
    exit_code: int
    help_text: str


class SetLaneRun(NamedTuple):
    result: Result
    called_hooks: tuple[str, ...]
    set_lane_env: dict[str, str]


RunSetLane = Callable[
    [
        str,
        str,
        str,
        dict[str, str],
        HookResult,
        HookResult,
        HookResult,
        HookResult,
        HookResult,
    ],
    SetLaneRun,
]

LANE_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]
default_lane = "Feature"

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf

[lane_limits]
Bug = 1
Feature = 2
"""

NO_DEFAULT_LANE_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf

[lane_limits]
Bug = 1
Feature = 2
"""

MULTI_LANE_VIEW = """states = ["Backlog", "In Progress", "Review", "Done"]
swimlanes = ["Bug", "Feature"]
default_lane = "Feature"

[wip_limits]
Backlog = inf
"In Progress" = 2
Review = 2
Done = inf

[lane_limits]
Bug = 1
Feature = 3
"""

EXPEDITE_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Expedite", "Bug", "Feature"]
default_lane = "Feature"
expedite_lane = "Expedite"

[wip_limits]
Backlog = inf
"In Progress" = 2
Done = inf

[lane_limits]
Expedite = 1
Bug = 1
Feature = 1
"""

MULTI_EXPEDITE_VIEW = """states = ["Backlog", "In Progress", "Review", "Done"]
swimlanes = ["Expedite", "Bug", "Feature"]
default_lane = "Feature"
expedite_lane = "Expedite"

[wip_limits]
Backlog = inf
"In Progress" = 2
Review = 2
Done = inf

[lane_limits]
Expedite = 1
Bug = 2
Feature = 2
"""

LANE_FREE_VIEW = """states = ["Backlog", "In Progress", "Done"]

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf
"""


def lane_count(count: int, bug: int, feature: int) -> str:
    return f"count = {count}\n" f'lanes = {{"Bug" = {bug}, "Feature" = {feature}}}\n'


def expedite_lane_count(count: int, expedite: int, bug: int, feature: int) -> str:
    return (
        f"count = {count}\n"
        f'lanes = {{"Expedite" = {expedite}, "Bug" = {bug}, '
        f'"Feature" = {feature}}}\n'
    )


def set_lane_env() -> dict[str, str]:
    env = dict(os.environ)
    env["GET_STATE_HOOK"] = "fake-get-state"
    env["DESCRIBE_HOOK"] = "fake-describe"
    env["COUNT_HOOK"] = "fake-count"
    env["GET_LANE_HOOK"] = "fake-get-lane"
    env["SET_LANE_HOOK"] = "fake-set-lane"
    return env


@pytest.fixture
def run_set_lane(runner: CliRunner) -> RunSetLane:
    def _run(
        ticket: str,
        lane: str,
        token: str,
        env: dict[str, str],
        get_state_result: HookResult,
        describe_result: HookResult,
        count_result: HookResult,
        get_lane_result: HookResult,
        set_lane_result: HookResult,
    ) -> SetLaneRun:
        called_hooks: list[str] = []
        captured_env: dict[str, str] = {}

        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
            called_hooks.append(hook)
            if hook == env.get("GET_STATE_HOOK"):
                if hook_env != {"WORKPULL_TICKET": ticket}:
                    return HookResult(1, "", "")
                return get_state_result
            if hook == env.get("DESCRIBE_HOOK"):
                if hook_env != {}:
                    return HookResult(1, "", "")
                return describe_result
            if hook == env.get("COUNT_HOOK"):
                if set(hook_env) != {"WORKPULL_STATE"}:
                    return HookResult(1, "", "")
                return count_result
            if hook == env.get("GET_LANE_HOOK"):
                if hook_env != {"WORKPULL_TICKET": ticket}:
                    return HookResult(1, "", "")
                return get_lane_result
            if hook == env.get("SET_LANE_HOOK"):
                captured_env.update(hook_env)
                if hook_env != {
                    "WORKPULL_TICKET": ticket,
                    "WORKPULL_LANE": lane,
                    "WORKPULL_TOKEN": token,
                }:
                    return HookResult(1, "", "")
                return set_lane_result
            return HookResult(1, "", "")

        result = runner.invoke(
            cli,
            ["set-lane", ticket, lane, "-"],
            env=env,
            obj={"run_hook": _fake_run_hook},
            input="token-1\n",
        )
        return SetLaneRun(
            result=result,
            called_hooks=tuple(called_hooks),
            set_lane_env=dict(captured_env),
        )

    return _run


def test_set_lane_help(runner: CliRunner, normalize_help: NormalizeHelp) -> None:
    # GIVEN
    expected: HelpOutcome = {
        "exit_code": 0,
        "help_text": normalize_help(
            """Usage: cli set-lane [OPTIONS] TICKET LANE TOKEN_FILE

            Set a ticket's lane.

            TOKEN_FILE holds the claim TOML claim-ticket wrote, or the raw token
            alone; '-' reads it from stdin. The token never travels in argv.

            Options:
              --help  Show this message and exit.
            """
        ),
    }
    # WHEN
    result = runner.invoke(cli, ["set-lane", "--help"])
    # THEN
    actual: HelpOutcome = {
        "exit_code": result.exit_code,
        "help_text": normalize_help(result.output),
    }
    assert expected == actual


def test_set_lane_happy_path(run_set_lane: RunSetLane) -> None:
    # WHEN
    run = run_set_lane(
        "ticket-1",
        "Feature",
        "token-1",
        set_lane_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(1, 1, 0), ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1-returned\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1-returned\n"
    assert run.set_lane_env == {
        "WORKPULL_TICKET": "ticket-1",
        "WORKPULL_LANE": "Feature",
        "WORKPULL_TOKEN": "token-1",
    }
    assert run.called_hooks == (
        "fake-get-state",
        "fake-describe",
        "fake-get-lane",
        "fake-set-lane",
    )


class SetLaneSameLaneCase(NamedTuple):
    case_name: str
    lane: str
    count_stdout: str
    current_lane: str


def _set_lane_same_lane_case_id(case: SetLaneSameLaneCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        SetLaneSameLaneCase(
            case_name="same_lane",
            lane="Bug",
            count_stdout=lane_count(1, 1, 0),
            current_lane="Bug",
        ),
        SetLaneSameLaneCase(
            case_name="same_default_lane_while_started",
            lane="Feature",
            count_stdout=lane_count(1, 0, 2),
            current_lane="Feature",
        ),
    ],
    ids=_set_lane_same_lane_case_id,
)
def test_set_lane_same_lane_skips_capacity_check(
    run_set_lane: RunSetLane, case: SetLaneSameLaneCase
) -> None:
    # WHEN
    run = run_set_lane(
        "ticket-1",
        case.lane,
        "token-1",
        set_lane_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, case.count_stdout, ""),
        HookResult(0, case.current_lane + "\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert "fake-count" not in run.called_hooks
    assert run.called_hooks.count("fake-set-lane") == 1


class SetLaneRefusalCase(NamedTuple):
    case_name: str
    lane: str
    get_state_stdout: str
    describe_stdout: str
    count_stdout: str
    get_lane_result: HookResult
    expected_output: str
    expected_get_lane_calls: int
    expected_count_calls: int


def _set_lane_refusal_case_id(case: SetLaneRefusalCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        SetLaneRefusalCase(
            case_name="started_ticket_into_default_lane",
            lane="Feature",
            get_state_stdout="In Progress\n",
            describe_stdout=LANE_VIEW,
            count_stdout=lane_count(1, 1, 0),
            get_lane_result=HookResult(0, "Bug\n", ""),
            expected_output=(
                "set-lane refused: started tickets cannot move into "
                "the default lane\n"
            ),
            expected_get_lane_calls=1,
            expected_count_calls=0,
        ),
        SetLaneRefusalCase(
            case_name="terminal_ticket_into_default_lane",
            lane="Feature",
            get_state_stdout="Done\n",
            describe_stdout=LANE_VIEW,
            count_stdout=lane_count(1, 1, 0),
            get_lane_result=HookResult(0, "Bug\n", ""),
            expected_output=(
                "set-lane refused: started tickets cannot move into "
                "the default lane\n"
            ),
            expected_get_lane_calls=1,
            expected_count_calls=0,
        ),
        SetLaneRefusalCase(
            case_name="undeclared_target_lane",
            lane="Other",
            get_state_stdout="Backlog\n",
            describe_stdout=LANE_VIEW,
            count_stdout=lane_count(1, 1, 0),
            get_lane_result=HookResult(0, "Bug\n", ""),
            expected_output=("set-lane refused: 'Other' is not a declared swimlane\n"),
            expected_get_lane_calls=0,
            expected_count_calls=0,
        ),
        SetLaneRefusalCase(
            case_name="lane_free_backend_declares_no_lanes",
            lane="Bug",
            get_state_stdout="Backlog\n",
            describe_stdout=LANE_FREE_VIEW,
            count_stdout="count = 1\n",
            get_lane_result=HookResult(0, "Bug\n", ""),
            expected_output="set-lane refused: 'Bug' is not a declared swimlane\n",
            expected_get_lane_calls=0,
            expected_count_calls=0,
        ),
        SetLaneRefusalCase(
            case_name="unknown_current_state",
            lane="Bug",
            get_state_stdout="Nope\n",
            describe_stdout=LANE_VIEW,
            count_stdout=lane_count(1, 0, 0),
            get_lane_result=HookResult(0, "Feature\n", ""),
            expected_output="set-lane refused: 'Nope' is not in describe\n",
            expected_get_lane_calls=0,
            expected_count_calls=0,
        ),
        SetLaneRefusalCase(
            case_name="target_lane_full",
            lane="Bug",
            get_state_stdout="In Progress\n",
            describe_stdout=LANE_VIEW,
            count_stdout=lane_count(1, 1, 1),
            get_lane_result=HookResult(0, "Feature\n", ""),
            expected_output="set-lane refused: lane 'Bug' is at its limit\n",
            expected_get_lane_calls=1,
            expected_count_calls=1,
        ),
        SetLaneRefusalCase(
            case_name="zero_limit_lane",
            lane="Bug",
            get_state_stdout="In Progress\n",
            describe_stdout=LANE_VIEW.replace("Bug = 1", "Bug = 0").replace(
                "Feature = 2", "Feature = 3"
            ),
            count_stdout=lane_count(1, 0, 1),
            get_lane_result=HookResult(0, "Feature\n", ""),
            expected_output="set-lane refused: lane 'Bug' is at its limit\n",
            expected_get_lane_calls=1,
            expected_count_calls=1,
        ),
    ],
    ids=_set_lane_refusal_case_id,
)
def test_set_lane_refusals(run_set_lane: RunSetLane, case: SetLaneRefusalCase) -> None:
    # WHEN
    run = run_set_lane(
        "ticket-1",
        case.lane,
        "token-1",
        set_lane_env(),
        HookResult(0, case.get_state_stdout, ""),
        HookResult(0, case.describe_stdout, ""),
        HookResult(0, case.count_stdout, ""),
        case.get_lane_result,
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == case.expected_output
    assert "fake-set-lane" not in run.called_hooks
    assert run.called_hooks.count("fake-get-lane") == case.expected_get_lane_calls
    assert run.called_hooks.count("fake-count") == case.expected_count_calls


def test_set_lane_in_first_state_never_refuses_on_capacity(
    run_set_lane: RunSetLane,
) -> None:
    # WHEN
    run = run_set_lane(
        "ticket-1",
        "Bug",
        "token-1",
        set_lane_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(1, 1, 0), ""),
        HookResult(0, "Feature\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert "fake-count" not in run.called_hooks


def test_set_lane_in_terminal_state_skips_capacity_check(
    run_set_lane: RunSetLane,
) -> None:
    # WHEN
    run = run_set_lane(
        "ticket-1",
        "Bug",
        "token-1",
        set_lane_env(),
        HookResult(0, "Done\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(1, 1, 0), ""),
        HookResult(0, "Feature\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert "fake-count" not in run.called_hooks


def test_set_lane_blocked_by_lane_total_from_other_state(
    runner: CliRunner,
) -> None:
    # GIVEN
    env = set_lane_env()
    count_by_state = {
        "Backlog": HookResult(0, lane_count(0, 0, 0), ""),
        "In Progress": HookResult(0, lane_count(1, 1, 0), ""),
        "Review": HookResult(0, lane_count(0, 0, 0), ""),
        "Done": HookResult(0, lane_count(0, 0, 0), ""),
    }
    called_hooks: list[str] = []

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        called_hooks.append(hook)
        if hook == "fake-get-state":
            if hook_env != {"WORKPULL_TICKET": "ticket-1"}:
                return HookResult(1, "", "")
            return HookResult(0, "Review\n", "")
        if hook == "fake-describe":
            if hook_env != {}:
                return HookResult(1, "", "")
            return HookResult(0, MULTI_LANE_VIEW, "")
        if hook == "fake-count":
            if set(hook_env) != {"WORKPULL_STATE"}:
                return HookResult(1, "", "")
            return count_by_state[hook_env["WORKPULL_STATE"]]
        if hook == "fake-get-lane":
            if hook_env != {"WORKPULL_TICKET": "ticket-1"}:
                return HookResult(1, "", "")
            return HookResult(0, "Feature\n", "")
        if hook == "fake-set-lane":
            return HookResult(0, "ticket-1\n", "")
        return HookResult(1, "", "")

    # WHEN
    result = runner.invoke(
        cli,
        ["set-lane", "ticket-1", "Bug", "-"],
        env=env,
        obj={"run_hook": _fake_run_hook},
        input="token-1\n",
    )
    # THEN
    assert result.exit_code == 2
    assert result.output == "set-lane refused: lane 'Bug' is at its limit\n"
    assert "fake-set-lane" not in called_hooks


def test_set_lane_deescalation_refused_when_state_at_limit(
    runner: CliRunner,
) -> None:
    # GIVEN an expedite ticket in a working state whose
    # counted WIP is at its limit, with room in the
    # target lane: de-escalation would raise the counted
    # WIP over the limit, because the count excludes
    # expedite tickets (design 025)
    env = set_lane_env()
    count_by_state = {
        "In Progress": HookResult(0, expedite_lane_count(2, 1, 0, 2), ""),
        "Review": HookResult(0, expedite_lane_count(0, 0, 0, 0), ""),
    }
    called_hooks: list[str] = []

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        called_hooks.append(hook)
        if hook == "fake-get-state":
            if hook_env != {"WORKPULL_TICKET": "ticket-1"}:
                return HookResult(1, "", "")
            return HookResult(0, "In Progress\n", "")
        if hook == "fake-describe":
            if hook_env != {}:
                return HookResult(1, "", "")
            return HookResult(0, MULTI_EXPEDITE_VIEW, "")
        if hook == "fake-count":
            if set(hook_env) != {"WORKPULL_STATE"}:
                return HookResult(1, "", "")
            return count_by_state[hook_env["WORKPULL_STATE"]]
        if hook == "fake-get-lane":
            if hook_env != {"WORKPULL_TICKET": "ticket-1"}:
                return HookResult(1, "", "")
            return HookResult(0, "Expedite\n", "")
        if hook == "fake-set-lane":
            return HookResult(0, "ticket-1\n", "")
        return HookResult(1, "", "")

    # WHEN
    result = runner.invoke(
        cli,
        ["set-lane", "ticket-1", "Bug", "-"],
        env=env,
        obj={"run_hook": _fake_run_hook},
        input="token-1\n",
    )
    # THEN
    assert result.exit_code == 2
    assert result.output == "set-lane refused: 'In Progress' is at its limit\n"
    assert "fake-set-lane" not in called_hooks


class SetLaneDeescalationCase(NamedTuple):
    case_name: str
    get_state_stdout: str
    count_stdout: str
    expected_count_calls: int


def _set_lane_deescalation_case_id(case: SetLaneDeescalationCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        SetLaneDeescalationCase(
            case_name="working_state_with_room",
            get_state_stdout="In Progress\n",
            count_stdout=expedite_lane_count(1, 1, 0, 1),
            expected_count_calls=1,
        ),
        SetLaneDeescalationCase(
            case_name="first_state_at_limit",
            get_state_stdout="Backlog\n",
            count_stdout=expedite_lane_count(2, 1, 1, 1),
            expected_count_calls=0,
        ),
        SetLaneDeescalationCase(
            case_name="terminal_state_at_limit",
            get_state_stdout="Done\n",
            count_stdout=expedite_lane_count(2, 1, 1, 1),
            expected_count_calls=0,
        ),
    ],
    ids=_set_lane_deescalation_case_id,
)
def test_set_lane_deescalation_allowed(
    run_set_lane: RunSetLane, case: SetLaneDeescalationCase
) -> None:
    # WHEN
    run = run_set_lane(
        "ticket-1",
        "Bug",
        "token-1",
        set_lane_env(),
        HookResult(0, case.get_state_stdout, ""),
        HookResult(0, EXPEDITE_VIEW, ""),
        HookResult(0, case.count_stdout, ""),
        HookResult(0, "Expedite\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-count") == case.expected_count_calls
    assert run.called_hooks.count("fake-set-lane") == 1


class SetLaneEscalationCase(NamedTuple):
    case_name: str
    count_stdout: str
    expected_exit_code: int
    expected_output: str
    expected_set_lane_calls: int


def _set_lane_escalation_case_id(case: SetLaneEscalationCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        SetLaneEscalationCase(
            case_name="state_at_limit_expedite_empty",
            count_stdout=expedite_lane_count(2, 0, 1, 1),
            expected_exit_code=0,
            expected_output="ticket-1\n",
            expected_set_lane_calls=1,
        ),
        SetLaneEscalationCase(
            case_name="expedite_occupied",
            count_stdout=expedite_lane_count(1, 1, 1, 0),
            expected_exit_code=2,
            expected_output="set-lane refused: lane 'Expedite' is at its limit\n",
            expected_set_lane_calls=0,
        ),
    ],
    ids=_set_lane_escalation_case_id,
)
def test_set_lane_escalation_into_expedite(
    run_set_lane: RunSetLane, case: SetLaneEscalationCase
) -> None:
    # WHEN
    run = run_set_lane(
        "ticket-1",
        "Expedite",
        "token-1",
        set_lane_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, EXPEDITE_VIEW, ""),
        HookResult(0, case.count_stdout, ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    if case.expected_exit_code == 0:
        assert run.result.exception is None
    assert run.result.exit_code == case.expected_exit_code
    assert run.result.output == case.expected_output
    assert run.called_hooks.count("fake-set-lane") == case.expected_set_lane_calls


def test_set_lane_ticket_with_no_current_lane(run_set_lane: RunSetLane) -> None:
    # WHEN
    run = run_set_lane(
        "ticket-1",
        "Bug",
        "token-1",
        set_lane_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(1, 0, 1), ""),
        HookResult(1, "", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-count") == 0


class SetLaneHookFailureCase(NamedTuple):
    case_name: str
    missing_hook: str
    get_state_result: HookResult
    describe_result: HookResult
    count_result: HookResult
    get_lane_result: HookResult
    set_lane_result: HookResult
    expected_exit_code: int
    expected_output: str


def _set_lane_hook_failure_case_id(case: SetLaneHookFailureCase) -> str:
    return case.case_name


_OK_GET_STATE = HookResult(0, "In Progress\n", "")
_OK_DESCRIBE = HookResult(0, NO_DEFAULT_LANE_VIEW, "")
_OK_COUNT = HookResult(0, lane_count(1, 1, 0), "")
_OK_GET_LANE = HookResult(0, "Bug\n", "")
_OK_SET_LANE = HookResult(0, "ticket-1\n", "")


@pytest.mark.parametrize(
    "case",
    [
        SetLaneHookFailureCase(
            case_name="missing_get_state_hook",
            missing_hook="GET_STATE_HOOK",
            get_state_result=_OK_GET_STATE,
            describe_result=_OK_DESCRIBE,
            count_result=_OK_COUNT,
            get_lane_result=_OK_GET_LANE,
            set_lane_result=_OK_SET_LANE,
            expected_exit_code=2,
            expected_output="GET_STATE_HOOK is not set\n",
        ),
        SetLaneHookFailureCase(
            case_name="missing_describe_hook",
            missing_hook="DESCRIBE_HOOK",
            get_state_result=_OK_GET_STATE,
            describe_result=_OK_DESCRIBE,
            count_result=_OK_COUNT,
            get_lane_result=_OK_GET_LANE,
            set_lane_result=_OK_SET_LANE,
            expected_exit_code=2,
            expected_output="DESCRIBE_HOOK is not set\n",
        ),
        SetLaneHookFailureCase(
            case_name="missing_get_lane_hook",
            missing_hook="GET_LANE_HOOK",
            get_state_result=_OK_GET_STATE,
            describe_result=_OK_DESCRIBE,
            count_result=_OK_COUNT,
            get_lane_result=_OK_GET_LANE,
            set_lane_result=_OK_SET_LANE,
            expected_exit_code=2,
            expected_output="GET_LANE_HOOK is not set\n",
        ),
        SetLaneHookFailureCase(
            case_name="missing_count_hook",
            missing_hook="COUNT_HOOK",
            get_state_result=_OK_GET_STATE,
            describe_result=_OK_DESCRIBE,
            count_result=_OK_COUNT,
            get_lane_result=_OK_GET_LANE,
            set_lane_result=_OK_SET_LANE,
            expected_exit_code=2,
            expected_output="COUNT_HOOK is not set\n",
        ),
        SetLaneHookFailureCase(
            case_name="missing_set_lane_hook",
            missing_hook="SET_LANE_HOOK",
            get_state_result=_OK_GET_STATE,
            describe_result=_OK_DESCRIBE,
            count_result=_OK_COUNT,
            get_lane_result=_OK_GET_LANE,
            set_lane_result=_OK_SET_LANE,
            expected_exit_code=2,
            expected_output="SET_LANE_HOOK is not set\n",
        ),
        SetLaneHookFailureCase(
            case_name="failing_get_state_hook",
            missing_hook="",
            get_state_result=HookResult(3, "", ""),
            describe_result=_OK_DESCRIBE,
            count_result=_OK_COUNT,
            get_lane_result=_OK_GET_LANE,
            set_lane_result=_OK_SET_LANE,
            expected_exit_code=3,
            expected_output="GET_STATE_HOOK failed with exit code 3: hook wrote nothing to stderr\n",
        ),
        SetLaneHookFailureCase(
            case_name="failing_describe_hook",
            missing_hook="",
            get_state_result=_OK_GET_STATE,
            describe_result=HookResult(3, "", ""),
            count_result=_OK_COUNT,
            get_lane_result=_OK_GET_LANE,
            set_lane_result=_OK_SET_LANE,
            expected_exit_code=3,
            expected_output="DESCRIBE_HOOK failed with exit code 3: hook wrote nothing to stderr\n",
        ),
        SetLaneHookFailureCase(
            case_name="failing_count_hook",
            missing_hook="",
            get_state_result=_OK_GET_STATE,
            describe_result=_OK_DESCRIBE,
            count_result=HookResult(3, "", ""),
            get_lane_result=_OK_GET_LANE,
            set_lane_result=_OK_SET_LANE,
            expected_exit_code=3,
            expected_output="COUNT_HOOK failed with exit code 3: hook wrote nothing to stderr\n",
        ),
        SetLaneHookFailureCase(
            case_name="failing_set_lane_hook",
            missing_hook="",
            get_state_result=_OK_GET_STATE,
            describe_result=_OK_DESCRIBE,
            count_result=_OK_COUNT,
            get_lane_result=_OK_GET_LANE,
            set_lane_result=HookResult(3, "", ""),
            expected_exit_code=3,
            expected_output="SET_LANE_HOOK failed with exit code 3: hook wrote nothing to stderr\n",
        ),
        SetLaneHookFailureCase(
            case_name="empty_get_state_output",
            missing_hook="",
            get_state_result=HookResult(0, "", ""),
            describe_result=_OK_DESCRIBE,
            count_result=_OK_COUNT,
            get_lane_result=_OK_GET_LANE,
            set_lane_result=_OK_SET_LANE,
            expected_exit_code=2,
            expected_output="get-state hook returned no state\n",
        ),
        SetLaneHookFailureCase(
            case_name="empty_get_lane_output",
            missing_hook="",
            get_state_result=_OK_GET_STATE,
            describe_result=_OK_DESCRIBE,
            count_result=_OK_COUNT,
            get_lane_result=HookResult(0, "", ""),
            set_lane_result=_OK_SET_LANE,
            expected_exit_code=2,
            expected_output="get-lane hook returned no lane\n",
        ),
        SetLaneHookFailureCase(
            case_name="undeclared_current_lane",
            missing_hook="",
            get_state_result=_OK_GET_STATE,
            describe_result=_OK_DESCRIBE,
            count_result=_OK_COUNT,
            get_lane_result=HookResult(0, "Other\n", ""),
            set_lane_result=_OK_SET_LANE,
            expected_exit_code=2,
            expected_output=(
                "get-lane hook returned a lane not in describe: 'Other'\n"
            ),
        ),
        SetLaneHookFailureCase(
            case_name="empty_set_lane_output",
            missing_hook="",
            get_state_result=_OK_GET_STATE,
            describe_result=_OK_DESCRIBE,
            count_result=_OK_COUNT,
            get_lane_result=_OK_GET_LANE,
            set_lane_result=HookResult(0, "", ""),
            expected_exit_code=2,
            expected_output="set-lane hook returned no ticket id\n",
        ),
        SetLaneHookFailureCase(
            case_name="invalid_describe_toml",
            missing_hook="",
            get_state_result=_OK_GET_STATE,
            describe_result=HookResult(0, "wait = \n", ""),
            count_result=_OK_COUNT,
            get_lane_result=_OK_GET_LANE,
            set_lane_result=_OK_SET_LANE,
            expected_exit_code=2,
            expected_output=(
                "describe hook output is not valid TOML: "
                "Invalid value (at line 1, column 8)\n"
            ),
        ),
        SetLaneHookFailureCase(
            case_name="invalid_count_toml",
            missing_hook="",
            get_state_result=_OK_GET_STATE,
            describe_result=_OK_DESCRIBE,
            count_result=HookResult(0, "wait = \n", ""),
            get_lane_result=_OK_GET_LANE,
            set_lane_result=_OK_SET_LANE,
            expected_exit_code=2,
            expected_output=(
                "count hook output is not valid TOML: "
                "Invalid value (at line 1, column 8)\n"
            ),
        ),
    ],
    ids=_set_lane_hook_failure_case_id,
)
def test_set_lane_hook_failures(
    run_set_lane: RunSetLane, case: SetLaneHookFailureCase
) -> None:
    # GIVEN
    env = set_lane_env()
    if case.missing_hook:
        env.pop(case.missing_hook, None)
    # WHEN
    run = run_set_lane(
        "ticket-1",
        "Feature",
        "token-1",
        env,
        case.get_state_result,
        case.describe_result,
        case.count_result,
        case.get_lane_result,
        case.set_lane_result,
    )
    # THEN
    assert run.result.exit_code == case.expected_exit_code
    assert run.result.output == case.expected_output


def write_mock_hook(filename: str, body: str, hook_command: HookCommand) -> str:
    hook = Path(filename)
    hook.write_text(body)
    return hook_command(filename)


def test_set_lane_real_hook(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # WHEN
    with isolated_filesystem():
        get_state_hook = write_mock_hook(
            "mock_get_state.py",
            "import os, sys\n"
            "if os.environ.get('WORKPULL_TICKET') != 'ticket-1':\n"
            "    sys.exit(1)\n"
            "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_TICKET'}:\n"
            "    sys.exit(1)\n"
            "sys.stdout.write('Backlog\\n')\n",
            hook_command,
        )
        describe_hook = write_mock_hook(
            "mock_describe.py",
            "import os, sys\n"
            "if {key for key in os.environ if key.startswith('WORKPULL_')}:\n"
            "    sys.exit(1)\n"
            "sys.stdout.write(" + repr(LANE_VIEW) + ")\n",
            hook_command,
        )
        count_hook = write_mock_hook(
            "mock_count.py",
            "import os, sys\n"
            "if os.environ.get('WORKPULL_STATE') != 'Backlog':\n"
            "    sys.exit(1)\n"
            "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_STATE'}:\n"
            "    sys.exit(1)\n"
            "sys.stdout.write(" + repr(lane_count(1, 1, 0)) + ")\n",
            hook_command,
        )
        get_lane_hook = write_mock_hook(
            "mock_get_lane.py",
            "import os, sys\n"
            "if os.environ.get('WORKPULL_TICKET') != 'ticket-1':\n"
            "    sys.exit(1)\n"
            "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_TICKET'}:\n"
            "    sys.exit(1)\n"
            "sys.stdout.write('Bug\\n')\n",
            hook_command,
        )
        set_lane_hook = write_mock_hook(
            "mock_set_lane.py",
            "import os, sys\n"
            "if os.environ.get('WORKPULL_TICKET') != 'ticket-1':\n"
            "    sys.exit(1)\n"
            "if os.environ.get('WORKPULL_LANE') != 'Feature':\n"
            "    sys.exit(1)\n"
            "if os.environ.get('WORKPULL_TOKEN') != 'token-1':\n"
            "    sys.exit(1)\n"
            "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_TICKET', 'WORKPULL_LANE', 'WORKPULL_TOKEN'}:\n"
            "    sys.exit(1)\n"
            "sys.stdout.write('ticket-1\\n')\n",
            hook_command,
        )
        env = dict(os.environ)
        env["GET_STATE_HOOK"] = get_state_hook
        env["DESCRIBE_HOOK"] = describe_hook
        env["COUNT_HOOK"] = count_hook
        env["GET_LANE_HOOK"] = get_lane_hook
        env["SET_LANE_HOOK"] = set_lane_hook
        result = runner.invoke(
            cli,
            ["set-lane", "ticket-1", "Feature", "-"],
            env=env,
            obj={},
            input="token-1\n",
        )
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert result.output == "ticket-1\n"
