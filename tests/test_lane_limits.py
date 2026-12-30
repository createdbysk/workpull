"""Tests for independent lane limits (design 050, issue 73)."""

import json
import os
from typing import NamedTuple

import pytest
from click.testing import CliRunner, Result

from workpull.cli import HookResult, cli

LANE_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]
default_lane = "Feature"

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf

[lane_limits]
Bug = 1
Feature = inf
"""

CAPACITIES_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]
default_lane = "Feature"

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf

[lane_limits]
Bug = 1
Feature = inf

[lane_capacities."In Progress"]
Bug = 2
Feature = 1

[slack]
"In Progress" = 0

[lane_slack."In Progress"."Bug"]
mode = "none"

[lane_slack."In Progress"."Feature"]
mode = "none"
"""


class Run(NamedTuple):
    result: Result
    moves: tuple[str, ...]


def _run(
    runner: CliRunner,
    command: list[str],
    *,
    view: str = LANE_VIEW,
    bug_count: int = 0,
    feature_count: int = 0,
    stdin: str | None = None,
    ticket_state: str = "Backlog",
    ticket_lane: str = "Bug",
) -> Run:
    env = dict(os.environ)
    for name in list(env):
        if name.endswith("_HOOK"):
            del env[name]
    for name in (
        "DESCRIBE",
        "COUNT",
        "LIST_DONE",
        "LIST_STATE",
        "SYSTEM_MOVE",
        "GET_LANE",
        "GET_STATE",
        "SET_LANE",
        "ADOPT",
        "PRIORITIZE",
    ):
        env[f"{name}_HOOK"] = f"fake-{name.lower().replace('_', '-')}"
    moves: list[str] = []
    offered = ["B"]

    def fake(hook_command: str, hook_env: dict[str, str]) -> HookResult:
        hook_env.pop("WORKPULL_TIMESTAMP", None)
        if hook_command == "fake-describe":
            return HookResult(0, view, "")
        if hook_command == "fake-count":
            if hook_env["WORKPULL_STATE"] == "In Progress":
                return HookResult(
                    0,
                    f"count = {bug_count + feature_count}\n"
                    f'lanes = {{"Bug" = {bug_count}, '
                    f'"Feature" = {feature_count}}}\n',
                    "",
                )
            return HookResult(0, 'count = 0\nlanes = {"Bug" = 0, "Feature" = 0}\n', "")
        if hook_command == "fake-list-done":
            names = offered if hook_env["WORKPULL_STATE"] == "In Progress" else []
            listed = ", ".join(f'"{name}"' for name in names)
            return HookResult(0, f"tickets = [{listed}]\n", "")
        if hook_command == "fake-list-state":
            return HookResult(0, "tickets = []\n", "")
        if hook_command == "fake-system-move":
            moves.append(hook_env["WORKPULL_TICKET"])
            offered.remove(hook_env["WORKPULL_TICKET"])
            return HookResult(0, f"{hook_env['WORKPULL_TICKET']}\n", "")
        if hook_command == "fake-get-lane":
            return HookResult(0, f"{ticket_lane}\n", "")
        if hook_command == "fake-get-state":
            return HookResult(0, f"{ticket_state}\n", "")
        if hook_command in ("fake-adopt", "fake-prioritize"):
            return HookResult(0, f"{hook_env['WORKPULL_TICKET']}\n", "")
        if hook_command == "fake-set-lane":
            return HookResult(0, f"{hook_env['WORKPULL_TICKET']}\n", "")
        raise AssertionError(hook_command)

    result = runner.invoke(
        cli,
        command,
        env=env,
        input=stdin,
        obj={"run_hook": fake, "clock": lambda: "2026-12-29T00:00:00Z"},
    )
    return Run(result=result, moves=tuple(moves))


class DescribeCase(NamedTuple):
    case_name: str
    view: str
    exit_code: int
    fragment: str


@pytest.mark.parametrize(
    "case",
    [
        DescribeCase(
            "lane_limit_above_column_sum",
            LANE_VIEW.replace("Bug = 1", "Bug = 99"),
            0,
            '"Bug" = 99',
        ),
        DescribeCase("lane_limit_inf", LANE_VIEW, 0, '"Feature" = inf'),
        DescribeCase(
            "lane_limit_zero", LANE_VIEW.replace("Bug = 1", "Bug = 0"), 0, '"Bug" = 0'
        ),
        DescribeCase(
            "working_state_inf_with_lanes",
            LANE_VIEW.replace('"In Progress" = 3', '"In Progress" = inf'),
            0,
            '"In Progress" = inf',
        ),
        DescribeCase(
            "capacities_with_lane_limits", CAPACITIES_VIEW, 0, "[lane_limits]"
        ),
        DescribeCase(
            "capacities_without_lane_limits_no_ceiling",
            CAPACITIES_VIEW.replace("[lane_limits]\nBug = 1\nFeature = inf\n\n", ""),
            0,
            "[lane_capacities",
        ),
        DescribeCase(
            "expedite_lane_limit_one",
            LANE_VIEW.replace(
                'default_lane = "Feature"',
                'default_lane = "Feature"\nexpedite_lane = "Bug"',
            ),
            0,
            '"Bug" = 1',
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_describe_lane_limit_declaration(runner: CliRunner, case: DescribeCase) -> None:
    run = _run(runner, ["describe"], view=case.view)
    assert run.result.exit_code == case.exit_code
    assert case.fragment in run.result.output


def test_pull_lane_at_limit_admits_nothing(runner: CliRunner) -> None:
    run = _run(runner, ["pull"], bug_count=1)
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.moves == ()


def test_pull_lane_under_limit_admits(runner: CliRunner) -> None:
    run = _run(runner, ["pull"], bug_count=0)
    assert run.result.exception is None
    assert run.moves == ("B",)


def test_pull_inf_lane_admits_without_a_limit(runner: CliRunner) -> None:
    # Feature declares inf; two Feature tickets already
    # stand in the working state and the candidate pulls.
    # Bug is the default lane here so the candidate in
    # intake is not blocked as default-lane work.
    run = _run(
        runner,
        ["pull"],
        view=LANE_VIEW.replace('default_lane = "Feature"', 'default_lane = "Bug"'),
        feature_count=2,
        ticket_lane="Feature",
    )
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.moves == ("B",)


def test_pull_capacities_lane_ceiling_binds_over_slice_room(
    runner: CliRunner,
) -> None:
    # Bug slice is 2 with 1 present: slice room exists,
    # the lane limit of 1 refuses the pull.
    run = _run(runner, ["pull"], view=CAPACITIES_VIEW, bug_count=1)
    assert run.result.exception is None
    assert run.moves == ()


def test_pull_capacities_under_ceiling_admits(runner: CliRunner) -> None:
    run = _run(runner, ["pull"], view=CAPACITIES_VIEW, bug_count=0)
    assert run.result.exception is None
    assert run.moves == ("B",)


def test_set_lane_into_lane_at_limit_refuses_on_capacities(
    runner: CliRunner,
) -> None:
    run = _run(
        runner,
        ["set-lane", "B", "Bug", "-"],
        view=CAPACITIES_VIEW,
        bug_count=1,
        stdin="token\n",
        ticket_state="In Progress",
        ticket_lane="Feature",
    )
    assert run.result.exit_code == 2
    assert "set-lane refused: lane 'Bug' is at its limit" in run.result.output


def test_board_model_inf_lane_limit_and_capacities_ceiling(
    runner: CliRunner,
) -> None:
    run = _run(runner, ["board", "--format", "json"], view=CAPACITIES_VIEW, bug_count=2)
    assert run.result.exception is None
    model = json.loads(run.result.output)
    lanes = {lane["name"]: lane for lane in model["lanes"]}
    assert lanes["Bug"]["limit"] == 1
    assert lanes["Bug"]["at_limit"] is True
    assert lanes["Feature"]["limit"] == "inf"
    assert lanes["Feature"]["at_limit"] is False
    assert {
        "kind": "lane_over_limit",
        "lane": "Bug",
        "total": 2,
        "limit": 1,
    } in model["breaches"]


def test_adopt_in_progress_into_lane_at_limit_refuses_on_capacities(
    runner: CliRunner,
) -> None:
    run = _run(
        runner,
        ["adopt", "B", "Bug"],
        view=CAPACITIES_VIEW,
        bug_count=1,
        ticket_state="In Progress",
    )
    assert run.result.exit_code == 2
    assert "adopt refused: lane 'Bug' is at its limit" in run.result.output
