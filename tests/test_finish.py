"""Tests for workpull finish, through Click's runner."""

import os
import tomllib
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

[wip_limits]
Backlog = inf
"In Progress" = 3
"In Work" = 3
Done = inf
"""

FIVE_STATE_DESCRIBE_VIEW = """states = ["Backlog", "Ready", "In Progress", "In Work", "Done"]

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
    moved_tickets: set[str] = set()

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        # Core stamps mutating hooks with
        # WORKPULL_TIMESTAMP (design 029); the
        # exact stamp is pinned in test_times.py.
        hook_env.pop("WORKPULL_TIMESTAMP", None)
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
            # The walk counts every state it visits; a state
            # with no result of its own counts zero.
            return count_results.get(
                hook_env["WORKPULL_STATE"], HookResult(0, "count = 0\n", "")
            )
        if hook == env.get("FINISH_HOOK"):
            if hook_env != {"WORKPULL_TICKET": ticket, "WORKPULL_TOKEN": token}:
                return UNEXPECTED_HOOK_CALL
            return finish_result
        if hook == env.get("SYSTEM_MOVE_HOOK"):
            if set(hook_env) != {"WORKPULL_TICKET", "WORKPULL_TO_STATE"}:
                return UNEXPECTED_HOOK_CALL
            result = system_move_results.get(
                SystemMoveCall(
                    ticket=hook_env["WORKPULL_TICKET"],
                    to_state=hook_env["WORKPULL_TO_STATE"],
                ),
                UNEXPECTED_HOOK_CALL,
            )
            if result.returncode == 0:
                moved_tickets.add(hook_env["WORKPULL_TICKET"])
            return result
        if hook == env.get("LIST_DONE_HOOK"):
            if set(hook_env) != {"WORKPULL_STATE"}:
                return UNEXPECTED_HOOK_CALL
            # Candidates for the named state. A ticket the
            # walk already moved is in wait, not done, so
            # it is not offered again; a state with no
            # result of its own offers nobody.
            listed = list_done_results.get(hook_env["WORKPULL_STATE"])
            if listed is None:
                return HookResult(0, "tickets = []\n", "")
            if listed.returncode != 0:
                return listed
            try:
                parsed = tomllib.loads(listed.stdout)
                names = parsed["tickets"]
            except (tomllib.TOMLDecodeError, KeyError):
                return listed
            if set(parsed) != {"tickets"}:
                return listed
            if not isinstance(names, list) or any(
                not isinstance(name, str) for name in names
            ):
                return listed
            offered = [name for name in names if name not in moved_tickets]
            rendered = ", ".join(f'"{name}"' for name in offered)
            return HookResult(0, f"tickets = [{rendered}]\n", "")
        return UNEXPECTED_HOOK_CALL

    result = runner.invoke(
        cli,
        ["finish", ticket, "-"],
        env=env,
        obj={"run_hook": _fake_run_hook},
        input=token + "\n",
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
    next_state: str
    count: int
    ticket_id: str
    system_move_called: bool


def _happy_case_id(case: FinishHappyCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        FinishHappyCase(
            case_name="capacity_available",
            next_state="In Progress",
            count=2,
            ticket_id="ticket-1",
            system_move_called=True,
        ),
        FinishHappyCase(
            case_name="no_capacity_at_limit",
            next_state="In Progress",
            count=3,
            ticket_id="ticket-1",
            system_move_called=False,
        ),
        FinishHappyCase(
            case_name="inf_limit",
            next_state="Done",
            count=99,
            ticket_id="ticket-1",
            system_move_called=True,
        ),
        FinishHappyCase(
            case_name="ticket_0",
            next_state="In Progress",
            count=2,
            ticket_id="0",
            system_move_called=True,
        ),
        FinishHappyCase(
            case_name="no_candidate_stays_done",
            next_state="",
            count=0,
            ticket_id="ticket-1",
            system_move_called=False,
        ),
    ],
    ids=_happy_case_id,
)
def test_finish_happy_path(run_finish: RunFinish, case: FinishHappyCase) -> None:
    # GIVEN
    # Finish runs the pull walk: the backend offers the
    # finished ticket as a candidate for its next state,
    # and the walk moves it when that state has room.
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": case.ticket_id}
    # WHEN
    env = finish_env()
    env["LIST_DONE_HOOK"] = "fake-list-done"
    run = run_finish(
        "ticket-1",
        "token-1",
        env,
        HookResult(0, "Backlog\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        {case.next_state: HookResult(0, f"count = {case.count}\n", "")},
        HookResult(0, f"{case.ticket_id}\n", ""),
        {
            SystemMoveCall(ticket=case.ticket_id, to_state=case.next_state): HookResult(
                0, f"{case.ticket_id}\n", ""
            )
        },
        {case.next_state: HookResult(0, f'tickets = ["{case.ticket_id}"]\n', "")},
    )
    result = run.result
    # THEN
    assert result.exception is None
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert run.called_hooks.count("fake-system-move") == (
        1 if case.system_move_called else 0
    )
    assert "fake-get-state" not in run.called_hooks
    assert run.called_hooks.count("fake-finish") == 1
    assert run.called_hooks.count("fake-describe") == 1


def test_finish_without_list_done_hook_stays_done(run_finish: RunFinish) -> None:
    # GIVEN
    # Without the list hook the walk cannot ask for
    # candidates, so finish marks the ticket done and
    # moves nothing, whatever the counts say.
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": "ticket-1"}
    # WHEN
    run = run_finish(
        "ticket-1",
        "token-1",
        finish_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        {"In Progress": HookResult(0, "count = 0\n", "")},
        HookResult(0, "ticket-1\n", ""),
        {
            SystemMoveCall(ticket="ticket-1", to_state="In Progress"): HookResult(
                0, "ticket-1\n", ""
            )
        },
        {"In Progress": HookResult(0, 'tickets = ["ticket-1"]\n', "")},
    )
    result = run.result
    # THEN
    assert result.exception is None
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert "fake-count" not in run.called_hooks
    assert "fake-list-done" not in run.called_hooks
    assert "fake-system-move" not in run.called_hooks


class FinishMissingHookCase(NamedTuple):
    case_name: str
    missing_hook: str
    list_hook_set: bool
    expected_exit_code: int
    finish_called: bool


def _missing_hook_case_id(case: FinishMissingHookCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        FinishMissingHookCase(
            case_name="missing_describe_hook",
            missing_hook="DESCRIBE_HOOK",
            list_hook_set=True,
            expected_exit_code=2,
            finish_called=False,
        ),
        FinishMissingHookCase(
            case_name="missing_finish_hook",
            missing_hook="FINISH_HOOK",
            list_hook_set=True,
            expected_exit_code=2,
            finish_called=False,
        ),
        FinishMissingHookCase(
            case_name="missing_count_hook_with_list_hook",
            missing_hook="COUNT_HOOK",
            list_hook_set=True,
            expected_exit_code=2,
            finish_called=True,
        ),
        FinishMissingHookCase(
            case_name="missing_count_hook_without_list_hook",
            missing_hook="COUNT_HOOK",
            list_hook_set=False,
            expected_exit_code=0,
            finish_called=True,
        ),
        FinishMissingHookCase(
            case_name="missing_get_state_hook",
            missing_hook="GET_STATE_HOOK",
            list_hook_set=True,
            expected_exit_code=0,
            finish_called=True,
        ),
    ],
    ids=_missing_hook_case_id,
)
def test_finish_missing_hook(
    run_finish: RunFinish, case: FinishMissingHookCase
) -> None:
    # GIVEN
    expected: TicketOutcome = {
        "exit_code": case.expected_exit_code,
        "ticket_id": "ticket-1" if case.expected_exit_code == 0 else None,
    }
    # WHEN
    env = finish_env()
    if case.list_hook_set:
        env["LIST_DONE_HOOK"] = "fake-list-done"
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
    expected_exit_code: int
    finish_called: bool


def _failing_hook_case_id(case: FinishFailingHookCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        FinishFailingHookCase(
            case_name="failing_describe_hook",
            failing_hook="DESCRIBE_HOOK",
            expected_exit_code=3,
            finish_called=False,
        ),
        FinishFailingHookCase(
            case_name="failing_finish_hook",
            failing_hook="FINISH_HOOK",
            expected_exit_code=3,
            finish_called=True,
        ),
        FinishFailingHookCase(
            case_name="failing_count_hook",
            failing_hook="COUNT_HOOK",
            expected_exit_code=3,
            finish_called=True,
        ),
        FinishFailingHookCase(
            case_name="failing_get_state_hook",
            failing_hook="GET_STATE_HOOK",
            expected_exit_code=0,
            finish_called=True,
        ),
    ],
    ids=_failing_hook_case_id,
)
def test_finish_failing_hook(
    run_finish: RunFinish, case: FinishFailingHookCase
) -> None:
    # GIVEN
    expected: TicketOutcome = {
        "exit_code": case.expected_exit_code,
        "ticket_id": "ticket-1" if case.expected_exit_code == 0 else None,
    }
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
    env = finish_env()
    env["LIST_DONE_HOOK"] = "fake-list-done"
    run = run_finish(
        "ticket-1",
        "token-1",
        env,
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
    env = finish_env()
    env["LIST_DONE_HOOK"] = "fake-list-done"
    run = run_finish(
        "ticket-1",
        "token-1",
        env,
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
    env = finish_env()
    env["LIST_DONE_HOOK"] = "fake-list-done"
    run = run_finish(
        "ticket-1",
        "token-1",
        env,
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
    env["LIST_DONE_HOOK"] = "fake-list-done"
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
        {"In Progress": HookResult(0, 'tickets = ["ticket-1"]\n', "")},
    )
    result = run.result
    # THEN
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual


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
        "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_STATE'}:\n"
        "    sys.exit(1)\n"
        f"count = {count} if os.environ.get('WORKPULL_STATE') == 'In Progress' else 0\n"
        "sys.stdout.write(f'count = {count}\\n')\n"
    )
    return hook_command("mock_count.py")


def write_mock_list_done_hook(hook_command: HookCommand) -> str:
    hook = Path("mock_list_done.py")
    hook.write_text(
        "import os, sys\n"
        "from pathlib import Path\n"
        "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_STATE'}:\n"
        "    sys.exit(1)\n"
        "offered = (\n"
        "    os.environ.get('WORKPULL_STATE') == 'In Progress'\n"
        "    and not Path('moved_ticket_1').exists()\n"
        ")\n"
        "tickets = '[\"ticket-1\"]' if offered else '[]'\n"
        "sys.stdout.write(f'tickets = {tickets}\\n')\n"
    )
    return hook_command("mock_list_done.py")


def write_mock_system_move_hook(hook_command: HookCommand) -> str:
    hook = Path("mock_system_move.py")
    hook.write_text(
        "import os, sys\n"
        "from pathlib import Path\n"
        "if os.environ.get('WORKPULL_TICKET') != 'ticket-1':\n"
        "    sys.exit(1)\n"
        "if os.environ.get('WORKPULL_TO_STATE') != 'In Progress':\n"
        "    sys.exit(1)\n"
        "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_TICKET', 'WORKPULL_TO_STATE', 'WORKPULL_TIMESTAMP'}:\n"
        "    sys.exit(1)\n"
        "Path('moved_ticket_1').write_text('moved')\n"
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
        "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_TICKET', 'WORKPULL_TOKEN', 'WORKPULL_TIMESTAMP'}:\n"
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
        describe_hook = write_mock_describe_hook(hook_command)
        count_hook = write_mock_count_hook(3, hook_command)
        list_done_hook = write_mock_list_done_hook(hook_command)
        hook = write_mock_finish_hook("ticket-1", hook_command)
        env = dict(os.environ)
        env["DESCRIBE_HOOK"] = describe_hook
        env["COUNT_HOOK"] = count_hook
        env["LIST_DONE_HOOK"] = list_done_hook
        env["FINISH_HOOK"] = hook
        result = runner.invoke(
            cli, ["finish", "ticket-1", "-"], env=env, obj={}, input="token-1\n"
        )
    # THEN
    assert result.exception is None
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual


def test_finish_real_hook_runs_pull_walk(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": "ticket-1"}
    # WHEN
    with isolated_filesystem():
        describe_hook = write_mock_describe_hook(hook_command)
        count_hook = write_mock_count_hook(2, hook_command)
        list_done_hook = write_mock_list_done_hook(hook_command)
        hook = write_mock_finish_hook("ticket-1", hook_command)
        system_move_hook = write_mock_system_move_hook(hook_command)
        env = dict(os.environ)
        env["DESCRIBE_HOOK"] = describe_hook
        env["COUNT_HOOK"] = count_hook
        env["LIST_DONE_HOOK"] = list_done_hook
        env["FINISH_HOOK"] = hook
        env["SYSTEM_MOVE_HOOK"] = system_move_hook
        result = runner.invoke(
            cli, ["finish", "ticket-1", "-"], env=env, obj={}, input="token-1\n"
        )
    # THEN
    assert result.exception is None
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual


def test_finish_help(runner: CliRunner, normalize_help: NormalizeHelp) -> None:
    # GIVEN
    expected: HelpOutcome = {
        "exit_code": 0,
        "help_text": normalize_help("""Usage: cli finish [OPTIONS] TICKET TOKEN_FILE

            Finish work on a ticket.

            TOKEN_FILE holds the claim TOML claim-ticket wrote, or the raw token
            alone; '-' reads it from stdin. The token never travels in argv.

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
            expected_output="LIST_DONE_HOOK failed with exit code 3: hook wrote nothing to stderr\n",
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
            expected_output=(
                "invalid list-done output: expected tickets; " "unknown key: 'extra'\n"
            ),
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
        {
            "Done": HookResult(0, 'tickets = ["ticket-2"]\n', ""),
            "In Progress": case.list_done_result,
        },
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
        {
            "Done": HookResult(0, 'tickets = ["ticket-2"]\n', ""),
            "In Progress": HookResult(0, 'tickets = ["ticket-3"]\n', ""),
        },
    )
    result = run.result
    # THEN
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert (
        result.output
        == "COUNT_HOOK failed with exit code 3: hook wrote nothing to stderr\n"
    )
    assert "fake-list-done" in run.called_hooks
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
            expected_list_calls=4,
            expected_system_move_calls=1,
        ),
        PullEarlyReturnCase(
            case_name="empty_done_list",
            count_opened_result=HookResult(0, "count = 0\n", ""),
            list_done_result=HookResult(0, "tickets = []\n", ""),
            expected_list_calls=5,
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
        {
            "Done": HookResult(0, 'tickets = ["ticket-2"]\n', ""),
            "In Progress": case.list_done_result,
        },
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
    count_by_state: dict[str, HookResult]
    candidates_by_state: dict[str, HookResult]
    moves: tuple[SystemMoveCall, ...]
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
            count_by_state={},
            candidates_by_state={
                "Done": HookResult(0, 'tickets = ["ticket-2"]\n', ""),
                "In Progress": HookResult(0, 'tickets = ["ticket-3"]\n', ""),
            },
            moves=(
                SystemMoveCall(ticket="ticket-2", to_state="Done"),
                SystemMoveCall(ticket="ticket-3", to_state="In Progress"),
            ),
            expected_count_calls=6,
            expected_list_calls=6,
        ),
        PullFinishCase(
            case_name="both_done_tickets_move_in_priority_order",
            ticket="ticket-2",
            count_by_state={},
            candidates_by_state={
                "Done": HookResult(0, 'tickets = ["ticket-2"]\n', ""),
                "In Progress": HookResult(
                    0, 'tickets = ["ticket-3", "ticket-4"]\n', ""
                ),
            },
            moves=(
                SystemMoveCall(ticket="ticket-2", to_state="Done"),
                SystemMoveCall(ticket="ticket-3", to_state="In Progress"),
                SystemMoveCall(ticket="ticket-4", to_state="In Progress"),
            ),
            expected_count_calls=7,
            expected_list_calls=7,
        ),
        PullFinishCase(
            case_name="no_capacity_no_move",
            ticket="ticket-1",
            count_by_state={
                "In Progress": HookResult(0, "count = 3\n", ""),
            },
            candidates_by_state={
                "In Progress": HookResult(0, 'tickets = ["ticket-3"]\n', ""),
            },
            moves=(),
            expected_count_calls=4,
            expected_list_calls=3,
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
    run = run_finish(
        case.ticket,
        "token-1",
        env,
        HookResult(0, "Backlog\n", ""),
        HookResult(0, DESCRIBE_VIEW, ""),
        case.count_by_state,
        HookResult(0, f"{case.ticket}\n", ""),
        {move: HookResult(0, f"{move.ticket}\n", "") for move in case.moves},
        case.candidates_by_state,
    )
    result = run.result
    # THEN
    assert result.exception is None
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert run.called_hooks.count("fake-list-done") == case.expected_list_calls
    assert run.called_hooks.count("fake-system-move") == len(case.moves)
    assert "fake-get-state" not in run.called_hooks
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
            expected_output="SYSTEM_MOVE_HOOK failed with exit code 3: hook wrote nothing to stderr\n",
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
        {
            "Done": HookResult(0, 'tickets = ["ticket-2"]\n', ""),
            "In Progress": HookResult(0, 'tickets = ["ticket-3"]\n', ""),
        },
    )
    result = run.result
    # THEN
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert result.output == case.expected_output
    assert run.called_hooks.count("fake-list-done") == 4
    assert run.called_hooks.count("fake-system-move") == 2


class WalkChainCase(NamedTuple):
    case_name: str
    describe_result: HookResult
    candidates_by_state: dict[str, HookResult]
    moves: tuple[SystemMoveCall, ...]
    expected_count_calls: int
    expected_list_calls: int


def _walk_chain_case_id(case: WalkChainCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        WalkChainCase(
            case_name="three_steps",
            describe_result=HookResult(0, DESCRIBE_VIEW, ""),
            candidates_by_state={
                "Done": HookResult(0, 'tickets = ["ticket-2"]\n', ""),
                "In Work": HookResult(0, 'tickets = ["ticket-3"]\n', ""),
                "In Progress": HookResult(0, 'tickets = ["ticket-4"]\n', ""),
            },
            moves=(
                SystemMoveCall(ticket="ticket-2", to_state="Done"),
                SystemMoveCall(ticket="ticket-3", to_state="In Work"),
                SystemMoveCall(ticket="ticket-4", to_state="In Progress"),
            ),
            expected_count_calls=7,
            expected_list_calls=7,
        ),
        WalkChainCase(
            case_name="four_steps",
            describe_result=HookResult(0, FIVE_STATE_DESCRIBE_VIEW, ""),
            candidates_by_state={
                "Done": HookResult(0, 'tickets = ["ticket-2"]\n', ""),
                "In Work": HookResult(0, 'tickets = ["ticket-3"]\n', ""),
                "In Progress": HookResult(0, 'tickets = ["ticket-4"]\n', ""),
                "Ready": HookResult(0, 'tickets = ["ticket-5"]\n', ""),
            },
            moves=(
                SystemMoveCall(ticket="ticket-2", to_state="Done"),
                SystemMoveCall(ticket="ticket-3", to_state="In Work"),
                SystemMoveCall(ticket="ticket-4", to_state="In Progress"),
                SystemMoveCall(ticket="ticket-5", to_state="Ready"),
            ),
            expected_count_calls=9,
            expected_list_calls=9,
        ),
    ],
    ids=_walk_chain_case_id,
)
def test_finish_walk_pulls_backwards_n_steps(
    run_finish: RunFinish, case: WalkChainCase
) -> None:
    # GIVEN
    # Finish ticket-2: the walk pulls it into Done, then
    # one candidate per state backwards from there, each
    # state asking the backend for its candidates.
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": "ticket-2"}
    # WHEN
    env = finish_env()
    env["LIST_DONE_HOOK"] = "fake-list-done"
    run = run_finish(
        "ticket-2",
        "token-1",
        env,
        HookResult(0, "In Work\n", ""),
        case.describe_result,
        {},
        HookResult(0, "ticket-2\n", ""),
        {move: HookResult(0, f"{move.ticket}\n", "") for move in case.moves},
        case.candidates_by_state,
    )
    result = run.result
    # THEN
    assert result.exception is None
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert run.called_hooks.count("fake-list-done") == case.expected_list_calls
    assert run.called_hooks.count("fake-system-move") == len(case.moves)
    assert "fake-get-state" not in run.called_hooks
    assert run.called_hooks.count("fake-finish") == 1
    assert run.called_hooks.count("fake-count") == case.expected_count_calls
    assert run.called_hooks.count("fake-describe") == 1


class WalkFailureCase(NamedTuple):
    case_name: str
    count_in_progress_result: HookResult
    list_in_progress_result: HookResult
    system_move_in_progress_result: HookResult
    expected_exit_code: int
    expected_output: str
    expected_list_calls: int
    expected_count_calls: int
    expected_system_move_calls: int


def _walk_failure_case_id(case: WalkFailureCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        WalkFailureCase(
            case_name="walk_count_at_limit",
            count_in_progress_result=HookResult(0, "count = 3\n", ""),
            list_in_progress_result=HookResult(0, 'tickets = ["ticket-4"]\n', ""),
            system_move_in_progress_result=HookResult(0, "ticket-4\n", ""),
            expected_exit_code=0,
            expected_output="ticket-2\n",
            expected_list_calls=5,
            expected_count_calls=6,
            expected_system_move_calls=2,
        ),
        WalkFailureCase(
            case_name="walk_list_done_failing",
            count_in_progress_result=HookResult(0, "count = 0\n", ""),
            list_in_progress_result=HookResult(3, "", ""),
            system_move_in_progress_result=HookResult(0, "ticket-4\n", ""),
            expected_exit_code=3,
            expected_output="LIST_DONE_HOOK failed with exit code 3: hook wrote nothing to stderr\n",
            expected_list_calls=5,
            expected_count_calls=5,
            expected_system_move_calls=2,
        ),
        WalkFailureCase(
            case_name="walk_system_move_failing",
            count_in_progress_result=HookResult(0, "count = 0\n", ""),
            list_in_progress_result=HookResult(0, 'tickets = ["ticket-4"]\n', ""),
            system_move_in_progress_result=HookResult(3, "", ""),
            expected_exit_code=3,
            expected_output="SYSTEM_MOVE_HOOK failed with exit code 3: hook wrote nothing to stderr\n",
            expected_list_calls=5,
            expected_count_calls=5,
            expected_system_move_calls=3,
        ),
    ],
    ids=_walk_failure_case_id,
)
def test_finish_walk_failure(run_finish: RunFinish, case: WalkFailureCase) -> None:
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
        HookResult(0, DESCRIBE_VIEW, ""),
        {
            "In Progress": case.count_in_progress_result,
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
                case.system_move_in_progress_result
            ),
        },
        {
            "Done": HookResult(0, 'tickets = ["ticket-2"]\n', ""),
            "In Work": HookResult(0, 'tickets = ["ticket-3"]\n', ""),
            "In Progress": case.list_in_progress_result,
        },
    )
    result = run.result
    # THEN
    actual: TicketOutcome = finish_outcome(result)
    assert expected == actual
    assert result.output == case.expected_output
    assert run.called_hooks.count("fake-list-done") == case.expected_list_calls
    assert run.called_hooks.count("fake-system-move") == case.expected_system_move_calls
    assert "fake-get-state" not in run.called_hooks
    assert run.called_hooks.count("fake-finish") == 1
    assert run.called_hooks.count("fake-count") == case.expected_count_calls
    assert run.called_hooks.count("fake-describe") == 1
