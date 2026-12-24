"""Tests for workpull times, through Click's runner.

Times are per-ticket intervals: how long a ticket sat in
each state and sub-state, read from the backend through
the get-times hook. Core stamps every mutating hook call
with WORKPULL_TIMESTAMP, one clock, core's.
"""

import os
from pathlib import Path
from typing import NamedTuple, TypedDict

import pytest
from click.testing import CliRunner, Result
from collections.abc import Callable

from workpull.cli import HookResult, cli

from conftest import THREE_STATE_VIEW

RunTimes = Callable[[str, dict[str, str], HookResult], Result]
NormalizeHelp = Callable[[str], str]

FIXED_TIMESTAMP = "2026-12-09T19:00:00.000000Z"

DESCRIBE_VIEW = THREE_STATE_VIEW

INTERVALS = """[[intervals]]
state = "Backlog"
substate = "wait"
entered = "2026-12-09T18:00:00.000000Z"
exited = "2026-12-09T18:05:00.000000Z"
[[intervals]]
state = "Backlog"
substate = "in_work"
entered = "2026-12-09T18:05:00.000000Z"
exited = "2026-12-09T18:20:00.000000Z"
[[intervals]]
state = "Backlog"
substate = "done"
entered = "2026-12-09T18:20:00.000000Z"
exited = "2026-12-09T18:21:00.000000Z"
[[intervals]]
state = "In Progress"
substate = "wait"
entered = "2026-12-09T18:21:00.000000Z"
"""


class TimesOutcome(TypedDict, total=False):
    exit_code: int
    output: str | None


class HelpOutcome(TypedDict, total=False):
    exit_code: int
    help_text: str


class InvalidTimesCase(NamedTuple):
    case_name: str
    hook_output: str


def times_outcome(result: Result) -> TimesOutcome:
    outcome: TimesOutcome = {"exit_code": result.exit_code}
    if result.exit_code == 0:
        outcome["output"] = result.output
    else:
        outcome["output"] = None
    return outcome


@pytest.fixture
def run_times(runner: CliRunner) -> RunTimes:
    def _run(ticket: str, env: dict[str, str], hook_result: HookResult) -> Result:
        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
            if hook != env.get("GET_TIMES_HOOK"):
                return HookResult(1, "", "")
            if hook_env != {"WORKPULL_TICKET": ticket}:
                return HookResult(1, "", "")
            return hook_result

        return runner.invoke(
            cli,
            ["times", ticket],
            env=env,
            obj={"run_hook": _fake_run_hook},
        )

    return _run


def test_times_help(runner: CliRunner, normalize_help: NormalizeHelp) -> None:
    # GIVEN
    expected: HelpOutcome = {
        "exit_code": 0,
        "help_text": normalize_help("""Usage: cli times [OPTIONS] TICKET

            Show a ticket's enter and exit times per state and sub-state.

            Options:
              --help  Show this message and exit.
            """),
    }
    # WHEN
    result = runner.invoke(cli, ["times", "--help"])
    # THEN
    actual: HelpOutcome = {
        "exit_code": result.exit_code,
        "help_text": normalize_help(result.output),
    }
    assert expected == actual


def test_times_happy_path(run_times: RunTimes) -> None:
    # GIVEN
    expected: TimesOutcome = {"exit_code": 0, "output": INTERVALS}
    # WHEN
    env = dict(os.environ)
    env["GET_TIMES_HOOK"] = "fake-hook"
    result = run_times("ticket-1", env, HookResult(0, INTERVALS, ""))
    # THEN
    assert result.exception is None
    actual: TimesOutcome = times_outcome(result)
    assert expected == actual


def test_times_no_intervals(run_times: RunTimes) -> None:
    # GIVEN
    expected: TimesOutcome = {"exit_code": 0, "output": "intervals = []\n"}
    # WHEN
    env = dict(os.environ)
    env["GET_TIMES_HOOK"] = "fake-hook"
    result = run_times("ticket-1", env, HookResult(0, "intervals = []\n", ""))
    # THEN
    assert result.exception is None
    actual: TimesOutcome = times_outcome(result)
    assert expected == actual


def test_times_missing_hook(run_times: RunTimes) -> None:
    # GIVEN
    expected: TimesOutcome = {"exit_code": 2, "output": None}
    # WHEN
    env = dict(os.environ)
    env.pop("GET_TIMES_HOOK", None)
    result = run_times("ticket-1", env, HookResult(0, INTERVALS, ""))
    # THEN
    actual: TimesOutcome = times_outcome(result)
    assert expected == actual


def test_times_failing_hook(run_times: RunTimes) -> None:
    # GIVEN
    expected: TimesOutcome = {"exit_code": 3, "output": None}
    # WHEN
    env = dict(os.environ)
    env["GET_TIMES_HOOK"] = "fake-hook"
    result = run_times("ticket-1", env, HookResult(3, "", ""))
    # THEN
    actual: TimesOutcome = times_outcome(result)
    assert expected == actual


def test_times_invalid_toml(run_times: RunTimes) -> None:
    # GIVEN
    expected: TimesOutcome = {"exit_code": 2, "output": None}
    # WHEN
    env = dict(os.environ)
    env["GET_TIMES_HOOK"] = "fake-hook"
    result = run_times("ticket-1", env, HookResult(0, "not = [valid\n", ""))
    # THEN
    actual: TimesOutcome = times_outcome(result)
    assert expected == actual


@pytest.mark.parametrize(
    "case",
    [
        InvalidTimesCase("extra_top_level_key", "intervals = []\nextra = 1\n"),
        InvalidTimesCase("missing_intervals", "tickets = []\n"),
        InvalidTimesCase("intervals_not_a_list", "intervals = 1\n"),
        InvalidTimesCase("interval_not_a_table", "intervals = [1]\n"),
        InvalidTimesCase(
            "missing_entered",
            '[[intervals]]\nstate = "Backlog"\nsubstate = "wait"\n',
        ),
        InvalidTimesCase(
            "extra_interval_key",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:00:00.000000Z"\n'
            'lane = "Bug"\n',
        ),
        InvalidTimesCase(
            "empty_state",
            "[[intervals]]\n"
            'state = ""\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:00:00.000000Z"\n',
        ),
        InvalidTimesCase(
            "state_with_quote",
            "[[intervals]]\n"
            "state = 'Back\"log'\n"
            'substate = "wait"\n'
            'entered = "2026-12-09T18:00:00.000000Z"\n',
        ),
        InvalidTimesCase(
            "unknown_substate",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "blocked"\n'
            'entered = "2026-12-09T18:00:00.000000Z"\n',
        ),
        InvalidTimesCase(
            "entered_not_a_timestamp",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "yesterday"\n',
        ),
        InvalidTimesCase(
            "entered_without_z",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:00:00+00:00"\n',
        ),
        InvalidTimesCase(
            "entered_not_a_real_date",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-13-09T18:00:00.000000Z"\n',
        ),
        InvalidTimesCase(
            "entered_as_toml_datetime",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            "entered = 2026-12-09T18:00:00Z\n",
        ),
        InvalidTimesCase(
            "exited_before_entered",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:05:00.000000Z"\n'
            'exited = "2026-12-09T18:00:00.000000Z"\n',
        ),
        InvalidTimesCase(
            "entered_missing_fraction",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:00:00Z"\n',
        ),
        InvalidTimesCase(
            "entered_one_digit_fraction",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:00:00.1Z"\n',
        ),
        InvalidTimesCase(
            "entered_seven_digit_fraction",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:00:00.0000000Z"\n',
        ),
        InvalidTimesCase(
            "exited_missing_fraction",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:00:00.000000Z"\n'
            'exited = "2026-12-09T18:05:00Z"\n',
        ),
        InvalidTimesCase(
            "exited_one_digit_fraction",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:00:00.000000Z"\n'
            'exited = "2026-12-09T18:05:00.1Z"\n',
        ),
        InvalidTimesCase(
            "exited_seven_digit_fraction",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:00:00.000000Z"\n'
            'exited = "2026-12-09T18:05:00.0000000Z"\n',
        ),
        InvalidTimesCase(
            "two_open_intervals",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:00:00.000000Z"\n'
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "in_work"\n'
            'entered = "2026-12-09T18:05:00.000000Z"\n',
        ),
        InvalidTimesCase(
            "open_interval_not_last",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:00:00.000000Z"\n'
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "in_work"\n'
            'entered = "2026-12-09T18:05:00.000000Z"\n'
            'exited = "2026-12-09T18:20:00.000000Z"\n',
        ),
        InvalidTimesCase(
            "entered_runs_backwards",
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:05:00.000000Z"\n'
            'exited = "2026-12-09T18:06:00.000000Z"\n'
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "in_work"\n'
            'entered = "2026-12-09T18:00:00.000000Z"\n',
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_times_invalid_output(run_times: RunTimes, case: InvalidTimesCase) -> None:
    # GIVEN
    expected: TimesOutcome = {"exit_code": 2, "output": None}
    # WHEN
    env = dict(os.environ)
    env["GET_TIMES_HOOK"] = "fake-hook"
    result = run_times("ticket-1", env, HookResult(0, case.hook_output, ""))
    # THEN
    actual: TimesOutcome = times_outcome(result)
    assert expected == actual


class TimesUnknownKeyCase(NamedTuple):
    case_name: str
    hook_output: str
    expected_output: str


def _unknown_key_case_id(case: TimesUnknownKeyCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        TimesUnknownKeyCase(
            case_name="extra_top_level_key",
            hook_output="intervals = []\nextra = 1\n",
            expected_output=(
                "invalid get-times output: expected intervals; "
                "unknown key: 'extra'\n"
            ),
        ),
        TimesUnknownKeyCase(
            case_name="extra_interval_key",
            hook_output=(
                "[[intervals]]\n"
                'state = "Backlog"\n'
                'substate = "wait"\n'
                'entered = "2026-12-09T18:00:00.000000Z"\n'
                'lane = "Bug"\n'
            ),
            expected_output=(
                "invalid get-times output: expected state, substate, "
                "entered; unknown key: 'lane'\n"
            ),
        ),
    ],
    ids=_unknown_key_case_id,
)
def test_times_unknown_keys_are_named(
    run_times: RunTimes, case: TimesUnknownKeyCase
) -> None:
    # GIVEN
    expected: TimesOutcome = {"exit_code": 2, "output": None}
    # WHEN
    env = dict(os.environ)
    env["GET_TIMES_HOOK"] = "fake-hook"
    result = run_times("ticket-1", env, HookResult(0, case.hook_output, ""))
    # THEN
    actual: TimesOutcome = times_outcome(result)
    assert expected == actual
    assert result.output == case.expected_output


class StampCase(NamedTuple):
    case_name: str
    args: list[str]
    stdin: str
    env: dict[str, str]
    hook_results: dict[str, HookResult]
    expected_envs: dict[str, dict[str, str]]


def _stamp_env(hooks: dict[str, str]) -> dict[str, str]:
    env = dict(os.environ)
    for name in (
        "DESCRIBE_HOOK",
        "ADOPT_HOOK",
        "CLAIM_TICKET_HOOK",
        "FINISH_HOOK",
        "STOP_HOOK",
        "CONTINUE_HOOK",
        "DISCARD_HOOK",
        "SYSTEM_MOVE_HOOK",
        "LIST_DONE_HOOK",
        "COUNT_HOOK",
        "GET_STATE_HOOK",
        "GET_LANE_HOOK",
        "LIST_STATE_HOOK",
        "GET_TIMES_HOOK",
        "PRIORITIZE_HOOK",
        "SET_LANE_HOOK",
    ):
        env.pop(name, None)
    env.update(hooks)
    return env


@pytest.mark.parametrize(
    "case",
    [
        StampCase(
            "adopt_is_stamped",
            ["adopt", "ticket-1", "WORKPULL_NO_LANE"],
            "",
            _stamp_env(
                {
                    "DESCRIBE_HOOK": "fake-describe",
                    "ADOPT_HOOK": "fake-adopt",
                    "PRIORITIZE_HOOK": "fake-prioritize",
                }
            ),
            {
                "fake-describe": HookResult(0, DESCRIBE_VIEW, ""),
                "fake-adopt": HookResult(0, "ticket-1\n", ""),
                "fake-prioritize": HookResult(0, "ticket-1\n", ""),
            },
            {
                "fake-describe": {},
                "fake-prioritize": {
                    "WORKPULL_TICKET": "ticket-1",
                    "WORKPULL_AFTER": "WORKPULL_BOTTOM",
                },
                "fake-adopt": {
                    "WORKPULL_TICKET": "ticket-1",
                    "WORKPULL_LANE": "WORKPULL_NO_LANE",
                    "WORKPULL_TIMESTAMP": FIXED_TIMESTAMP,
                },
            },
        ),
        StampCase(
            "claim_ticket_is_stamped",
            ["claim-ticket", "Backlog", "{claim_file}"],
            "",
            _stamp_env({"CLAIM_TICKET_HOOK": "fake-claim"}),
            {
                "fake-claim": HookResult(
                    0, 'ticket = "ticket-1"\ntoken = "token-1"\n', ""
                ),
            },
            {
                "fake-claim": {
                    "WORKPULL_STATE": "Backlog",
                    "WORKPULL_TIMESTAMP": FIXED_TIMESTAMP,
                },
            },
        ),
        StampCase(
            "finish_is_stamped",
            ["finish", "ticket-1", "-"],
            "token-1\n",
            _stamp_env(
                {"DESCRIBE_HOOK": "fake-describe", "FINISH_HOOK": "fake-finish"}
            ),
            {
                "fake-describe": HookResult(0, DESCRIBE_VIEW, ""),
                "fake-finish": HookResult(0, "ticket-1\n", ""),
            },
            {
                "fake-describe": {},
                "fake-finish": {
                    "WORKPULL_TICKET": "ticket-1",
                    "WORKPULL_TOKEN": "token-1",
                    "WORKPULL_TIMESTAMP": FIXED_TIMESTAMP,
                },
            },
        ),
        StampCase(
            "stop_is_stamped",
            ["stop", "ticket-1", "-"],
            "token-1\n",
            _stamp_env({"STOP_HOOK": "fake-stop"}),
            {"fake-stop": HookResult(0, "ticket-1\n", "")},
            {
                "fake-stop": {
                    "WORKPULL_TICKET": "ticket-1",
                    "WORKPULL_TOKEN": "token-1",
                    "WORKPULL_TIMESTAMP": FIXED_TIMESTAMP,
                },
            },
        ),
        StampCase(
            "continue_is_stamped",
            ["continue", "ticket-1", "-"],
            "token-1\n",
            _stamp_env({"CONTINUE_HOOK": "fake-continue"}),
            {"fake-continue": HookResult(0, "ticket-1\n", "")},
            {
                "fake-continue": {
                    "WORKPULL_TICKET": "ticket-1",
                    "WORKPULL_TOKEN": "token-1",
                    "WORKPULL_TIMESTAMP": FIXED_TIMESTAMP,
                },
            },
        ),
        StampCase(
            "discard_is_stamped",
            ["discard", "ticket-1", "-"],
            "token-1\n",
            _stamp_env({"DISCARD_HOOK": "fake-discard"}),
            {"fake-discard": HookResult(0, "ticket-1\n", "")},
            {
                "fake-discard": {
                    "WORKPULL_TICKET": "ticket-1",
                    "WORKPULL_TOKEN": "token-1",
                    "WORKPULL_TIMESTAMP": FIXED_TIMESTAMP,
                },
            },
        ),
        StampCase(
            "prioritize_is_not_stamped",
            ["prioritize", "ticket-1", "WORKPULL_TOP"],
            "",
            _stamp_env({"PRIORITIZE_HOOK": "fake-prioritize"}),
            {"fake-prioritize": HookResult(0, "ticket-1\n", "")},
            {
                "fake-prioritize": {
                    "WORKPULL_TICKET": "ticket-1",
                    "WORKPULL_AFTER": "WORKPULL_TOP",
                },
            },
        ),
        StampCase(
            "get_state_is_not_stamped",
            ["get-state", "ticket-1"],
            "",
            _stamp_env({"GET_STATE_HOOK": "fake-get-state"}),
            {"fake-get-state": HookResult(0, "Backlog\n", "")},
            {"fake-get-state": {"WORKPULL_TICKET": "ticket-1"}},
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_mutating_hooks_are_stamped(
    runner: CliRunner, tmp_path: Path, case: StampCase
) -> None:
    # GIVEN
    seen_envs: dict[str, dict[str, str]] = {}

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        seen_envs[hook] = dict(hook_env)
        return case.hook_results.get(hook, HookResult(1, "", ""))

    # WHEN
    args = [
        str(tmp_path / "claim.toml") if arg == "{claim_file}" else arg
        for arg in case.args
    ]
    result = runner.invoke(
        cli,
        args,
        env=case.env,
        obj={"run_hook": _fake_run_hook, "clock": lambda: FIXED_TIMESTAMP},
        input=case.stdin,
    )
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert seen_envs == case.expected_envs


def test_pull_system_move_is_stamped(runner: CliRunner) -> None:
    # GIVEN
    seen_envs: dict[str, dict[str, str]] = {}
    list_done_results = {
        "Done": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(0, 'tickets = ["ticket-1"]\n', ""),
        "Backlog": HookResult(0, "tickets = []\n", ""),
    }

    moved: list[str] = []

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        seen_envs[hook] = dict(hook_env)
        if hook == "fake-describe":
            return HookResult(0, DESCRIBE_VIEW, "")
        if hook == "fake-count":
            return HookResult(0, "count = 0\n", "")
        if hook == "fake-list-done":
            if moved:
                return HookResult(0, "tickets = []\n", "")
            return list_done_results[hook_env["WORKPULL_STATE"]]
        if hook == "fake-system-move":
            moved.append(hook_env["WORKPULL_TICKET"])
            return HookResult(0, "ticket-1\n", "")
        return HookResult(1, "", "")

    env = _stamp_env(
        {
            "DESCRIBE_HOOK": "fake-describe",
            "COUNT_HOOK": "fake-count",
            "LIST_DONE_HOOK": "fake-list-done",
            "SYSTEM_MOVE_HOOK": "fake-system-move",
        }
    )
    # WHEN
    result = runner.invoke(
        cli,
        ["pull"],
        env=env,
        obj={"run_hook": _fake_run_hook, "clock": lambda: FIXED_TIMESTAMP},
    )
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert result.output == "ticket-1\n"
    assert seen_envs["fake-system-move"] == {
        "WORKPULL_TICKET": "ticket-1",
        "WORKPULL_TO_STATE": "In Progress",
        "WORKPULL_TIMESTAMP": FIXED_TIMESTAMP,
    }
    assert seen_envs["fake-list-done"] == {"WORKPULL_STATE": "Backlog"}
    assert seen_envs["fake-count"] == {"WORKPULL_STATE": "Backlog"}
    assert seen_envs["fake-describe"] == {}


def test_finish_cascade_stamps_each_move_with_its_own_time(
    runner: CliRunner,
) -> None:
    # GIVEN a finish whose pull walk moves two tickets:
    # ticket-2 from In Progress into Done, then the
    # just-finished ticket-1 from Backlog into
    # In Progress. The clock advances at every read, so
    # a stamp cached for the whole walk cannot pass.
    stamps = iter(
        [
            "2026-12-09T19:00:00.000000Z",
            "2026-12-09T19:01:00.000000Z",
            "2026-12-09T19:02:00.000000Z",
        ]
    )
    list_done_results = {
        "Done": ['tickets = ["ticket-2"]\n', "tickets = []\n"],
        "In Progress": ['tickets = ["ticket-1"]\n', "tickets = []\n"],
        "Backlog": ["tickets = []\n"],
    }
    mutating_envs: list[tuple[str, dict[str, str]]] = []

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        if hook == "fake-describe":
            return HookResult(0, DESCRIBE_VIEW, "")
        if hook == "fake-count":
            return HookResult(0, "count = 0\n", "")
        if hook == "fake-list-done":
            return HookResult(
                0, list_done_results[hook_env["WORKPULL_STATE"]].pop(0), ""
            )
        mutating_envs.append((hook, dict(hook_env)))
        return HookResult(0, hook_env["WORKPULL_TICKET"] + "\n", "")

    env = _stamp_env(
        {
            "DESCRIBE_HOOK": "fake-describe",
            "COUNT_HOOK": "fake-count",
            "LIST_DONE_HOOK": "fake-list-done",
            "SYSTEM_MOVE_HOOK": "fake-system-move",
            "FINISH_HOOK": "fake-finish",
        }
    )
    # WHEN
    result = runner.invoke(
        cli,
        ["finish", "ticket-1", "-"],
        env=env,
        obj={"run_hook": _fake_run_hook, "clock": lambda: next(stamps)},
        input="token-1\n",
    )
    # THEN the finish and each move carry successive
    # stamps, one clock read per mutating call
    assert result.exception is None
    assert result.exit_code == 0
    assert result.output == "ticket-1\n"
    assert mutating_envs == [
        (
            "fake-finish",
            {
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-1",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
        ),
        (
            "fake-system-move",
            {
                "WORKPULL_TICKET": "ticket-2",
                "WORKPULL_TO_STATE": "Done",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:01:00.000000Z",
            },
        ),
        (
            "fake-system-move",
            {
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TO_STATE": "In Progress",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:02:00.000000Z",
            },
        ),
    ]
