"""Tests for the expedite class of service (design 025), through Click's runner."""

import contextlib
import itertools
import json
import os
import tomllib
from typing import NamedTuple, TypedDict

import pytest
from click.testing import CliRunner, Result
from collections.abc import Callable

from workpull.cli import HookResult, cli

RunDescribe = Callable[[dict[str, str], HookResult], Result]


_claim_file_counter = itertools.count(1)


def next_claim_file() -> str:
    return f"claim-{next(_claim_file_counter)}.toml"


class DescribeOutcome(TypedDict, total=False):
    exit_code: int
    output: str


EXPEDITE_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature", "Expedite"]
default_lane = "Feature"
expedite_lane = "Expedite"

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf

[lane_limits]
Bug = 1
Feature = 2
Expedite = 1
"""

EXPEDITE_VIEW_NORMALIZED = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature", "Expedite"]
default_lane = "Feature"
expedite_lane = "Expedite"

[wip_limits]
"Backlog" = inf
"In Progress" = 3
"Done" = inf

[lane_limits]
"Bug" = 1
"Feature" = 2
"Expedite" = 1"""

LANE_FREE_VIEW = """states = ["Backlog", "Done"]

[wip_limits]
Backlog = inf
Done = inf
"""


@pytest.fixture
def run_describe(runner: CliRunner) -> RunDescribe:
    def _run(env: dict[str, str], hook_result: HookResult) -> Result:
        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
            if hook != env.get("DESCRIBE_HOOK"):
                return HookResult(1, "", "")
            if hook_env != {}:
                return HookResult(1, "", "")
            return hook_result

        return runner.invoke(
            cli,
            ["describe"],
            env=env,
            obj={"run_hook": _fake_run_hook},
        )

    return _run


def describe_env() -> dict[str, str]:
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-describe"
    return env


def test_describe_with_expedite_lane_happy_path(run_describe: RunDescribe) -> None:
    # The lane sum holds only with the expedite lane
    # excluded: Bug 1 + Feature 2 = In Progress 3, and
    # Expedite 1 stands outside the equality.
    # GIVEN
    expected: DescribeOutcome = {
        "exit_code": 0,
        "output": EXPEDITE_VIEW_NORMALIZED,
    }
    # WHEN
    result = run_describe(describe_env(), HookResult(0, EXPEDITE_VIEW, ""))
    # THEN
    assert result.exception is None
    actual: DescribeOutcome = {
        "exit_code": result.exit_code,
        "output": result.output.strip(),
    }
    assert expected == actual
    parsed = tomllib.loads(result.output)
    assert parsed["expedite_lane"] == "Expedite"
    assert parsed["lane_limits"] == {"Bug": 1, "Feature": 2, "Expedite": 1}


def test_describe_expedite_lane_without_default_lane(
    run_describe: RunDescribe,
) -> None:
    # GIVEN
    body = EXPEDITE_VIEW.replace('default_lane = "Feature"\n', "")
    # WHEN
    result = run_describe(describe_env(), HookResult(0, body, ""))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    parsed = tomllib.loads(result.output)
    assert parsed["expedite_lane"] == "Expedite"
    assert "default_lane" not in parsed


def test_describe_expedite_lane_no_working_states(
    run_describe: RunDescribe,
) -> None:
    # GIVEN
    body = """states = ["Backlog", "Done"]
swimlanes = ["Bug", "Expedite"]
expedite_lane = "Expedite"

[wip_limits]
Backlog = inf
Done = inf

[lane_limits]
Bug = 5
Expedite = 1
"""
    # WHEN
    result = run_describe(describe_env(), HookResult(0, body, ""))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    parsed = tomllib.loads(result.output)
    assert parsed["expedite_lane"] == "Expedite"


class ExpediteDescribeInvalidCase(NamedTuple):
    case_name: str
    body: str
    expected_output: str


def _expedite_describe_invalid_case_id(case: ExpediteDescribeInvalidCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        ExpediteDescribeInvalidCase(
            case_name="expedite_lane_without_swimlanes",
            body=LANE_FREE_VIEW.replace(
                'states = ["Backlog", "Done"]',
                'states = ["Backlog", "Done"]\nexpedite_lane = "Expedite"',
            ),
            expected_output=(
                "invalid describe output: expedite_lane requires swimlanes\n"
            ),
        ),
        ExpediteDescribeInvalidCase(
            case_name="expedite_lane_not_a_string",
            body=EXPEDITE_VIEW.replace(
                'expedite_lane = "Expedite"',
                "expedite_lane = 1",
            ),
            expected_output="invalid describe output: invalid expedite_lane: 1\n",
        ),
        ExpediteDescribeInvalidCase(
            case_name="expedite_lane_unhashable",
            body=EXPEDITE_VIEW.replace(
                'expedite_lane = "Expedite"',
                "expedite_lane = {a = 1}",
            ),
            expected_output=(
                "invalid describe output: invalid expedite_lane: {'a': 1}\n"
            ),
        ),
        ExpediteDescribeInvalidCase(
            case_name="expedite_lane_not_declared",
            body=EXPEDITE_VIEW.replace(
                'expedite_lane = "Expedite"',
                'expedite_lane = "Other"',
            ),
            expected_output=(
                "invalid describe output: expedite_lane is not in "
                "swimlanes: 'Other'\n"
            ),
        ),
        ExpediteDescribeInvalidCase(
            case_name="expedite_lane_is_default_lane",
            body=EXPEDITE_VIEW.replace(
                'expedite_lane = "Expedite"',
                'expedite_lane = "Feature"',
            ),
            expected_output=(
                "invalid describe output: expedite_lane must not be "
                "the default lane\n"
            ),
        ),
        ExpediteDescribeInvalidCase(
            case_name="expedite_lane_limit_zero",
            body=EXPEDITE_VIEW.replace("Expedite = 1", "Expedite = 0"),
            expected_output=(
                "invalid describe output: expedite lane limit must "
                "be 1: 'Expedite'\n"
            ),
        ),
        ExpediteDescribeInvalidCase(
            case_name="expedite_lane_limit_two",
            body=EXPEDITE_VIEW.replace("Expedite = 1", "Expedite = 2"),
            expected_output=(
                "invalid describe output: expedite lane limit must "
                "be 1: 'Expedite'\n"
            ),
        ),
        ExpediteDescribeInvalidCase(
            case_name="expedite_lane_limit_inf",
            body=EXPEDITE_VIEW.replace("Expedite = 1", "Expedite = inf"),
            expected_output=(
                "invalid describe output: wip_limit must be finite when "
                "swimlanes are declared: 'Expedite'\n"
            ),
        ),
        ExpediteDescribeInvalidCase(
            case_name="expedite_lane_limit_two_no_working_states",
            body="""states = ["Backlog", "Done"]
swimlanes = ["Bug", "Expedite"]
expedite_lane = "Expedite"

[wip_limits]
Backlog = inf
Done = inf

[lane_limits]
Bug = 5
Expedite = 2
""",
            expected_output=(
                "invalid describe output: expedite lane limit must "
                "be 1: 'Expedite'\n"
            ),
        ),
        ExpediteDescribeInvalidCase(
            case_name="expedite_sum_mismatch",
            body=EXPEDITE_VIEW.replace("Bug = 1", "Bug = 2"),
            expected_output=(
                "invalid describe output: sum of lane limits excluding "
                "the expedite lane (4) must equal sum of "
                "working-state limits (3)\n"
            ),
        ),
    ],
    ids=_expedite_describe_invalid_case_id,
)
def test_describe_invalid_expedite_output(
    run_describe: RunDescribe, case: ExpediteDescribeInvalidCase
) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "output": case.expected_output}
    # WHEN
    result = run_describe(describe_env(), HookResult(0, case.body, ""))
    # THEN
    actual: DescribeOutcome = {"exit_code": result.exit_code, "output": result.output}
    assert expected == actual


EXPEDITE_CHAIN_VIEW = """states = ["Backlog", "In Progress", "Review", "Done"]
swimlanes = ["Bug", "Feature", "Expedite"]
default_lane = "Feature"
expedite_lane = "Expedite"

[wip_limits]
Backlog = inf
"In Progress" = 2
Review = 2
Done = inf

[lane_limits]
Bug = 1
Feature = 3
Expedite = 1
"""

EXPEDITE_FINITE_DONE_VIEW = EXPEDITE_VIEW.replace("Done = inf", "Done = 1")


def expedite_count(count: int, bug: int, feature: int, expedite: int) -> str:
    return (
        f"count = {count}\n"
        f'lanes = {{"Bug" = {bug}, "Feature" = {feature}, '
        f'"Expedite" = {expedite}}}\n'
    )


RunCount = Callable[[str, dict[str, str], HookResult, HookResult], Result]


@pytest.fixture
def run_count(runner: CliRunner) -> RunCount:
    def _run(
        state: str,
        env: dict[str, str],
        describe_result: HookResult,
        count_result: HookResult,
    ) -> Result:
        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
            if hook == env.get("DESCRIBE_HOOK"):
                if hook_env != {}:
                    return HookResult(1, "", "")
                return describe_result
            if hook == env.get("COUNT_HOOK"):
                if hook_env != {"WORKPULL_STATE": state}:
                    return HookResult(1, "", "")
                return count_result
            return HookResult(1, "", "")

        return runner.invoke(
            cli,
            ["count", state],
            env=env,
            obj={"run_hook": _fake_run_hook},
        )

    return _run


def count_env() -> dict[str, str]:
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-describe"
    env["COUNT_HOOK"] = "fake-count"
    return env


def test_count_expedite_board_passes_breakdown_through(
    run_count: RunCount,
) -> None:
    # The count excludes the expedite ticket; the
    # breakdown still shows it in the Expedite slice.
    # GIVEN
    body = expedite_count(2, 1, 1, 1)
    # WHEN
    result = run_count(
        "In Progress",
        count_env(),
        HookResult(0, EXPEDITE_VIEW, ""),
        HookResult(0, body, ""),
    )
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert result.stdout.strip() == body.strip()


class ExpeditePullRun(NamedTuple):
    result: Result
    moved: tuple[str, ...]
    called_hooks: tuple[str, ...]


RunExpeditePull = Callable[
    [
        dict[str, str],
        HookResult,
        dict[str, HookResult],
        dict[str, HookResult],
        dict[str, HookResult],
    ],
    ExpeditePullRun,
]


def expedite_pull_env() -> dict[str, str]:
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-describe"
    env["COUNT_HOOK"] = "fake-count"
    env["LIST_DONE_HOOK"] = "fake-list-done"
    env["SYSTEM_MOVE_HOOK"] = "fake-system-move"
    env["GET_LANE_HOOK"] = "fake-get-lane"
    env["GET_STATE_HOOK"] = "fake-get-state"
    return env


@pytest.fixture
def run_expedite_pull(runner: CliRunner) -> RunExpeditePull:
    def _run(
        env: dict[str, str],
        describe_result: HookResult,
        count_by_state: dict[str, HookResult],
        done_by_state: dict[str, HookResult],
        lane_by_ticket: dict[str, HookResult],
    ) -> ExpeditePullRun:
        moved: list[str] = []
        called_hooks: list[str] = []
        done_lists: dict[str, list[str]] = {
            state: list(tomllib.loads(result.stdout)["tickets"])
            for state, result in done_by_state.items()
        }
        # The fake backend's routing is the linear chain in
        # describe order: candidates for a state are the
        # done tickets in the state before it.
        states = list(tomllib.loads(describe_result.stdout)["states"])

        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
            # Core stamps mutating hooks with
            # WORKPULL_TIMESTAMP (design 029); the
            # exact stamp is pinned in test_times.py.
            hook_env.pop("WORKPULL_TIMESTAMP", None)
            called_hooks.append(hook)
            if hook == env.get("DESCRIBE_HOOK"):
                if hook_env != {}:
                    return HookResult(1, "", "")
                return describe_result
            if hook == env.get("COUNT_HOOK"):
                if set(hook_env) != {"WORKPULL_STATE"}:
                    return HookResult(1, "", "")
                return count_by_state.get(
                    hook_env["WORKPULL_STATE"], HookResult(1, "", "")
                )
            if hook == env.get("LIST_DONE_HOOK"):
                if set(hook_env) != {"WORKPULL_STATE"}:
                    return HookResult(1, "", "")
                target = hook_env["WORKPULL_STATE"]
                index = states.index(target) if target in states else 0
                tickets = done_lists.get(states[index - 1], []) if index > 0 else []
                names = ", ".join(f'"{ticket}"' for ticket in tickets)
                return HookResult(0, f"tickets = [{names}]\n", "")
            if hook == env.get("GET_STATE_HOOK"):
                if set(hook_env) != {"WORKPULL_TICKET"}:
                    return HookResult(1, "", "")
                for state, tickets in done_lists.items():
                    if hook_env["WORKPULL_TICKET"] in tickets:
                        return HookResult(0, state + "\n", "")
                return HookResult(1, "", "")
            if hook == env.get("GET_LANE_HOOK"):
                if set(hook_env) != {"WORKPULL_TICKET"}:
                    return HookResult(1, "", "")
                return lane_by_ticket.get(
                    hook_env["WORKPULL_TICKET"], HookResult(1, "", "")
                )
            if hook == env.get("SYSTEM_MOVE_HOOK"):
                if set(hook_env) != {"WORKPULL_TICKET", "WORKPULL_TO_STATE"}:
                    return HookResult(1, "", "")
                ticket = hook_env["WORKPULL_TICKET"]
                for done_list in done_lists.values():
                    if ticket in done_list:
                        done_list.remove(ticket)
                moved.append(ticket)
                return HookResult(0, ticket + "\n", "")
            return HookResult(1, "", "")

        result = runner.invoke(cli, ["pull"], env=env, obj={"run_hook": _fake_run_hook})
        return ExpeditePullRun(
            result=result, moved=tuple(moved), called_hooks=tuple(called_hooks)
        )

    return _run


def test_pull_expedite_into_full_state(run_expedite_pull: RunExpeditePull) -> None:
    # In Progress is at its limit of 3; the expedite
    # ticket is exempt from the state limit and moves.
    # GIVEN
    counts = {
        "Done": HookResult(0, expedite_count(0, 0, 0, 0), ""),
        "In Progress": HookResult(0, expedite_count(3, 1, 2, 0), ""),
        "Backlog": HookResult(0, expedite_count(1, 0, 0, 0), ""),
    }
    done = {
        "Done": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(0, "tickets = []\n", ""),
        "Backlog": HookResult(0, 'tickets = ["ticket-expedite"]\n', ""),
    }
    # WHEN
    run = run_expedite_pull(
        expedite_pull_env(),
        HookResult(0, EXPEDITE_VIEW, ""),
        counts,
        done,
        {"ticket-expedite": HookResult(0, "Expedite\n", "")},
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-expedite\n"
    assert run.moved == ("ticket-expedite",)


def test_pull_ordinary_blocked_at_full_state_expedite_behind_moves(
    run_expedite_pull: RunExpeditePull,
) -> None:
    # The state gate is per candidate: the ordinary
    # ticket ahead in the list is blocked by the full
    # state, the expedite ticket behind it moves.
    # GIVEN
    counts = {
        "Done": HookResult(0, expedite_count(0, 0, 0, 0), ""),
        "In Progress": HookResult(0, expedite_count(3, 1, 2, 0), ""),
        "Backlog": HookResult(0, expedite_count(2, 0, 0, 0), ""),
    }
    done = {
        "Done": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(0, "tickets = []\n", ""),
        "Backlog": HookResult(0, 'tickets = ["ticket-bug", "ticket-expedite"]\n', ""),
    }
    # WHEN
    run = run_expedite_pull(
        expedite_pull_env(),
        HookResult(0, EXPEDITE_VIEW, ""),
        counts,
        done,
        {
            "ticket-bug": HookResult(0, "Bug\n", ""),
            "ticket-expedite": HookResult(0, "Expedite\n", ""),
        },
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-expedite\n"
    assert run.moved == ("ticket-expedite",)


def test_pull_expedite_blocked_when_expedite_lane_full(
    run_expedite_pull: RunExpeditePull,
) -> None:
    # Another expedite ticket is already in a working
    # state, so the expedite lane total is at its
    # limit of 1 and this expedite ticket cannot enter.
    # GIVEN
    counts = {
        "Done": HookResult(0, expedite_count(0, 0, 0, 0), ""),
        "In Progress": HookResult(0, expedite_count(1, 0, 1, 1), ""),
        "Backlog": HookResult(0, expedite_count(1, 0, 0, 0), ""),
    }
    done = {
        "Done": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(0, "tickets = []\n", ""),
        "Backlog": HookResult(0, 'tickets = ["ticket-expedite"]\n', ""),
    }
    # WHEN
    run = run_expedite_pull(
        expedite_pull_env(),
        HookResult(0, EXPEDITE_VIEW, ""),
        counts,
        done,
        {"ticket-expedite": HookResult(0, "Expedite\n", "")},
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == ""
    assert run.moved == ()


def test_pull_expedite_from_working_state_at_lane_limit(
    run_expedite_pull: RunExpeditePull,
) -> None:
    # The expedite ticket is done in In Progress and
    # Review is at its limit. The move is exempt from
    # the state limit, and the lane total does not
    # change within the working states, so it moves
    # even though the expedite total is already 1.
    # GIVEN
    counts = {
        "Done": HookResult(0, expedite_count(0, 0, 0, 0), ""),
        "Review": HookResult(0, expedite_count(2, 1, 1, 0), ""),
        "In Progress": HookResult(0, expedite_count(1, 0, 1, 1), ""),
        "Backlog": HookResult(0, expedite_count(0, 0, 0, 0), ""),
    }
    done = {
        "Done": HookResult(0, "tickets = []\n", ""),
        "Review": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(0, 'tickets = ["ticket-expedite"]\n', ""),
        "Backlog": HookResult(0, "tickets = []\n", ""),
    }
    # WHEN
    run = run_expedite_pull(
        expedite_pull_env(),
        HookResult(0, EXPEDITE_CHAIN_VIEW, ""),
        counts,
        done,
        {"ticket-expedite": HookResult(0, "Expedite\n", "")},
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-expedite\n"
    assert run.moved == ("ticket-expedite",)


def test_pull_expedite_into_terminal_state_at_limit(
    run_expedite_pull: RunExpeditePull,
) -> None:
    # Done has a finite limit of 1 and is full. The
    # ordinary ticket cannot enter; the expedite
    # ticket is exempt and moves. Core fetches lanes
    # here only because the state gate blocks.
    # GIVEN
    counts = {
        "Done": HookResult(0, expedite_count(1, 0, 1, 0), ""),
        "In Progress": HookResult(0, expedite_count(2, 1, 1, 0), ""),
        "Backlog": HookResult(0, expedite_count(0, 0, 0, 0), ""),
    }
    done = {
        "Done": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(
            0, 'tickets = ["ticket-bug", "ticket-expedite"]\n', ""
        ),
        "Backlog": HookResult(0, "tickets = []\n", ""),
    }
    # WHEN
    run = run_expedite_pull(
        expedite_pull_env(),
        HookResult(0, EXPEDITE_FINITE_DONE_VIEW, ""),
        counts,
        done,
        {
            "ticket-bug": HookResult(0, "Bug\n", ""),
            "ticket-expedite": HookResult(0, "Expedite\n", ""),
        },
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-expedite\n"
    assert run.moved == ("ticket-expedite",)
    assert run.called_hooks.count("fake-get-lane") == 3


def test_pull_ordinary_into_terminal_state_blocked_at_limit(
    run_expedite_pull: RunExpeditePull,
) -> None:
    # GIVEN
    counts = {
        "Done": HookResult(0, expedite_count(1, 0, 1, 0), ""),
        "In Progress": HookResult(0, expedite_count(1, 1, 0, 0), ""),
        "Backlog": HookResult(0, expedite_count(0, 0, 0, 0), ""),
    }
    done = {
        "Done": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(0, 'tickets = ["ticket-bug"]\n', ""),
        "Backlog": HookResult(0, "tickets = []\n", ""),
    }
    # WHEN
    run = run_expedite_pull(
        expedite_pull_env(),
        HookResult(0, EXPEDITE_FINITE_DONE_VIEW, ""),
        counts,
        done,
        {"ticket-bug": HookResult(0, "Bug\n", "")},
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == ""
    assert run.moved == ()


class ExpediteFinishRun(NamedTuple):
    result: Result
    called_hooks: tuple[str, ...]


RunExpediteFinish = Callable[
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
        HookResult,
    ],
    ExpediteFinishRun,
]


def expedite_finish_env() -> dict[str, str]:
    env = dict(os.environ)
    env["GET_STATE_HOOK"] = "fake-get-state"
    env["DESCRIBE_HOOK"] = "fake-describe"
    env["COUNT_HOOK"] = "fake-count"
    env["GET_LANE_HOOK"] = "fake-get-lane"
    env["FINISH_HOOK"] = "fake-finish"
    env["SYSTEM_MOVE_HOOK"] = "fake-system-move"
    env["LIST_DONE_HOOK"] = "fake-list-done"
    return env


@pytest.fixture
def run_expedite_finish(runner: CliRunner) -> RunExpediteFinish:
    def _run(
        ticket: str,
        next_state: str,
        token: str,
        env: dict[str, str],
        get_state_result: HookResult,
        describe_result: HookResult,
        count_result: HookResult,
        get_lane_result: HookResult,
        finish_result: HookResult,
        system_move_result: HookResult,
    ) -> ExpediteFinishRun:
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
            if hook == env.get("FINISH_HOOK"):
                if hook_env != {
                    "WORKPULL_TICKET": ticket,
                    "WORKPULL_TOKEN": token,
                }:
                    return HookResult(1, "", "")
                return finish_result
            if hook == env.get("LIST_DONE_HOOK"):
                if set(hook_env) != {"WORKPULL_STATE"}:
                    return HookResult(1, "", "")
                # The finished ticket is the one candidate,
                # offered for its next state until it moves.
                finished_id = finish_result.stdout.strip()
                if (
                    hook_env["WORKPULL_STATE"] == next_state
                    and finished_id not in moved_tickets
                ):
                    return HookResult(0, f'tickets = ["{finished_id}"]\n', "")
                return HookResult(0, "tickets = []\n", "")
            if hook == env.get("SYSTEM_MOVE_HOOK"):
                if hook_env != {
                    "WORKPULL_TICKET": finish_result.stdout.strip(),
                    "WORKPULL_TO_STATE": next_state,
                }:
                    return HookResult(1, "", "")
                if system_move_result.returncode == 0:
                    moved_tickets.add(finish_result.stdout.strip())
                return system_move_result
            return HookResult(1, "", "")

        result = runner.invoke(
            cli,
            ["finish", ticket, "-"],
            env=env,
            obj={"run_hook": _fake_run_hook},
            input=token + "\n",
        )
        return ExpediteFinishRun(result=result, called_hooks=tuple(called_hooks))

    return _run


def test_finish_expedite_pulls_into_full_next_state(
    run_expedite_finish: RunExpediteFinish,
) -> None:
    # In Progress is at its limit of 3; the expedite
    # ticket's immediate pull is exempt from it.
    # WHEN
    run = run_expedite_finish(
        "ticket-1",
        "In Progress",
        "token-1",
        expedite_finish_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, EXPEDITE_VIEW, ""),
        HookResult(0, expedite_count(3, 1, 2, 0), ""),
        HookResult(0, "Expedite\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-system-move") == 1


def test_finish_ordinary_stays_done_at_full_next_state(
    run_expedite_finish: RunExpediteFinish,
) -> None:
    # WHEN
    run = run_expedite_finish(
        "ticket-1",
        "In Progress",
        "token-1",
        expedite_finish_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, EXPEDITE_VIEW, ""),
        HookResult(0, expedite_count(3, 1, 2, 0), ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert "fake-system-move" not in run.called_hooks


def test_finish_expedite_blocked_when_expedite_lane_full(
    run_expedite_finish: RunExpediteFinish,
) -> None:
    # WHEN
    run = run_expedite_finish(
        "ticket-1",
        "In Progress",
        "token-1",
        expedite_finish_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, EXPEDITE_VIEW, ""),
        HookResult(0, expedite_count(1, 0, 1, 1), ""),
        HookResult(0, "Expedite\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert "fake-system-move" not in run.called_hooks


def test_finish_ordinary_into_terminal_state_at_limit_stays_done(
    run_expedite_finish: RunExpediteFinish,
) -> None:
    # Done has a finite limit of 1 and is full; an
    # ordinary ticket's immediate pull is blocked.
    # WHEN
    run = run_expedite_finish(
        "ticket-1",
        "Done",
        "token-1",
        expedite_finish_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, EXPEDITE_FINITE_DONE_VIEW, ""),
        HookResult(0, expedite_count(1, 0, 1, 0), ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-get-lane") == 1
    assert "fake-system-move" not in run.called_hooks


def test_finish_expedite_into_terminal_state_at_limit(
    run_expedite_finish: RunExpediteFinish,
) -> None:
    # Done has a finite limit of 1 and is full; the
    # expedite ticket's immediate pull is exempt.
    # WHEN
    run = run_expedite_finish(
        "ticket-1",
        "Done",
        "token-1",
        expedite_finish_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, EXPEDITE_FINITE_DONE_VIEW, ""),
        HookResult(0, expedite_count(1, 0, 1, 0), ""),
        HookResult(0, "Expedite\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-system-move") == 1


def test_finish_into_terminal_state_with_room_fetches_no_lane(
    run_expedite_finish: RunExpediteFinish,
) -> None:
    # Done has a finite limit of 1 and room under it;
    # the immediate pull moves the ticket without
    # fetching its lane, as in design 023. The lane
    # fetch exists only to test the exemption when
    # the state gate would otherwise block.
    # WHEN
    run = run_expedite_finish(
        "ticket-1",
        "Done",
        "token-1",
        expedite_finish_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, EXPEDITE_FINITE_DONE_VIEW, ""),
        HookResult(0, expedite_count(0, 0, 0, 0), ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-get-lane") == 0
    assert run.called_hooks.count("fake-system-move") == 1


class ExpediteAdoptRun(NamedTuple):
    result: Result
    called_hooks: tuple[str, ...]
    adopt_env: dict[str, str]


RunExpediteAdopt = Callable[
    [str, str, dict[str, str], HookResult, HookResult, HookResult, HookResult],
    ExpediteAdoptRun,
]


def expedite_adopt_env() -> dict[str, str]:
    env = dict(os.environ)
    env["GET_STATE_HOOK"] = "fake-get-state"
    env["DESCRIBE_HOOK"] = "fake-describe"
    env["COUNT_HOOK"] = "fake-count"
    env["GET_LANE_HOOK"] = "fake-get-lane"
    env["ADOPT_HOOK"] = "fake-adopt"
    env["PRIORITIZE_HOOK"] = "fake-prioritize"
    return env


@pytest.fixture
def run_expedite_adopt(runner: CliRunner) -> RunExpediteAdopt:
    def _run(
        ticket: str,
        lane: str,
        env: dict[str, str],
        get_state_result: HookResult,
        describe_result: HookResult,
        count_result: HookResult,
        adopt_result: HookResult,
    ) -> ExpediteAdoptRun:
        called_hooks: list[str] = []
        captured_env: dict[str, str] = {}

        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
            # Core stamps mutating hooks with
            # WORKPULL_TIMESTAMP (design 029); the
            # exact stamp is pinned in test_times.py.
            hook_env.pop("WORKPULL_TIMESTAMP", None)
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
            if hook == env.get("ADOPT_HOOK"):
                captured_env.update(hook_env)
                if hook_env.get("WORKPULL_TICKET") != ticket:
                    return HookResult(1, "", "")
                return adopt_result
            if hook == env.get("PRIORITIZE_HOOK"):
                if hook_env != {
                    "WORKPULL_TICKET": ticket,
                    "WORKPULL_AFTER": "WORKPULL_BOTTOM",
                }:
                    return HookResult(1, "", "")
                return HookResult(0, f"{ticket}\n", "")
            return HookResult(1, "", "")

        result = runner.invoke(
            cli,
            ["adopt", ticket, lane],
            env=env,
            obj={"run_hook": _fake_run_hook},
        )
        return ExpediteAdoptRun(
            result=result,
            called_hooks=tuple(called_hooks),
            adopt_env=dict(captured_env),
        )

    return _run


def test_adopt_expedite_into_full_working_state(
    run_expedite_adopt: RunExpediteAdopt,
) -> None:
    # In Progress is at its limit of 3; adopting into
    # the expedite lane is exempt from the state limit.
    # WHEN
    run = run_expedite_adopt(
        "ticket-1",
        "Expedite",
        expedite_adopt_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, EXPEDITE_VIEW, ""),
        HookResult(0, expedite_count(3, 1, 2, 0), ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks == (
        "fake-describe",
        "fake-get-state",
        "fake-count",
        "fake-adopt",
        "fake-prioritize",
    )
    assert run.adopt_env == {
        "WORKPULL_TICKET": "ticket-1",
        "WORKPULL_LANE": "Expedite",
        "WORKPULL_TO_STATE": "In Progress",
    }


def test_adopt_expedite_blocked_when_expedite_lane_full(
    run_expedite_adopt: RunExpediteAdopt,
) -> None:
    # WHEN
    run = run_expedite_adopt(
        "ticket-1",
        "Expedite",
        expedite_adopt_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, EXPEDITE_VIEW, ""),
        HookResult(0, expedite_count(1, 0, 1, 1), ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == "adopt refused: lane 'Expedite' is at its limit\n"
    assert "fake-adopt" not in run.called_hooks
    assert run.adopt_env == {}


def test_adopt_ordinary_into_full_working_state_refused(
    run_expedite_adopt: RunExpediteAdopt,
) -> None:
    # WHEN
    run = run_expedite_adopt(
        "ticket-1",
        "Bug",
        expedite_adopt_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, EXPEDITE_VIEW, ""),
        HookResult(0, expedite_count(3, 0, 3, 0), ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == "adopt refused: 'In Progress' is at its limit\n"
    assert "fake-adopt" not in run.called_hooks
    assert run.adopt_env == {}


EXPEDITE_COMPONENT_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Standard", "Expedite", "Unsorted"]
default_lane = "Unsorted"
expedite_lane = "Expedite"

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf

[lane_limits]
Bug = 1
Standard = 2
Expedite = 1
Unsorted = 0
"""


class ExpediteTicket(NamedTuple):
    ticket_id: str
    state: str
    priority: str
    token: str | None
    finished: bool
    lane: str


class ExpediteBackendState(NamedTuple):
    tickets: tuple[ExpediteTicket, ...]
    unadopted: tuple[str, ...]


class ExpediteHooks(NamedTuple):
    describe: str
    count: str
    get_state: str
    get_lane: str
    claim_ticket: str
    finish: str
    continue_ticket: str
    stop: str
    system_move: str
    list_done: str
    discard: str
    adopt: str
    prioritize: str


_EXPEDITE_BACKEND_SCRIPT = r"""import json
import os
import sys
import tomllib
from pathlib import Path

STATE_PATH = Path("expedite_backend_state.json")
DESCRIBE_VIEW = __DESCRIBE_VIEW__


def load_state():
    return json.loads(STATE_PATH.read_text())


def save_state(state):
    STATE_PATH.write_text(json.dumps(state))


def find_ticket(state, ticket_id):
    for ticket in state["tickets"]:
        if ticket["ticket"] == ticket_id:
            return ticket
    return None


def priority_key(number):
    digits = str(number)
    return chr(ord("a") + len(digits) - 1) + digits


def check_env(expected):
    if {key for key in os.environ if key.startswith("WORKPULL_")} != expected:
        sys.exit(1)


def expedite_rank(ticket):
    view = tomllib.loads(DESCRIBE_VIEW)
    return 0 if ticket["lane"] == view.get("expedite_lane") else 1


def next_state(ticket):
    # The backend's routing is the linear chain in
    # describe order.
    states = tomllib.loads(DESCRIBE_VIEW)["states"]
    if ticket["state"] not in states:
        return None
    index = states.index(ticket["state"])
    if index + 1 >= len(states):
        return None
    return states[index + 1]


def main():
    hook = sys.argv[1]
    state = load_state()
    view = tomllib.loads(DESCRIBE_VIEW)
    if hook == "describe":
        check_env(set())
        sys.stdout.write(DESCRIBE_VIEW)
    elif hook == "count":
        check_env({"WORKPULL_STATE"})
        state_name = os.environ["WORKPULL_STATE"]
        in_state = [
            ticket for ticket in state["tickets"] if ticket["state"] == state_name
        ]
        count = sum(
            1 for ticket in in_state if ticket["lane"] != view.get("expedite_lane")
        )
        lanes = {
            lane: sum(1 for ticket in in_state if ticket["lane"] == lane)
            for lane in view["swimlanes"]
        }
        entries = ", ".join(
            '"' + lane + '" = ' + str(lanes[lane]) for lane in view["swimlanes"]
        )
        sys.stdout.write(f"count = {count}\nlanes = {{{entries}}}\n")
    elif hook == "get-state":
        check_env({"WORKPULL_TICKET"})
        ticket = find_ticket(state, os.environ["WORKPULL_TICKET"])
        if ticket is None:
            sys.exit(1)
        sys.stdout.write(ticket["state"] + "\n")
    elif hook == "get-lane":
        check_env({"WORKPULL_TICKET"})
        ticket = find_ticket(state, os.environ["WORKPULL_TICKET"])
        if ticket is None:
            sys.exit(1)
        sys.stdout.write(ticket["lane"] + "\n")
    elif hook == "claim-ticket":
        check_env({"WORKPULL_STATE", "WORKPULL_TIMESTAMP"})
        state_name = os.environ["WORKPULL_STATE"]
        candidates = [
            ticket
            for ticket in state["tickets"]
            if ticket["state"] == state_name and ticket["token"] is None
        ]
        candidates.sort(key=lambda ticket: ticket["priority"])
        candidates.sort(key=expedite_rank)
        if not candidates:
            sys.exit(1)
        ticket = candidates[0]
        ticket["token"] = "token-" + ticket["ticket"]
        save_state(state)
        ticket_id = ticket["ticket"]
        sys.stdout.write(
            'ticket = "' + ticket_id + '"\ntoken = "token-' + ticket_id + '"\n'
        )
    elif hook == "finish":
        check_env({"WORKPULL_TICKET", "WORKPULL_TOKEN", "WORKPULL_TIMESTAMP"})
        ticket = find_ticket(state, os.environ["WORKPULL_TICKET"])
        if (
            ticket is None
            or ticket["token"] != os.environ["WORKPULL_TOKEN"]
            or ticket["finished"]
        ):
            sys.exit(1)
        ticket["finished"] = True
        ticket["token"] = None
        save_state(state)
        sys.stdout.write(ticket["ticket"] + "\n")
    elif hook == "continue":
        check_env({"WORKPULL_TICKET", "WORKPULL_TOKEN", "WORKPULL_TIMESTAMP"})
        ticket = find_ticket(state, os.environ["WORKPULL_TICKET"])
        if (
            ticket is None
            or ticket["token"] != os.environ["WORKPULL_TOKEN"]
            or not ticket["finished"]
        ):
            sys.exit(1)
        ticket["finished"] = False
        save_state(state)
        sys.stdout.write(ticket["ticket"] + "\n")
    elif hook == "stop":
        check_env({"WORKPULL_TICKET", "WORKPULL_TOKEN", "WORKPULL_TIMESTAMP"})
        ticket = find_ticket(state, os.environ["WORKPULL_TICKET"])
        if (
            ticket is None
            or ticket["token"] != os.environ["WORKPULL_TOKEN"]
            or ticket["finished"]
        ):
            sys.exit(1)
        ticket["token"] = None
        save_state(state)
        sys.stdout.write(ticket["ticket"] + "\n")
    elif hook == "list-done":
        check_env({"WORKPULL_STATE"})
        state_name = os.environ["WORKPULL_STATE"]
        done = [
            ticket
            for ticket in state["tickets"]
            if next_state(ticket) == state_name
            and ticket["finished"]
            and ticket["token"] is None
        ]
        done.sort(key=lambda ticket: ticket["priority"])
        done.sort(key=expedite_rank)
        names = ", ".join('"' + ticket["ticket"] + '"' for ticket in done)
        sys.stdout.write("tickets = [" + names + "]\n")
    elif hook == "system-move":
        check_env({"WORKPULL_TICKET", "WORKPULL_TO_STATE", "WORKPULL_TIMESTAMP"})
        ticket = find_ticket(state, os.environ["WORKPULL_TICKET"])
        to_state = os.environ["WORKPULL_TO_STATE"]
        if (
            ticket is None
            or not ticket["finished"]
            or ticket["token"] is not None
            or next_state(ticket) != to_state
        ):
            sys.exit(1)
        ticket["state"] = to_state
        ticket["finished"] = False
        save_state(state)
        sys.stdout.write(ticket["ticket"] + "\n")
    elif hook == "discard":
        check_env({"WORKPULL_TICKET", "WORKPULL_TOKEN", "WORKPULL_TIMESTAMP"})
        ticket = find_ticket(state, os.environ["WORKPULL_TICKET"])
        if ticket is None or ticket["token"] != os.environ["WORKPULL_TOKEN"]:
            sys.exit(1)
        state["tickets"].remove(ticket)
        save_state(state)
        sys.stdout.write(ticket["ticket"] + "\n")
    elif hook == "adopt":
        check_env({"WORKPULL_TICKET", "WORKPULL_LANE", "WORKPULL_TIMESTAMP"})
        ticket_id = os.environ["WORKPULL_TICKET"]
        if ticket_id not in state["unadopted"]:
            sys.exit(1)
        state["unadopted"].remove(ticket_id)
        priority = priority_key(state["next_adopt_key"])
        state["next_adopt_key"] += 1
        state["tickets"].append(
            {
                "ticket": ticket_id,
                "state": view["states"][0],
                "priority": priority,
                "token": None,
                "finished": False,
                "lane": os.environ["WORKPULL_LANE"],
            }
        )
        save_state(state)
        sys.stdout.write(ticket_id + "\n")
    elif hook == "prioritize":
        check_env({"WORKPULL_TICKET", "WORKPULL_AFTER"})
        ticket = find_ticket(state, os.environ["WORKPULL_TICKET"])
        if ticket is None or os.environ["WORKPULL_AFTER"] != "WORKPULL_BOTTOM":
            sys.exit(1)
        ticket["priority"] = priority_key(state["next_adopt_key"])
        state["next_adopt_key"] += 1
        save_state(state)
        sys.stdout.write(ticket["ticket"] + "\n")
    else:
        sys.exit(1)


main()
"""


def write_expedite_backend(
    hook_command: Callable[[str], str], initial_state: ExpediteBackendState
) -> ExpediteHooks:
    from pathlib import Path

    Path("expedite_backend.py").write_text(
        _EXPEDITE_BACKEND_SCRIPT.replace(
            "__DESCRIBE_VIEW__", repr(EXPEDITE_COMPONENT_VIEW)
        )
    )
    Path("expedite_backend_state.json").write_text(
        json.dumps(
            {
                "tickets": [
                    {
                        "ticket": ticket.ticket_id,
                        "state": ticket.state,
                        "priority": ticket.priority,
                        "token": ticket.token,
                        "finished": ticket.finished,
                        "lane": ticket.lane,
                    }
                    for ticket in initial_state.tickets
                ],
                "unadopted": list(initial_state.unadopted),
                "next_adopt_key": 0,
            }
        )
    )
    return ExpediteHooks(
        describe=hook_command("expedite_backend.py describe"),
        count=hook_command("expedite_backend.py count"),
        get_state=hook_command("expedite_backend.py get-state"),
        get_lane=hook_command("expedite_backend.py get-lane"),
        claim_ticket=hook_command("expedite_backend.py claim-ticket"),
        finish=hook_command("expedite_backend.py finish"),
        continue_ticket=hook_command("expedite_backend.py continue"),
        stop=hook_command("expedite_backend.py stop"),
        system_move=hook_command("expedite_backend.py system-move"),
        list_done=hook_command("expedite_backend.py list-done"),
        discard=hook_command("expedite_backend.py discard"),
        adopt=hook_command("expedite_backend.py adopt"),
        prioritize=hook_command("expedite_backend.py prioritize"),
    )


def read_expedite_backend_state() -> ExpediteBackendState:
    from pathlib import Path

    raw = json.loads(Path("expedite_backend_state.json").read_text())
    return ExpediteBackendState(
        tickets=tuple(
            ExpediteTicket(
                ticket_id=ticket["ticket"],
                state=ticket["state"],
                priority=ticket["priority"],
                token=ticket["token"],
                finished=ticket["finished"],
                lane=ticket["lane"],
            )
            for ticket in raw["tickets"]
        ),
        unadopted=tuple(raw["unadopted"]),
    )


def expedite_backend_env(hooks: ExpediteHooks) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("WORKPULL_")
    }
    env["DESCRIBE_HOOK"] = hooks.describe
    env["COUNT_HOOK"] = hooks.count
    env["GET_STATE_HOOK"] = hooks.get_state
    env["GET_LANE_HOOK"] = hooks.get_lane
    env["CLAIM_TICKET_HOOK"] = hooks.claim_ticket
    env["FINISH_HOOK"] = hooks.finish
    env["CONTINUE_HOOK"] = hooks.continue_ticket
    env["STOP_HOOK"] = hooks.stop
    env["SYSTEM_MOVE_HOOK"] = hooks.system_move
    env["LIST_DONE_HOOK"] = hooks.list_done
    env["DISCARD_HOOK"] = hooks.discard
    env["ADOPT_HOOK"] = hooks.adopt
    env["PRIORITIZE_HOOK"] = hooks.prioritize
    return env


def test_component_expedite_flow(
    runner: CliRunner,
    isolated_filesystem: Callable[[], contextlib.AbstractContextManager[str]],
    hook_command: Callable[[str], str],
) -> None:
    # GIVEN
    initial_state = ExpediteBackendState(tickets=(), unadopted=("1", "2", "3", "4"))
    # WHEN
    with isolated_filesystem():
        hooks = write_expedite_backend(hook_command, initial_state)
        env = expedite_backend_env(hooks)
        runner.invoke(cli, ["adopt", "1", "Bug"], env=env, obj={})
        runner.invoke(cli, ["adopt", "2", "Standard"], env=env, obj={})
        runner.invoke(cli, ["adopt", "3", "Expedite"], env=env, obj={})
        runner.invoke(cli, ["adopt", "4", "Expedite"], env=env, obj={})
        first_claim_file = next_claim_file()
        first_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", first_claim_file], env=env, obj={}
        )
        first_move = runner.invoke(
            cli, ["finish", "3", first_claim_file], env=env, obj={}
        )
        second_claim_file = next_claim_file()
        second_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", second_claim_file], env=env, obj={}
        )
        second_move = runner.invoke(
            cli, ["finish", "4", second_claim_file], env=env, obj={}
        )
        locked_claim_file = next_claim_file()
        locked_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", locked_claim_file], env=env, obj={}
        )
        third_claim_file = next_claim_file()
        third_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", third_claim_file], env=env, obj={}
        )
        third_move = runner.invoke(
            cli, ["finish", "1", third_claim_file], env=env, obj={}
        )
        fourth_claim_file = next_claim_file()
        fourth_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", fourth_claim_file], env=env, obj={}
        )
        fourth_move = runner.invoke(
            cli, ["finish", "2", fourth_claim_file], env=env, obj={}
        )
        full_count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        locked_pull = runner.invoke(cli, ["pull"], env=env, obj={})
        locked_continue = runner.invoke(
            cli, ["continue", "4", locked_claim_file], env=env, obj={}
        )
        locked_finish = runner.invoke(
            cli, ["finish", "4", locked_claim_file], env=env, obj={}
        )
        started_claim_file = next_claim_file()
        started_claim = runner.invoke(
            cli, ["claim-ticket", "In Progress", started_claim_file], env=env, obj={}
        )
        started_move = runner.invoke(
            cli, ["finish", "3", started_claim_file], env=env, obj={}
        )
        final_state = read_expedite_backend_state()
    # THEN
    assert first_claim.exception is None
    assert first_claim.output.strip() == "3"
    assert first_move.exception is None
    assert second_claim.exception is None
    assert second_claim.output.strip() == "4"
    assert second_move.exception is None
    assert locked_claim.exception is None
    assert locked_claim.output.strip() == "4"
    assert third_claim.exception is None
    assert third_claim.output.strip() == "1"
    assert third_move.exception is None
    assert fourth_claim.exception is None
    assert fourth_claim.output.strip() == "2"
    assert fourth_move.exception is None
    # In Progress holds three tickets at a limit of 3
    # with the expedite ticket uncounted: count is 2.
    assert full_count.exception is None
    assert full_count.output.strip() == (
        "count = 2\n"
        'lanes = {"Bug" = 1, "Standard" = 1, "Expedite" = 1, "Unsorted" = 0}'
    )
    # The claimed done expedite ticket is locked, so
    # the sweep moves nothing.
    assert locked_pull.exception is None
    assert locked_pull.output.strip() == ""
    assert locked_continue.exception is None
    assert locked_finish.exception is None
    assert started_claim.exception is None
    assert started_claim.output.strip() == "3"
    assert started_move.exception is None
    assert final_state == ExpediteBackendState(
        tickets=(
            ExpediteTicket(
                ticket_id="1",
                state="In Progress",
                priority="a1",
                token=None,
                finished=False,
                lane="Bug",
            ),
            ExpediteTicket(
                ticket_id="2",
                state="In Progress",
                priority="a3",
                token=None,
                finished=False,
                lane="Standard",
            ),
            ExpediteTicket(
                ticket_id="3",
                state="Done",
                priority="a5",
                token=None,
                finished=False,
                lane="Expedite",
            ),
            ExpediteTicket(
                ticket_id="4",
                state="In Progress",
                priority="a7",
                token=None,
                finished=False,
                lane="Expedite",
            ),
        ),
        unadopted=(),
    )


def test_component_expedite_moves_through_full_board(
    runner: CliRunner,
    isolated_filesystem: Callable[[], contextlib.AbstractContextManager[str]],
    hook_command: Callable[[str], str],
) -> None:
    # In Progress, the one working state, is at its
    # limit of 3 with ordinary tickets. The expedite
    # ticket is claimed ahead of a higher-priority
    # ordinary ticket and pulled into the full state:
    # state limits do not block it.
    # GIVEN
    initial_state = ExpediteBackendState(
        tickets=(
            ExpediteTicket(
                ticket_id="1",
                state="In Progress",
                priority="a0",
                token=None,
                finished=False,
                lane="Bug",
            ),
            ExpediteTicket(
                ticket_id="2",
                state="In Progress",
                priority="a1",
                token=None,
                finished=False,
                lane="Standard",
            ),
            ExpediteTicket(
                ticket_id="3",
                state="In Progress",
                priority="a2",
                token=None,
                finished=False,
                lane="Standard",
            ),
            ExpediteTicket(
                ticket_id="5",
                state="Backlog",
                priority="a3",
                token=None,
                finished=False,
                lane="Bug",
            ),
            ExpediteTicket(
                ticket_id="4",
                state="Backlog",
                priority="a4",
                token=None,
                finished=False,
                lane="Expedite",
            ),
        ),
        unadopted=(),
    )
    # WHEN
    with isolated_filesystem():
        hooks = write_expedite_backend(hook_command, initial_state)
        env = expedite_backend_env(hooks)
        full_count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        backlog_claim_file = next_claim_file()
        backlog_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", backlog_claim_file], env=env, obj={}
        )
        into_full = runner.invoke(
            cli, ["finish", "4", backlog_claim_file], env=env, obj={}
        )
        started_claim_file = next_claim_file()
        started_claim = runner.invoke(
            cli, ["claim-ticket", "In Progress", started_claim_file], env=env, obj={}
        )
        into_done = runner.invoke(
            cli, ["finish", "4", started_claim_file], env=env, obj={}
        )
        final_count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        final_state = read_expedite_backend_state()
    # THEN
    assert full_count.exception is None
    assert full_count.output.strip() == (
        "count = 3\n"
        'lanes = {"Bug" = 1, "Standard" = 2, "Expedite" = 0, "Unsorted" = 0}'
    )
    assert backlog_claim.exception is None
    assert backlog_claim.output.strip() == "4"
    assert into_full.exception is None
    assert into_full.output.strip() == "4"
    assert started_claim.exception is None
    assert started_claim.output.strip() == "4"
    assert into_done.exception is None
    assert into_done.output.strip() == "4"
    assert final_count.exception is None
    assert final_count.output.strip() == (
        "count = 3\n"
        'lanes = {"Bug" = 1, "Standard" = 2, "Expedite" = 0, "Unsorted" = 0}'
    )
    assert final_state == ExpediteBackendState(
        tickets=(
            ExpediteTicket(
                ticket_id="1",
                state="In Progress",
                priority="a0",
                token=None,
                finished=False,
                lane="Bug",
            ),
            ExpediteTicket(
                ticket_id="2",
                state="In Progress",
                priority="a1",
                token=None,
                finished=False,
                lane="Standard",
            ),
            ExpediteTicket(
                ticket_id="3",
                state="In Progress",
                priority="a2",
                token=None,
                finished=False,
                lane="Standard",
            ),
            ExpediteTicket(
                ticket_id="5",
                state="Backlog",
                priority="a3",
                token=None,
                finished=False,
                lane="Bug",
            ),
            ExpediteTicket(
                ticket_id="4",
                state="Done",
                priority="a4",
                token=None,
                finished=False,
                lane="Expedite",
            ),
        ),
        unadopted=(),
    )


def test_component_expedite_does_not_consume_last_wip_spot(
    runner: CliRunner,
    isolated_filesystem: Callable[[], contextlib.AbstractContextManager[str]],
    hook_command: Callable[[str], str],
) -> None:
    # In Progress has one WIP spot left: count 2 at a
    # limit of 3. The expedite ticket enters without
    # consuming the spot, because total WIP excludes
    # expedite, and an ordinary ticket still enters
    # after it. The count reads at the limit, within
    # it, with four tickets in the state.
    # GIVEN
    initial_state = ExpediteBackendState(
        tickets=(
            ExpediteTicket(
                ticket_id="1",
                state="In Progress",
                priority="a0",
                token=None,
                finished=False,
                lane="Bug",
            ),
            ExpediteTicket(
                ticket_id="2",
                state="In Progress",
                priority="a1",
                token=None,
                finished=False,
                lane="Standard",
            ),
            ExpediteTicket(
                ticket_id="3",
                state="Backlog",
                priority="a2",
                token=None,
                finished=False,
                lane="Expedite",
            ),
            ExpediteTicket(
                ticket_id="4",
                state="Backlog",
                priority="a3",
                token=None,
                finished=False,
                lane="Standard",
            ),
        ),
        unadopted=(),
    )
    # WHEN
    with isolated_filesystem():
        hooks = write_expedite_backend(hook_command, initial_state)
        env = expedite_backend_env(hooks)
        one_spot_count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        expedite_claim_file = next_claim_file()
        expedite_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", expedite_claim_file], env=env, obj={}
        )
        expedite_move = runner.invoke(
            cli, ["finish", "3", expedite_claim_file], env=env, obj={}
        )
        after_expedite_count = runner.invoke(
            cli, ["count", "In Progress"], env=env, obj={}
        )
        ordinary_claim_file = next_claim_file()
        ordinary_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", ordinary_claim_file], env=env, obj={}
        )
        ordinary_move = runner.invoke(
            cli, ["finish", "4", ordinary_claim_file], env=env, obj={}
        )
        final_count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        final_state = read_expedite_backend_state()
    # THEN
    assert one_spot_count.exception is None
    assert one_spot_count.output.strip() == (
        "count = 2\n"
        'lanes = {"Bug" = 1, "Standard" = 1, "Expedite" = 0, "Unsorted" = 0}'
    )
    assert expedite_claim.exception is None
    assert expedite_claim.output.strip() == "3"
    assert expedite_move.exception is None
    assert expedite_move.output.strip() == "3"
    # The expedite ticket is in the state and the
    # count is unchanged: the spot is still open.
    assert after_expedite_count.exception is None
    assert after_expedite_count.output.strip() == (
        "count = 2\n"
        'lanes = {"Bug" = 1, "Standard" = 1, "Expedite" = 1, "Unsorted" = 0}'
    )
    assert ordinary_claim.exception is None
    assert ordinary_claim.output.strip() == "4"
    assert ordinary_move.exception is None
    assert ordinary_move.output.strip() == "4"
    # Four tickets in the state, count at the limit:
    # within limit, because the expedite ticket is
    # not counted.
    assert final_count.exception is None
    assert final_count.output.strip() == (
        "count = 3\n"
        'lanes = {"Bug" = 1, "Standard" = 2, "Expedite" = 1, "Unsorted" = 0}'
    )
    assert final_state == ExpediteBackendState(
        tickets=(
            ExpediteTicket(
                ticket_id="1",
                state="In Progress",
                priority="a0",
                token=None,
                finished=False,
                lane="Bug",
            ),
            ExpediteTicket(
                ticket_id="2",
                state="In Progress",
                priority="a1",
                token=None,
                finished=False,
                lane="Standard",
            ),
            ExpediteTicket(
                ticket_id="3",
                state="In Progress",
                priority="a2",
                token=None,
                finished=False,
                lane="Expedite",
            ),
            ExpediteTicket(
                ticket_id="4",
                state="In Progress",
                priority="a3",
                token=None,
                finished=False,
                lane="Standard",
            ),
        ),
        unadopted=(),
    )
