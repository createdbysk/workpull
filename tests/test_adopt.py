"""Tests for workpull adopt, through Click's runner."""

import os
from pathlib import Path
from typing import NamedTuple, TypedDict

import contextlib

import pytest
from click.testing import CliRunner, Result
from collections.abc import Callable

from workpull.cli import HookResult, cli

RunAdopt = Callable[[str, dict[str, str], HookResult], Result]
IsolatedFilesystem = Callable[[], contextlib.AbstractContextManager[str]]
HookCommand = Callable[[str], str]
NormalizeHelp = Callable[[str], str]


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
        "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_TICKET'}:\n"
        "    sys.exit(1)\n"
        f"sys.stdout.write('{ticket_id}\\n')\n"
    )
    return hook_command("mock_adopt.py")


def adopt_outcome(result: Result) -> TicketOutcome:
    outcome: TicketOutcome = {"exit_code": result.exit_code}
    if result.exit_code == 0:
        outcome["ticket_id"] = result.output.strip()
    else:
        outcome["ticket_id"] = None
    return outcome


@pytest.fixture
def run_adopt(runner: CliRunner) -> RunAdopt:
    def _run(ticket: str, env: dict[str, str], hook_result: HookResult) -> Result:
        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
            if hook != env.get("ADOPT_HOOK"):
                return HookResult(1, "", "")
            if hook_env != {"WORKPULL_TICKET": ticket}:
                return HookResult(1, "", "")
            return hook_result

        return runner.invoke(
            cli,
            ["adopt", ticket],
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
    env["ADOPT_HOOK"] = "fake-hook"
    result = run_adopt("ticket-1", env, HookResult(0, f"{ticket_id}\n", ""))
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
        env = dict(os.environ)
        env["ADOPT_HOOK"] = hook
        result = runner.invoke(cli, ["adopt", "ticket-1"], env=env, obj={})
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
    result = run_adopt("ticket-1", env, HookResult(0, "ticket-1\n", ""))
    # THEN
    actual: TicketOutcome = adopt_outcome(result)
    assert expected == actual


def test_adopt_failing_hook(run_adopt: RunAdopt) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 3, "ticket_id": None}
    # WHEN
    env = dict(os.environ)
    env["ADOPT_HOOK"] = "fake-hook"
    result = run_adopt("ticket-1", env, HookResult(3, "", ""))
    # THEN
    actual: TicketOutcome = adopt_outcome(result)
    assert expected == actual


def test_adopt_empty_ticket_id(run_adopt: RunAdopt) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 2, "ticket_id": None}
    # WHEN
    env = dict(os.environ)
    env["ADOPT_HOOK"] = "fake-hook"
    result = run_adopt("ticket-1", env, HookResult(0, "", ""))
    # THEN
    actual: TicketOutcome = adopt_outcome(result)
    assert expected == actual


DESCRIBE_VIEW = """states = ["Backlog", "In Progress", "Done"]

[transitions]
Backlog = "In Progress"
"In Progress" = "Done"

[wip_limits]
Backlog = {work = inf, wait = 3}
"In Progress" = {work = 3, wait = 2}
Done = {work = inf, wait = inf}
"""


class HookCall(NamedTuple):
    hook: str
    hook_env: dict[str, str]


class AdoptInProgressRun(NamedTuple):
    result: Result
    calls: tuple[HookCall, ...]


RunAdoptInProgress = Callable[
    [str, dict[str, str], HookResult, HookResult, HookResult, HookResult],
    AdoptInProgressRun,
]


@pytest.fixture
def run_adopt_in_progress(runner: CliRunner) -> RunAdoptInProgress:
    def _run(
        ticket: str,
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
        }
        calls: list[HookCall] = []

        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
            calls.append(HookCall(hook=hook, hook_env=dict(hook_env)))
            result = results_by_hook.get(hook)
            if result is None:
                return HookResult(1, "", "")
            return result

        result = runner.invoke(
            cli,
            ["adopt", ticket],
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
    return env


def test_adopt_in_progress_with_capacity_enters_matching_state(
    run_adopt_in_progress: RunAdoptInProgress,
) -> None:
    # GIVEN
    expected_calls = (
        HookCall(hook="get-state-hook", hook_env={"WORKPULL_TICKET": "ticket-1"}),
        HookCall(hook="describe-hook", hook_env={}),
        HookCall(hook="count-hook", hook_env={"WORKPULL_STATE": "In Progress"}),
        HookCall(
            hook="adopt-hook",
            hook_env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TO_STATE": "In Progress",
            },
        ),
    )
    # WHEN
    run = run_adopt_in_progress(
        "ticket-1",
        in_progress_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        HookResult(0, "wait = 0\nwork = 1\n", ""),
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
    hook_env={"WORKPULL_TICKET": "ticket-1", "WORKPULL_TO_STATE": "In Progress"},
)
_ADOPT_DONE_CALL = HookCall(
    hook="adopt-hook",
    hook_env={"WORKPULL_TICKET": "ticket-1", "WORKPULL_TO_STATE": "Done"},
)
_ADOPT_FIRST_STATE_CALL = HookCall(
    hook="adopt-hook", hook_env={"WORKPULL_TICKET": "ticket-1"}
)


@pytest.mark.parametrize(
    "case",
    [
        AdoptPreCheckCase(
            case_name="matching_state_at_work_limit_is_refused",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "wait = 0\nwork = 3\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=2,
            expected_output="adopt refused: 'In Progress' is at its work limit\n",
            expected_calls=(_GET_STATE_CALL, _DESCRIBE_CALL, _COUNT_CALL),
        ),
        AdoptPreCheckCase(
            case_name="matching_state_above_work_limit_is_refused",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "wait = 0\nwork = 4\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=2,
            expected_output="adopt refused: 'In Progress' is at its work limit\n",
            expected_calls=(_GET_STATE_CALL, _DESCRIBE_CALL, _COUNT_CALL),
        ),
        AdoptPreCheckCase(
            case_name="matching_state_one_below_work_limit_is_adopted",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "wait = 0\nwork = 2\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=0,
            expected_output="ticket-1\n",
            expected_calls=(
                _GET_STATE_CALL,
                _DESCRIBE_CALL,
                _COUNT_CALL,
                _ADOPT_IN_PROGRESS_CALL,
            ),
        ),
        AdoptPreCheckCase(
            case_name="wait_at_or_over_limit_does_not_block_in_progress_adopt",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "wait = 2\nwork = 1\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=0,
            expected_output="ticket-1\n",
            expected_calls=(
                _GET_STATE_CALL,
                _DESCRIBE_CALL,
                _COUNT_CALL,
                _ADOPT_IN_PROGRESS_CALL,
            ),
        ),
        AdoptPreCheckCase(
            case_name="infinite_work_limit_always_has_capacity",
            get_state_result=HookResult(0, "Done\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "wait = 0\nwork = 100\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=0,
            expected_output="ticket-1\n",
            expected_calls=(
                _GET_STATE_CALL,
                _DESCRIBE_CALL,
                _COUNT_DONE_CALL,
                _ADOPT_DONE_CALL,
            ),
        ),
        AdoptPreCheckCase(
            case_name="state_not_in_describe_is_refused",
            get_state_result=HookResult(0, "Nope\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "wait = 0\nwork = 0\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=2,
            expected_output="adopt refused: 'Nope' is not in describe\n",
            expected_calls=(_GET_STATE_CALL, _DESCRIBE_CALL),
        ),
        AdoptPreCheckCase(
            case_name="first_state_reported_adopts_ungated",
            get_state_result=HookResult(0, "Backlog\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "wait = 0\nwork = 0\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=0,
            expected_output="ticket-1\n",
            expected_calls=(
                _GET_STATE_CALL,
                _DESCRIBE_CALL,
                _ADOPT_FIRST_STATE_CALL,
            ),
        ),
        AdoptPreCheckCase(
            case_name="get_state_failure_adopts_into_first_state",
            get_state_result=HookResult(1, "", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "wait = 0\nwork = 0\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=0,
            expected_output="ticket-1\n",
            expected_calls=(_GET_STATE_CALL, _ADOPT_FIRST_STATE_CALL),
        ),
        AdoptPreCheckCase(
            case_name="get_state_empty_output_is_refused",
            get_state_result=HookResult(0, "", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "wait = 0\nwork = 0\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=2,
            expected_output="get-state hook returned no state\n",
            expected_calls=(_GET_STATE_CALL,),
        ),
        AdoptPreCheckCase(
            case_name="describe_failure_preserves_exit_code",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(4, "", ""),
            count_result=HookResult(0, "wait = 0\nwork = 0\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=4,
            expected_output="",
            expected_calls=(_GET_STATE_CALL, _DESCRIBE_CALL),
        ),
        AdoptPreCheckCase(
            case_name="count_failure_preserves_exit_code",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(5, "", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=5,
            expected_output="",
            expected_calls=(_GET_STATE_CALL, _DESCRIBE_CALL, _COUNT_CALL),
        ),
        AdoptPreCheckCase(
            case_name="malformed_describe_toml_is_refused",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(0, "wait = \n", ""),
            count_result=HookResult(0, "wait = 0\nwork = 0\n", ""),
            adopt_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=2,
            expected_output=(
                "describe hook output is not valid TOML: "
                "Invalid value (at line 1, column 8)\n"
            ),
            expected_calls=(_GET_STATE_CALL, _DESCRIBE_CALL),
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
            expected_calls=(_GET_STATE_CALL, _DESCRIBE_CALL, _COUNT_CALL),
        ),
        AdoptPreCheckCase(
            case_name="adopt_hook_failure_preserves_exit_code",
            get_state_result=HookResult(0, "In Progress\n", ""),
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            count_result=HookResult(0, "wait = 0\nwork = 1\n", ""),
            adopt_result=HookResult(3, "", ""),
            expected_exit_code=3,
            expected_output="",
            expected_calls=(
                _GET_STATE_CALL,
                _DESCRIBE_CALL,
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
            expected_calls=(_GET_STATE_CALL,),
        ),
        AdoptMissingHookCase(
            case_name="count_hook_missing",
            missing_hook="COUNT_HOOK",
            expected_output="COUNT_HOOK is not set\n",
            expected_calls=(_GET_STATE_CALL, _DESCRIBE_CALL),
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
        env,
        HookResult(0, "In Progress\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        HookResult(0, "wait = 0\nwork = 1\n", ""),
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
        env,
        HookResult(0, "In Progress\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        HookResult(0, "wait = 0\nwork = 1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == "ADOPT_HOOK is not set\n"
    assert run.calls == ()


def test_adopt_help(runner: CliRunner, normalize_help: NormalizeHelp) -> None:
    # GIVEN
    expected: HelpOutcome = {
        "exit_code": 0,
        "help_text": normalize_help("""Usage: cli adopt [OPTIONS] TICKET

            Adopt a ticket.

            Options:
              --help  Show this message and exit.
            """),
    }
    # WHEN
    result = runner.invoke(cli, ["adopt", "--help"])
    # THEN
    actual: HelpOutcome = {
        "exit_code": result.exit_code,
        "help_text": normalize_help(result.output),
    }
    assert expected == actual
