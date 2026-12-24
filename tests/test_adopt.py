"""Tests for workpull adopt, through Click's runner."""

import os
from pathlib import Path
from typing import NamedTuple, TypedDict


import pytest
from click.testing import CliRunner, Result
from collections.abc import Callable

from workpull.cli import HookResult, cli

from conftest import IsolatedFilesystem, THREE_STATE_VIEW

RunAdopt = Callable[[str, str, dict[str, str], HookResult], Result]
HookCommand = Callable[[str], str]
NormalizeHelp = Callable[[str], str]

NO_LANE = "WORKPULL_NO_LANE"

DESCRIBE_VIEW = THREE_STATE_VIEW

FINITE_TERMINAL_DESCRIBE_VIEW = """states = ["Backlog", "In Progress", "Done"]

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = 2
"""

LANE_DESCRIBE_VIEW = """states = ["Backlog", "In Progress", "Done"]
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


class TicketOutcome(TypedDict, total=False):
    exit_code: int
    ticket_id: str | None


class HelpOutcome(TypedDict, total=False):
    exit_code: int
    help_text: str


def write_mock_hook(ticket_id: str, hook_command: HookCommand) -> str:
    hook = Path("mock_adopt.py")
    hook.write_text(
        "import os, sys\n"
        "if os.environ.get('WORKPULL_TICKET') != 'ticket-1':\n"
        "    sys.exit(1)\n"
        "if os.environ.get('WORKPULL_LANE') != 'WORKPULL_NO_LANE':\n"
        "    sys.exit(1)\n"
        "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_TICKET', 'WORKPULL_LANE', 'WORKPULL_TIMESTAMP'}:\n"
        "    sys.exit(1)\n"
        f"sys.stdout.write('{ticket_id}\\n')\n"
    )
    return hook_command("mock_adopt.py")


def write_mock_describe_hook(hook_command: HookCommand) -> str:
    hook = Path("mock_describe.py")
    hook.write_text("import sys\n" f"sys.stdout.write({DESCRIBE_VIEW!r})\n")
    return hook_command("mock_describe.py")


def adopt_outcome(result: Result) -> TicketOutcome:
    outcome: TicketOutcome = {"exit_code": result.exit_code}
    if result.exit_code == 0:
        outcome["ticket_id"] = result.output.strip()
    else:
        outcome["ticket_id"] = None
    return outcome


@pytest.fixture
def run_adopt(runner: CliRunner) -> RunAdopt:
    def _run(
        ticket: str, lane: str, env: dict[str, str], hook_result: HookResult
    ) -> Result:
        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
            # Core stamps mutating hooks with
            # WORKPULL_TIMESTAMP (design 029); the
            # exact stamp is pinned in test_times.py.
            hook_env.pop("WORKPULL_TIMESTAMP", None)
            if hook == env.get("DESCRIBE_HOOK"):
                if hook_env != {}:
                    return HookResult(1, "", "")
                return HookResult(0, DESCRIBE_VIEW, "")
            if hook == env.get("PRIORITIZE_HOOK"):
                if hook_env != {
                    "WORKPULL_TICKET": ticket,
                    "WORKPULL_AFTER": "WORKPULL_BOTTOM",
                }:
                    return HookResult(1, "", "")
                return HookResult(0, f"{ticket}\n", "")
            if hook != env.get("ADOPT_HOOK"):
                return HookResult(1, "", "")
            if hook_env != {"WORKPULL_TICKET": ticket, "WORKPULL_LANE": lane}:
                return HookResult(1, "", "")
            return hook_result

        return runner.invoke(
            cli,
            ["adopt", ticket, lane],
            env=env,
            obj={"run_hook": _fake_run_hook},
        )

    return _run


@pytest.mark.parametrize("ticket_id", ["ticket-1", "0"])
def test_adopt_happy_path(run_adopt: RunAdopt, ticket_id: str) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": ticket_id}
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "describe-hook"
    env["ADOPT_HOOK"] = "fake-hook"
    env["PRIORITIZE_HOOK"] = "prioritize-hook"
    result = run_adopt("ticket-1", NO_LANE, env, HookResult(0, f"{ticket_id}\n", ""))
    # THEN
    assert result.exception is None
    actual: TicketOutcome = adopt_outcome(result)
    assert expected == actual


def test_adopt_real_hook(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": "ticket-1"}
    # WHEN
    with isolated_filesystem():
        hook = write_mock_hook("ticket-1", hook_command)
        describe_hook = write_mock_describe_hook(hook_command)
        prioritize = Path("mock_prioritize.py")
        prioritize.write_text(
            "import os, sys\n"
            "if os.environ.get('WORKPULL_AFTER') != 'WORKPULL_BOTTOM':\n"
            "    sys.exit(1)\n"
            "sys.stdout.write('ticket-1\\n')\n"
        )
        env = dict(os.environ)
        env["DESCRIBE_HOOK"] = describe_hook
        env["ADOPT_HOOK"] = hook
        env["PRIORITIZE_HOOK"] = hook_command("mock_prioritize.py")
        result = runner.invoke(cli, ["adopt", "ticket-1", NO_LANE], env=env, obj={})
    # THEN
    assert result.exception is None
    actual: TicketOutcome = adopt_outcome(result)
    assert expected == actual


def test_adopt_missing_hook(run_adopt: RunAdopt) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 2, "ticket_id": None}
    # WHEN
    env = dict(os.environ)
    env.pop("ADOPT_HOOK", None)
    result = run_adopt("ticket-1", NO_LANE, env, HookResult(0, "ticket-1\n", ""))
    # THEN
    actual: TicketOutcome = adopt_outcome(result)
    assert expected == actual


def test_adopt_failing_hook(run_adopt: RunAdopt) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 3, "ticket_id": None}
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "describe-hook"
    env["ADOPT_HOOK"] = "fake-hook"
    env["PRIORITIZE_HOOK"] = "prioritize-hook"
    result = run_adopt("ticket-1", NO_LANE, env, HookResult(3, "", ""))
    # THEN
    actual: TicketOutcome = adopt_outcome(result)
    assert expected == actual


def test_adopt_empty_ticket_id(run_adopt: RunAdopt) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 2, "ticket_id": None}
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "describe-hook"
    env["ADOPT_HOOK"] = "fake-hook"
    env["PRIORITIZE_HOOK"] = "prioritize-hook"
    result = run_adopt("ticket-1", NO_LANE, env, HookResult(0, "", ""))
    # THEN
    actual: TicketOutcome = adopt_outcome(result)
    assert expected == actual


class HookCall(NamedTuple):
    hook: str
    hook_env: dict[str, str]


class AdoptInProgressRun(NamedTuple):
    result: Result
    calls: tuple[HookCall, ...]


RunAdoptInProgress = Callable[
    [str, str, dict[str, str], HookResult, HookResult, HookResult, HookResult],
    AdoptInProgressRun,
]


@pytest.fixture
def run_adopt_in_progress(runner: CliRunner) -> RunAdoptInProgress:
    def _run(
        ticket: str,
        lane: str,
        env: dict[str, str],
        get_state_result: HookResult,
        describe_result: HookResult,
        count_result: HookResult,
        adopt_result: HookResult,
    ) -> AdoptInProgressRun:
        results_by_hook = {
            env.get("GET_STATE_HOOK"): get_state_result,
            env.get("DESCRIBE_HOOK"): describe_result,
            env.get("COUNT_HOOK"): count_result,
            env.get("ADOPT_HOOK"): adopt_result,
            env.get("PRIORITIZE_HOOK"): HookResult(0, f"{ticket}\n", ""),
        }
        calls: list[HookCall] = []

        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
            # Core stamps mutating hooks with
            # WORKPULL_TIMESTAMP (design 029); the
            # exact stamp is pinned in test_times.py.
            hook_env.pop("WORKPULL_TIMESTAMP", None)
            calls.append(HookCall(hook=hook, hook_env=dict(hook_env)))
            result = results_by_hook.get(hook)
            if result is None:
                return HookResult(1, "", "")
            return result

        result = runner.invoke(
            cli,
            ["adopt", ticket, lane],
            env=env,
            obj={"run_hook": _fake_run_hook},
        )
        return AdoptInProgressRun(result=result, calls=tuple(calls))

    return _run


def in_progress_env() -> dict[str, str]:
    env = dict(os.environ)
    env["GET_STATE_HOOK"] = "get-state-hook"
    env["DESCRIBE_HOOK"] = "describe-hook"
    env["COUNT_HOOK"] = "count-hook"
    env["ADOPT_HOOK"] = "adopt-hook"
    env["PRIORITIZE_HOOK"] = "prioritize-hook"
    return env


def test_adopt_in_progress_with_capacity_enters_matching_state(
    run_adopt_in_progress: RunAdoptInProgress,
) -> None:
    # GIVEN
    expected_calls = (
        HookCall(hook="describe-hook", hook_env={}),
        HookCall(hook="get-state-hook", hook_env={"WORKPULL_TICKET": "ticket-1"}),
        HookCall(hook="count-hook", hook_env={"WORKPULL_STATE": "In Progress"}),
        HookCall(
            hook="adopt-hook",
            hook_env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_LANE": NO_LANE,
                "WORKPULL_TO_STATE": "In Progress",
            },
        ),
        HookCall(
            hook="prioritize-hook",
            hook_env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_AFTER": "WORKPULL_BOTTOM",
            },
        ),
    )
    # WHEN
    run = run_adopt_in_progress(
        "ticket-1",
        NO_LANE,
        in_progress_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        HookResult(0, "count = 1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.calls == expected_calls


class AdoptPreCheckCase(NamedTuple):
    case_name: str
    get_state_result: HookResult
    describe_result: HookResult
    count_result: HookResult
    adopt_result: HookResult
    expected_exit_code: int
    expected_output: str
    expected_calls: tuple[HookCall, ...]


def _adopt_pre_check_case_id(case: AdoptPreCheckCase) -> str:
    return case.case_name


_GET_STATE_CALL = HookCall(
    hook="get-state-hook", hook_env={"WORKPULL_TICKET": "ticket-1"}
)
_DESCRIBE_CALL = HookCall(hook="describe-hook", hook_env={})
_COUNT_CALL = HookCall(hook="count-hook", hook_env={"WORKPULL_STATE": "In Progress"})
_COUNT_DONE_CALL = HookCall(hook="count-hook", hook_env={"WORKPULL_STATE": "Done"})
_ADOPT_IN_PROGRESS_CALL = HookCall(
    hook="adopt-hook",
    hook_env={
        "WORKPULL_TICKET": "ticket-1",
        "WORKPULL_LANE": NO_LANE,
        "WORKPULL_TO_STATE": "In Progress",
    },
)
_ADOPT_DONE_CALL = HookCall(
    hook="adopt-hook",
    hook_env={
        "WORKPULL_TICKET": "ticket-1",
        "WORKPULL_LANE": NO_LANE,
        "WORKPULL_TO_STATE": "Done",
    },
)
_PRIORITIZE_CALL = HookCall(
    hook="prioritize-hook",
    hook_env={"WORKPULL_TICKET": "ticket-1", "WORKPULL_AFTER": "WORKPULL_BOTTOM"},
)
_ADOPT_FIRST_STATE_CALL = HookCall(
    hook="adopt-hook",
    hook_env={"WORKPULL_TICKET": "ticket-1", "WORKPULL_LANE": NO_LANE},
)


@pytest.mark.parametrize(
    "case",
    [
        AdoptPreCheckCase(
            case_name="matching_state_at_limit_is_refused",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "count = 3\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=2,
            expected_output="adopt refused: 'In Progress' is at its limit\n",
            expected_calls=(_DESCRIBE_CALL, _GET_STATE_CALL, _COUNT_CALL),
        ),
        AdoptPreCheckCase(
            case_name="matching_state_above_limit_is_refused",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "count = 4\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=2,
            expected_output="adopt refused: 'In Progress' is at its limit\n",
            expected_calls=(_DESCRIBE_CALL, _GET_STATE_CALL, _COUNT_CALL),
        ),
        AdoptPreCheckCase(
            case_name="matching_state_one_below_limit_is_adopted",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "count = 2\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=0,
            expected_output="ticket-1\n",
            expected_calls=(
                _DESCRIBE_CALL,
                _GET_STATE_CALL,
                _COUNT_CALL,
                _ADOPT_IN_PROGRESS_CALL,
                _PRIORITIZE_CALL,
            ),
        ),
        AdoptPreCheckCase(
            case_name="infinite_limit_always_has_capacity",
            get_state_result=HookResult(0, "Done\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "count = 100\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=0,
            expected_output="ticket-1\n",
            expected_calls=(
                _DESCRIBE_CALL,
                _GET_STATE_CALL,
                _COUNT_DONE_CALL,
                _ADOPT_DONE_CALL,
                _PRIORITIZE_CALL,
            ),
        ),
        AdoptPreCheckCase(
            case_name="terminal_state_at_limit_is_refused",
            get_state_result=HookResult(0, "Done\n", ""),
            describe_result=HookResult(0, FINITE_TERMINAL_DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "count = 2\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=2,
            expected_output="adopt refused: 'Done' is at its limit\n",
            expected_calls=(_DESCRIBE_CALL, _GET_STATE_CALL, _COUNT_DONE_CALL),
        ),
        AdoptPreCheckCase(
            case_name="state_not_in_describe_is_refused",
            get_state_result=HookResult(0, "Nope\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "count = 0\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=2,
            expected_output="adopt refused: 'Nope' is not in describe\n",
            expected_calls=(_DESCRIBE_CALL, _GET_STATE_CALL),
        ),
        AdoptPreCheckCase(
            case_name="first_state_reported_adopts_ungated",
            get_state_result=HookResult(0, "Backlog\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "count = 0\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=0,
            expected_output="ticket-1\n",
            expected_calls=(
                _DESCRIBE_CALL,
                _GET_STATE_CALL,
                _ADOPT_FIRST_STATE_CALL,
                _PRIORITIZE_CALL,
            ),
        ),
        AdoptPreCheckCase(
            case_name="get_state_failure_adopts_into_first_state",
            get_state_result=HookResult(1, "", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "count = 0\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=0,
            expected_output="ticket-1\n",
            expected_calls=(
                _DESCRIBE_CALL,
                _GET_STATE_CALL,
                _ADOPT_FIRST_STATE_CALL,
                _PRIORITIZE_CALL,
            ),
        ),
        AdoptPreCheckCase(
            case_name="get_state_empty_output_is_refused",
            get_state_result=HookResult(0, "", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "count = 0\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=2,
            expected_output="get-state hook returned no state\n",
            expected_calls=(_DESCRIBE_CALL, _GET_STATE_CALL),
        ),
        AdoptPreCheckCase(
            case_name="describe_failure_preserves_exit_code",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(4, "", ""),
            count_result=HookResult(0, "count = 0\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=4,
            expected_output="DESCRIBE_HOOK failed with exit code 4: hook wrote nothing to stderr\n",
            expected_calls=(_DESCRIBE_CALL,),
        ),
        AdoptPreCheckCase(
            case_name="count_failure_preserves_exit_code",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(5, "", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=5,
            expected_output="COUNT_HOOK failed with exit code 5: hook wrote nothing to stderr\n",
            expected_calls=(_DESCRIBE_CALL, _GET_STATE_CALL, _COUNT_CALL),
        ),
        AdoptPreCheckCase(
            case_name="malformed_describe_toml_is_refused",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(0, "wait = \n", ""),
            count_result=HookResult(0, "count = 0\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=2,
            expected_output=(
                "describe hook output is not valid TOML: "
                "Invalid value (at line 1, column 8)\n"
            ),
            expected_calls=(_DESCRIBE_CALL,),
        ),
        AdoptPreCheckCase(
            case_name="malformed_count_toml_is_refused",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "wait = \n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=2,
            expected_output=(
                "count hook output is not valid TOML: "
                "Invalid value (at line 1, column 8)\n"
            ),
            expected_calls=(_DESCRIBE_CALL, _GET_STATE_CALL, _COUNT_CALL),
        ),
        AdoptPreCheckCase(
            case_name="adopt_hook_failure_preserves_exit_code",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "count = 1\n", ""),
            adopt_result=HookResult(3, "", ""),
            expected_exit_code=3,
            expected_output="ADOPT_HOOK failed with exit code 3: hook wrote nothing to stderr\n",
            expected_calls=(
                _DESCRIBE_CALL,
                _GET_STATE_CALL,
                _COUNT_CALL,
                _ADOPT_IN_PROGRESS_CALL,
            ),
        ),
    ],
    ids=_adopt_pre_check_case_id,
)
def test_adopt_pre_check_cases(
    run_adopt_in_progress: RunAdoptInProgress, case: AdoptPreCheckCase
) -> None:
    # GIVEN
    expected_exit_code = case.expected_exit_code
    expected_output = case.expected_output
    expected_calls = case.expected_calls
    # WHEN
    run = run_adopt_in_progress(
        "ticket-1",
        NO_LANE,
        in_progress_env(),
        case.get_state_result,
        case.describe_result,
        case.count_result,
        case.adopt_result,
    )
    # THEN
    if expected_exit_code == 0:
        assert run.result.exception is None
    assert run.result.exit_code == expected_exit_code
    assert run.result.output == expected_output
    assert run.calls == expected_calls


class AdoptMissingHookCase(NamedTuple):
    case_name: str
    missing_hook: str
    expected_output: str
    expected_calls: tuple[HookCall, ...]


def _adopt_missing_hook_case_id(case: AdoptMissingHookCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        AdoptMissingHookCase(
            case_name="describe_hook_missing",
            missing_hook="DESCRIBE_HOOK",
            expected_output="DESCRIBE_HOOK is not set\n",
            expected_calls=(),
        ),
        AdoptMissingHookCase(
            case_name="count_hook_missing",
            missing_hook="COUNT_HOOK",
            expected_output="COUNT_HOOK is not set\n",
            expected_calls=(_DESCRIBE_CALL, _GET_STATE_CALL),
        ),
    ],
    ids=_adopt_missing_hook_case_id,
)
def test_adopt_in_progress_missing_check_hook_exits_2(
    run_adopt_in_progress: RunAdoptInProgress, case: AdoptMissingHookCase
) -> None:
    # GIVEN
    env = in_progress_env()
    env.pop(case.missing_hook, None)
    # WHEN
    run = run_adopt_in_progress(
        "ticket-1",
        NO_LANE,
        env,
        HookResult(0, "In Progress\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        HookResult(0, "count = 1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == case.expected_output
    assert run.calls == case.expected_calls


def test_adopt_missing_adopt_hook_runs_no_other_hook(
    run_adopt_in_progress: RunAdoptInProgress,
) -> None:
    # GIVEN
    env = in_progress_env()
    env.pop("ADOPT_HOOK", None)
    # WHEN
    run = run_adopt_in_progress(
        "ticket-1",
        NO_LANE,
        env,
        HookResult(0, "In Progress\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        HookResult(0, "count = 1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == "ADOPT_HOOK is not set\n"
    assert run.calls == ()


class AdoptLaneValidationCase(NamedTuple):
    case_name: str
    lane: str
    describe_result: HookResult
    get_state_result: HookResult
    expected_exit_code: int
    expected_output: str
    expected_calls: tuple[HookCall, ...]


def _adopt_lane_validation_case_id(case: AdoptLaneValidationCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        AdoptLaneValidationCase(
            case_name="sentinel_rejected_on_laned_board",
            lane=NO_LANE,
            describe_result=HookResult(0, LANE_DESCRIBE_VIEW, ""),
            get_state_result=HookResult(1, "", ""),
            expected_exit_code=2,
            expected_output=(
                "adopt refused: 'WORKPULL_NO_LANE' is not a declared swimlane\n"
            ),
            expected_calls=(_DESCRIBE_CALL,),
        ),
        AdoptLaneValidationCase(
            case_name="undeclared_lane_rejected_on_laned_board",
            lane="Other",
            describe_result=HookResult(0, LANE_DESCRIBE_VIEW, ""),
            get_state_result=HookResult(1, "", ""),
            expected_exit_code=2,
            expected_output="adopt refused: 'Other' is not a declared swimlane\n",
            expected_calls=(_DESCRIBE_CALL,),
        ),
        AdoptLaneValidationCase(
            case_name="lane_name_rejected_on_unlaned_board",
            lane="Bug",
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            get_state_result=HookResult(1, "", ""),
            expected_exit_code=2,
            expected_output=(
                "adopt refused: lane must be WORKPULL_NO_LANE when "
                "describe declares no swimlanes\n"
            ),
            expected_calls=(_DESCRIBE_CALL,),
        ),
        AdoptLaneValidationCase(
            case_name="declared_lane_adopted_into_first_state",
            lane="Bug",
            describe_result=HookResult(0, LANE_DESCRIBE_VIEW, ""),
            get_state_result=HookResult(1, "", ""),
            expected_exit_code=0,
            expected_output="ticket-1\n",
            expected_calls=(
                _DESCRIBE_CALL,
                _GET_STATE_CALL,
                HookCall(
                    hook="adopt-hook",
                    hook_env={"WORKPULL_TICKET": "ticket-1", "WORKPULL_LANE": "Bug"},
                ),
                _PRIORITIZE_CALL,
            ),
        ),
        AdoptLaneValidationCase(
            case_name="default_lane_adopted_into_first_state",
            lane="Feature",
            describe_result=HookResult(0, LANE_DESCRIBE_VIEW, ""),
            get_state_result=HookResult(1, "", ""),
            expected_exit_code=0,
            expected_output="ticket-1\n",
            expected_calls=(
                _DESCRIBE_CALL,
                _GET_STATE_CALL,
                HookCall(
                    hook="adopt-hook",
                    hook_env={
                        "WORKPULL_TICKET": "ticket-1",
                        "WORKPULL_LANE": "Feature",
                    },
                ),
                _PRIORITIZE_CALL,
            ),
        ),
    ],
    ids=_adopt_lane_validation_case_id,
)
def test_adopt_lane_validation_cases(
    run_adopt_in_progress: RunAdoptInProgress, case: AdoptLaneValidationCase
) -> None:
    # GIVEN
    expected_exit_code = case.expected_exit_code
    expected_output = case.expected_output
    expected_calls = case.expected_calls
    # WHEN
    run = run_adopt_in_progress(
        "ticket-1",
        case.lane,
        in_progress_env(),
        case.get_state_result,
        case.describe_result,
        HookResult(0, "count = 0\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    if expected_exit_code == 0:
        assert run.result.exception is None
    assert run.result.exit_code == expected_exit_code
    assert run.result.output == expected_output
    assert run.calls == expected_calls


def test_adopt_help(runner: CliRunner, normalize_help: NormalizeHelp) -> None:
    # GIVEN
    expected: HelpOutcome = {
        "exit_code": 0,
        "help_text": normalize_help(
            """Usage: cli adopt [OPTIONS] TICKET LANE [WORK_TYPE]

            Adopt a ticket.

            WORK_TYPE is the ticket's work item type, required when describe declares
            types and refused when it declares none (design 038).

            Options:
              --help  Show this message and exit.
            """
        ),
    }
    # WHEN
    result = runner.invoke(cli, ["adopt", "--help"])
    # THEN
    actual: HelpOutcome = {
        "exit_code": result.exit_code,
        "help_text": normalize_help(result.output),
    }
    assert expected == actual
