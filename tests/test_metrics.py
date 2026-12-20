"""Tests for workpull metrics, through Click's runner.

Metrics are flow data a client renders: lead time,
throughput, cumulative flow, aging, and per-state time,
computed by core from every ticket's intervals, which
the backend answers through the list-intervals hook
(design 046).
"""

import json
import os
import sys
from pathlib import Path
from typing import Any, NamedTuple, override

import pytest
from click.testing import CliRunner, Result
from collections.abc import Callable, Mapping

from workpull.cli import HookResult, cli

from conftest import THREE_STATE_VIEW, HookCall, make_fake_run_hook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from plugins.github_adapter import github_backend as backend

NOW = "2026-12-10T12:00:00.000000Z"

NormalizeHelp = Callable[[str], str]

VIEW = """states = ["Backlog", "In Progress", "Done"]
types = ["Feature", "Bug"]
swimlanes = ["Standard", "Expedite"]
default_lane = "Standard"
expedite_lane = "Expedite"
[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf
[lane_limits]
Standard = 3
Expedite = 1
"""

INTERVALS = """[[tickets]]
id = "1"
lane = "Standard"
type = "Feature"
[[tickets.intervals]]
state = "Backlog"
substate = "wait"
entered = "2026-12-07T09:00:00.000000Z"
exited = "2026-12-08T09:00:00.000000Z"
[[tickets.intervals]]
state = "In Progress"
substate = "wait"
entered = "2026-12-08T09:00:00.000000Z"
exited = "2026-12-08T10:00:00.000000Z"
[[tickets.intervals]]
state = "In Progress"
substate = "in_work"
entered = "2026-12-08T10:00:00.000000Z"
exited = "2026-12-09T10:00:00.000000Z"
[[tickets.intervals]]
state = "Done"
substate = "wait"
entered = "2026-12-09T10:00:00.000000Z"
[[tickets]]
id = "2"
lane = "Standard"
type = "Bug"
[[tickets.intervals]]
state = "Backlog"
substate = "wait"
entered = "2026-12-08T09:00:00.000000Z"
exited = "2026-12-09T09:00:00.000000Z"
[[tickets.intervals]]
state = "In Progress"
substate = "in_work"
entered = "2026-12-09T09:00:00.000000Z"
exited = "2026-12-10T09:00:00.000000Z"
[[tickets.intervals]]
state = "Done"
substate = "wait"
entered = "2026-12-10T09:00:00.000000Z"
[[tickets]]
id = "3"
lane = "Expedite"
type = "Bug"
[[tickets.intervals]]
state = "Backlog"
substate = "wait"
entered = "2026-12-09T12:00:00.000000Z"
exited = "2026-12-09T13:00:00.000000Z"
[[tickets.intervals]]
state = "In Progress"
substate = "in_work"
entered = "2026-12-09T13:00:00.000000Z"
[[tickets]]
id = "4"
[[tickets.intervals]]
state = "Backlog"
substate = "wait"
entered = "2026-12-10T00:00:00.000000Z"
"""

DAYS = ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10"]


def _throughput(counts: list[int]) -> list[dict[str, Any]]:
    return [
        {"date": day, "count": count} for day, count in zip(DAYS, counts, strict=True)
    ]


EXPECTED: dict[str, Any] = {
    "generated_at": NOW,
    "states": ["Backlog", "In Progress", "Done"],
    "working_states": ["In Progress"],
    "terminal_state": "Done",
    "lead_time": {
        "count": 2,
        "percentiles": {"p50": 86400, "p85": 90000, "p95": 90000},
        "tickets": [
            {
                "id": "1",
                "started_at": "2026-12-08T09:00:00.000000Z",
                "completed_at": "2026-12-09T10:00:00.000000Z",
                "lead_time_seconds": 90000,
                "lane": "Standard",
                "type": "Feature",
            },
            {
                "id": "2",
                "started_at": "2026-12-09T09:00:00.000000Z",
                "completed_at": "2026-12-10T09:00:00.000000Z",
                "lead_time_seconds": 86400,
                "lane": "Standard",
                "type": "Bug",
            },
        ],
    },
    "throughput": _throughput([0, 0, 1, 1]),
    "cumulative_flow": [
        {
            "date": "2026-12-07",
            "counts": {"Backlog": 1, "In Progress": 0, "Done": 0},
        },
        {
            "date": "2026-12-08",
            "counts": {"Backlog": 1, "In Progress": 1, "Done": 0},
        },
        {
            "date": "2026-12-09",
            "counts": {"Backlog": 0, "In Progress": 2, "Done": 1},
        },
        {
            "date": "2026-12-10",
            "counts": {"Backlog": 1, "In Progress": 1, "Done": 2},
        },
    ],
    "aging": [
        {
            "id": "3",
            "state": "In Progress",
            "substate": "in_work",
            "entered": "2026-12-09T13:00:00.000000Z",
            "age_seconds": 82800,
            "lane": "Expedite",
            "type": "Bug",
        },
        {
            "id": "4",
            "state": "Backlog",
            "substate": "wait",
            "entered": "2026-12-10T00:00:00.000000Z",
            "age_seconds": 43200,
        },
    ],
    "per_state_time": [
        {"state": "Backlog", "total_seconds": 219600, "tickets": 4},
        {"state": "In Progress", "total_seconds": 259200, "tickets": 3},
        {"state": "Done", "total_seconds": 104400, "tickets": 2},
    ],
    "by_type": [
        {
            "type": "Feature",
            "lead_time": {
                "count": 1,
                "percentiles": {"p50": 90000, "p85": 90000, "p95": 90000},
            },
            "throughput": _throughput([0, 0, 1, 0]),
        },
        {
            "type": "Bug",
            "lead_time": {
                "count": 1,
                "percentiles": {"p50": 86400, "p85": 86400, "p95": 86400},
            },
            "throughput": _throughput([0, 0, 0, 1]),
        },
    ],
    "by_lane": [
        {
            "lane": "Standard",
            "lead_time": {
                "count": 2,
                "percentiles": {"p50": 86400, "p85": 90000, "p95": 90000},
            },
            "throughput": _throughput([0, 0, 1, 1]),
        },
        {
            "lane": "Expedite",
            "lead_time": {"count": 0},
            "throughput": _throughput([0, 0, 0, 0]),
        },
    ],
}


def _run(
    runner: CliRunner,
    view: str,
    intervals: HookResult,
    env_extra: dict[str, str] | None = None,
) -> tuple[Result, list[HookCall]]:
    calls: list[HookCall] = []
    env = dict(os.environ)
    for name in list(env):
        if name.endswith("_HOOK"):
            env.pop(name)
    env.pop("WORKPULL_HOOKS_CONFIG", None)
    env["DESCRIBE_HOOK"] = "describe-hook"
    env["LIST_INTERVALS_HOOK"] = "list-intervals-hook"
    if env_extra:
        env.update(env_extra)
    result = runner.invoke(
        cli,
        ["metrics"],
        env=env,
        obj={
            "run_hook": make_fake_run_hook(
                {
                    "describe-hook": HookResult(0, view, ""),
                    "list-intervals-hook": intervals,
                },
                calls,
            ),
            "clock": lambda: NOW,
        },
    )
    return result, calls


def test_metrics_help(runner: CliRunner, normalize_help: NormalizeHelp) -> None:
    # GIVEN
    expected = normalize_help("""Usage: cli metrics [OPTIONS]

        Print flow metrics as one JSON document.

        Options:
          --help  Show this message and exit.
        """)
    # WHEN
    result = runner.invoke(cli, ["metrics", "--help"])
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert normalize_help(result.output) == expected


def test_metrics_computes_flow_data(runner: CliRunner) -> None:
    # GIVEN
    # WHEN
    result, calls = _run(runner, VIEW, HookResult(0, INTERVALS, ""))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert json.loads(result.output) == EXPECTED
    assert result.output == json.dumps(EXPECTED, indent=2) + "\n"
    assert calls == [
        HookCall(hook="describe-hook", env={}),
        HookCall(hook="list-intervals-hook", env={}),
    ]


def test_metrics_empty_board(runner: CliRunner) -> None:
    # GIVEN no ticket has intervals
    # WHEN
    result, _calls = _run(runner, THREE_STATE_VIEW, HookResult(0, "tickets = []\n", ""))
    # THEN no percentiles, no series, no breakdowns:
    # absent, never null or fabricated
    assert result.exception is None
    assert result.exit_code == 0
    assert json.loads(result.output) == {
        "generated_at": NOW,
        "states": ["Backlog", "In Progress", "Done"],
        "working_states": ["In Progress"],
        "terminal_state": "Done",
        "lead_time": {"count": 0, "tickets": []},
        "throughput": [],
        "cumulative_flow": [],
        "aging": [],
        "per_state_time": [
            {"state": "Backlog", "total_seconds": 0, "tickets": 0},
            {"state": "In Progress", "total_seconds": 0, "tickets": 0},
            {"state": "Done", "total_seconds": 0, "tickets": 0},
        ],
    }


def test_metrics_missing_hook_refuses(runner: CliRunner) -> None:
    # GIVEN metrics is opt-in by wiring the hook
    # WHEN
    result, calls = _run(
        runner, VIEW, HookResult(0, INTERVALS, ""), {"LIST_INTERVALS_HOOK": ""}
    )
    # THEN
    assert result.exit_code == 2
    assert result.output == "LIST_INTERVALS_HOOK is not set\n"
    assert calls == [HookCall(hook="describe-hook", env={})]


def test_metrics_hook_failure_names_hook(runner: CliRunner) -> None:
    # GIVEN
    # WHEN
    result, _calls = _run(runner, VIEW, HookResult(3, "", "backend down\n"))
    # THEN
    assert result.exit_code == 3
    assert result.output == (
        "LIST_INTERVALS_HOOK failed with exit code 3:\nbackend down\n"
    )


def test_metrics_hook_output_not_toml(runner: CliRunner) -> None:
    # GIVEN
    # WHEN
    result, _calls = _run(runner, VIEW, HookResult(0, "not = [toml\n", ""))
    # THEN
    assert result.exit_code == 2
    assert result.output.startswith("list-intervals hook output is not valid TOML: ")


def _ticket(body: str) -> str:
    return '[[tickets]]\nid = "1"\n' + body


_ONE_INTERVAL = """[[tickets.intervals]]
state = "In Progress"
substate = "in_work"
entered = "2026-12-09T09:00:00.000000Z"
"""


class InvalidIntervalsCase(NamedTuple):
    case_name: str
    hook_output: str
    expected_output: str


INVALID_CASES = [
    InvalidIntervalsCase(
        case_name="unknown_top_key",
        hook_output="tickets = []\nextra = 1\n",
        expected_output=(
            "invalid list-intervals output: expected tickets; " "unknown key: 'extra'\n"
        ),
    ),
    InvalidIntervalsCase(
        case_name="tickets_not_a_list",
        hook_output="tickets = 1\n",
        expected_output="invalid list-intervals output: expected tickets\n",
    ),
    InvalidIntervalsCase(
        case_name="ticket_not_a_table",
        hook_output="tickets = [1]\n",
        expected_output="invalid list-intervals output: expected tickets\n",
    ),
    InvalidIntervalsCase(
        case_name="ticket_unknown_key",
        hook_output=_ticket("extra = 1\n" + _ONE_INTERVAL),
        expected_output=(
            "invalid list-intervals output: expected id, intervals; "
            "unknown key: 'extra'\n"
        ),
    ),
    InvalidIntervalsCase(
        case_name="ticket_missing_id",
        hook_output="[[tickets]]\n" + _ONE_INTERVAL,
        expected_output=("invalid list-intervals output: expected id, intervals\n"),
    ),
    InvalidIntervalsCase(
        case_name="ticket_empty_id",
        hook_output='[[tickets]]\nid = ""\n' + _ONE_INTERVAL,
        expected_output="invalid list-intervals output: invalid id\n",
    ),
    InvalidIntervalsCase(
        case_name="duplicate_ticket",
        hook_output=_ticket(_ONE_INTERVAL) + _ticket(_ONE_INTERVAL),
        expected_output="invalid list-intervals output: duplicate ticket: '1'\n",
    ),
    InvalidIntervalsCase(
        case_name="empty_intervals",
        hook_output=_ticket("intervals = []\n"),
        expected_output="invalid list-intervals output: expected intervals\n",
    ),
    InvalidIntervalsCase(
        case_name="intervals_not_a_list",
        hook_output=_ticket("intervals = 1\n"),
        expected_output="invalid list-intervals output: expected intervals\n",
    ),
    InvalidIntervalsCase(
        case_name="unknown_lane",
        hook_output=_ticket('lane = "Elsewhere"\n' + _ONE_INTERVAL),
        expected_output="invalid list-intervals output: invalid lane\n",
    ),
    InvalidIntervalsCase(
        case_name="unknown_type",
        hook_output=_ticket('type = "Chore"\n' + _ONE_INTERVAL),
        expected_output="invalid list-intervals output: invalid type\n",
    ),
    InvalidIntervalsCase(
        case_name="interval_not_a_table",
        hook_output=_ticket("intervals = [1]\n"),
        expected_output=(
            "invalid list-intervals output: expected state, substate, entered\n"
        ),
    ),
    InvalidIntervalsCase(
        case_name="interval_unknown_key",
        hook_output=_ticket(_ONE_INTERVAL + "extra = 1\n"),
        expected_output=(
            "invalid list-intervals output: expected state, substate, "
            "entered; unknown key: 'extra'\n"
        ),
    ),
    InvalidIntervalsCase(
        case_name="unknown_state",
        hook_output=_ticket(_ONE_INTERVAL.replace("In Progress", "Doing")),
        expected_output="invalid list-intervals output: invalid state\n",
    ),
    InvalidIntervalsCase(
        case_name="invalid_substate",
        hook_output=_ticket(_ONE_INTERVAL.replace("in_work", "working")),
        expected_output="invalid list-intervals output: invalid substate\n",
    ),
    InvalidIntervalsCase(
        case_name="invalid_entered",
        hook_output=_ticket(
            _ONE_INTERVAL.replace("2026-12-09T09:00:00.000000Z", "yesterday")
        ),
        expected_output="invalid list-intervals output: invalid entered\n",
    ),
    InvalidIntervalsCase(
        case_name="entered_in_future",
        hook_output=_ticket(
            _ONE_INTERVAL.replace(
                "2026-12-09T09:00:00.000000Z", "2026-12-11T09:00:00.000000Z"
            )
        ),
        expected_output="invalid list-intervals output: entered is in the future\n",
    ),
    InvalidIntervalsCase(
        case_name="invalid_exited",
        hook_output=_ticket(_ONE_INTERVAL + 'exited = "later"\n'),
        expected_output="invalid list-intervals output: invalid exited\n",
    ),
    InvalidIntervalsCase(
        case_name="exited_before_entered",
        hook_output=_ticket(_ONE_INTERVAL + 'exited = "2026-12-09T08:00:00.000000Z"\n'),
        expected_output="invalid list-intervals output: invalid exited\n",
    ),
    InvalidIntervalsCase(
        case_name="exited_in_future",
        hook_output=_ticket(_ONE_INTERVAL + 'exited = "2026-12-11T09:00:00.000000Z"\n'),
        expected_output="invalid list-intervals output: exited is in the future\n",
    ),
    InvalidIntervalsCase(
        case_name="open_interval_not_last",
        hook_output=_ticket(_ONE_INTERVAL + _ONE_INTERVAL),
        expected_output=("invalid list-intervals output: open interval is not last\n"),
    ),
    InvalidIntervalsCase(
        case_name="entered_runs_backwards",
        hook_output=_ticket(
            _ONE_INTERVAL.replace(
                "entered =",
                'exited = "2026-12-09T10:00:00.000000Z"\nentered =',
            )
            + _ONE_INTERVAL.replace(
                "2026-12-09T09:00:00.000000Z", "2026-12-09T08:00:00.000000Z"
            )
        ),
        expected_output=("invalid list-intervals output: entered runs backwards\n"),
    ),
    InvalidIntervalsCase(
        case_name="overlapping_intervals",
        hook_output=_ticket(
            _ONE_INTERVAL
            + 'exited = "2026-12-09T11:00:00.000000Z"\n'
            + _ONE_INTERVAL.replace(
                "2026-12-09T09:00:00.000000Z", "2026-12-09T10:00:00.000000Z"
            )
        ),
        expected_output=("invalid list-intervals output: intervals overlap\n"),
    ),
]


@pytest.mark.parametrize("case", INVALID_CASES, ids=lambda case: case.case_name)
def test_metrics_refuses_malformed_intervals(
    runner: CliRunner, case: InvalidIntervalsCase
) -> None:
    # GIVEN
    # WHEN
    result, _calls = _run(runner, VIEW, HookResult(0, case.hook_output, ""))
    # THEN
    assert result.exit_code == 2
    assert result.output == case.expected_output


@pytest.mark.parametrize(
    "case",
    [
        InvalidIntervalsCase(
            case_name="lane_without_swimlanes",
            hook_output=_ticket('lane = "Standard"\n' + _ONE_INTERVAL),
            expected_output="invalid list-intervals output: invalid lane\n",
        ),
        InvalidIntervalsCase(
            case_name="type_without_types",
            hook_output=_ticket('type = "Bug"\n' + _ONE_INTERVAL),
            expected_output="invalid list-intervals output: invalid type\n",
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_metrics_refuses_undeclared_dimensions(
    runner: CliRunner, case: InvalidIntervalsCase
) -> None:
    # GIVEN a board declaring neither lanes nor types
    # WHEN
    result, _calls = _run(runner, THREE_STATE_VIEW, HookResult(0, case.hook_output, ""))
    # THEN
    assert result.exit_code == 2
    assert result.output == case.expected_output


def test_metrics_percentiles_are_nearest_rank(runner: CliRunner) -> None:
    # GIVEN four completed tickets, lead times 1, 2, 3,
    # and 100 hours
    tickets = []
    for number, hours in enumerate((1, 2, 3, 100), start=1):
        tickets.append(
            f'[[tickets]]\nid = "{number}"\n'
            "[[tickets.intervals]]\n"
            'state = "In Progress"\nsubstate = "in_work"\n'
            'entered = "2026-12-01T00:00:00.000000Z"\n'
            f'exited = "2026-12-0{1 + hours // 24}T{hours % 24:02d}'
            ':00:00.000000Z"\n'
            "[[tickets.intervals]]\n"
            'state = "Done"\nsubstate = "wait"\n'
            f'entered = "2026-12-0{1 + hours // 24}T{hours % 24:02d}'
            ':00:00.000000Z"\n'
        )
    # WHEN
    result, _calls = _run(runner, THREE_STATE_VIEW, HookResult(0, "".join(tickets), ""))
    # THEN nearest-rank: p50 is the 2nd of 4, p85 and
    # p95 the 4th; no interpolation
    assert result.exception is None
    document = json.loads(result.output)
    assert document["lead_time"]["percentiles"] == {
        "p50": 7200,
        "p85": 360000,
        "p95": 360000,
    }
    assert "by_type" not in document
    assert "by_lane" not in document


def test_metrics_terminal_first_and_closed_open_ends(
    runner: CliRunner,
) -> None:
    # GIVEN a ticket adopted into the terminal state
    # (never started: throughput, no lead time), a
    # ticket whose last interval closed outside the
    # terminal state (not aging), and a gap between
    # intervals (in no state at that day end)
    intervals = """[[tickets]]
id = "1"
[[tickets.intervals]]
state = "Done"
substate = "wait"
entered = "2026-12-08T09:00:00.000000Z"
[[tickets]]
id = "2"
[[tickets.intervals]]
state = "In Progress"
substate = "in_work"
entered = "2026-12-08T09:00:00.000000Z"
exited = "2026-12-08T10:00:00.000000Z"
[[tickets]]
id = "3"
[[tickets.intervals]]
state = "Backlog"
substate = "wait"
entered = "2026-12-08T09:00:00.000000Z"
exited = "2026-12-08T10:00:00.000000Z"
[[tickets.intervals]]
state = "In Progress"
substate = "wait"
entered = "2026-12-10T09:00:00.000000Z"
"""
    # WHEN
    result, _calls = _run(runner, THREE_STATE_VIEW, HookResult(0, intervals, ""))
    # THEN
    assert result.exception is None
    document = json.loads(result.output)
    assert document["lead_time"] == {"count": 0, "tickets": []}
    assert document["throughput"] == [
        {"date": "2026-12-08", "count": 1},
        {"date": "2026-12-09", "count": 0},
        {"date": "2026-12-10", "count": 0},
    ]
    assert document["cumulative_flow"] == [
        {
            "date": "2026-12-08",
            "counts": {"Backlog": 0, "In Progress": 0, "Done": 1},
        },
        {
            "date": "2026-12-09",
            "counts": {"Backlog": 0, "In Progress": 0, "Done": 1},
        },
        {
            "date": "2026-12-10",
            "counts": {"Backlog": 0, "In Progress": 1, "Done": 1},
        },
    ]
    assert document["aging"] == [
        {
            "id": "3",
            "state": "In Progress",
            "substate": "wait",
            "entered": "2026-12-10T09:00:00.000000Z",
            "age_seconds": 10800,
        }
    ]


class AgingRunCase(NamedTuple):
    case_name: str
    intervals: str
    expected_aging: list[dict[str, Any]]


@pytest.mark.parametrize(
    "case",
    [
        AgingRunCase(
            case_name="gap_breaks_run",
            intervals="""[[tickets]]
id = "1"
[[tickets.intervals]]
state = "In Progress"
substate = "in_work"
entered = "2026-12-08T09:00:00.000000Z"
exited = "2026-12-08T10:00:00.000000Z"
[[tickets.intervals]]
state = "In Progress"
substate = "in_work"
entered = "2026-12-10T09:00:00.000000Z"
""",
            expected_aging=[
                {
                    "id": "1",
                    "state": "In Progress",
                    "substate": "in_work",
                    "entered": "2026-12-10T09:00:00.000000Z",
                    "age_seconds": 10800,
                }
            ],
        ),
        AgingRunCase(
            case_name="touching_substates_continue_run",
            intervals="""[[tickets]]
id = "1"
[[tickets.intervals]]
state = "In Progress"
substate = "wait"
entered = "2026-12-10T09:00:00.000000Z"
exited = "2026-12-10T10:00:00.000000Z"
[[tickets.intervals]]
state = "In Progress"
substate = "in_work"
entered = "2026-12-10T10:00:00.000000Z"
""",
            expected_aging=[
                {
                    "id": "1",
                    "state": "In Progress",
                    "substate": "in_work",
                    "entered": "2026-12-10T09:00:00.000000Z",
                    "age_seconds": 10800,
                }
            ],
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_metrics_aging_uses_current_contiguous_run(
    runner: CliRunner, case: AgingRunCase
) -> None:
    # GIVEN
    # WHEN
    result, _calls = _run(runner, THREE_STATE_VIEW, HookResult(0, case.intervals, ""))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert json.loads(result.output)["aging"] == case.expected_aging


def test_metrics_recompletion_lead_time_and_throughput(
    runner: CliRunner,
) -> None:
    # GIVEN a ticket completes, returns to a working
    # state, and completes again
    intervals = """[[tickets]]
id = "1"
[[tickets.intervals]]
state = "In Progress"
substate = "in_work"
entered = "2026-12-08T09:00:00.000000Z"
exited = "2026-12-08T10:00:00.000000Z"
[[tickets.intervals]]
state = "Done"
substate = "wait"
entered = "2026-12-08T10:00:00.000000Z"
exited = "2026-12-08T11:00:00.000000Z"
[[tickets.intervals]]
state = "In Progress"
substate = "in_work"
entered = "2026-12-08T11:00:00.000000Z"
exited = "2026-12-08T12:00:00.000000Z"
[[tickets.intervals]]
state = "Done"
substate = "wait"
entered = "2026-12-08T12:00:00.000000Z"
"""
    # WHEN
    result, _calls = _run(runner, THREE_STATE_VIEW, HookResult(0, intervals, ""))
    # THEN lead time ends at the first completion, while
    # throughput counts both terminal entries
    assert result.exception is None
    assert result.exit_code == 0
    document = json.loads(result.output)
    assert document["lead_time"] == {
        "count": 1,
        "percentiles": {"p50": 3600, "p85": 3600, "p95": 3600},
        "tickets": [
            {
                "id": "1",
                "started_at": "2026-12-08T09:00:00.000000Z",
                "completed_at": "2026-12-08T10:00:00.000000Z",
                "lead_time_seconds": 3600,
            }
        ],
    }
    assert document["throughput"] == [
        {"date": "2026-12-08", "count": 2},
        {"date": "2026-12-09", "count": 0},
        {"date": "2026-12-10", "count": 0},
    ]


def test_metrics_cumulative_flow_exit_exactly_at_midnight(
    runner: CliRunner,
) -> None:
    # GIVEN an interval exits exactly at midnight as the
    # next state begins
    intervals = """[[tickets]]
id = "1"
[[tickets.intervals]]
state = "Backlog"
substate = "wait"
entered = "2026-12-08T09:00:00.000000Z"
exited = "2026-12-09T00:00:00.000000Z"
[[tickets.intervals]]
state = "In Progress"
substate = "wait"
entered = "2026-12-09T00:00:00.000000Z"
"""
    # WHEN
    result, _calls = _run(runner, THREE_STATE_VIEW, HookResult(0, intervals, ""))
    # THEN the old state counts at the first day end and
    # the new state from the next day
    assert result.exception is None
    assert result.exit_code == 0
    assert json.loads(result.output)["cumulative_flow"] == [
        {
            "date": "2026-12-08",
            "counts": {"Backlog": 1, "In Progress": 0, "Done": 0},
        },
        {
            "date": "2026-12-09",
            "counts": {"Backlog": 0, "In Progress": 1, "Done": 0},
        },
        {
            "date": "2026-12-10",
            "counts": {"Backlog": 0, "In Progress": 1, "Done": 0},
        },
    ]


class FakeGithubStore(backend.GithubStore):
    """In-memory GitHub layer: config text plus issues."""

    def __init__(self, config: str, issues: list[backend.Issue]) -> None:
        self._config = config
        self._issues = {issue.number: issue for issue in issues}

    @override
    def read_config(self) -> str:
        return self._config

    @override
    def get_issue(self, number: str) -> backend.Issue | None:
        return self._issues.get(number)

    @override
    def list_issues(self) -> list[backend.Issue]:
        return [issue for issue in self._issues.values() if issue.state == "open"]

    @override
    def list_closed_issues(self) -> list[backend.Issue]:
        return [issue for issue in self._issues.values() if issue.state == "closed"]

    @override
    def update_issue(self, issue: backend.Issue) -> None:
        self._issues[issue.number] = issue

    @override
    def set_project_status(self, number: str, project_number: int, status: str) -> None:
        raise NotImplementedError


ADAPTER_CONFIG = VIEW


def _issue(
    number: str,
    labels: tuple[str, ...],
    history: tuple[backend.HistoryEntry, ...],
    state: str = "open",
) -> backend.Issue:
    record = backend.Record(key="5", finished=False, token_hash=None, history=history)
    return backend.Issue(
        number=number,
        body=backend.render_body("Body", record),
        labels=labels,
        state=state,
        state_reason="completed" if state == "closed" else None,
    )


def test_adapter_list_intervals_includes_closed_and_skips_no_history() -> None:
    # GIVEN an open ticket, a closed terminal ticket, a
    # ticket with no recorded history, and an unadopted
    # issue
    store = FakeGithubStore(
        ADAPTER_CONFIG,
        [
            _issue(
                "2",
                (
                    "workpull:In Progress",
                    "workpull-lane:Expedite",
                    "workpull-type:Bug",
                ),
                (
                    backend.HistoryEntry(
                        "Backlog", "wait", "2026-12-09T12:00:00.000000Z"
                    ),
                    backend.HistoryEntry(
                        "In Progress", "in_work", "2026-12-09T13:00:00.000000Z"
                    ),
                ),
            ),
            _issue(
                "10",
                ("workpull:Done", "workpull-type:Feature"),
                (
                    backend.HistoryEntry(
                        "In Progress", "in_work", "2026-12-08T09:00:00.000000Z"
                    ),
                    backend.HistoryEntry("Done", "wait", "2026-12-09T10:00:00.000000Z"),
                ),
                state="closed",
            ),
            _issue("3", ("workpull:Backlog",), ()),
            backend.Issue(
                number="4",
                body="Body",
                labels=(),
                state="open",
                state_reason=None,
            ),
        ],
    )
    # WHEN
    actual = backend.list_intervals(store)
    # THEN ticket order is numeric, the closed ticket
    # carries the default lane, and the history-less
    # ticket is absent: its times cannot be backfilled
    assert actual == (
        backend.TicketIntervals(
            ticket="2",
            lane="Expedite",
            work_type="Bug",
            intervals=(
                backend.Interval(
                    "Backlog",
                    "wait",
                    "2026-12-09T12:00:00.000000Z",
                    "2026-12-09T13:00:00.000000Z",
                ),
                backend.Interval(
                    "In Progress",
                    "in_work",
                    "2026-12-09T13:00:00.000000Z",
                    None,
                ),
            ),
        ),
        backend.TicketIntervals(
            ticket="10",
            lane="Standard",
            work_type="Feature",
            intervals=(
                backend.Interval(
                    "In Progress",
                    "in_work",
                    "2026-12-08T09:00:00.000000Z",
                    "2026-12-09T10:00:00.000000Z",
                ),
                backend.Interval("Done", "wait", "2026-12-09T10:00:00.000000Z", None),
            ),
        ),
    )


def test_adapter_run_list_intervals_renders_toml(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # GIVEN
    store = FakeGithubStore(
        ADAPTER_CONFIG,
        [
            _issue(
                "2",
                ("workpull:In Progress", "workpull-type:Bug"),
                (
                    backend.HistoryEntry(
                        "In Progress", "in_work", "2026-12-09T13:00:00.000000Z"
                    ),
                ),
            )
        ],
    )

    def _store_from_env(env: Mapping[str, str]) -> FakeGithubStore:
        return store

    monkeypatch.setattr(backend, "store_from_env", _store_from_env)
    # WHEN
    exit_code, output = backend.run_list_intervals({})
    # THEN
    assert exit_code == 0
    assert output == (
        '[[tickets]]\nid = "2"\nlane = "Standard"\ntype = "Bug"\n'
        "[[tickets.intervals]]\n"
        'state = "In Progress"\nsubstate = "in_work"\n'
        'entered = "2026-12-09T13:00:00.000000Z"\n'
    )


def test_adapter_run_list_intervals_empty_and_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # GIVEN no adopted ticket with history
    store = FakeGithubStore(ADAPTER_CONFIG, [])

    def _store_from_env(env: Mapping[str, str]) -> FakeGithubStore:
        return store

    monkeypatch.setattr(backend, "store_from_env", _store_from_env)
    # WHEN
    # THEN
    assert backend.run_list_intervals({}) == (0, "tickets = []\n")

    # GIVEN no store configured
    def _no_store(env: Mapping[str, str]) -> FakeGithubStore:
        raise backend.AdapterFailure("no store")

    monkeypatch.setattr(backend, "store_from_env", _no_store)
    # WHEN
    # THEN the established silent failure shape
    assert backend.run_list_intervals({}) == (1, "")


def test_adapter_list_intervals_no_lanes_no_types() -> None:
    # GIVEN a board declaring neither dimension
    store = FakeGithubStore(
        THREE_STATE_VIEW,
        [
            _issue(
                "1",
                ("workpull:Backlog",),
                (
                    backend.HistoryEntry(
                        "Backlog", "wait", "2026-12-09T12:00:00.000000Z"
                    ),
                ),
            )
        ],
    )
    # WHEN
    actual = backend.list_intervals(store)
    # THEN
    assert actual[0].lane is None
    assert actual[0].work_type is None


def test_metrics_declared_group_without_tickets_is_absent(
    runner: CliRunner,
) -> None:
    # GIVEN types and lanes declared beyond the ones
    # tickets carry
    view = (
        VIEW.replace(
            'types = ["Feature", "Bug"]', 'types = ["Feature", "Bug", "Chore"]'
        )
        .replace(
            'swimlanes = ["Standard", "Expedite"]',
            'swimlanes = ["Standard", "Expedite", "Intangible"]',
        )
        .replace("Expedite = 1", "Expedite = 1\nIntangible = 0")
    )
    # WHEN
    result, _calls = _run(runner, view, HookResult(0, INTERVALS, ""))
    # THEN only carried groups appear, in declaration
    # order
    assert result.exception is None
    document = json.loads(result.output)
    assert [group["type"] for group in document["by_type"]] == [
        "Feature",
        "Bug",
    ]
    assert [group["lane"] for group in document["by_lane"]] == [
        "Standard",
        "Expedite",
    ]


def test_adapter_run_list_intervals_renders_exited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # GIVEN a closed interval followed by the open one
    store = FakeGithubStore(
        ADAPTER_CONFIG,
        [
            _issue(
                "2",
                ("workpull:Done",),
                (
                    backend.HistoryEntry(
                        "In Progress", "in_work", "2026-12-09T13:00:00.000000Z"
                    ),
                    backend.HistoryEntry("Done", "wait", "2026-12-10T09:00:00.000000Z"),
                ),
                state="closed",
            )
        ],
    )

    def _store_from_env(env: Mapping[str, str]) -> FakeGithubStore:
        return store

    monkeypatch.setattr(backend, "store_from_env", _store_from_env)
    # WHEN
    exit_code, output = backend.run_list_intervals({})
    # THEN
    assert exit_code == 0
    assert 'exited = "2026-12-10T09:00:00.000000Z"\n' in output
