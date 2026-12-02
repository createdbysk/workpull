"""Tests for workpull finish, through Click's runner."""

import os
from pathlib import Path
from typing import NamedTuple, TypedDict

import contextlib

import pytest
from click.testing import CliRunner, Result
from collections.abc import Callable

from workpull.cli import HookResult, cli


class FinishRun(NamedTuple):
    result: Result
    called_hooks: tuple[str, ...]


IsolatedFilesystem = Callable[[], contextlib.AbstractContextManager[str]]
HookCommand = Callable[[str], str]
NormalizeHelp = Callable[[str], str]


class TicketOutcome(TypedDict, total=False):
    exit_code: int
    ticket_id: str | None


class HelpOutcome(TypedDict, total=False):
    exit_code: int
    help_text: str


class SystemMoveCall(NamedTuple):
    ticket: str
    to_state: str


# A hook call the test never expects: exit 1, no output.
# Any fake branch that returns this is a guard, not a stub.
UNEXPECTED_HOOK_CALL = HookResult(1, "", "")


DESCRIBE_VIEW = """states = ["Backlog", "In Progress", "In Work", "Done"]

[transitions]
Backlog = "In Progress"
"In Progress" = "Done"

[wip_limits]
Backlog = inf
"In Progress" = 3
"In Work" = 3
Done = inf
"""

CHAINED_DESCRIBE_VIEW = """states = ["Backlog", "In Progress", "In Work", "Done"]

[transitions]
Backlog = "In Progress"
"In Progress" = "In Work"
"In Work" = "Done"

[wip_limits]
Backlog = inf
"In Progress" = 3
"In Work" = 3
Done = inf
"""

FIVE_STATE_CHAINED_DESCRIBE_VIEW = """states = ["Backlog", "Ready", "In Progress", "In Work", "Done"]

[transitions]
Backlog = "Ready"
Ready = "In Progress"
"In Progress" = "In Work"
"In Work" = "Done"

[wip_limits]
Backlog = inf
Ready = 3
"In Progress" = 3
"In Work" = 3
Done = inf
"""


def finish_outcome(result: Result) -> TicketOutcome:
    outcome: TicketOutcome = {"exit_code": result.exit_code}
    if result.exit_code == 0:
        outcome["ticket_id"] = result.output.strip()
    else:
        outcome["ticket_id"] = None
    return outcome


def finish_env() -> dict[str, str]:
    env = dict(os.environ)
    env["GET_STATE_HOOK"] = "fake-get-state"
    env["DESCRIBE_HOOK"] = "fake-describe"
    env["COUNT_HOOK"] = "fake-count"
    env["FINISH_HOOK"] = "fake-finish"
    env["SYSTEM_MOVE_HOOK"] = "fake-system-move"
    env.pop("LIST_DONE_HOOK", None)
    return env


def _run_finish(
    runner: CliRunner,
    ticket: str,
    token: str,
    env: dict[str, str],
    get_state_result: HookResult,
    describe_result: HookResult,
    count_results: dict[str, HookResult],
    finish_result: HookResult,
    system_move_results: dict[SystemMoveCall, HookResult],
    list_done_results: dict[str, HookResult],
) -> FinishRun:
    called_hooks: list[str] = []

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        called_hooks.append(hook)
        if hook == env.get("GET_STATE_HOOK"):
            if hook_env != {"WORKPULL_TICKET": ticket}:
                return UNEXPECTED_HOOK_CALL
            return get_state_result
        if hook == env.get("DESCRIBE_HOOK"):
            if hook_env != {}:
                return UNEXPECTED_HOOK_CALL
            return describe_result
        if hook == env.get("COUNT_HOOK"):
            if set(hook_env) != {"WORKPULL_STATE"}:
                return UNEXPECTED_HOOK_CALL
            return count_results.get(hook_env["WORKPULL_STATE"], UNEXPECTED_HOOK_CALL)
        if hook == env.get("FINISH_HOOK"):
            if hook_env != {"WORKPULL_TICKET": ticket, "WORKPULL_TOKEN": token}:
                return UNEXPECTED_HOOK_CALL
            return finish_result
        if hook == env.get("SYSTEM_MOVE_HOOK"):
            if set(hook_env) != {"WORKPULL_TICKET", "WORKPULL_TO_STATE"}:
                return UNEXPECTED_HOOK_CALL
            return system_move_results.get(
                SystemMoveCall(
                    ticket=hook_env["WORKPULL_TICKET"],
                    to_state=hook_env["WORKPULL_TO_STATE"],
                ),
                UNEXPECTED_HOOK_CALL,
            )
        if hook == env.get("LIST_DONE_HOOK"):
            if set(hook_env) != {"WORKPULL_STATE"}:
                return UNEXPECTED_HOOK_CALL
            return list_done_results.get(
                hook_env["WORKPULL_STATE"], UNEXPECTED_HOOK_CALL
            )
        return UNEXPECTED_HOOK_CALL

    result = runner.invoke(
        cli,
        ["finish", ticket, token],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    return FinishRun(result=result, called_hooks=tuple(called_hooks))


RunFinish = Callable[
    [
        str,
        str,
        dict[str, str],
        HookResult,
        HookResult,
        dict[str, HookResult],
        HookResult,
        dict[SystemMoveCall, HookResult],
        dict[str, HookResult],
    ],
    FinishRun,
]


@pytest.fixture
def run_finish(runner: CliRunner) -> RunFinish:
    def _run(
        ticket: str,
        token: str,
        env: dict[str, str],
        get_state_result: HookResult,
        describe_result: HookResult,
        count_results: dict[str, HookResult],
        finish_result: HookResult,
        system_move_results: dict[SystemMoveCall, HookResult],
        list_done_results: dict[str, HookResult],
    ) -> FinishRun:
        return _run_finish(
            runner,
            ticket,
            token,
            env,
            get_state_result,
            describe_result,
            count_results,
            finish_result,
            system_move_results,
            list_done_results,
        )

    return _run


class FinishHappyCase(NamedTuple):
    case_name: str
    current_state: str
    next_state: str
    count: int
    ticket_id: str
    system_move_called: bool
    count_called: bool


def _happy_case_id(case: FinishHappyCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        FinishHappyCase(
            case_name="capacity_available",
            current_state="Backlog",
            next_state="In Progress",
            count=2,
            ticket_id="ticket-1",
            system_move_called=True,
            count_called=True,
        ),
        FinishHappyCase(
            case_name="no_capacity_at_limit",
            current_state="Backlog",
            next_state="In Progress",
            count=3,
            ticket_id="ticket-1",
            system_move_called=False,
            count_called=True,
        ),
        FinishHappyCase(
            case_name="inf_limit",
            current_state="In Progress",
            next_state="Done",
            count=99,
            ticket_id="ticket-1",
            system_move_called=True,
            count_called=True,
        ),
        FinishHappyCase(
            case_name="ticket_0",
            current_state="Backlog",
            next_state="In Progress",
            count=2,
            ticket_id="0",
            system_move_called=True,
            count_called=True,
        ),
        FinishHappyCase(
            case_name="terminal_state_stays_done",
            current_state="Done",
            next_state="",
            count=0,
            ticket_id="ticket-1",
            system_move_called=False,
            count_called=False,
        ),
    ],
    ids=_happy_case_id,
)
def test_finish_happy_path(run_finish: RunFinish, case: FinishHappyCase) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": case.ticket_id}
    # WHEN
    run = run_finish(
        "ticket-1",
        "token-1",
        finish_env(),
        HookResult(0, f"{case.current_state}\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        {case.next_state: HookResult(0, f"count = {case.count}\n", "")},
        HookResult(0, f"{case.ticket_id}\n", ""),
        {
            SystemMoveCall(ticket=case.ticket_id, to_state=case.next_state): HookResult(
                0, f"{case.ticket_id}\n", ""
            )
        },
        {},
    )
    result = run.result
    # THEN
    assert result.exception is None
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert run.called_hooks.count("fake-system-move") == (
        1 if case.system_move_called else 0
    )
    assert run.called_hooks.count("fake-count") == (1 if case.count_called else 0)
    assert run.called_hooks.count("fake-get-state") == 1
    assert run.called_hooks.count("fake-finish") == 1
    assert run.called_hooks.count("fake-describe") == 1


class FinishMissingHookCase(NamedTuple):
    case_name: str
    missing_hook: str
    finish_called: bool


def _missing_hook_case_id(case: FinishMissingHookCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        FinishMissingHookCase(
            case_name="missing_get_state_hook",
            missing_hook="GET_STATE_HOOK",
            finish_called=False,
        ),
        FinishMissingHookCase(
            case_name="missing_describe_hook",
            missing_hook="DESCRIBE_HOOK",
            finish_called=False,
        ),
        FinishMissingHookCase(
            case_name="missing_finish_hook",
            missing_hook="FINISH_HOOK",
            finish_called=False,
        ),
        FinishMissingHookCase(
            case_name="missing_count_hook",
            missing_hook="COUNT_HOOK",
            finish_called=True,
        ),
    ],
    ids=_missing_hook_case_id,
)
def test_finish_missing_hook(
    run_finish: RunFinish, case: FinishMissingHookCase
) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 2, "ticket_id": None}
    # WHEN
    env = finish_env()
    env.pop(case.missing_hook, None)
    run = run_finish(
        "ticket-1",
        "token-1",
        env,
        HookResult(0, "Backlog\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        {"In Progress": HookResult(0, "count = 2\n", "")},
        HookResult(0, "ticket-1\n", ""),
        {
            SystemMoveCall(ticket="ticket-1", to_state="In Progress"): HookResult(
                0, "ticket-1\n", ""
            )
        },
        {},
    )
    result = run.result
    # THEN
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert ("fake-finish" in run.called_hooks) == case.finish_called


class FinishFailingHookCase(NamedTuple):
    case_name: str
    failing_hook: str
    finish_called: bool


def _failing_hook_case_id(case: FinishFailingHookCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        FinishFailingHookCase(
            case_name="failing_get_state_hook",
            failing_hook="GET_STATE_HOOK",
            finish_called=False,
        ),
        FinishFailingHookCase(
            case_name="failing_describe_hook",
            failing_hook="DESCRIBE_HOOK",
            finish_called=False,
        ),
        FinishFailingHookCase(
            case_name="failing_finish_hook",
            failing_hook="FINISH_HOOK",
            finish_called=True,
        ),
        FinishFailingHookCase(
            case_name="failing_count_hook",
            failing_hook="COUNT_HOOK",
            finish_called=True,
        ),
    ],
    ids=_failing_hook_case_id,
)
def test_finish_failing_hook(
    run_finish: RunFinish, case: FinishFailingHookCase
) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 3, "ticket_id": None}
    # WHEN
    failing = HookResult(3, "", "")
    get_state_result = (
        failing
        if case.failing_hook == "GET_STATE_HOOK"
        else HookResult(0, "Backlog\n", "")
    )
    describe_result = (
        failing
        if case.failing_hook == "DESCRIBE_HOOK"
        else HookResult(0, DESCRIBE_VIEW, "")
    )
    count_result = (
        failing
        if case.failing_hook == "COUNT_HOOK"
        else HookResult(0, "count = 2\n", "")
    )
    finish_result = (
        failing
        if case.failing_hook == "FINISH_HOOK"
        else HookResult(0, "ticket-1\n", "")
    )
    run = run_finish(
        "ticket-1",
        "token-1",
        finish_env(),
        get_state_result,
        describe_result,
        {"In Progress": count_result},
        finish_result,
        {
            SystemMoveCall(ticket="ticket-1", to_state="In Progress"): HookResult(
                0, "ticket-1\n", ""
            )
        },
        {},
    )
    result = run.result
    # THEN
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert ("fake-finish" in run.called_hooks) == case.finish_called


class FinishInvalidTomlCase(NamedTuple):
    case_name: str
    invalid_hook: str


def _invalid_toml_case_id(case: FinishInvalidTomlCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        FinishInvalidTomlCase(
            case_name="invalid_describe_toml",
            invalid_hook="DESCRIBE_HOOK",
        ),
        FinishInvalidTomlCase(
            case_name="invalid_count_toml",
            invalid_hook="COUNT_HOOK",
        ),
    ],
    ids=_invalid_toml_case_id,
)
def test_finish_invalid_toml(
    run_finish: RunFinish, case: FinishInvalidTomlCase
) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 2, "ticket_id": None}
    # WHEN
    invalid = HookResult(0, "wait = \n", "")
    describe_result = (
        invalid
        if case.invalid_hook == "DESCRIBE_HOOK"
        else HookResult(0, DESCRIBE_VIEW, "")
    )
    count_result = (
        invalid
        if case.invalid_hook == "COUNT_HOOK"
        else HookResult(0, "count = 2\n", "")
    )
    run = run_finish(
        "ticket-1",
        "token-1",
        finish_env(),
        HookResult(0, "Backlog\n", ""),
        describe_result,
        {"In Progress": count_result},
        HookResult(0, "ticket-1\n", ""),
        {
            SystemMoveCall(ticket="ticket-1", to_state="In Progress"): HookResult(
                0, "ticket-1\n", ""
            )
        },
        {},
    )
    result = run.result
    # THEN
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual


class FinishInvalidOutputCase(NamedTuple):
    case_name: str
    get_state_stdout: str
    describe_stdout: str
    count_stdout: str


def _invalid_output_case_id(case: FinishInvalidOutputCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        FinishInvalidOutputCase(
            case_name="invalid_describe_output",
            get_state_stdout="Backlog\n",
            describe_stdout="""states = ["Backlog", "Done"]

[transitions]
Backlog = "Backlog"

[wip_limits]
Backlog = inf
Done = inf
""",
            count_stdout="count = 2\n",
        ),
        FinishInvalidOutputCase(
            case_name="empty_state",
            get_state_stdout="",
            describe_stdout=DESCRIBE_VIEW,
            count_stdout="count = 2\n",
        ),
        FinishInvalidOutputCase(
            case_name="invalid_count_output",
            get_state_stdout="Backlog\n",
            describe_stdout=DESCRIBE_VIEW,
            count_stdout="work = 3\n",
        ),
    ],
    ids=_invalid_output_case_id,
)
def test_finish_invalid_output(
    run_finish: RunFinish, case: FinishInvalidOutputCase
) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 2, "ticket_id": None}
    # WHEN
    run = run_finish(
        "ticket-1",
        "token-1",
        finish_env(),
        HookResult(0, case.get_state_stdout, ""),
        HookResult(0, case.describe_stdout, ""),
        {"In Progress": HookResult(0, case.count_stdout, "")},
        HookResult(0, "ticket-1\n", ""),
        {
            SystemMoveCall(ticket="ticket-1", to_state="In Progress"): HookResult(
                0, "ticket-1\n", ""
            )
        },
        {},
    )
    result = run.result
    # THEN
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual


def test_finish_unknown_current_state_stays_done(run_finish: RunFinish) -> None:
    # GIVEN
    # The backend reports a state describe does not name.
    # Finish is never refused, and with no next state in
    # describe there is no pull to attempt.
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": "ticket-1"}
    # WHEN
    run = run_finish(
        "ticket-1",
        "token-1",
        finish_env(),
        HookResult(0, "Unknown\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        {},
        HookResult(0, "ticket-1\n", ""),
        {},
        {},
    )
    result = run.result
    # THEN
    assert result.exception is None
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert "fake-count" not in run.called_hooks
    assert "fake-system-move" not in run.called_hooks


class FinishHookFailureCase(NamedTuple):
    case_name: str
    finish_hook_set: bool
    finish_result: HookResult
    expected_exit_code: int


def _finish_hook_failure_case_id(case: FinishHookFailureCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        FinishHookFailureCase(
            case_name="missing_hook",
            finish_hook_set=False,
            finish_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=2,
        ),
        FinishHookFailureCase(
            case_name="failing_hook",
            finish_hook_set=True,
            finish_result=HookResult(3, "", ""),
            expected_exit_code=3,
        ),
        FinishHookFailureCase(
            case_name="empty_ticket_id",
            finish_hook_set=True,
            finish_result=HookResult(0, "", ""),
            expected_exit_code=2,
        ),
    ],
    ids=_finish_hook_failure_case_id,
)
def test_finish_hook_failure(
    run_finish: RunFinish, case: FinishHookFailureCase
) -> None:
    # GIVEN
    expected: TicketOutcome = {
        "exit_code": case.expected_exit_code,
        "ticket_id": None,
    }
    # WHEN
    env = finish_env()
    if not case.finish_hook_set:
        env.pop("FINISH_HOOK", None)
    run = run_finish(
        "ticket-1",
        "token-1",
        env,
        HookResult(0, "Backlog\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        {"In Progress": HookResult(0, "count = 2\n", "")},
        case.finish_result,
        {
            SystemMoveCall(ticket="ticket-1", to_state="In Progress"): HookResult(
                0, "ticket-1\n", ""
            )
        },
        {},
    )
    result = run.result
    # THEN
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert "fake-system-move" not in run.called_hooks


class SystemMoveFailureCase(NamedTuple):
    case_name: str
    system_move_hook_set: bool
    system_move_result: HookResult
    expected_exit_code: int


def _system_move_failure_case_id(case: SystemMoveFailureCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        SystemMoveFailureCase(
            case_name="missing_hook",
            system_move_hook_set=False,
            system_move_result=HookResult(0, "ticket-1\n", ""),
            expected_exit_code=2,
        ),
        SystemMoveFailureCase(
            case_name="failing_hook",
            system_move_hook_set=True,
            system_move_result=HookResult(3, "", ""),
            expected_exit_code=3,
        ),
        SystemMoveFailureCase(
            case_name="empty_ticket_id",
            system_move_hook_set=True,
            system_move_result=HookResult(0, "", ""),
            expected_exit_code=2,
        ),
    ],
    ids=_system_move_failure_case_id,
)
def test_finish_system_move_failure(
    run_finish: RunFinish, case: SystemMoveFailureCase
) -> None:
    # GIVEN
    expected: TicketOutcome = {
        "exit_code": case.expected_exit_code,
        "ticket_id": None,
    }
    # WHEN
    env = finish_env()
    if not case.system_move_hook_set:
        env.pop("SYSTEM_MOVE_HOOK", None)
    run = run_finish(
        "ticket-1",
        "token-1",
        env,
        HookResult(0, "Backlog\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        {"In Progress": HookResult(0, "count = 2\n", "")},
        HookResult(0, "ticket-1\n", ""),
        {
            SystemMoveCall(ticket="ticket-1", to_state="In Progress"): (
                case.system_move_result
            )
        },
        {},
    )
    result = run.result
    # THEN
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual


def write_mock_get_state_hook(hook_command: HookCommand) -> str:
    hook = Path("mock_get_state.py")
    hook.write_text(
        "import os, sys\n"
        "if os.environ.get('WORKPULL_TICKET') != 'ticket-1':\n"
        "    sys.exit(1)\n"
        "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_TICKET'}:\n"
        "    sys.exit(1)\n"
        "sys.stdout.write('Backlog\\n')\n"
    )
    return hook_command("mock_get_state.py")


def write_mock_describe_hook(hook_command: HookCommand) -> str:
    hook = Path("mock_describe.py")
    hook.write_text(
        "import os, sys\n"
        "if {key for key in os.environ if key.startswith('WORKPULL_')}:\n"
        "    sys.exit(1)\n"
        "sys.stdout.write(" + repr(DESCRIBE_VIEW) + ")\n"
    )
    return hook_command("mock_describe.py")


def write_mock_count_hook(count: int, hook_command: HookCommand) -> str:
    hook = Path("mock_count.py")
    hook.write_text(
        "import os, sys\n"
        "if os.environ.get('WORKPULL_STATE') != 'In Progress':\n"
        "    sys.exit(1)\n"
        "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_STATE'}:\n"
        "    sys.exit(1)\n"
        f"sys.stdout.write('count = {count}\\n')\n"
    )
    return hook_command("mock_count.py")


def write_mock_system_move_hook(hook_command: HookCommand) -> str:
    hook = Path("mock_system_move.py")
    hook.write_text(
        "import os, sys\n"
        "if os.environ.get('WORKPULL_TICKET') != 'ticket-1':\n"
        "    sys.exit(1)\n"
        "if os.environ.get('WORKPULL_TO_STATE') != 'In Progress':\n"
        "    sys.exit(1)\n"
        "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_TICKET', 'WORKPULL_TO_STATE'}:\n"
        "    sys.exit(1)\n"
        "sys.stdout.write('ticket-1\\n')\n"
    )
    return hook_command("mock_system_move.py")


def write_mock_finish_hook(ticket_id: str, hook_command: HookCommand) -> str:
    hook = Path("mock_finish.py")
    hook.write_text(
        "import os, sys\n"
        "if os.environ.get('WORKPULL_TICKET') != 'ticket-1':\n"
        "    sys.exit(1)\n"
        "if os.environ.get('WORKPULL_TOKEN') != 'token-1':\n"
        "    sys.exit(1)\n"
        "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_TICKET', 'WORKPULL_TOKEN'}:\n"
        "    sys.exit(1)\n"
        f"sys.stdout.write('{ticket_id}\\n')\n"
    )
    return hook_command("mock_finish.py")


def test_finish_real_hook(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": "ticket-1"}
    # WHEN
    with isolated_filesystem():
        get_state_hook = write_mock_get_state_hook(hook_command)
        describe_hook = write_mock_describe_hook(hook_command)
        count_hook = write_mock_count_hook(3, hook_command)
        hook = write_mock_finish_hook("ticket-1", hook_command)
        env = dict(os.environ)
        env["GET_STATE_HOOK"] = get_state_hook
        env["DESCRIBE_HOOK"] = describe_hook
        env["COUNT_HOOK"] = count_hook
        env["FINISH_HOOK"] = hook
        result = runner.invoke(cli, ["finish", "ticket-1", "token-1"], env=env, obj={})
    # THEN
    assert result.exception is None
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual


def test_finish_real_hook_pulls_immediately(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": "ticket-1"}
    # WHEN
    with isolated_filesystem():
        get_state_hook = write_mock_get_state_hook(hook_command)
        describe_hook = write_mock_describe_hook(hook_command)
        count_hook = write_mock_count_hook(2, hook_command)
        hook = write_mock_finish_hook("ticket-1", hook_command)
        system_move_hook = write_mock_system_move_hook(hook_command)
        env = dict(os.environ)
        env["GET_STATE_HOOK"] = get_state_hook
        env["DESCRIBE_HOOK"] = describe_hook
        env["COUNT_HOOK"] = count_hook
        env["FINISH_HOOK"] = hook
        env["SYSTEM_MOVE_HOOK"] = system_move_hook
        result = runner.invoke(cli, ["finish", "ticket-1", "token-1"], env=env, obj={})
    # THEN
    assert result.exception is None
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual


def test_finish_help(runner: CliRunner, normalize_help: NormalizeHelp) -> None:
    # GIVEN
    expected: HelpOutcome = {
        "exit_code": 0,
        "help_text": normalize_help("""Usage: cli finish [OPTIONS] TICKET TOKEN

            Finish work on a ticket.

            Options:
              --help  Show this message and exit.
            """),
    }
    # WHEN
    result = runner.invoke(cli, ["finish", "--help"])
    # THEN
    actual: HelpOutcome = {
        "exit_code": result.exit_code,
        "help_text": normalize_help(result.output),
    }
    assert expected == actual


class ListDoneFailureCase(NamedTuple):
    case_name: str
    list_done_result: HookResult
    expected_exit_code: int
    expected_output: str


def _list_done_failure_case_id(case: ListDoneFailureCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        ListDoneFailureCase(
            case_name="failing_hook",
            list_done_result=HookResult(3, "", ""),
            expected_exit_code=3,
            expected_output="",
        ),
        ListDoneFailureCase(
            case_name="invalid_toml",
            list_done_result=HookResult(0, "wait = \n", ""),
            expected_exit_code=2,
            expected_output="list-done hook output is not valid TOML: Invalid value (at line 1, column 8)\n",
        ),
        ListDoneFailureCase(
            case_name="wrong_shape",
            list_done_result=HookResult(0, 'tickets = "ticket-3"\n', ""),
            expected_exit_code=2,
            expected_output="invalid list-done output: expected tickets\n",
        ),
        ListDoneFailureCase(
            case_name="empty_ticket",
            list_done_result=HookResult(0, 'tickets = [""]\n', ""),
            expected_exit_code=2,
            expected_output="invalid list-done output: expected tickets\n",
        ),
        ListDoneFailureCase(
            case_name="non_string_ticket",
            list_done_result=HookResult(0, "tickets = [1]\n", ""),
            expected_exit_code=2,
            expected_output="invalid list-done output: expected tickets\n",
        ),
        ListDoneFailureCase(
            case_name="extra_key",
            list_done_result=HookResult(0, 'tickets = ["ticket-3"]\nextra = 1\n', ""),
            expected_exit_code=2,
            expected_output="invalid list-done output: expected tickets\n",
        ),
    ],
    ids=_list_done_failure_case_id,
)
def test_finish_pull_list_done_failure(
    run_finish: RunFinish, case: ListDoneFailureCase
) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": case.expected_exit_code, "ticket_id": None}
    # WHEN
    env = finish_env()
    env["LIST_DONE_HOOK"] = "fake-list-done"
    run = run_finish(
        "ticket-2",
        "token-1",
        env,
        HookResult(0, "In Progress\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        {
            "Done": HookResult(0, "count = 0\n", ""),
            "In Progress": HookResult(0, "count = 0\n", ""),
        },
        HookResult(0, "ticket-2\n", ""),
        {
            SystemMoveCall(ticket="ticket-2", to_state="Done"): HookResult(
                0, "ticket-2\n", ""
            ),
            SystemMoveCall(ticket="ticket-3", to_state="In Progress"): HookResult(
                0, "ticket-3\n", ""
            ),
        },
        {"Backlog": case.list_done_result},
    )
    result = run.result
    # THEN
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert result.output == case.expected_output
    assert "fake-list-done" in run.called_hooks
    assert run.called_hooks.count("fake-system-move") == 1


def test_finish_pull_count_failure(run_finish: RunFinish) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 3, "ticket_id": None}
    # WHEN
    env = finish_env()
    env["LIST_DONE_HOOK"] = "fake-list-done"
    run = run_finish(
        "ticket-2",
        "token-1",
        env,
        HookResult(0, "In Progress\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        {
            "Done": HookResult(0, "count = 0\n", ""),
            "In Progress": HookResult(3, "", ""),
        },
        HookResult(0, "ticket-2\n", ""),
        {
            SystemMoveCall(ticket="ticket-2", to_state="Done"): HookResult(
                0, "ticket-2\n", ""
            ),
            SystemMoveCall(ticket="ticket-3", to_state="In Progress"): HookResult(
                0, "ticket-3\n", ""
            ),
        },
        {"Backlog": HookResult(0, 'tickets = ["ticket-3"]\n', "")},
    )
    result = run.result
    # THEN
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert result.output == ""
    assert "fake-list-done" not in run.called_hooks
    assert run.called_hooks.count("fake-system-move") == 1


class PullEarlyReturnCase(NamedTuple):
    case_name: str
    count_opened_result: HookResult
    list_done_result: HookResult
    expected_list_calls: int
    expected_system_move_calls: int


def _pull_early_return_case_id(case: PullEarlyReturnCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        PullEarlyReturnCase(
            case_name="no_capacity",
            count_opened_result=HookResult(0, "count = 3\n", ""),
            list_done_result=HookResult(0, 'tickets = ["ticket-3"]\n', ""),
            expected_list_calls=0,
            expected_system_move_calls=1,
        ),
        PullEarlyReturnCase(
            case_name="empty_done_list",
            count_opened_result=HookResult(0, "count = 0\n", ""),
            list_done_result=HookResult(0, "tickets = []\n", ""),
            expected_list_calls=1,
            expected_system_move_calls=1,
        ),
    ],
    ids=_pull_early_return_case_id,
)
def test_finish_pull_early_return(
    run_finish: RunFinish, case: PullEarlyReturnCase
) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": "ticket-2"}
    # WHEN
    env = finish_env()
    env["LIST_DONE_HOOK"] = "fake-list-done"
    run = run_finish(
        "ticket-2",
        "token-1",
        env,
        HookResult(0, "In Progress\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        {
            "Done": HookResult(0, "count = 0\n", ""),
            "In Progress": case.count_opened_result,
        },
        HookResult(0, "ticket-2\n", ""),
        {
            SystemMoveCall(ticket="ticket-2", to_state="Done"): HookResult(
                0, "ticket-2\n", ""
            ),
            SystemMoveCall(ticket="ticket-3", to_state="In Progress"): HookResult(
                0, "ticket-3\n", ""
            ),
        },
        {"Backlog": case.list_done_result},
    )
    result = run.result
    # THEN
    assert result.exception is None
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert run.called_hooks.count("fake-list-done") == case.expected_list_calls
    assert run.called_hooks.count("fake-system-move") == case.expected_system_move_calls


class PullFinishCase(NamedTuple):
    case_name: str
    ticket: str
    current_state: str
    next_state: str
    pull_ticket: str
    count_next_result: HookResult
    count_opened_result: HookResult
    list_done_result: HookResult
    expected_system_move_calls: int
    predecessor_state: str
    count_predecessor_result: HookResult
    list_done_predecessor_result: HookResult
    expected_count_calls: int
    expected_list_calls: int


def _pull_finish_case_id(case: PullFinishCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        PullFinishCase(
            case_name="single_done_ticket",
            ticket="ticket-2",
            current_state="In Progress",
            next_state="Done",
            pull_ticket="ticket-3",
            count_next_result=HookResult(0, "count = 0\n", ""),
            count_opened_result=HookResult(0, "count = 0\n", ""),
            list_done_result=HookResult(0, 'tickets = ["ticket-3"]\n', ""),
            expected_system_move_calls=2,
            predecessor_state="Backlog",
            count_predecessor_result=HookResult(0, "count = 0\n", ""),
            list_done_predecessor_result=HookResult(0, "tickets = []\n", ""),
            expected_count_calls=2,
            expected_list_calls=1,
        ),
        PullFinishCase(
            case_name="highest_priority_of_two_done_tickets",
            ticket="ticket-2",
            current_state="In Progress",
            next_state="Done",
            pull_ticket="ticket-3",
            count_next_result=HookResult(0, "count = 0\n", ""),
            count_opened_result=HookResult(0, "count = 0\n", ""),
            list_done_result=HookResult(0, 'tickets = ["ticket-3", "ticket-4"]\n', ""),
            expected_system_move_calls=2,
            predecessor_state="Backlog",
            count_predecessor_result=HookResult(0, "count = 1\n", ""),
            list_done_predecessor_result=HookResult(0, "tickets = []\n", ""),
            expected_count_calls=2,
            expected_list_calls=1,
        ),
        PullFinishCase(
            case_name="no_capacity_no_cascade",
            ticket="ticket-1",
            current_state="Backlog",
            next_state="In Progress",
            pull_ticket="ticket-3",
            count_next_result=HookResult(0, "count = 3\n", ""),
            count_opened_result=HookResult(0, "count = 2\n", ""),
            list_done_result=HookResult(0, 'tickets = ["ticket-3"]\n', ""),
            expected_system_move_calls=0,
            # No slot opened, so no cascade runs and these
            # results are never consumed.
            predecessor_state="",
            count_predecessor_result=HookResult(0, "count = 0\n", ""),
            list_done_predecessor_result=HookResult(0, "tickets = []\n", ""),
            expected_count_calls=1,
            expected_list_calls=0,
        ),
    ],
    ids=_pull_finish_case_id,
)
def test_finish_pull(run_finish: RunFinish, case: PullFinishCase) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": case.ticket}
    # WHEN
    env = finish_env()
    env["LIST_DONE_HOOK"] = "fake-list-done"
    count_results = {
        case.next_state: case.count_next_result,
        case.current_state: case.count_opened_result,
    }
    list_done_results = {
        case.predecessor_state: case.list_done_result,
    }
    if case.predecessor_state:
        count_results[case.predecessor_state] = case.count_predecessor_result
        # The cascade's second step lists the done tickets
        # of the predecessor's predecessor; Backlog has
        # none, so the list result for Backlog itself is
        # what the first step consumed. The second step
        # counts Backlog, finds no predecessor, and stops.
        list_done_results[case.current_state] = case.list_done_predecessor_result
    run = run_finish(
        case.ticket,
        "token-1",
        env,
        HookResult(0, f"{case.current_state}\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        count_results,
        HookResult(0, f"{case.ticket}\n", ""),
        {
            SystemMoveCall(ticket=case.ticket, to_state=case.next_state): HookResult(
                0, f"{case.ticket}\n", ""
            ),
            SystemMoveCall(
                ticket=case.pull_ticket, to_state=case.current_state
            ): HookResult(0, f"{case.pull_ticket}\n", ""),
        },
        list_done_results,
    )
    result = run.result
    # THEN
    assert result.exception is None
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert run.called_hooks.count("fake-list-done") == case.expected_list_calls
    assert run.called_hooks.count("fake-system-move") == case.expected_system_move_calls
    assert run.called_hooks.count("fake-get-state") == 1
    assert run.called_hooks.count("fake-finish") == 1
    assert run.called_hooks.count("fake-count") == case.expected_count_calls
    assert run.called_hooks.count("fake-describe") == 1


class PullSystemMoveFailureCase(NamedTuple):
    case_name: str
    pull_system_move_result: HookResult
    expected_exit_code: int
    expected_output: str


def _pull_system_move_failure_case_id(case: PullSystemMoveFailureCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        PullSystemMoveFailureCase(
            case_name="failing_hook",
            pull_system_move_result=HookResult(3, "", ""),
            expected_exit_code=3,
            expected_output="",
        ),
        PullSystemMoveFailureCase(
            case_name="empty_ticket_id",
            pull_system_move_result=HookResult(0, "", ""),
            expected_exit_code=2,
            expected_output="system move hook returned no ticket id\n",
        ),
    ],
    ids=_pull_system_move_failure_case_id,
)
def test_finish_pull_system_move_failure(
    run_finish: RunFinish, case: PullSystemMoveFailureCase
) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": case.expected_exit_code, "ticket_id": None}
    # WHEN
    env = finish_env()
    env["LIST_DONE_HOOK"] = "fake-list-done"
    run = run_finish(
        "ticket-2",
        "token-1",
        env,
        HookResult(0, "In Progress\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        {
            "Done": HookResult(0, "count = 0\n", ""),
            "In Progress": HookResult(0, "count = 0\n", ""),
        },
        HookResult(0, "ticket-2\n", ""),
        {
            SystemMoveCall(ticket="ticket-2", to_state="Done"): HookResult(
                0, "ticket-2\n", ""
            ),
            SystemMoveCall(ticket="ticket-3", to_state="In Progress"): (
                case.pull_system_move_result
            ),
        },
        {"Backlog": HookResult(0, 'tickets = ["ticket-3"]\n', "")},
    )
    result = run.result
    # THEN
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert result.output == case.expected_output
    assert run.called_hooks.count("fake-list-done") == 1
    assert run.called_hooks.count("fake-system-move") == 2


class CascadeStepResults(NamedTuple):
    state: str
    count_result: HookResult
    list_done_result: HookResult
    pulled_ticket: str
    system_move_result: HookResult


class CascadeChainCase(NamedTuple):
    case_name: str
    describe_result: HookResult
    first_list_done_result: HookResult
    cascade_steps: tuple[CascadeStepResults, ...]
    expected_count_calls: int
    expected_list_calls: int
    expected_system_move_calls: int


def _cascade_chain_case_id(case: CascadeChainCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        CascadeChainCase(
            case_name="three_steps",
            describe_result=HookResult(0, CHAINED_DESCRIBE_VIEW, ""),
            first_list_done_result=HookResult(0, 'tickets = ["ticket-3"]\n', ""),
            cascade_steps=(
                CascadeStepResults(
                    state="In Progress",
                    count_result=HookResult(0, "count = 0\n", ""),
                    list_done_result=HookResult(0, 'tickets = ["ticket-4"]\n', ""),
                    pulled_ticket="ticket-4",
                    system_move_result=HookResult(0, "ticket-4\n", ""),
                ),
            ),
            expected_count_calls=3,
            expected_list_calls=2,
            expected_system_move_calls=3,
        ),
        CascadeChainCase(
            case_name="four_steps",
            describe_result=HookResult(0, FIVE_STATE_CHAINED_DESCRIBE_VIEW, ""),
            first_list_done_result=HookResult(0, 'tickets = ["ticket-3"]\n', ""),
            cascade_steps=(
                CascadeStepResults(
                    state="In Progress",
                    count_result=HookResult(0, "count = 0\n", ""),
                    list_done_result=HookResult(0, 'tickets = ["ticket-4"]\n', ""),
                    pulled_ticket="ticket-4",
                    system_move_result=HookResult(0, "ticket-4\n", ""),
                ),
                CascadeStepResults(
                    state="Ready",
                    count_result=HookResult(0, "count = 0\n", ""),
                    list_done_result=HookResult(0, 'tickets = ["ticket-5"]\n', ""),
                    pulled_ticket="ticket-5",
                    system_move_result=HookResult(0, "ticket-5\n", ""),
                ),
            ),
            expected_count_calls=4,
            expected_list_calls=3,
            expected_system_move_calls=4,
        ),
    ],
    ids=_cascade_chain_case_id,
)
def test_finish_cascade_pulls_backwards_n_steps(
    run_finish: RunFinish, case: CascadeChainCase
) -> None:
    # GIVEN
    # Finish ticket-2 in In Work: the immediate pull moves
    # it to Done, then the cascade pulls ticket-3 into
    # In Work from In Progress's done list, and one done
    # ticket per opened slot backwards from there. Each
    # cascade step lists the done tickets of the state
    # before the state it fills.
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": "ticket-2"}
    # WHEN
    env = finish_env()
    env["LIST_DONE_HOOK"] = "fake-list-done"
    count_results = {
        "Done": HookResult(0, "count = 0\n", ""),
        "In Work": HookResult(0, "count = 0\n", ""),
    }
    list_done_results = {"In Progress": case.first_list_done_result}
    system_move_results = {
        SystemMoveCall(ticket="ticket-2", to_state="Done"): HookResult(
            0, "ticket-2\n", ""
        ),
        SystemMoveCall(ticket="ticket-3", to_state="In Work"): HookResult(
            0, "ticket-3\n", ""
        ),
    }
    for step in case.cascade_steps:
        count_results[step.state] = step.count_result
        system_move_results[
            SystemMoveCall(ticket=step.pulled_ticket, to_state=step.state)
        ] = step.system_move_result
    # The step into a state lists the done tickets of that
    # state's predecessor, so key each step's list result
    # by the predecessor the step pulls from: the steps
    # walk backwards, so step N's list is keyed by the
    # state step N+1 fills, and the last step's list is
    # keyed by the first state.
    step_states = [step.state for step in case.cascade_steps]
    for index, step in enumerate(case.cascade_steps):
        if index + 1 < len(step_states):
            list_done_results[step_states[index + 1]] = step.list_done_result
        else:
            list_done_results["Backlog"] = step.list_done_result
    run = run_finish(
        "ticket-2",
        "token-1",
        env,
        HookResult(0, "In Work\n", ""),
        case.describe_result,
        count_results,
        HookResult(0, "ticket-2\n", ""),
        system_move_results,
        list_done_results,
    )
    result = run.result
    # THEN
    assert result.exception is None
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert run.called_hooks.count("fake-list-done") == case.expected_list_calls
    assert run.called_hooks.count("fake-system-move") == case.expected_system_move_calls
    assert run.called_hooks.count("fake-get-state") == 1
    assert run.called_hooks.count("fake-finish") == 1
    assert run.called_hooks.count("fake-count") == case.expected_count_calls
    assert run.called_hooks.count("fake-describe") == 1


class CascadeFailureCase(NamedTuple):
    case_name: str
    count_cascade_result: HookResult
    list_done_cascade_result: HookResult
    cascade_system_move_result: HookResult
    expected_exit_code: int
    expected_output: str
    expected_list_calls: int
    expected_system_move_calls: int


def _cascade_failure_case_id(case: CascadeFailureCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        CascadeFailureCase(
            case_name="cascade_count_at_limit",
            count_cascade_result=HookResult(0, "count = 3\n", ""),
            list_done_cascade_result=HookResult(0, 'tickets = ["ticket-4"]\n', ""),
            cascade_system_move_result=HookResult(0, "ticket-4\n", ""),
            expected_exit_code=0,
            expected_output="ticket-2\n",
            expected_list_calls=1,
            expected_system_move_calls=2,
        ),
        CascadeFailureCase(
            case_name="cascade_list_done_failing",
            count_cascade_result=HookResult(0, "count = 0\n", ""),
            list_done_cascade_result=HookResult(3, "", ""),
            cascade_system_move_result=HookResult(0, "ticket-4\n", ""),
            expected_exit_code=3,
            expected_output="",
            expected_list_calls=2,
            expected_system_move_calls=2,
        ),
        CascadeFailureCase(
            case_name="cascade_system_move_failing",
            count_cascade_result=HookResult(0, "count = 0\n", ""),
            list_done_cascade_result=HookResult(0, 'tickets = ["ticket-4"]\n', ""),
            cascade_system_move_result=HookResult(3, "", ""),
            expected_exit_code=3,
            expected_output="",
            expected_list_calls=2,
            expected_system_move_calls=3,
        ),
    ],
    ids=_cascade_failure_case_id,
)
def test_finish_cascade_failure(
    run_finish: RunFinish, case: CascadeFailureCase
) -> None:
    # GIVEN
    expected: TicketOutcome = {
        "exit_code": case.expected_exit_code,
        "ticket_id": "ticket-2" if case.expected_exit_code == 0 else None,
    }
    # WHEN
    env = finish_env()
    env["LIST_DONE_HOOK"] = "fake-list-done"
    run = run_finish(
        "ticket-2",
        "token-1",
        env,
        HookResult(0, "In Work\n", ""),
        HookResult(0, CHAINED_DESCRIBE_VIEW, ""),
        {
            "Done": HookResult(0, "count = 0\n", ""),
            "In Work": HookResult(0, "count = 0\n", ""),
            "In Progress": case.count_cascade_result,
        },
        HookResult(0, "ticket-2\n", ""),
        {
            SystemMoveCall(ticket="ticket-2", to_state="Done"): HookResult(
                0, "ticket-2\n", ""
            ),
            SystemMoveCall(ticket="ticket-3", to_state="In Work"): HookResult(
                0, "ticket-3\n", ""
            ),
            SystemMoveCall(ticket="ticket-4", to_state="In Progress"): (
                case.cascade_system_move_result
            ),
        },
        {
            "In Progress": HookResult(0, 'tickets = ["ticket-3"]\n', ""),
            "Backlog": case.list_done_cascade_result,
        },
    )
    result = run.result
    # THEN
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert result.output == case.expected_output
    assert run.called_hooks.count("fake-list-done") == case.expected_list_calls
    assert run.called_hooks.count("fake-system-move") == case.expected_system_move_calls
    assert run.called_hooks.count("fake-get-state") == 1
    assert run.called_hooks.count("fake-finish") == 1
    assert run.called_hooks.count("fake-count") == 3
    assert run.called_hooks.count("fake-describe") == 1
