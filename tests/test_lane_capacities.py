"""Tests for dedicated lane capacity (design 027), through Click's runner."""

import os
import tomllib
from typing import NamedTuple, TypedDict

import pytest
from click.testing import CliRunner, Result
from collections.abc import Callable

from workpull.cli import HookResult, cli

RunDescribe = Callable[[dict[str, str], HookResult], Result]
NormalizeHelp = Callable[[str], str]


class DescribeOutcome(TypedDict, total=False):
    exit_code: int
    output: str


SLICE_VIEW = """states = ["Backlog", "In Progress", "Review", "Done"]
swimlanes = ["Bug", "Feature"]

[wip_limits]
Backlog = inf
"In Progress" = 2
Review = 2
Done = inf

[lane_capacities."In Progress"]
Bug = 1
Feature = 1

[lane_capacities."Review"]
Bug = 1
Feature = 1

[slack]
"In Progress" = 1
Review = 0

[lane_slack."In Progress"."Bug"]
mode = "column"

[lane_slack."In Progress"."Feature"]
mode = "column"

[lane_slack."Review"."Bug"]
mode = "column"

[lane_slack."Review"."Feature"]
mode = "column"
"""

SLICE_VIEW_NORMALIZED = """states = ["Backlog", "In Progress", "Review", "Done"]
swimlanes = ["Bug", "Feature"]

[wip_limits]
"Backlog" = inf
"In Progress" = 2
"Review" = 2
"Done" = inf

[lane_capacities."In Progress"]
"Bug" = 1
"Feature" = 1

[lane_capacities."Review"]
"Bug" = 1
"Feature" = 1

[slack]
"In Progress" = 1
"Review" = 0

[lane_slack."In Progress"."Bug"]
mode = "column"

[lane_slack."In Progress"."Feature"]
mode = "column"

[lane_slack."Review"."Bug"]
mode = "column"

[lane_slack."Review"."Feature"]
mode = "column"
""".strip()
EXPEDITE_SLICE_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Expedite", "Bug"]
expedite_lane = "Expedite"

[wip_limits]
Backlog = inf
"In Progress" = 1
Done = inf

[lane_capacities."In Progress"]
Bug = 1

[slack]
"In Progress" = 1

[lane_slack."In Progress"."Bug"]
mode = "column"
"""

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


def test_describe_with_lane_capacities_happy_path(
    run_describe: RunDescribe,
) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 0, "output": SLICE_VIEW_NORMALIZED}
    # WHEN
    result = run_describe(describe_env(), HookResult(0, SLICE_VIEW, ""))
    # THEN
    assert result.exception is None
    actual: DescribeOutcome = {
        "exit_code": result.exit_code,
        "output": result.output.strip(),
    }
    assert expected == actual
    parsed = tomllib.loads(result.output)
    assert parsed["slack"] == {"In Progress": 1, "Review": 0}
    assert parsed["lane_capacities"] == {
        "In Progress": {"Bug": 1, "Feature": 1},
        "Review": {"Bug": 1, "Feature": 1},
    }


def test_describe_lane_capacities_with_expedite_lane(
    run_describe: RunDescribe,
) -> None:
    # GIVEN
    expected_output = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Expedite", "Bug"]
expedite_lane = "Expedite"

[wip_limits]
"Backlog" = inf
"In Progress" = 1
"Done" = inf

[lane_capacities."In Progress"]
"Bug" = 1

[slack]
"In Progress" = 1

[lane_slack."In Progress"."Bug"]
mode = "column"
""".strip()
    # WHEN
    result = run_describe(describe_env(), HookResult(0, EXPEDITE_SLICE_VIEW, ""))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert result.output.strip() == expected_output
    parsed = tomllib.loads(result.output)
    assert parsed["lane_capacities"] == {"In Progress": {"Bug": 1}}
    assert parsed["slack"] == {"In Progress": 1}


def test_describe_lane_capacities_no_working_states_empty_table(
    run_describe: RunDescribe,
) -> None:
    # GIVEN
    body = """states = ["Backlog", "Done"]
swimlanes = ["Bug"]
lane_capacities = {}
slack = {}
lane_slack = {}

[wip_limits]
Backlog = inf
Done = inf
"""
    expected_output = """states = ["Backlog", "Done"]
swimlanes = ["Bug"]

[wip_limits]
"Backlog" = inf
"Done" = inf

[lane_capacities]

[slack]
""".strip()
    # WHEN
    result = run_describe(describe_env(), HookResult(0, body, ""))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert result.output.strip() == expected_output


def test_describe_default_lane_slice_accepted(run_describe: RunDescribe) -> None:
    # GIVEN
    body = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Unsorted"]
default_lane = "Unsorted"

[wip_limits]
Backlog = inf
"In Progress" = 2
Done = inf

[lane_capacities."In Progress"]
Bug = 1
Unsorted = 1

[slack]
"In Progress" = 0

[lane_slack."In Progress"."Bug"]
mode = "column"

[lane_slack."In Progress"."Unsorted"]
mode = "column"
"""
    # WHEN
    result = run_describe(describe_env(), HookResult(0, body, ""))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    parsed = tomllib.loads(result.output)
    assert parsed["lane_capacities"] == {"In Progress": {"Bug": 1, "Unsorted": 1}}
    assert parsed["slack"] == {"In Progress": 0}


def test_describe_slack_on_top_of_the_slices(run_describe: RunDescribe) -> None:
    # GIVEN slices summing to the state's wip limit and
    # slack larger than that limit: slack is excess
    # capacity on top of the slices, in no sum
    body = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]

[wip_limits]
Backlog = inf
"In Progress" = 2
Done = inf

[lane_capacities."In Progress"]
Bug = 1
Feature = 1

[slack]
"In Progress" = 5

[lane_slack."In Progress"."Bug"]
mode = "column"

[lane_slack."In Progress"."Feature"]
mode = "column"
"""
    # WHEN
    result = run_describe(describe_env(), HookResult(0, body, ""))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    parsed = tomllib.loads(result.output)
    assert parsed["wip_limits"]["In Progress"] == 2
    assert parsed["slack"] == {"In Progress": 5}


class DescribeInvalidCase(NamedTuple):
    case_name: str
    body: str
    expected_output: str


def _describe_invalid_case_id(case: DescribeInvalidCase) -> str:
    return case.case_name


_KEYS_MESSAGE = (
    "invalid describe output: describe output must contain states "
    "and wip_limits, and may contain swimlanes, default_lane, "
    "expedite_lane, lane_limits, slack, lane_capacities, "
    "lane_slack, features, lower_limits, types, policies, and lane_policies"
)


@pytest.mark.parametrize(
    "case",
    [
        DescribeInvalidCase(
            case_name="unknown_top_level_key",
            body=LANE_FREE_VIEW.replace(
                'states = ["Backlog", "Done"]',
                'states = ["Backlog", "Done"]\nextra = 1',
            ),
            expected_output=_KEYS_MESSAGE + "; unknown key: 'extra'\n",
        ),
        DescribeInvalidCase(
            case_name="lane_capacities_without_swimlanes",
            body=LANE_FREE_VIEW.replace(
                'states = ["Backlog", "Done"]',
                'states = ["Backlog", "Done"]\nlane_capacities = {}',
            ),
            expected_output=(
                "invalid describe output: lane_capacities requires swimlanes\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="slack_without_swimlanes",
            body=LANE_FREE_VIEW.replace(
                'states = ["Backlog", "Done"]',
                'states = ["Backlog", "Done"]\nslack = {}',
            ),
            expected_output="invalid describe output: slack requires swimlanes\n",
        ),
        DescribeInvalidCase(
            case_name="slack_without_capacities",
            body="""states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]

[wip_limits]
Backlog = inf
"In Progress" = 2
Done = inf

[lane_limits]
Bug = 1
Feature = 1

[slack]
"In Progress" = 0
""",
            expected_output="invalid describe output: slack requires lane_capacities\n",
        ),
        DescribeInvalidCase(
            case_name="capacities_without_slack",
            body=SLICE_VIEW.replace(
                """
[slack]
"In Progress" = 1
Review = 0
""",
                "",
            ),
            expected_output=(
                "invalid describe output: slack is required "
                "when lane_capacities are declared\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="capacities_and_lane_limits_together",
            body=SLICE_VIEW + """
[lane_limits]
Bug = 2
Feature = 2
""",
            expected_output=(
                "invalid describe output: lane_limits and "
                "lane_capacities must not both be declared\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="slack_not_a_table",
            body="""states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]
slack = 1

[wip_limits]
Backlog = inf
"In Progress" = 2
Done = inf

[lane_capacities."In Progress"]
Bug = 1
Feature = 1

[lane_slack."In Progress"."Bug"]
mode = "column"

[lane_slack."In Progress"."Feature"]
mode = "column"
""",
            expected_output="invalid describe output: slack must be a table\n",
        ),
        DescribeInvalidCase(
            case_name="slack_missing_working_state",
            body=SLICE_VIEW.replace("Review = 0\n", ""),
            expected_output=(
                "invalid describe output: slack must contain "
                "exactly one entry per working state\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="slack_extra_first_state",
            body=SLICE_VIEW.replace(
                '[slack]\n"In Progress" = 1\nReview = 0\n',
                '[slack]\n"In Progress" = 1\nReview = 0\nBacklog = 0\n',
            ),
            expected_output=(
                "invalid describe output: slack must contain "
                "exactly one entry per working state; "
                "unknown key: 'Backlog'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="slack_negative",
            body=SLICE_VIEW.replace(
                '"In Progress" = 1\nReview', '"In Progress" = -1\nReview'
            ),
            expected_output=(
                "invalid describe output: invalid slack: " "'In Progress' -> -1\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="slack_bool",
            body=SLICE_VIEW.replace(
                '"In Progress" = 1\nReview', '"In Progress" = true\nReview'
            ),
            expected_output=(
                "invalid describe output: invalid slack: " "'In Progress' -> True\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="slack_float",
            body=SLICE_VIEW.replace(
                '"In Progress" = 1\nReview', '"In Progress" = 1.5\nReview'
            ),
            expected_output=(
                "invalid describe output: invalid slack: " "'In Progress' -> 1.5\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="slack_string",
            body=SLICE_VIEW.replace(
                '"In Progress" = 1\nReview', '"In Progress" = "one"\nReview'
            ),
            expected_output=(
                "invalid describe output: invalid slack: " "'In Progress' -> 'one'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="slack_inf",
            body=SLICE_VIEW.replace(
                '"In Progress" = 1\nReview', '"In Progress" = inf\nReview'
            ),
            expected_output=(
                "invalid describe output: slack must be finite: " "'In Progress'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="capacities_not_a_table",
            body="""states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]
lane_capacities = 1

[wip_limits]
Backlog = inf
"In Progress" = 2
Done = inf

[slack]
"In Progress" = 0
""",
            expected_output=(
                "invalid describe output: lane_capacities must be a table\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="capacities_missing_working_state",
            body=SLICE_VIEW.replace(
                """
[lane_capacities."Review"]
Bug = 1
Feature = 1
""",
                "",
            ),
            expected_output=(
                "invalid describe output: lane_capacities must contain "
                "exactly one entry per working state\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="capacities_extra_first_state",
            body=SLICE_VIEW + """
[lane_capacities."Backlog"]
Bug = 0
Feature = 0
""",
            expected_output=(
                "invalid describe output: lane_capacities must contain "
                "exactly one entry per working state; "
                "unknown key: 'Backlog'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="capacities_state_not_a_table",
            body="""states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]

[wip_limits]
Backlog = inf
"In Progress" = 2
Done = inf

[lane_capacities]
"In Progress" = 1

[slack]
"In Progress" = 0

[lane_slack."In Progress"."Bug"]
mode = "column"

[lane_slack."In Progress"."Feature"]
mode = "column"
""",
            expected_output=(
                "invalid describe output: lane capacities for "
                "'In Progress' must be a table\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="capacities_missing_lane",
            body=SLICE_VIEW.replace("Bug = 1\nFeature = 1", "Bug = 2", 1),
            expected_output=(
                "invalid describe output: lane capacities for "
                "'In Progress' must contain exactly one entry per "
                "swimlane\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="capacities_extra_lane",
            body=SLICE_VIEW.replace(
                "Bug = 1\nFeature = 1", "Bug = 1\nFeature = 1\nSpare = 0", 1
            ),
            expected_output=(
                "invalid describe output: lane capacities for "
                "'In Progress' must contain exactly one entry per "
                "swimlane; unknown key: 'Spare'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="capacities_include_expedite_lane",
            body=EXPEDITE_SLICE_VIEW.replace("Bug = 1", "Expedite = 0\nBug = 1"),
            expected_output=(
                "invalid describe output: lane capacities for "
                "'In Progress' must contain exactly one entry per "
                "swimlane; unknown key: 'Expedite'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="capacity_negative",
            body=SLICE_VIEW.replace("Bug = 1\nFeature = 1", "Bug = -1\nFeature = 3"),
            expected_output=(
                "invalid describe output: invalid lane capacity: "
                "'In Progress' -> 'Bug' -> -1\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="capacity_bool",
            body=SLICE_VIEW.replace("Bug = 1\nFeature = 1", "Bug = true\nFeature = 2"),
            expected_output=(
                "invalid describe output: invalid lane capacity: "
                "'In Progress' -> 'Bug' -> True\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="capacity_float",
            body=SLICE_VIEW.replace("Bug = 1\nFeature = 1", "Bug = 1.5\nFeature = 1"),
            expected_output=(
                "invalid describe output: invalid lane capacity: "
                "'In Progress' -> 'Bug' -> 1.5\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="capacity_string",
            body=SLICE_VIEW.replace("Bug = 1\nFeature = 1", 'Bug = "one"\nFeature = 2'),
            expected_output=(
                "invalid describe output: invalid lane capacity: "
                "'In Progress' -> 'Bug' -> 'one'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="capacity_inf",
            body=SLICE_VIEW.replace("Bug = 1\nFeature = 1", "Bug = inf\nFeature = 1"),
            expected_output=(
                "invalid describe output: lane capacity must be "
                "finite: 'In Progress' -> 'Bug'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="capacity_sum_mismatch",
            body=SLICE_VIEW.replace("Bug = 1\nFeature = 1", "Bug = 2\nFeature = 1"),
            expected_output=(
                "invalid describe output: sum of lane capacities "
                "in 'In Progress' (3) must equal the state's "
                "wip limit (2)\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="working_state_inf_with_capacities",
            body=SLICE_VIEW.replace('"In Progress" = 2', '"In Progress" = inf'),
            expected_output=(
                "invalid describe output: wip_limit must be finite "
                "when swimlanes are declared: 'In Progress'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="working_state_inf_and_capacity_sum_mismatch",
            body=SLICE_VIEW.replace('"In Progress" = 2', '"In Progress" = inf').replace(
                "Bug = 1\nFeature = 1", "Bug = 2\nFeature = 1"
            ),
            expected_output=(
                "invalid describe output: wip_limit must be finite "
                "when swimlanes are declared: 'In Progress'\n"
            ),
        ),
    ],
    ids=_describe_invalid_case_id,
)
def test_describe_invalid_lane_capacities_output(
    run_describe: RunDescribe, case: DescribeInvalidCase
) -> None:
    # WHEN
    result = run_describe(describe_env(), HookResult(0, case.body, ""))
    # THEN
    expected: DescribeOutcome = {"exit_code": 2, "output": case.expected_output}
    actual: DescribeOutcome = {"exit_code": result.exit_code, "output": result.output}
    assert expected == actual


class SlicePullRun(NamedTuple):
    result: Result
    moved: tuple[str, ...]
    called_hooks: tuple[str, ...]


RunSlicePull = Callable[
    [
        dict[str, str],
        HookResult,
        dict[str, HookResult],
        dict[str, HookResult],
        dict[str, HookResult],
    ],
    SlicePullRun,
]


def slice_pull_env() -> dict[str, str]:
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-describe"
    env["COUNT_HOOK"] = "fake-count"
    env["LIST_DONE_HOOK"] = "fake-list-done"
    env["SYSTEM_MOVE_HOOK"] = "fake-system-move"
    env["GET_LANE_HOOK"] = "fake-get-lane"
    env["GET_STATE_HOOK"] = "fake-get-state"
    return env


def slice_count(count: int, bug: int, feature: int) -> str:
    return f"count = {count}\n" f'lanes = {{"Bug" = {bug}, "Feature" = {feature}}}\n'


@pytest.fixture
def run_slice_pull(runner: CliRunner) -> RunSlicePull:
    def _run(
        env: dict[str, str],
        describe_result: HookResult,
        count_by_state: dict[str, HookResult],
        done_by_state: dict[str, HookResult],
        lane_by_ticket: dict[str, HookResult],
    ) -> SlicePullRun:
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
        return SlicePullRun(
            result=result, moved=tuple(moved), called_hooks=tuple(called_hooks)
        )

    return _run


TWO_SEAT_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]

[wip_limits]
Backlog = inf
"In Progress" = 2
Done = inf

[lane_capacities."In Progress"]
Bug = 1
Feature = 1

[slack]
"In Progress" = 0

[lane_slack."In Progress"."Bug"]
mode = "column"

[lane_slack."In Progress"."Feature"]
mode = "column"
"""


def _two_seat_counts(in_progress: str) -> dict[str, HookResult]:
    return {
        "Done": HookResult(0, slice_count(0, 0, 0), ""),
        "In Progress": HookResult(0, in_progress, ""),
        "Backlog": HookResult(0, slice_count(3, 1, 2), ""),
    }


def test_pull_starved_lane_takes_its_dedicated_seat(
    run_slice_pull: RunSlicePull,
) -> None:
    # GIVEN a tall Feature lane at its slice, Bug's seat empty,
    # and Feature candidates ahead of Bug's in priority order
    counts = _two_seat_counts(slice_count(1, 0, 1))
    done = {
        "Backlog": HookResult(0, 'tickets = ["feature-2", "feature-3", "bug-1"]\n', ""),
    }
    # WHEN
    run = run_slice_pull(
        slice_pull_env(),
        HookResult(0, TWO_SEAT_VIEW, ""),
        counts,
        done,
        {
            "feature-2": HookResult(0, "Feature\n", ""),
            "feature-3": HookResult(0, "Feature\n", ""),
            "bug-1": HookResult(0, "Bug\n", ""),
        },
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "bug-1\n"
    assert run.moved == ("bug-1",)


def test_pull_dedicated_seat_is_never_borrowed(
    run_slice_pull: RunSlicePull,
) -> None:
    # GIVEN Feature at its slice, Bug's dedicated seat empty,
    # and no slack to borrow
    counts = _two_seat_counts(slice_count(1, 0, 1))
    done = {"Backlog": HookResult(0, 'tickets = ["feature-2"]\n', "")}
    # WHEN
    run = run_slice_pull(
        slice_pull_env(),
        HookResult(0, TWO_SEAT_VIEW, ""),
        counts,
        done,
        {"feature-2": HookResult(0, "Feature\n", "")},
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == ""
    assert run.moved == ()


THREE_SEAT_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]

[wip_limits]
Backlog = inf
"In Progress" = 2
Done = inf

[lane_capacities."In Progress"]
Bug = 1
Feature = 1

[slack]
"In Progress" = 1

[lane_slack."In Progress"."Bug"]
mode = "column"

[lane_slack."In Progress"."Feature"]
mode = "column"
"""


def _three_seat_counts(in_progress: str) -> dict[str, HookResult]:
    return {
        "Done": HookResult(0, slice_count(0, 0, 0), ""),
        "In Progress": HookResult(0, in_progress, ""),
        "Backlog": HookResult(0, slice_count(2, 1, 1), ""),
    }


def test_pull_lane_past_its_slice_borrows_slack(
    run_slice_pull: RunSlicePull,
) -> None:
    # GIVEN both lanes at their slices and the slack unused
    counts = _three_seat_counts(slice_count(2, 1, 1))
    done = {"Backlog": HookResult(0, 'tickets = ["feature-2"]\n', "")}
    # WHEN
    run = run_slice_pull(
        slice_pull_env(),
        HookResult(0, THREE_SEAT_VIEW, ""),
        counts,
        done,
        {"feature-2": HookResult(0, "Feature\n", "")},
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "feature-2\n"
    assert run.moved == ("feature-2",)


class SlackExhaustedCase(NamedTuple):
    case_name: str
    in_progress_count_stdout: str
    candidate: str
    candidate_lane: str


def _slack_exhausted_case_id(case: SlackExhaustedCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        SlackExhaustedCase(
            case_name="slack_borrowed_by_bug",
            in_progress_count_stdout=slice_count(2, 2, 0),
            candidate="bug-3",
            candidate_lane="Bug",
        ),
        SlackExhaustedCase(
            case_name="slack_borrowed_by_feature",
            in_progress_count_stdout=slice_count(2, 0, 2),
            candidate="feature-3",
            candidate_lane="Feature",
        ),
    ],
    ids=_slack_exhausted_case_id,
)
def test_pull_borrowing_refused_when_slack_exhausted(
    run_slice_pull: RunSlicePull, case: SlackExhaustedCase
) -> None:
    # GIVEN a lane at its slice, a seat free in the state,
    # and no unused slack to borrow
    counts = _three_seat_counts(case.in_progress_count_stdout)
    done = {"Backlog": HookResult(0, f'tickets = ["{case.candidate}"]\n', "")}
    # WHEN
    run = run_slice_pull(
        slice_pull_env(),
        HookResult(0, THREE_SEAT_VIEW, ""),
        counts,
        done,
        {case.candidate: HookResult(0, case.candidate_lane + "\n", "")},
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == ""
    assert run.moved == ()


FOUR_LANE_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature", "Chore"]

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf

[lane_capacities."In Progress"]
Bug = 1
Feature = 1
Chore = 1

[slack]
"In Progress" = 2

[lane_slack."In Progress"."Bug"]
mode = "column"

[lane_slack."In Progress"."Feature"]
mode = "column"

[lane_slack."In Progress"."Chore"]
mode = "column"
"""


def _four_lane_count(count: int, bug: int, feature: int, chore: int) -> str:
    return (
        f"count = {count}\n"
        f'lanes = {{"Bug" = {bug}, "Feature" = {feature}, '
        f'"Chore" = {chore}}}\n'
    )


def test_pull_slack_borrowed_by_two_lanes(
    run_slice_pull: RunSlicePull,
) -> None:
    # GIVEN Bug and Feature each borrowing one of the two
    # slack seats, Chore's dedicated seat empty, and a Bug
    # candidate past its slice ahead of Chore's
    counts = {
        "Done": HookResult(0, _four_lane_count(0, 0, 0, 0), ""),
        "In Progress": HookResult(0, _four_lane_count(4, 2, 2, 0), ""),
        "Backlog": HookResult(0, _four_lane_count(2, 1, 0, 1), ""),
    }
    done = {"Backlog": HookResult(0, 'tickets = ["bug-3", "chore-1"]\n', "")}
    # WHEN
    run = run_slice_pull(
        slice_pull_env(),
        HookResult(0, FOUR_LANE_VIEW, ""),
        counts,
        done,
        {
            "bug-3": HookResult(0, "Bug\n", ""),
            "chore-1": HookResult(0, "Chore\n", ""),
        },
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "chore-1\n"
    assert run.moved == ("chore-1",)


class WithinWorkingCase(NamedTuple):
    case_name: str
    review_count_stdout: str
    expected_output: str
    expected_moved: tuple[str, ...]


def _within_working_case_id(case: WithinWorkingCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        WithinWorkingCase(
            case_name="target_slice_full",
            review_count_stdout=slice_count(2, 1, 1),
            expected_output="",
            expected_moved=(),
        ),
        WithinWorkingCase(
            case_name="target_slice_has_room",
            review_count_stdout=slice_count(1, 0, 1),
            expected_output="bug-1\n",
            expected_moved=("bug-1",),
        ),
    ],
    ids=_within_working_case_id,
)
def test_pull_within_working_states_needs_slice_room(
    run_slice_pull: RunSlicePull, case: WithinWorkingCase
) -> None:
    # GIVEN a Bug ticket done in In Progress, a working state
    counts = {
        "Done": HookResult(0, slice_count(0, 0, 0), ""),
        "Review": HookResult(0, case.review_count_stdout, ""),
        "In Progress": HookResult(0, slice_count(1, 1, 0), ""),
        "Backlog": HookResult(0, slice_count(0, 0, 0), ""),
    }
    done = {"In Progress": HookResult(0, 'tickets = ["bug-1"]\n', "")}
    # WHEN
    run = run_slice_pull(
        slice_pull_env(),
        HookResult(0, SLICE_VIEW, ""),
        counts,
        done,
        {"bug-1": HookResult(0, "Bug\n", "")},
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == case.expected_output
    assert run.moved == case.expected_moved


def test_pull_into_terminal_state_needs_no_slice(
    run_slice_pull: RunSlicePull,
) -> None:
    # GIVEN a Bug ticket done in Review; Done carries no slices
    counts = {
        "Done": HookResult(0, slice_count(0, 0, 0), ""),
        "Review": HookResult(0, slice_count(1, 1, 0), ""),
        "In Progress": HookResult(0, slice_count(0, 0, 0), ""),
        "Backlog": HookResult(0, slice_count(0, 0, 0), ""),
    }
    done = {"Review": HookResult(0, 'tickets = ["bug-1"]\n', "")}
    # WHEN
    run = run_slice_pull(
        slice_pull_env(),
        HookResult(0, SLICE_VIEW, ""),
        counts,
        done,
        {"bug-1": HookResult(0, "Bug\n", "")},
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "bug-1\n"
    assert run.moved == ("bug-1",)


DEFAULT_SLICE_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Unsorted"]
default_lane = "Unsorted"

[wip_limits]
Backlog = inf
"In Progress" = 1
Done = inf

[lane_capacities."In Progress"]
Bug = 1
Unsorted = 0

[slack]
"In Progress" = 1

[lane_slack."In Progress"."Bug"]
mode = "column"

[lane_slack."In Progress"."Unsorted"]
mode = "column"
"""


def test_pull_skips_default_lane_ticket_out_of_first_state_with_slices(
    run_slice_pull: RunSlicePull,
) -> None:
    # GIVEN an Unsorted ticket done in Backlog, the first state,
    # with slack room waiting in In Progress
    counts = {
        "Done": HookResult(0, 'count = 0\nlanes = {"Bug" = 0, "Unsorted" = 0}\n', ""),
        "In Progress": HookResult(
            0, 'count = 0\nlanes = {"Bug" = 0, "Unsorted" = 0}\n', ""
        ),
        "Backlog": HookResult(
            0, 'count = 1\nlanes = {"Bug" = 0, "Unsorted" = 1}\n', ""
        ),
    }
    done = {"Backlog": HookResult(0, 'tickets = ["unsorted-1"]\n', "")}
    # WHEN
    run = run_slice_pull(
        slice_pull_env(),
        HookResult(0, DEFAULT_SLICE_VIEW, ""),
        counts,
        done,
        {"unsorted-1": HookResult(0, "Unsorted\n", "")},
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == ""
    assert run.moved == ()


def _expedite_slice_count(count: int, expedite: int, bug: int) -> str:
    return f"count = {count}\n" f'lanes = {{"Expedite" = {expedite}, "Bug" = {bug}}}\n'


def test_pull_expedite_exempt_from_slices_and_state_limit(
    run_slice_pull: RunSlicePull,
) -> None:
    # GIVEN In Progress at its derived cap (dedicated WIP
    # plus slack), Bug past its slice borrowing the slack
    counts = {
        "Done": HookResult(0, _expedite_slice_count(0, 0, 0), ""),
        "In Progress": HookResult(0, _expedite_slice_count(2, 0, 2), ""),
        "Backlog": HookResult(0, _expedite_slice_count(2, 1, 1), ""),
    }
    done = {
        "Backlog": HookResult(0, 'tickets = ["exp-1", "bug-2"]\n', ""),
    }
    # WHEN
    run = run_slice_pull(
        slice_pull_env(),
        HookResult(0, EXPEDITE_SLICE_VIEW, ""),
        counts,
        done,
        {
            "exp-1": HookResult(0, "Expedite\n", ""),
            "bug-2": HookResult(0, "Bug\n", ""),
        },
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "exp-1\n"
    assert run.moved == ("exp-1",)


def test_pull_second_expedite_refused_at_limit_one(
    run_slice_pull: RunSlicePull,
) -> None:
    # GIVEN an expedite ticket already in the working states
    counts = {
        "Done": HookResult(0, _expedite_slice_count(0, 0, 0), ""),
        "In Progress": HookResult(0, _expedite_slice_count(1, 1, 1), ""),
        "Backlog": HookResult(0, _expedite_slice_count(1, 1, 0), ""),
    }
    done = {"Backlog": HookResult(0, 'tickets = ["exp-2"]\n', "")}
    # WHEN
    run = run_slice_pull(
        slice_pull_env(),
        HookResult(0, EXPEDITE_SLICE_VIEW, ""),
        counts,
        done,
        {"exp-2": HookResult(0, "Expedite\n", "")},
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == ""
    assert run.moved == ()


class SliceAdoptRun(NamedTuple):
    result: Result
    called_hooks: tuple[str, ...]
    adopt_env: dict[str, str]


RunSliceAdopt = Callable[
    [str, str, dict[str, str], HookResult, HookResult, HookResult, HookResult],
    SliceAdoptRun,
]


def slice_adopt_env() -> dict[str, str]:
    env = dict(os.environ)
    env["GET_STATE_HOOK"] = "fake-get-state"
    env["DESCRIBE_HOOK"] = "fake-describe"
    env["COUNT_HOOK"] = "fake-count"
    env["GET_LANE_HOOK"] = "fake-get-lane"
    env["ADOPT_HOOK"] = "fake-adopt"
    env["PRIORITIZE_HOOK"] = "fake-prioritize"
    return env


@pytest.fixture
def run_slice_adopt(runner: CliRunner) -> RunSliceAdopt:
    def _run(
        ticket: str,
        lane: str,
        env: dict[str, str],
        get_state_result: HookResult,
        describe_result: HookResult,
        count_result: HookResult,
        adopt_result: HookResult,
    ) -> SliceAdoptRun:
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
        return SliceAdoptRun(
            result=result,
            called_hooks=tuple(called_hooks),
            adopt_env=dict(captured_env),
        )

    return _run


class SliceAdoptRoomCase(NamedTuple):
    case_name: str
    count_stdout: str


def _slice_adopt_room_case_id(case: SliceAdoptRoomCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        SliceAdoptRoomCase(
            case_name="own_slice_room",
            count_stdout=slice_count(1, 0, 1),
        ),
        SliceAdoptRoomCase(
            case_name="borrowed_slack_room",
            count_stdout=slice_count(2, 1, 1),
        ),
    ],
    ids=_slice_adopt_room_case_id,
)
def test_adopt_in_progress_with_slice_room(
    run_slice_adopt: RunSliceAdopt, case: SliceAdoptRoomCase
) -> None:
    # WHEN
    run = run_slice_adopt(
        "ticket-1",
        "Bug",
        slice_adopt_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, THREE_SEAT_VIEW, ""),
        HookResult(0, case.count_stdout, ""),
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
        "WORKPULL_LANE": "Bug",
        "WORKPULL_TO_STATE": "In Progress",
    }


def test_adopt_in_progress_refused_without_slice_room(
    run_slice_adopt: RunSliceAdopt,
) -> None:
    # GIVEN Bug past its slice borrowing the slack, with a
    # seat free in the state
    run = run_slice_adopt(
        "ticket-1",
        "Bug",
        slice_adopt_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, THREE_SEAT_VIEW, ""),
        HookResult(0, slice_count(2, 2, 0), ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == (
        "adopt refused: lane 'Bug' has no room in 'In Progress'\n"
    )
    assert "fake-adopt" not in run.called_hooks
    assert "fake-get-lane" not in run.called_hooks
    assert run.adopt_env == {}
    assert run.called_hooks.count("fake-count") == 1


def test_adopt_into_terminal_state_skips_slice_gate(
    run_slice_adopt: RunSliceAdopt,
) -> None:
    # GIVEN a ticket reported in Done, the terminal state
    run = run_slice_adopt(
        "ticket-1",
        "Bug",
        slice_adopt_env(),
        HookResult(0, "Done\n", ""),
        HookResult(0, THREE_SEAT_VIEW, ""),
        HookResult(0, slice_count(0, 0, 0), ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.adopt_env == {
        "WORKPULL_TICKET": "ticket-1",
        "WORKPULL_LANE": "Bug",
        "WORKPULL_TO_STATE": "Done",
    }


def test_adopt_default_lane_into_working_state_refused_with_slices(
    run_slice_adopt: RunSliceAdopt,
) -> None:
    # WHEN
    run = run_slice_adopt(
        "ticket-1",
        "Unsorted",
        slice_adopt_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, DEFAULT_SLICE_VIEW, ""),
        HookResult(0, 'count = 0\nlanes = {"Bug" = 0, "Unsorted" = 0}\n', ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == (
        "adopt refused: ticket cannot start in the default lane\n"
    )
    assert "fake-adopt" not in run.called_hooks


class SliceAdoptExpediteCase(NamedTuple):
    case_name: str
    count_stdout: str
    expected_exit_code: int
    expected_output: str


def _slice_adopt_expedite_case_id(case: SliceAdoptExpediteCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        SliceAdoptExpediteCase(
            case_name="expedite_total_below_one",
            count_stdout=_expedite_slice_count(2, 0, 2),
            expected_exit_code=0,
            expected_output="ticket-1\n",
        ),
        SliceAdoptExpediteCase(
            case_name="expedite_total_at_one",
            count_stdout=_expedite_slice_count(1, 1, 1),
            expected_exit_code=2,
            expected_output="adopt refused: lane 'Expedite' is at its limit\n",
        ),
    ],
    ids=_slice_adopt_expedite_case_id,
)
def test_adopt_in_progress_expedite_lane_with_slices(
    run_slice_adopt: RunSliceAdopt, case: SliceAdoptExpediteCase
) -> None:
    # WHEN
    run = run_slice_adopt(
        "ticket-1",
        "Expedite",
        slice_adopt_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, EXPEDITE_SLICE_VIEW, ""),
        HookResult(0, case.count_stdout, ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == case.expected_exit_code
    assert run.result.output == case.expected_output
    if case.expected_exit_code == 0:
        assert run.result.exception is None
    else:
        assert "fake-adopt" not in run.called_hooks


class SliceSetLaneRun(NamedTuple):
    result: Result
    called_hooks: tuple[str, ...]
    set_lane_env: dict[str, str]


RunSliceSetLane = Callable[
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
    SliceSetLaneRun,
]


def slice_set_lane_env() -> dict[str, str]:
    env = dict(os.environ)
    env["GET_STATE_HOOK"] = "fake-get-state"
    env["DESCRIBE_HOOK"] = "fake-describe"
    env["COUNT_HOOK"] = "fake-count"
    env["GET_LANE_HOOK"] = "fake-get-lane"
    env["SET_LANE_HOOK"] = "fake-set-lane"
    return env


@pytest.fixture
def run_slice_set_lane(runner: CliRunner) -> RunSliceSetLane:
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
    ) -> SliceSetLaneRun:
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
            input=token + "\n",
        )
        return SliceSetLaneRun(
            result=result,
            called_hooks=tuple(called_hooks),
            set_lane_env=dict(captured_env),
        )

    return _run


class SliceSetLaneRoomCase(NamedTuple):
    case_name: str
    count_stdout: str


def _slice_set_lane_room_case_id(case: SliceSetLaneRoomCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        SliceSetLaneRoomCase(
            case_name="own_slice_room",
            count_stdout=slice_count(1, 0, 1),
        ),
        SliceSetLaneRoomCase(
            case_name="borrowed_slack_room",
            count_stdout=slice_count(2, 1, 1),
        ),
    ],
    ids=_slice_set_lane_room_case_id,
)
def test_set_lane_in_working_state_with_slice_room(
    run_slice_set_lane: RunSliceSetLane, case: SliceSetLaneRoomCase
) -> None:
    # WHEN
    run = run_slice_set_lane(
        "ticket-1",
        "Bug",
        "token-1",
        slice_set_lane_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, THREE_SEAT_VIEW, ""),
        HookResult(0, case.count_stdout, ""),
        HookResult(0, "Feature\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.set_lane_env == {
        "WORKPULL_TICKET": "ticket-1",
        "WORKPULL_LANE": "Bug",
        "WORKPULL_TOKEN": "token-1",
    }


def test_set_lane_in_working_state_refused_without_slice_room(
    run_slice_set_lane: RunSliceSetLane,
) -> None:
    # GIVEN Bug past its slice borrowing the slack, and a
    # Feature ticket there moving into Bug
    run = run_slice_set_lane(
        "ticket-1",
        "Bug",
        "token-1",
        slice_set_lane_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, THREE_SEAT_VIEW, ""),
        HookResult(0, slice_count(3, 2, 1), ""),
        HookResult(0, "Feature\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == (
        "set-lane refused: lane 'Bug' has no room in 'In Progress'\n"
    )
    assert "fake-set-lane" not in run.called_hooks
    assert run.set_lane_env == {}


class SliceSetLaneExpediteCase(NamedTuple):
    case_name: str
    count_stdout: str
    expected_exit_code: int
    expected_output: str


def _slice_set_lane_expedite_case_id(case: SliceSetLaneExpediteCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        SliceSetLaneExpediteCase(
            case_name="expedite_total_below_one",
            count_stdout=_expedite_slice_count(1, 0, 1),
            expected_exit_code=0,
            expected_output="ticket-1\n",
        ),
        SliceSetLaneExpediteCase(
            case_name="expedite_total_at_one",
            count_stdout=_expedite_slice_count(1, 1, 1),
            expected_exit_code=2,
            expected_output="set-lane refused: lane 'Expedite' is at its limit\n",
        ),
    ],
    ids=_slice_set_lane_expedite_case_id,
)
def test_set_lane_into_expedite_lane_with_slices(
    run_slice_set_lane: RunSliceSetLane, case: SliceSetLaneExpediteCase
) -> None:
    # WHEN
    run = run_slice_set_lane(
        "ticket-1",
        "Expedite",
        "token-1",
        slice_set_lane_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, EXPEDITE_SLICE_VIEW, ""),
        HookResult(0, case.count_stdout, ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == case.expected_exit_code
    assert run.result.output == case.expected_output
    if case.expected_exit_code == 0:
        assert run.result.exception is None
    else:
        assert "fake-set-lane" not in run.called_hooks


class SliceSetLaneDeescalationCase(NamedTuple):
    case_name: str
    count_stdout: str
    expected_exit_code: int
    expected_output: str


def _slice_set_lane_deescalation_case_id(
    case: SliceSetLaneDeescalationCase,
) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        SliceSetLaneDeescalationCase(
            case_name="allowed_at_bare_limit_with_slack_room",
            count_stdout=_expedite_slice_count(1, 1, 1),
            expected_exit_code=0,
            expected_output="ticket-1\n",
        ),
        SliceSetLaneDeescalationCase(
            case_name="refused_at_hard_cap",
            count_stdout=_expedite_slice_count(2, 1, 2),
            expected_exit_code=2,
            expected_output="set-lane refused: 'In Progress' is at its limit\n",
        ),
    ],
    ids=_slice_set_lane_deescalation_case_id,
)
def test_set_lane_deescalation_with_slices_uses_hard_cap(
    run_slice_set_lane: RunSliceSetLane,
    case: SliceSetLaneDeescalationCase,
) -> None:
    # GIVEN an expedite ticket in In Progress, whose
    # dedicated WIP is 1 with slack 1, so the hard cap
    # is 2 (EXPEDITE_SLICE_VIEW): de-escalation raises
    # the counted WIP by one (design 025) and needs
    # room under the hard cap, not the bare limit
    # WHEN
    run = run_slice_set_lane(
        "ticket-1",
        "Bug",
        "token-1",
        slice_set_lane_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, EXPEDITE_SLICE_VIEW, ""),
        HookResult(0, case.count_stdout, ""),
        HookResult(0, "Expedite\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == case.expected_exit_code
    assert run.result.output == case.expected_output
    if case.expected_exit_code == 0:
        assert run.result.exception is None
        assert run.set_lane_env == {
            "WORKPULL_TICKET": "ticket-1",
            "WORKPULL_LANE": "Bug",
            "WORKPULL_TOKEN": "token-1",
        }
    else:
        assert "fake-set-lane" not in run.called_hooks
        assert run.set_lane_env == {}


RunSliceCount = Callable[[str, dict[str, str], HookResult, HookResult], Result]


def slice_count_env() -> dict[str, str]:
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-describe"
    env["COUNT_HOOK"] = "fake-count"
    return env


@pytest.fixture
def run_slice_count(runner: CliRunner) -> RunSliceCount:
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
            cli, ["count", state], env=env, obj={"run_hook": _fake_run_hook}
        )

    return _run


class SliceCountCase(NamedTuple):
    case_name: str
    state: str
    count_stdout: str
    expected_output: str


def _slice_count_case_id(case: SliceCountCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        SliceCountCase(
            case_name="working_state_with_borrowing",
            state="In Progress",
            count_stdout=slice_count(3, 2, 1),
            expected_output=(
                "count = 3\n"
                'lanes = {"Bug" = 2, "Feature" = 1}\n'
                "slack_borrowed = 1\n"
                "lane_slack_borrowed = 0\n"
            ),
        ),
        SliceCountCase(
            case_name="working_state_without_borrowing",
            state="In Progress",
            count_stdout=slice_count(2, 1, 1),
            expected_output=(
                "count = 2\n"
                'lanes = {"Bug" = 1, "Feature" = 1}\n'
                "slack_borrowed = 0\n"
                "lane_slack_borrowed = 0\n"
            ),
        ),
        SliceCountCase(
            case_name="first_state_has_no_borrowed_figure",
            state="Backlog",
            count_stdout=slice_count(2, 1, 1),
            expected_output=("count = 2\n" 'lanes = {"Bug" = 1, "Feature" = 1}\n'),
        ),
        SliceCountCase(
            case_name="terminal_state_has_no_borrowed_figure",
            state="Done",
            count_stdout=slice_count(2, 1, 1),
            expected_output=("count = 2\n" 'lanes = {"Bug" = 1, "Feature" = 1}\n'),
        ),
        SliceCountCase(
            case_name="hook_lanes_out_of_swimlane_order",
            state="In Progress",
            count_stdout='count = 3\nlanes = {"Feature" = 1, "Bug" = 2}\n',
            expected_output=(
                "count = 3\n"
                'lanes = {"Bug" = 2, "Feature" = 1}\n'
                "slack_borrowed = 1\n"
                "lane_slack_borrowed = 0\n"
            ),
        ),
        SliceCountCase(
            case_name="hook_lanes_out_of_swimlane_order_first_state",
            state="Backlog",
            count_stdout='count = 2\nlanes = {"Feature" = 1, "Bug" = 1}\n',
            expected_output=("count = 2\n" 'lanes = {"Bug" = 1, "Feature" = 1}\n'),
        ),
        SliceCountCase(
            case_name="hook_lanes_out_of_swimlane_order_terminal_state",
            state="Done",
            count_stdout='count = 2\nlanes = {"Feature" = 1, "Bug" = 1}\n',
            expected_output=("count = 2\n" 'lanes = {"Bug" = 1, "Feature" = 1}\n'),
        ),
    ],
    ids=_slice_count_case_id,
)
def test_count_with_capacities_reports_borrowed_slack(
    run_slice_count: RunSliceCount, case: SliceCountCase
) -> None:
    # WHEN
    result = run_slice_count(
        case.state,
        slice_count_env(),
        HookResult(0, SLICE_VIEW, ""),
        HookResult(0, case.count_stdout, ""),
    )
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert result.output == case.expected_output
