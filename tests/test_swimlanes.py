"""Tests for swimlanes (design 022), through Click's runner."""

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


LANE_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]
default_lane = "Feature"

[transitions]
Backlog = "In Progress"
"In Progress" = "Done"

[wip_limits]
Backlog = {work = inf, wait = 3}
"In Progress" = {work = 3, wait = 2}
Done = {work = inf, wait = inf}

[lane_limits]
Bug = {work = 1, wait = 1}
Feature = {work = 2, wait = 1}
"""

LANE_VIEW_NORMALIZED = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]
default_lane = "Feature"

[transitions]
"Backlog" = "In Progress"
"In Progress" = "Done"

[wip_limits]
"Backlog" = {work = inf, wait = 3}
"In Progress" = {work = 3, wait = 2}
"Done" = {work = inf, wait = inf}

[lane_limits]
"Bug" = {work = 1, wait = 1}
"Feature" = {work = 2, wait = 1}"""

NO_DEFAULT_LANE_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]

[transitions]
Backlog = "In Progress"
"In Progress" = "Done"

[wip_limits]
Backlog = {work = inf, wait = 3}
"In Progress" = {work = 3, wait = 2}
Done = {work = inf, wait = inf}

[lane_limits]
Bug = {work = 1, wait = 1}
Feature = {work = 2, wait = 1}
"""

MULTI_LANE_VIEW = """states = ["Backlog", "In Progress", "Review", "Done"]
swimlanes = ["Bug", "Feature"]
default_lane = "Feature"

[transitions]
Backlog = "In Progress"
"In Progress" = "Review"
Review = "Done"

[wip_limits]
Backlog = {work = inf, wait = 3}
"In Progress" = {work = 2, wait = 1}
Review = {work = 2, wait = 1}
Done = {work = inf, wait = inf}

[lane_limits]
Bug = {work = 1, wait = 1}
Feature = {work = 3, wait = 1}
"""

LANE_FREE_VIEW = """states = ["Backlog", "Done"]

[transitions]
Backlog = "Done"

[wip_limits]
Backlog = {work = inf, wait = 3}
Done = {work = inf, wait = inf}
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


def test_describe_with_swimlanes_happy_path(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 0, "output": LANE_VIEW_NORMALIZED}
    # WHEN
    result = run_describe(describe_env(), HookResult(0, LANE_VIEW, ""))
    # THEN
    assert result.exception is None
    actual: DescribeOutcome = {
        "exit_code": result.exit_code,
        "output": result.output.strip(),
    }
    assert expected == actual
    parsed = tomllib.loads(result.output)
    assert parsed["swimlanes"] == ["Bug", "Feature"]
    assert parsed["default_lane"] == "Feature"
    assert parsed["lane_limits"] == {
        "Bug": {"work": 1, "wait": 1},
        "Feature": {"work": 2, "wait": 1},
    }


def test_describe_swimlanes_without_default_lane(run_describe: RunDescribe) -> None:
    # GIVEN
    body = """states = ["Backlog", "Done"]
swimlanes = ["Bug"]

[transitions]
Backlog = "Done"

[wip_limits]
Backlog = {work = inf, wait = 3}
Done = {work = inf, wait = inf}

[lane_limits]
Bug = {work = 1, wait = 1}
"""
    expected_output = """states = ["Backlog", "Done"]
swimlanes = ["Bug"]

[transitions]
"Backlog" = "Done"

[wip_limits]
"Backlog" = {work = inf, wait = 3}
"Done" = {work = inf, wait = inf}

[lane_limits]
"Bug" = {work = 1, wait = 1}"""
    # WHEN
    result = run_describe(describe_env(), HookResult(0, body, ""))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert result.output.strip() == expected_output


def test_describe_no_working_states_lanes_gate_nothing(
    run_describe: RunDescribe,
) -> None:
    # GIVEN
    body = """states = ["Backlog", "Done"]
swimlanes = ["Bug", "Feature"]

[transitions]
Backlog = "Done"

[wip_limits]
Backlog = {work = inf, wait = 3}
Done = {work = inf, wait = inf}

[lane_limits]
Bug = {work = 5, wait = 5}
Feature = {work = 7, wait = 7}
"""
    # WHEN
    result = run_describe(describe_env(), HookResult(0, body, ""))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    parsed = tomllib.loads(result.output)
    assert parsed["lane_limits"] == {
        "Bug": {"work": 5, "wait": 5},
        "Feature": {"work": 7, "wait": 7},
    }


def test_describe_lane_limit_above_one_state_limit_accepted_when_sums_match(
    run_describe: RunDescribe,
) -> None:
    # GIVEN
    body = """states = ["Backlog", "In Progress", "Review", "Done"]
swimlanes = ["Bug", "Feature"]

[transitions]
Backlog = "In Progress"
"In Progress" = "Review"
Review = "Done"

[wip_limits]
Backlog = {work = inf, wait = 3}
"In Progress" = {work = 2, wait = 1}
Review = {work = 2, wait = 1}
Done = {work = inf, wait = inf}

[lane_limits]
Bug = {work = 3, wait = 1}
Feature = {work = 1, wait = 1}
"""
    # WHEN
    result = run_describe(describe_env(), HookResult(0, body, ""))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0


class DescribeInvalidCase(NamedTuple):
    case_name: str
    body: str
    expected_output: str


def _describe_invalid_case_id(case: DescribeInvalidCase) -> str:
    return case.case_name


_KEYS_MESSAGE = (
    "invalid describe output: describe output must contain states, "
    "transitions, and wip_limits, and may contain swimlanes, "
    "default_lane, and lane_limits\n"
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
            expected_output=_KEYS_MESSAGE,
        ),
        DescribeInvalidCase(
            case_name="missing_states_key",
            body="""transitions = {}
wip_limits = {}
""",
            expected_output=_KEYS_MESSAGE,
        ),
        DescribeInvalidCase(
            case_name="swimlanes_not_a_list",
            body=LANE_FREE_VIEW.replace(
                'states = ["Backlog", "Done"]',
                'states = ["Backlog", "Done"]\nswimlanes = "Bug"',
            ),
            expected_output=(
                "invalid describe output: swimlanes must be a non-empty list\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="swimlanes_empty",
            body=LANE_FREE_VIEW.replace(
                'states = ["Backlog", "Done"]',
                'states = ["Backlog", "Done"]\nswimlanes = []',
            ),
            expected_output=(
                "invalid describe output: swimlanes must be a non-empty list\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="swimlane_not_a_string",
            body=LANE_FREE_VIEW.replace(
                'states = ["Backlog", "Done"]',
                'states = ["Backlog", "Done"]\nswimlanes = [1]',
            ),
            expected_output="invalid describe output: invalid swimlane name: 1\n",
        ),
        DescribeInvalidCase(
            case_name="swimlane_unhashable",
            body=LANE_FREE_VIEW.replace(
                'states = ["Backlog", "Done"]',
                'states = ["Backlog", "Done"]\nswimlanes = [{a = 1}]',
            ),
            expected_output=(
                "invalid describe output: invalid swimlane name: {'a': 1}\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="swimlanes_duplicate",
            body=LANE_FREE_VIEW.replace(
                'states = ["Backlog", "Done"]',
                'states = ["Backlog", "Done"]\nswimlanes = ["Bug", "Bug"]',
            ),
            expected_output="invalid describe output: swimlanes must be unique\n",
        ),
        DescribeInvalidCase(
            case_name="swimlane_bad_characters",
            body=LANE_FREE_VIEW.replace(
                'states = ["Backlog", "Done"]',
                'states = ["Backlog", "Done"]\nswimlanes = ["Bug; rm"]',
            ),
            expected_output=(
                "invalid describe output: invalid swimlane name: 'Bug; rm'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="swimlane_whitespace_padded",
            body=LANE_FREE_VIEW.replace(
                'states = ["Backlog", "Done"]',
                'states = ["Backlog", "Done"]\nswimlanes = ["Bug "]',
            ),
            expected_output="invalid describe output: invalid swimlane name: 'Bug '\n",
        ),
        DescribeInvalidCase(
            case_name="default_lane_without_swimlanes",
            body=LANE_FREE_VIEW.replace(
                'states = ["Backlog", "Done"]',
                'states = ["Backlog", "Done"]\ndefault_lane = "Bug"',
            ),
            expected_output=(
                "invalid describe output: default_lane requires swimlanes\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="default_lane_not_a_string",
            body=LANE_FREE_VIEW.replace(
                'states = ["Backlog", "Done"]',
                'states = ["Backlog", "Done"]\nswimlanes = ["Bug"]\ndefault_lane = 1',
            ),
            expected_output="invalid describe output: invalid default_lane: 1\n",
        ),
        DescribeInvalidCase(
            case_name="default_lane_not_declared",
            body=LANE_FREE_VIEW.replace(
                'states = ["Backlog", "Done"]',
                'states = ["Backlog", "Done"]\nswimlanes = ["Bug"]\n'
                'default_lane = "Feature"',
            ),
            expected_output=(
                "invalid describe output: default_lane is not in "
                "swimlanes: 'Feature'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limits_without_swimlanes",
            body="""states = ["Backlog", "Done"]

[transitions]
Backlog = "Done"

[wip_limits]
Backlog = {work = inf, wait = 3}
Done = {work = inf, wait = inf}

[lane_limits]
Bug = {work = 1, wait = 1}
""",
            expected_output=(
                "invalid describe output: lane_limits requires swimlanes\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limits_missing_when_swimlanes_declared",
            body=LANE_VIEW.replace(
                "[lane_limits]\nBug = {work = 1, wait = 1}\n"
                "Feature = {work = 2, wait = 1}\n",
                "",
            ),
            expected_output=(
                "invalid describe output: lane_limits is required when "
                "swimlanes are declared\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limits_not_a_table",
            body=LANE_VIEW.replace(
                'default_lane = "Feature"',
                'default_lane = "Feature"\nlane_limits = "Bug"',
            ).replace(
                "[lane_limits]\nBug = {work = 1, wait = 1}\n"
                "Feature = {work = 2, wait = 1}\n",
                "",
            ),
            expected_output=("invalid describe output: lane_limits must be a table\n"),
        ),
        DescribeInvalidCase(
            case_name="lane_limits_missing_a_lane",
            body=LANE_VIEW.replace("Feature = {work = 2, wait = 1}\n", ""),
            expected_output=(
                "invalid describe output: lane_limits must contain "
                "exactly one entry per swimlane\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limits_extra_lane",
            body=LANE_VIEW.replace(
                "Feature = {work = 2, wait = 1}",
                "Feature = {work = 2, wait = 1}\nOther = {work = 1, wait = 1}",
            ),
            expected_output=(
                "invalid describe output: lane_limits must contain "
                "exactly one entry per swimlane\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limits_entry_not_a_table",
            body=LANE_VIEW.replace("Bug = {work = 1, wait = 1}", "Bug = 1"),
            expected_output=(
                "invalid describe output: invalid lane_limits: 'Bug' -> 1\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limits_entry_missing_wait",
            body=LANE_VIEW.replace("Bug = {work = 1, wait = 1}", "Bug = {work = 1}"),
            expected_output=(
                "invalid describe output: lane_limits for 'Bug' must "
                "contain exactly work and wait\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limits_entry_extra_field",
            body=LANE_VIEW.replace(
                "Bug = {work = 1, wait = 1}",
                "Bug = {work = 1, wait = 1, extra = 1}",
            ),
            expected_output=(
                "invalid describe output: lane_limits for 'Bug' must "
                "contain exactly work and wait\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limit_zero",
            body=LANE_VIEW.replace(
                "Bug = {work = 1, wait = 1}", "Bug = {work = 0, wait = 1}"
            ),
            expected_output=(
                "invalid describe output: invalid wip_limit: 'Bug' " "-> work 0\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limit_bool",
            body=LANE_VIEW.replace(
                "Bug = {work = 1, wait = 1}", "Bug = {work = true, wait = 1}"
            ),
            expected_output=(
                "invalid describe output: invalid wip_limit: 'Bug' " "-> work True\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limit_finite_float",
            body=LANE_VIEW.replace(
                "Bug = {work = 1, wait = 1}", "Bug = {work = 1.5, wait = 1}"
            ),
            expected_output=(
                "invalid describe output: invalid wip_limit: 'Bug' " "-> work 1.5\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limit_string",
            body=LANE_VIEW.replace(
                "Bug = {work = 1, wait = 1}", 'Bug = {work = "one", wait = 1}'
            ),
            expected_output=(
                "invalid describe output: invalid wip_limit: 'Bug' " "-> work 'one'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limit_inf",
            body=LANE_VIEW.replace(
                "Bug = {work = 1, wait = 1}", "Bug = {work = inf, wait = 1}"
            ),
            expected_output=(
                "invalid describe output: wip_limit must be finite when "
                "swimlanes are declared: 'Bug' -> work\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="working_state_work_inf_with_lanes",
            body=LANE_VIEW.replace(
                '"In Progress" = {work = 3, wait = 2}',
                '"In Progress" = {work = inf, wait = 2}',
            ),
            expected_output=(
                "invalid describe output: wip_limit must be finite when "
                "swimlanes are declared: 'In Progress' -> work\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="working_state_wait_inf_with_lanes",
            body=LANE_VIEW.replace(
                '"In Progress" = {work = 3, wait = 2}',
                '"In Progress" = {work = 3, wait = inf}',
            ),
            expected_output=(
                "invalid describe output: wip_limit must be finite when "
                "swimlanes are declared: 'In Progress' -> wait\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_work_sum_mismatch",
            body=LANE_VIEW.replace(
                "Bug = {work = 1, wait = 1}", "Bug = {work = 2, wait = 1}"
            ),
            expected_output=(
                "invalid describe output: sum of lane work limits (4) "
                "must equal sum of working-state work limits (3)\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_wait_sum_mismatch",
            body=LANE_VIEW.replace(
                "Feature = {work = 2, wait = 1}",
                "Feature = {work = 2, wait = 2}",
            ),
            expected_output=(
                "invalid describe output: sum of lane wait limits (3) "
                "must equal sum of working-state wait limits (2)\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="wip_entry_with_lanes_table_rejected",
            body=LANE_VIEW.replace(
                '"In Progress" = {work = 3, wait = 2}',
                '"In Progress" = {work = 3, wait = 2, '
                "lanes = {Bug = {work = 1, wait = 1}}}",
            ),
            expected_output=(
                "invalid describe output: wip_limits for 'In Progress' "
                "must contain exactly work and wait\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="wip_entry_extra_field",
            body=LANE_VIEW.replace(
                "Backlog = {work = inf, wait = 3}",
                "Backlog = {work = inf, wait = 3, extra = 1}",
            ),
            expected_output=(
                "invalid describe output: wip_limits for 'Backlog' must "
                "contain exactly work and wait\n"
            ),
        ),
    ],
    ids=_describe_invalid_case_id,
)
def test_describe_invalid_swimlane_output(
    run_describe: RunDescribe, case: DescribeInvalidCase
) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "output": case.expected_output}
    # WHEN
    result = run_describe(describe_env(), HookResult(0, case.body, ""))
    # THEN
    actual: DescribeOutcome = {"exit_code": result.exit_code, "output": result.output}
    assert expected == actual


RunCount = Callable[[str, dict[str, str], HookResult, HookResult], Result]

LANE_COUNT = (
    "wait = 2\nwork = 3\n"
    'lanes = {"Bug" = {work = 1, wait = 1}, "Feature" = {work = 2, wait = 1}}\n'
)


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


def test_count_with_lane_breakdown_happy_path(run_count: RunCount) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 0, "output": LANE_COUNT.strip()}
    # WHEN
    result = run_count(
        "In Progress",
        count_env(),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, LANE_COUNT, ""),
    )
    # THEN
    assert result.exception is None
    actual: DescribeOutcome = {
        "exit_code": result.exit_code,
        "output": result.stdout.strip(),
    }
    assert expected == actual


def test_count_lane_arithmetic_is_trusted_not_summed(
    run_count: RunCount,
) -> None:
    # GIVEN
    body = (
        "wait = 9\nwork = 9\n"
        'lanes = {"Bug" = {work = 1, wait = 1}, "Feature" = {work = 2, wait = 1}}\n'
    )
    # WHEN
    result = run_count(
        "In Progress",
        count_env(),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, body, ""),
    )
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert result.stdout.strip() == body.strip()


class CountLaneCase(NamedTuple):
    case_name: str
    state: str
    describe_stdout: str
    count_stdout: str
    expected_exit_code: int


def _count_lane_case_id(case: CountLaneCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        CountLaneCase(
            case_name="breakdown_missing_when_lanes_declared",
            state="In Progress",
            describe_stdout=LANE_VIEW,
            count_stdout="wait = 2\nwork = 3\n",
            expected_exit_code=2,
        ),
        CountLaneCase(
            case_name="breakdown_rejected_when_no_lanes_declared",
            state="In Progress",
            describe_stdout=LANE_FREE_VIEW,
            count_stdout=LANE_COUNT,
            expected_exit_code=2,
        ),
        CountLaneCase(
            case_name="breakdown_missing_a_lane",
            state="In Progress",
            describe_stdout=LANE_VIEW,
            count_stdout=(
                "wait = 2\nwork = 3\n" 'lanes = {"Bug" = {work = 1, wait = 1}}\n'
            ),
            expected_exit_code=2,
        ),
        CountLaneCase(
            case_name="breakdown_extra_lane",
            state="In Progress",
            describe_stdout=LANE_VIEW,
            count_stdout=(
                "wait = 2\nwork = 3\n"
                'lanes = {"Bug" = {work = 1, wait = 1}, '
                '"Feature" = {work = 2, wait = 1}, '
                '"Other" = {work = 0, wait = 0}}\n'
            ),
            expected_exit_code=2,
        ),
        CountLaneCase(
            case_name="breakdown_empty_when_lanes_declared",
            state="In Progress",
            describe_stdout=LANE_VIEW,
            count_stdout="wait = 2\nwork = 3\nlanes = {}\n",
            expected_exit_code=2,
        ),
        CountLaneCase(
            case_name="lane_free_two_line_count_still_accepted",
            state="In Progress",
            describe_stdout=LANE_FREE_VIEW,
            count_stdout="wait = 2\nwork = 3\n",
            expected_exit_code=0,
        ),
        CountLaneCase(
            case_name="first_state_two_line_count_rejected",
            state="Backlog",
            describe_stdout=LANE_VIEW,
            count_stdout="wait = 2\nwork = 3\n",
            expected_exit_code=2,
        ),
        CountLaneCase(
            case_name="first_state_full_breakdown_accepted",
            state="Backlog",
            describe_stdout=LANE_VIEW,
            count_stdout=LANE_COUNT,
            expected_exit_code=0,
        ),
    ],
    ids=_count_lane_case_id,
)
def test_count_lane_breakdown_conditional_on_describe(
    run_count: RunCount, case: CountLaneCase
) -> None:
    # GIVEN
    expected_exit_code = case.expected_exit_code
    # WHEN
    result = run_count(
        case.state,
        count_env(),
        HookResult(0, case.describe_stdout, ""),
        HookResult(0, case.count_stdout, ""),
    )
    # THEN
    if expected_exit_code == 0:
        assert result.exception is None
        assert result.stdout.strip() == case.count_stdout.strip()
    else:
        assert result.stdout.strip() == ""
    assert result.exit_code == expected_exit_code


class CountShapeCase(NamedTuple):
    case_name: str
    count_stdout: str


def _count_shape_case_id(case: CountShapeCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        CountShapeCase(
            case_name="lanes_not_a_table",
            count_stdout='wait = 2\nwork = 3\nlanes = "Bug"\n',
        ),
        CountShapeCase(
            case_name="lane_entry_not_a_table",
            count_stdout='wait = 2\nwork = 3\nlanes = {"Bug" = 1}\n',
        ),
        CountShapeCase(
            case_name="lane_entry_missing_wait",
            count_stdout='wait = 2\nwork = 3\nlanes = {"Bug" = {work = 1}}\n',
        ),
        CountShapeCase(
            case_name="lane_entry_extra_field",
            count_stdout=(
                'wait = 2\nwork = 3\nlanes = {"Bug" = {work = 1, wait = 1, '
                "extra = 1}}\n"
            ),
        ),
        CountShapeCase(
            case_name="lane_work_bool",
            count_stdout=(
                'wait = 2\nwork = 3\nlanes = {"Bug" = {work = true, wait = 1}}\n'
            ),
        ),
        CountShapeCase(
            case_name="lane_wait_negative",
            count_stdout=(
                'wait = 2\nwork = 3\nlanes = {"Bug" = {work = 1, wait = -1}}\n'
            ),
        ),
        CountShapeCase(
            case_name="lane_work_string",
            count_stdout=(
                'wait = 2\nwork = 3\nlanes = {"Bug" = {work = "1", wait = 1}}\n'
            ),
        ),
        CountShapeCase(
            case_name="lane_wait_float",
            count_stdout=(
                'wait = 2\nwork = 3\nlanes = {"Bug" = {work = 1, wait = 1.5}}\n'
            ),
        ),
    ],
    ids=_count_shape_case_id,
)
def test_count_invalid_lane_breakdown_shape(
    run_count: RunCount, case: CountShapeCase
) -> None:
    # GIVEN
    env = count_env()
    env.pop("DESCRIBE_HOOK", None)
    # WHEN
    result = run_count(
        "In Progress",
        env,
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, case.count_stdout, ""),
    )
    # THEN
    assert result.exit_code == 2
    assert result.stdout.strip() == ""


def test_count_without_describe_hook_validates_shape_only(
    run_count: RunCount,
) -> None:
    # GIVEN
    env = count_env()
    env.pop("DESCRIBE_HOOK", None)
    # WHEN
    result = run_count(
        "In Progress",
        env,
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, LANE_COUNT, ""),
    )
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert result.stdout.strip() == LANE_COUNT.strip()


class CountDescribeFailureCase(NamedTuple):
    case_name: str
    describe_result: HookResult
    expected_exit_code: int


def _count_describe_failure_case_id(case: CountDescribeFailureCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        CountDescribeFailureCase(
            case_name="failing_describe_hook",
            describe_result=HookResult(3, "", ""),
            expected_exit_code=3,
        ),
        CountDescribeFailureCase(
            case_name="invalid_describe_toml",
            describe_result=HookResult(0, "wait = \n", ""),
            expected_exit_code=2,
        ),
        CountDescribeFailureCase(
            case_name="invalid_describe_output",
            describe_result=HookResult(
                0,
                """states = ["Backlog", "Done"]

[transitions]
Backlog = "Backlog"

[wip_limits]
Backlog = {work = inf, wait = 3}
Done = {work = inf, wait = inf}
""",
                "",
            ),
            expected_exit_code=2,
        ),
    ],
    ids=_count_describe_failure_case_id,
)
def test_count_describe_failure_has_no_decision(
    run_count: RunCount, case: CountDescribeFailureCase
) -> None:
    # WHEN
    result = run_count(
        "In Progress",
        count_env(),
        case.describe_result,
        HookResult(0, LANE_COUNT, ""),
    )
    # THEN
    assert result.exit_code == case.expected_exit_code
    assert result.stdout.strip() == ""


class LaneTransitionRun(NamedTuple):
    result: Result
    called_hooks: tuple[str, ...]


RunLaneTransition = Callable[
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
    LaneTransitionRun,
]

RunLaneCanTransition = Callable[
    [str, str, dict[str, str], HookResult, HookResult, HookResult, HookResult],
    LaneTransitionRun,
]


def lane_count(
    wait: int,
    work: int,
    bug_wait: int,
    bug_work: int,
    feature_wait: int,
    feature_work: int,
) -> str:
    return (
        f"wait = {wait}\nwork = {work}\n"
        f'lanes = {{"Bug" = {{work = {bug_work}, wait = {bug_wait}}}, '
        f'"Feature" = {{work = {feature_work}, wait = {feature_wait}}}}}\n'
    )


def lane_transition_env() -> dict[str, str]:
    env = dict(os.environ)
    env["GET_STATE_HOOK"] = "fake-get-state"
    env["DESCRIBE_HOOK"] = "fake-describe"
    env["COUNT_HOOK"] = "fake-count"
    env["GET_LANE_HOOK"] = "fake-get-lane"
    env["TRANSITION_HOOK"] = "fake-transition"
    env["SYSTEM_MOVE_HOOK"] = "fake-system-move"
    env.pop("LIST_WAITING_HOOK", None)
    return env


@pytest.fixture
def run_lane_transition(runner: CliRunner) -> RunLaneTransition:
    def _run(
        ticket: str,
        to_state: str,
        token: str,
        env: dict[str, str],
        get_state_result: HookResult,
        describe_result: HookResult,
        count_result: HookResult,
        get_lane_result: HookResult,
        transition_result: HookResult,
        system_move_result: HookResult,
    ) -> LaneTransitionRun:
        called_hooks: list[str] = []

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
                if hook_env != {"WORKPULL_STATE": to_state}:
                    return HookResult(1, "", "")
                return count_result
            if hook == env.get("GET_LANE_HOOK"):
                if hook_env != {"WORKPULL_TICKET": ticket}:
                    return HookResult(1, "", "")
                return get_lane_result
            if hook == env.get("TRANSITION_HOOK"):
                if hook_env != {
                    "WORKPULL_TICKET": ticket,
                    "WORKPULL_TO_STATE": to_state,
                    "WORKPULL_TOKEN": token,
                }:
                    return HookResult(1, "", "")
                return transition_result
            if hook == env.get("SYSTEM_MOVE_HOOK"):
                if hook_env != {
                    "WORKPULL_TICKET": transition_result.stdout.strip(),
                    "WORKPULL_TO_STATE": to_state,
                }:
                    return HookResult(1, "", "")
                return system_move_result
            return HookResult(1, "", "")

        result = runner.invoke(
            cli,
            ["transition", ticket, to_state, token],
            env=env,
            obj={"run_hook": _fake_run_hook},
        )
        return LaneTransitionRun(result=result, called_hooks=tuple(called_hooks))

    return _run


@pytest.fixture
def run_lane_can_transition(runner: CliRunner) -> RunLaneCanTransition:
    def _run(
        ticket: str,
        to_state: str,
        env: dict[str, str],
        get_state_result: HookResult,
        describe_result: HookResult,
        count_result: HookResult,
        get_lane_result: HookResult,
    ) -> LaneTransitionRun:
        called_hooks: list[str] = []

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
                if hook_env != {"WORKPULL_STATE": to_state}:
                    return HookResult(1, "", "")
                return count_result
            if hook == env.get("GET_LANE_HOOK"):
                if hook_env != {"WORKPULL_TICKET": ticket}:
                    return HookResult(1, "", "")
                return get_lane_result
            return HookResult(1, "", "")

        result = runner.invoke(
            cli,
            ["can-transition", ticket, to_state],
            env=env,
            obj={"run_hook": _fake_run_hook},
        )
        return LaneTransitionRun(result=result, called_hooks=tuple(called_hooks))

    return _run


def test_transition_with_lane_room_moves_immediately(
    run_lane_transition: RunLaneTransition,
) -> None:
    # WHEN
    run = run_lane_transition(
        "ticket-1",
        "In Progress",
        "token-1",
        lane_transition_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(1, 1, 0, 0, 0, 0), ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-get-lane") == 1
    assert run.called_hooks.count("fake-transition") == 1
    assert run.called_hooks.count("fake-system-move") == 1


class LaneTransitionRefusalCase(NamedTuple):
    case_name: str
    to_state: str
    count_stdout: str
    get_lane_result: HookResult
    expected_output: str
    expected_get_lane_calls: int


def _lane_transition_refusal_case_id(case: LaneTransitionRefusalCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        LaneTransitionRefusalCase(
            case_name="lane_wait_full",
            to_state="In Progress",
            count_stdout=lane_count(1, 1, 1, 0, 0, 0),
            get_lane_result=HookResult(0, "Bug\n", ""),
            expected_output=(
                "transition is not allowed: lane 'Bug' is at its wait limit\n"
            ),
            expected_get_lane_calls=1,
        ),
        LaneTransitionRefusalCase(
            case_name="state_wait_full_names_state_limit",
            to_state="In Progress",
            count_stdout=lane_count(2, 1, 0, 0, 0, 0),
            get_lane_result=HookResult(0, "Bug\n", ""),
            expected_output=(
                "transition is not allowed: 'In Progress' is at its " "wait limit\n"
            ),
            expected_get_lane_calls=0,
        ),
        LaneTransitionRefusalCase(
            case_name="unreachable_stays_generic",
            to_state="Done",
            count_stdout=lane_count(0, 0, 0, 0, 0, 0),
            get_lane_result=HookResult(0, "Bug\n", ""),
            expected_output="transition is not allowed\n",
            expected_get_lane_calls=0,
        ),
        LaneTransitionRefusalCase(
            case_name="no_lane_reported",
            to_state="In Progress",
            count_stdout=lane_count(1, 1, 0, 0, 0, 0),
            get_lane_result=HookResult(1, "", ""),
            expected_output="transition is not allowed: ticket reports no lane\n",
            expected_get_lane_calls=1,
        ),
        LaneTransitionRefusalCase(
            case_name="default_lane_cannot_start",
            to_state="In Progress",
            count_stdout=lane_count(1, 1, 0, 0, 0, 0),
            get_lane_result=HookResult(0, "Feature\n", ""),
            expected_output=(
                "transition is not allowed: ticket cannot start in "
                "the default lane\n"
            ),
            expected_get_lane_calls=1,
        ),
    ],
    ids=_lane_transition_refusal_case_id,
)
def test_transition_lane_refusals_name_blocking_limit(
    run_lane_transition: RunLaneTransition, case: LaneTransitionRefusalCase
) -> None:
    # WHEN
    run = run_lane_transition(
        "ticket-1",
        case.to_state,
        "token-1",
        lane_transition_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, case.count_stdout, ""),
        case.get_lane_result,
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == case.expected_output
    assert "fake-transition" not in run.called_hooks
    assert run.called_hooks.count("fake-get-lane") == case.expected_get_lane_calls


def test_transition_lane_work_full_waits_without_system_move(
    run_lane_transition: RunLaneTransition,
) -> None:
    # WHEN
    run = run_lane_transition(
        "ticket-1",
        "In Progress",
        "token-1",
        lane_transition_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(1, 1, 0, 1, 0, 0), ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-transition") == 1
    assert "fake-system-move" not in run.called_hooks


class GetLaneFailureCase(NamedTuple):
    case_name: str
    get_lane_hook_set: bool
    get_lane_result: HookResult
    expected_output: str


def _get_lane_failure_case_id(case: GetLaneFailureCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        GetLaneFailureCase(
            case_name="missing_get_lane_hook",
            get_lane_hook_set=False,
            get_lane_result=HookResult(0, "Bug\n", ""),
            expected_output="GET_LANE_HOOK is not set\n",
        ),
        GetLaneFailureCase(
            case_name="empty_lane_output",
            get_lane_hook_set=True,
            get_lane_result=HookResult(0, "", ""),
            expected_output="get-lane hook returned no lane\n",
        ),
        GetLaneFailureCase(
            case_name="undeclared_lane",
            get_lane_hook_set=True,
            get_lane_result=HookResult(0, "Other\n", ""),
            expected_output=(
                "get-lane hook returned a lane not in describe: 'Other'\n"
            ),
        ),
    ],
    ids=_get_lane_failure_case_id,
)
def test_transition_get_lane_contract_breaks(
    run_lane_transition: RunLaneTransition, case: GetLaneFailureCase
) -> None:
    # GIVEN
    env = lane_transition_env()
    if not case.get_lane_hook_set:
        env.pop("GET_LANE_HOOK", None)
    # WHEN
    run = run_lane_transition(
        "ticket-1",
        "In Progress",
        "token-1",
        env,
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(1, 1, 0, 0, 0, 0), ""),
        case.get_lane_result,
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == case.expected_output
    assert "fake-transition" not in run.called_hooks


def test_transition_missing_lane_breakdown_on_decision_path(
    run_lane_transition: RunLaneTransition,
) -> None:
    # WHEN
    run = run_lane_transition(
        "ticket-1",
        "In Progress",
        "token-1",
        lane_transition_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, "wait = 1\nwork = 1\n", ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == "invalid count output: invalid lanes breakdown\n"
    assert "fake-transition" not in run.called_hooks


def test_transition_lane_free_backend_never_calls_get_lane(
    run_lane_transition: RunLaneTransition,
) -> None:
    # GIVEN
    lane_free_view = """states = ["Backlog", "In Progress", "Done"]

[transitions]
Backlog = "In Progress"
"In Progress" = "Done"

[wip_limits]
Backlog = {work = inf, wait = 3}
"In Progress" = {work = 3, wait = 2}
Done = {work = inf, wait = inf}
"""
    # WHEN
    run = run_lane_transition(
        "ticket-1",
        "In Progress",
        "token-1",
        lane_transition_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, lane_free_view, ""),
        HookResult(0, "wait = 1\nwork = 1\n", ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert "fake-get-lane" not in run.called_hooks
    assert run.called_hooks.count("fake-system-move") == 1


def test_transition_lane_free_state_full_names_state_limit(
    run_lane_transition: RunLaneTransition,
) -> None:
    # GIVEN
    lane_free_view = """states = ["Backlog", "In Progress", "Done"]

[transitions]
Backlog = "In Progress"
"In Progress" = "Done"

[wip_limits]
Backlog = {work = inf, wait = 3}
"In Progress" = {work = 3, wait = 2}
Done = {work = inf, wait = inf}
"""
    # WHEN
    run = run_lane_transition(
        "ticket-1",
        "In Progress",
        "token-1",
        lane_transition_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, lane_free_view, ""),
        HookResult(0, "wait = 2\nwork = 1\n", ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == (
        "transition is not allowed: 'In Progress' is at its wait limit\n"
    )
    assert "fake-get-lane" not in run.called_hooks


def test_transition_default_lane_past_first_state_moves(
    run_lane_transition: RunLaneTransition,
) -> None:
    # A started ticket in the default lane is unreachable
    # through core moves; backend-reported state can still
    # present one. The blocker bars starting in the default
    # lane, so a later transition still moves.
    # WHEN
    run = run_lane_transition(
        "ticket-1",
        "Done",
        "token-1",
        lane_transition_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(0, 0, 0, 0, 0, 0), ""),
        HookResult(0, "Feature\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-transition") == 1
    assert run.called_hooks.count("fake-system-move") == 1
    assert "fake-get-lane" not in run.called_hooks


def test_transition_without_default_lane_moves_from_first_state(
    run_lane_transition: RunLaneTransition,
) -> None:
    # WHEN
    run = run_lane_transition(
        "ticket-1",
        "In Progress",
        "token-1",
        lane_transition_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, NO_DEFAULT_LANE_VIEW, ""),
        HookResult(0, lane_count(1, 1, 0, 0, 0, 0), ""),
        HookResult(0, "Feature\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-transition") == 1
    assert run.called_hooks.count("fake-system-move") == 1


def test_claim_in_default_lane_then_set_lane_then_transition(
    runner: CliRunner,
) -> None:
    # GIVEN
    env = lane_transition_env()
    env["CLAIM_TICKET_HOOK"] = "fake-claim-ticket"
    env["SET_LANE_HOOK"] = "fake-set-lane"
    ticket_lane = {"lane": "Feature"}
    called_hooks: list[str] = []

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        called_hooks.append(hook)
        if hook == "fake-claim-ticket":
            if hook_env != {"WORKPULL_STATE": "Backlog"}:
                return HookResult(1, "", "")
            return HookResult(0, 'ticket = "ticket-1"\ntoken = "token-1"\n', "")
        if hook == "fake-get-state":
            if hook_env != {"WORKPULL_TICKET": "ticket-1"}:
                return HookResult(1, "", "")
            return HookResult(0, "Backlog\n", "")
        if hook == "fake-describe":
            if hook_env != {}:
                return HookResult(1, "", "")
            return HookResult(0, LANE_VIEW, "")
        if hook == "fake-count":
            if set(hook_env) != {"WORKPULL_STATE"}:
                return HookResult(1, "", "")
            return HookResult(0, lane_count(0, 0, 0, 0, 0, 0), "")
        if hook == "fake-get-lane":
            if hook_env != {"WORKPULL_TICKET": "ticket-1"}:
                return HookResult(1, "", "")
            return HookResult(0, ticket_lane["lane"] + "\n", "")
        if hook == "fake-set-lane":
            if hook_env != {
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_LANE": "Bug",
                "WORKPULL_TOKEN": "token-1",
            }:
                return HookResult(1, "", "")
            ticket_lane["lane"] = "Bug"
            return HookResult(0, "ticket-1\n", "")
        if hook == "fake-transition":
            if hook_env != {
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TO_STATE": "In Progress",
                "WORKPULL_TOKEN": "token-1",
            }:
                return HookResult(1, "", "")
            return HookResult(0, "ticket-1\n", "")
        if hook == "fake-system-move":
            if hook_env != {
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TO_STATE": "In Progress",
            }:
                return HookResult(1, "", "")
            return HookResult(0, "ticket-1\n", "")
        return HookResult(1, "", "")

    # WHEN
    claim = runner.invoke(
        cli, ["claim-ticket", "Backlog"], env=env, obj={"run_hook": _fake_run_hook}
    )
    blocked = runner.invoke(
        cli,
        ["transition", "ticket-1", "In Progress", "token-1"],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    set_lane = runner.invoke(
        cli,
        ["set-lane", "ticket-1", "Bug", "token-1"],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    moved = runner.invoke(
        cli,
        ["transition", "ticket-1", "In Progress", "token-1"],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    # THEN
    assert claim.exception is None
    assert claim.exit_code == 0
    assert claim.output == 'ticket = "ticket-1"\ntoken = "token-1"\n'
    assert blocked.exit_code == 2
    assert blocked.output == (
        "transition is not allowed: ticket cannot start in the default lane\n"
    )
    assert set_lane.exception is None
    assert set_lane.exit_code == 0
    assert set_lane.output == "ticket-1\n"
    assert moved.exception is None
    assert moved.exit_code == 0
    assert moved.output == "ticket-1\n"
    assert called_hooks.count("fake-claim-ticket") == 1
    assert called_hooks.count("fake-set-lane") == 1
    assert called_hooks.count("fake-transition") == 1
    assert called_hooks.count("fake-system-move") == 1


class LaneCanTransitionCase(NamedTuple):
    case_name: str
    count_stdout: str
    get_lane_result: HookResult
    expected_exit_code: int
    expected_output: str


def _lane_can_transition_case_id(case: LaneCanTransitionCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        LaneCanTransitionCase(
            case_name="true_with_lane_room",
            count_stdout=lane_count(1, 1, 0, 0, 0, 0),
            get_lane_result=HookResult(0, "Bug\n", ""),
            expected_exit_code=0,
            expected_output="true\n",
        ),
        LaneCanTransitionCase(
            case_name="false_lane_wait_full",
            count_stdout=lane_count(1, 1, 1, 0, 0, 0),
            get_lane_result=HookResult(0, "Bug\n", ""),
            expected_exit_code=0,
            expected_output="false\n",
        ),
        LaneCanTransitionCase(
            case_name="false_no_lane_reported",
            count_stdout=lane_count(1, 1, 0, 0, 0, 0),
            get_lane_result=HookResult(1, "", ""),
            expected_exit_code=0,
            expected_output="false\n",
        ),
        LaneCanTransitionCase(
            case_name="false_default_lane_cannot_start",
            count_stdout=lane_count(1, 1, 0, 0, 0, 0),
            get_lane_result=HookResult(0, "Feature\n", ""),
            expected_exit_code=0,
            expected_output="false\n",
        ),
        LaneCanTransitionCase(
            case_name="undeclared_lane_has_no_decision",
            count_stdout=lane_count(1, 1, 0, 0, 0, 0),
            get_lane_result=HookResult(0, "Other\n", ""),
            expected_exit_code=2,
            expected_output=(
                "get-lane hook returned a lane not in describe: 'Other'\n"
            ),
        ),
    ],
    ids=_lane_can_transition_case_id,
)
def test_can_transition_with_lanes(
    run_lane_can_transition: RunLaneCanTransition, case: LaneCanTransitionCase
) -> None:
    # WHEN
    run = run_lane_can_transition(
        "ticket-1",
        "In Progress",
        lane_transition_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, case.count_stdout, ""),
        case.get_lane_result,
    )
    # THEN
    if case.expected_exit_code == 0:
        assert run.result.exception is None
    assert run.result.exit_code == case.expected_exit_code
    assert run.result.output == case.expected_output


class LanePullRun(NamedTuple):
    result: Result
    moved: tuple[str, ...]
    called_hooks: tuple[str, ...]


RunLanePull = Callable[
    [
        dict[str, str],
        HookResult,
        dict[str, HookResult],
        dict[str, HookResult],
        dict[str, HookResult],
    ],
    LanePullRun,
]


def lane_pull_env() -> dict[str, str]:
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-describe"
    env["COUNT_HOOK"] = "fake-count"
    env["LIST_WAITING_HOOK"] = "fake-list-waiting"
    env["SYSTEM_MOVE_HOOK"] = "fake-system-move"
    env["GET_LANE_HOOK"] = "fake-get-lane"
    return env


@pytest.fixture
def run_lane_pull(runner: CliRunner) -> RunLanePull:
    def _run(
        env: dict[str, str],
        describe_result: HookResult,
        count_by_state: dict[str, HookResult],
        waiting_by_state: dict[str, HookResult],
        lane_by_ticket: dict[str, HookResult],
    ) -> LanePullRun:
        moved: list[str] = []
        called_hooks: list[str] = []
        waiting_lists: dict[str, list[str]] = {
            state: list(tomllib.loads(result.stdout)["tickets"])
            for state, result in waiting_by_state.items()
        }

        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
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
            if hook == env.get("LIST_WAITING_HOOK"):
                if set(hook_env) != {"WORKPULL_STATE"}:
                    return HookResult(1, "", "")
                tickets = waiting_lists.get(hook_env["WORKPULL_STATE"])
                if tickets is None:
                    return HookResult(1, "", "")
                names = ", ".join(f'"{ticket}"' for ticket in tickets)
                return HookResult(0, f"tickets = [{names}]\n", "")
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
                waiting_lists[hook_env["WORKPULL_TO_STATE"]].remove(ticket)
                moved.append(ticket)
                return HookResult(0, ticket + "\n", "")
            return HookResult(1, "", "")

        result = runner.invoke(cli, ["pull"], env=env, obj={"run_hook": _fake_run_hook})
        return LanePullRun(
            result=result, moved=tuple(moved), called_hooks=tuple(called_hooks)
        )

    return _run


def _pull_counts() -> dict[str, HookResult]:
    return {
        "Done": HookResult(0, lane_count(0, 0, 0, 0, 0, 0), ""),
        "In Progress": HookResult(0, lane_count(2, 1, 0, 1, 0, 0), ""),
        "Backlog": HookResult(0, lane_count(0, 2, 0, 0, 0, 0), ""),
    }


def _pull_waiting() -> dict[str, HookResult]:
    return {
        "Done": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(
            0, 'tickets = ["ticket-bug", "ticket-feature"]\n', ""
        ),
        "Backlog": HookResult(0, "tickets = []\n", ""),
    }


class PullLaneCase(NamedTuple):
    case_name: str
    in_progress_count_stdout: str
    lane_by_ticket: dict[str, HookResult]
    expected_output: str
    expected_moved: tuple[str, ...]


def _pull_lane_case_id(case: PullLaneCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        PullLaneCase(
            case_name="lane_full",
            in_progress_count_stdout=lane_count(2, 1, 0, 1, 0, 0),
            lane_by_ticket={
                "ticket-bug": HookResult(0, "Bug\n", ""),
                "ticket-feature": HookResult(0, "Feature\n", ""),
            },
            expected_output="ticket-feature\n",
            expected_moved=("ticket-feature",),
        ),
        PullLaneCase(
            case_name="no_lane",
            in_progress_count_stdout=lane_count(2, 1, 0, 1, 0, 0),
            lane_by_ticket={
                "ticket-bug": HookResult(1, "", ""),
                "ticket-feature": HookResult(0, "Feature\n", ""),
            },
            expected_output="ticket-feature\n",
            expected_moved=("ticket-feature",),
        ),
        PullLaneCase(
            case_name="both_lanes_have_room",
            in_progress_count_stdout=lane_count(2, 1, 0, 0, 0, 0),
            lane_by_ticket={
                "ticket-bug": HookResult(0, "Bug\n", ""),
                "ticket-feature": HookResult(0, "Feature\n", ""),
            },
            expected_output="ticket-bug\nticket-feature\n",
            expected_moved=("ticket-bug", "ticket-feature"),
        ),
    ],
    ids=_pull_lane_case_id,
)
def test_pull_lane_room_in_priority_order(
    run_lane_pull: RunLanePull, case: PullLaneCase
) -> None:
    # GIVEN
    counts = _pull_counts()
    counts["In Progress"] = HookResult(0, case.in_progress_count_stdout, "")
    # WHEN
    run = run_lane_pull(
        lane_pull_env(),
        HookResult(0, LANE_VIEW, ""),
        counts,
        _pull_waiting(),
        case.lane_by_ticket,
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == case.expected_output
    assert run.moved == case.expected_moved


def test_pull_moves_nothing_when_every_lane_is_full(
    run_lane_pull: RunLanePull,
) -> None:
    # GIVEN
    counts = _pull_counts()
    counts["In Progress"] = HookResult(
        0,
        "wait = 2\nwork = 1\n"
        'lanes = {"Bug" = {work = 1, wait = 0}, '
        '"Feature" = {work = 2, wait = 0}}\n',
        "",
    )
    # WHEN
    run = run_lane_pull(
        lane_pull_env(),
        HookResult(0, LANE_VIEW, ""),
        counts,
        _pull_waiting(),
        {
            "ticket-bug": HookResult(0, "Bug\n", ""),
            "ticket-feature": HookResult(0, "Feature\n", ""),
        },
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == ""
    assert run.moved == ()


def test_pull_undeclared_lane_stops_sweep_with_earlier_moves_standing(
    run_lane_pull: RunLanePull,
) -> None:
    # GIVEN
    counts = {
        "Done": HookResult(0, lane_count(1, 0, 0, 0, 0, 0), ""),
        "In Progress": HookResult(0, lane_count(1, 1, 0, 0, 0, 0), ""),
        "Backlog": HookResult(0, lane_count(0, 0, 0, 0, 0, 0), ""),
    }
    waiting = {
        "Done": HookResult(0, 'tickets = ["ticket-done"]\n', ""),
        "In Progress": HookResult(0, 'tickets = ["ticket-bad"]\n', ""),
        "Backlog": HookResult(0, "tickets = []\n", ""),
    }
    # WHEN
    run = run_lane_pull(
        lane_pull_env(),
        HookResult(0, LANE_VIEW, ""),
        counts,
        waiting,
        {
            "ticket-done": HookResult(0, "Bug\n", ""),
            "ticket-bad": HookResult(0, "Other\n", ""),
        },
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == (
        "ticket-done\n" "get-lane hook returned a lane not in describe: 'Other'\n"
    )
    assert run.moved == ("ticket-done",)
    # Only ticket-bad fetches a lane; the pull into the
    # terminal state fetches none.
    assert run.called_hooks.count("fake-get-lane") == 1


def test_pull_lane_free_backend_never_calls_get_lane(
    run_lane_pull: RunLanePull,
) -> None:
    # GIVEN
    lane_free_view = """states = ["Backlog", "In Progress", "Done"]

[transitions]
Backlog = "In Progress"
"In Progress" = "Done"

[wip_limits]
Backlog = {work = inf, wait = 3}
"In Progress" = {work = 3, wait = 2}
Done = {work = inf, wait = inf}
"""
    counts = {
        "Done": HookResult(0, "wait = 0\nwork = 0\n", ""),
        "In Progress": HookResult(0, "wait = 1\nwork = 1\n", ""),
        "Backlog": HookResult(0, "wait = 0\nwork = 1\n", ""),
    }
    waiting = {
        "Done": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(0, 'tickets = ["ticket-1"]\n', ""),
        "Backlog": HookResult(0, "tickets = []\n", ""),
    }
    # WHEN
    run = run_lane_pull(
        lane_pull_env(),
        HookResult(0, lane_free_view, ""),
        counts,
        waiting,
        {"ticket-1": HookResult(0, "Bug\n", "")},
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert "fake-get-lane" not in run.called_hooks


class CascadeLaneCase(NamedTuple):
    case_name: str
    in_progress_count_stdout: str
    expected_moved: tuple[str, ...]


def _cascade_lane_case_id(case: CascadeLaneCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        CascadeLaneCase(
            case_name="full_lane_skips_to_next_ticket",
            in_progress_count_stdout=lane_count(2, 1, 0, 1, 0, 0),
            expected_moved=("ticket-1", "ticket-feature"),
        ),
        CascadeLaneCase(
            case_name="first_lane_has_room_moves_first_ticket",
            in_progress_count_stdout=lane_count(2, 1, 0, 0, 0, 0),
            expected_moved=("ticket-1", "ticket-bug"),
        ),
    ],
    ids=_cascade_lane_case_id,
)
def test_transition_cascade_lane_room_in_priority_order(
    runner: CliRunner, case: CascadeLaneCase
) -> None:
    # GIVEN
    env = lane_transition_env()
    env["LIST_WAITING_HOOK"] = "fake-list-waiting"
    count_by_state = {
        "Done": HookResult(0, lane_count(0, 0, 0, 0, 0, 0), ""),
        "In Progress": HookResult(0, case.in_progress_count_stdout, ""),
        "Backlog": HookResult(0, lane_count(0, 0, 0, 0, 0, 0), ""),
    }
    waiting_by_state = {
        "In Progress": HookResult(
            0, 'tickets = ["ticket-bug", "ticket-feature"]\n', ""
        ),
        "Backlog": HookResult(0, "tickets = []\n", ""),
    }
    lane_by_ticket = {
        "ticket-1": HookResult(0, "Bug\n", ""),
        "ticket-bug": HookResult(0, "Bug\n", ""),
        "ticket-feature": HookResult(0, "Feature\n", ""),
    }
    moved: list[str] = []

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        if hook == "fake-get-state":
            if hook_env != {"WORKPULL_TICKET": "ticket-1"}:
                return HookResult(1, "", "")
            return HookResult(0, "In Progress\n", "")
        if hook == "fake-describe":
            if hook_env != {}:
                return HookResult(1, "", "")
            return HookResult(0, LANE_VIEW, "")
        if hook == "fake-count":
            if set(hook_env) != {"WORKPULL_STATE"}:
                return HookResult(1, "", "")
            return count_by_state[hook_env["WORKPULL_STATE"]]
        if hook == "fake-get-lane":
            if set(hook_env) != {"WORKPULL_TICKET"}:
                return HookResult(1, "", "")
            return lane_by_ticket[hook_env["WORKPULL_TICKET"]]
        if hook == "fake-transition":
            if hook_env != {
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TO_STATE": "Done",
                "WORKPULL_TOKEN": "token-1",
            }:
                return HookResult(1, "", "")
            return HookResult(0, "ticket-1\n", "")
        if hook == "fake-list-waiting":
            if set(hook_env) != {"WORKPULL_STATE"}:
                return HookResult(1, "", "")
            return waiting_by_state[hook_env["WORKPULL_STATE"]]
        if hook == "fake-system-move":
            if set(hook_env) != {"WORKPULL_TICKET", "WORKPULL_TO_STATE"}:
                return HookResult(1, "", "")
            moved.append(hook_env["WORKPULL_TICKET"])
            return HookResult(0, hook_env["WORKPULL_TICKET"] + "\n", "")
        return HookResult(1, "", "")

    # WHEN
    result = runner.invoke(
        cli,
        ["transition", "ticket-1", "Done", "token-1"],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert result.output == "ticket-1\n"
    assert tuple(moved) == case.expected_moved


class LaneAdoptRun(NamedTuple):
    result: Result
    called_hooks: tuple[str, ...]
    adopt_env: dict[str, str]


RunLaneAdopt = Callable[
    [str, dict[str, str], HookResult, HookResult, HookResult, HookResult, HookResult],
    LaneAdoptRun,
]


def lane_adopt_env() -> dict[str, str]:
    env = dict(os.environ)
    env["GET_STATE_HOOK"] = "fake-get-state"
    env["DESCRIBE_HOOK"] = "fake-describe"
    env["COUNT_HOOK"] = "fake-count"
    env["GET_LANE_HOOK"] = "fake-get-lane"
    env["ADOPT_HOOK"] = "fake-adopt"
    return env


@pytest.fixture
def run_lane_adopt(runner: CliRunner) -> RunLaneAdopt:
    def _run(
        ticket: str,
        env: dict[str, str],
        get_state_result: HookResult,
        describe_result: HookResult,
        count_result: HookResult,
        get_lane_result: HookResult,
        adopt_result: HookResult,
    ) -> LaneAdoptRun:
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
            if hook == env.get("ADOPT_HOOK"):
                captured_env.update(hook_env)
                if hook_env.get("WORKPULL_TICKET") != ticket:
                    return HookResult(1, "", "")
                return adopt_result
            return HookResult(1, "", "")

        result = runner.invoke(
            cli,
            ["adopt", ticket],
            env=env,
            obj={"run_hook": _fake_run_hook},
        )
        return LaneAdoptRun(
            result=result,
            called_hooks=tuple(called_hooks),
            adopt_env=dict(captured_env),
        )

    return _run


def test_adopt_in_progress_with_lane_room(run_lane_adopt: RunLaneAdopt) -> None:
    # WHEN
    run = run_lane_adopt(
        "ticket-1",
        lane_adopt_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(0, 1, 0, 0, 0, 0), ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks == (
        "fake-get-state",
        "fake-describe",
        "fake-count",
        "fake-get-lane",
        "fake-adopt",
    )
    assert run.adopt_env == {
        "WORKPULL_TICKET": "ticket-1",
        "WORKPULL_TO_STATE": "In Progress",
    }


class LaneAdoptRefusalCase(NamedTuple):
    case_name: str
    get_state_stdout: str
    count_stdout: str
    get_lane_hook_set: bool
    get_lane_result: HookResult
    expected_output: str
    expected_get_lane_calls: int
    expected_count_calls: int


def _lane_adopt_refusal_case_id(case: LaneAdoptRefusalCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        LaneAdoptRefusalCase(
            case_name="lane_work_full",
            get_state_stdout="In Progress\n",
            count_stdout=lane_count(0, 1, 0, 1, 0, 0),
            get_lane_hook_set=True,
            get_lane_result=HookResult(0, "Bug\n", ""),
            expected_output="adopt refused: lane 'Bug' is at its work limit\n",
            expected_get_lane_calls=1,
            expected_count_calls=1,
        ),
        LaneAdoptRefusalCase(
            case_name="state_work_full_skips_lane_fetch",
            get_state_stdout="In Progress\n",
            count_stdout=lane_count(0, 3, 0, 0, 0, 0),
            get_lane_hook_set=True,
            get_lane_result=HookResult(0, "Bug\n", ""),
            expected_output="adopt refused: 'In Progress' is at its work limit\n",
            expected_get_lane_calls=0,
            expected_count_calls=1,
        ),
        LaneAdoptRefusalCase(
            case_name="no_lane_reported",
            get_state_stdout="In Progress\n",
            count_stdout=lane_count(0, 1, 0, 0, 0, 0),
            get_lane_hook_set=True,
            get_lane_result=HookResult(1, "", ""),
            expected_output="adopt refused: ticket reports no lane\n",
            expected_get_lane_calls=1,
            expected_count_calls=1,
        ),
        LaneAdoptRefusalCase(
            case_name="undeclared_lane",
            get_state_stdout="In Progress\n",
            count_stdout=lane_count(0, 1, 0, 0, 0, 0),
            get_lane_hook_set=True,
            get_lane_result=HookResult(0, "Other\n", ""),
            expected_output=(
                "get-lane hook returned a lane not in describe: 'Other'\n"
            ),
            expected_get_lane_calls=1,
            expected_count_calls=1,
        ),
        LaneAdoptRefusalCase(
            case_name="missing_get_lane_hook",
            get_state_stdout="In Progress\n",
            count_stdout=lane_count(0, 1, 0, 0, 0, 0),
            get_lane_hook_set=False,
            get_lane_result=HookResult(0, "Bug\n", ""),
            expected_output="GET_LANE_HOOK is not set\n",
            expected_get_lane_calls=0,
            expected_count_calls=1,
        ),
        LaneAdoptRefusalCase(
            case_name="default_lane_cannot_start",
            get_state_stdout="In Progress\n",
            count_stdout=lane_count(0, 1, 0, 0, 0, 0),
            get_lane_hook_set=True,
            get_lane_result=HookResult(0, "Feature\n", ""),
            expected_output="adopt refused: ticket cannot start in the default lane\n",
            expected_get_lane_calls=1,
            expected_count_calls=1,
        ),
        LaneAdoptRefusalCase(
            case_name="default_lane_refusal_precedes_lane_work_limit",
            get_state_stdout="In Progress\n",
            count_stdout=lane_count(0, 2, 0, 0, 0, 2),
            get_lane_hook_set=True,
            get_lane_result=HookResult(0, "Feature\n", ""),
            expected_output="adopt refused: ticket cannot start in the default lane\n",
            expected_get_lane_calls=1,
            expected_count_calls=1,
        ),
        LaneAdoptRefusalCase(
            case_name="terminal_default_lane_cannot_start",
            get_state_stdout="Done\n",
            count_stdout=lane_count(0, 0, 0, 0, 0, 0),
            get_lane_hook_set=True,
            get_lane_result=HookResult(0, "Feature\n", ""),
            expected_output="adopt refused: ticket cannot start in the default lane\n",
            expected_get_lane_calls=1,
            expected_count_calls=1,
        ),
        LaneAdoptRefusalCase(
            case_name="terminal_no_lane_reported",
            get_state_stdout="Done\n",
            count_stdout=lane_count(0, 0, 0, 0, 0, 0),
            get_lane_hook_set=True,
            get_lane_result=HookResult(1, "", ""),
            expected_output="adopt refused: ticket reports no lane\n",
            expected_get_lane_calls=1,
            expected_count_calls=1,
        ),
    ],
    ids=_lane_adopt_refusal_case_id,
)
def test_adopt_in_progress_lane_refusals(
    run_lane_adopt: RunLaneAdopt, case: LaneAdoptRefusalCase
) -> None:
    # GIVEN
    env = lane_adopt_env()
    if not case.get_lane_hook_set:
        env.pop("GET_LANE_HOOK", None)
    # WHEN
    run = run_lane_adopt(
        "ticket-1",
        env,
        HookResult(0, case.get_state_stdout, ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, case.count_stdout, ""),
        case.get_lane_result,
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == case.expected_output
    assert "fake-adopt" not in run.called_hooks
    assert run.adopt_env == {}
    assert run.called_hooks.count("fake-get-lane") == case.expected_get_lane_calls
    assert run.called_hooks.count("fake-count") == case.expected_count_calls


def test_adopt_first_state_stays_ungated_with_lanes(
    run_lane_adopt: RunLaneAdopt,
) -> None:
    # WHEN
    run = run_lane_adopt(
        "ticket-1",
        lane_adopt_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(0, 0, 0, 0, 0, 0), ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks == ("fake-get-state", "fake-describe", "fake-adopt")
    assert run.adopt_env == {"WORKPULL_TICKET": "ticket-1"}


def test_adopt_in_progress_without_default_lane(run_lane_adopt: RunLaneAdopt) -> None:
    # WHEN
    run = run_lane_adopt(
        "ticket-1",
        lane_adopt_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, NO_DEFAULT_LANE_VIEW, ""),
        HookResult(0, lane_count(0, 1, 0, 0, 0, 0), ""),
        HookResult(0, "Feature\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.adopt_env == {
        "WORKPULL_TICKET": "ticket-1",
        "WORKPULL_TO_STATE": "In Progress",
    }


def test_adopt_first_state_in_default_lane_stays_ungated(
    run_lane_adopt: RunLaneAdopt,
) -> None:
    # WHEN
    run = run_lane_adopt(
        "ticket-1",
        lane_adopt_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(0, 0, 0, 0, 0, 0), ""),
        HookResult(0, "Feature\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks == ("fake-get-state", "fake-describe", "fake-adopt")
    assert run.adopt_env == {"WORKPULL_TICKET": "ticket-1"}


def test_adopt_lane_free_backend_never_calls_get_lane(
    run_lane_adopt: RunLaneAdopt,
) -> None:
    # GIVEN
    lane_free_view = """states = ["Backlog", "In Progress", "Done"]

[transitions]
Backlog = "In Progress"
"In Progress" = "Done"

[wip_limits]
Backlog = {work = inf, wait = 3}
"In Progress" = {work = 3, wait = 2}
Done = {work = inf, wait = inf}
"""
    # WHEN
    run = run_lane_adopt(
        "ticket-1",
        lane_adopt_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, lane_free_view, ""),
        HookResult(0, "wait = 0\nwork = 1\n", ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert "fake-get-lane" not in run.called_hooks
    assert run.adopt_env == {
        "WORKPULL_TICKET": "ticket-1",
        "WORKPULL_TO_STATE": "In Progress",
    }


NO_WORKING_LANE_VIEW = """states = ["Backlog", "Done"]
swimlanes = ["Bug", "Feature"]
default_lane = "Feature"

[transitions]
Backlog = "Done"

[wip_limits]
Backlog = {work = inf, wait = 3}
Done = {work = inf, wait = inf}

[lane_limits]
Bug = {work = 1, wait = 1}
Feature = {work = 1, wait = 1}
"""


def _multi_count_by_state(in_progress: str, review: str) -> dict[str, HookResult]:
    return {
        "Backlog": HookResult(0, lane_count(0, 0, 0, 0, 0, 0), ""),
        "In Progress": HookResult(0, in_progress, ""),
        "Review": HookResult(0, review, ""),
        "Done": HookResult(0, lane_count(0, 0, 0, 0, 0, 0), ""),
    }


def _run_multi_transition(
    runner: CliRunner,
    current_state: str,
    to_state: str,
    count_by_state: dict[str, HookResult],
    lane: str,
) -> LaneTransitionRun:
    env = lane_transition_env()
    called_hooks: list[str] = []

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        called_hooks.append(hook)
        if hook == "fake-get-state":
            if hook_env != {"WORKPULL_TICKET": "ticket-1"}:
                return HookResult(1, "", "")
            return HookResult(0, current_state + "\n", "")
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
            return HookResult(0, lane + "\n", "")
        if hook == "fake-transition":
            if hook_env != {
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TO_STATE": to_state,
                "WORKPULL_TOKEN": "token-1",
            }:
                return HookResult(1, "", "")
            return HookResult(0, "ticket-1\n", "")
        if hook == "fake-system-move":
            if hook_env != {
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TO_STATE": to_state,
            }:
                return HookResult(1, "", "")
            return HookResult(0, "ticket-1\n", "")
        return HookResult(1, "", "")

    result = runner.invoke(
        cli,
        ["transition", "ticket-1", to_state, "token-1"],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    return LaneTransitionRun(result=result, called_hooks=tuple(called_hooks))


def test_transition_lane_wait_total_blocks_across_states(
    runner: CliRunner,
) -> None:
    # WHEN
    run = _run_multi_transition(
        runner,
        "Backlog",
        "In Progress",
        _multi_count_by_state(
            lane_count(0, 0, 0, 0, 0, 0),
            lane_count(1, 0, 1, 0, 0, 0),
        ),
        "Bug",
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == (
        "transition is not allowed: lane 'Bug' is at its wait limit\n"
    )
    assert "fake-transition" not in run.called_hooks


def test_transition_waits_when_lane_work_total_full_in_other_state(
    runner: CliRunner,
) -> None:
    # WHEN
    run = _run_multi_transition(
        runner,
        "Backlog",
        "In Progress",
        _multi_count_by_state(
            lane_count(0, 0, 0, 0, 0, 0),
            lane_count(0, 1, 0, 1, 0, 0),
        ),
        "Bug",
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-transition") == 1
    assert "fake-system-move" not in run.called_hooks


def test_transition_working_to_working_moves_immediately_at_lane_limit(
    runner: CliRunner,
) -> None:
    # WHEN
    run = _run_multi_transition(
        runner,
        "In Progress",
        "Review",
        _multi_count_by_state(
            lane_count(0, 1, 0, 1, 0, 0),
            lane_count(0, 0, 0, 0, 0, 0),
        ),
        "Bug",
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-transition") == 1
    assert run.called_hooks.count("fake-system-move") == 1


def test_transition_into_terminal_state_needs_no_lane(
    run_lane_transition: RunLaneTransition,
) -> None:
    # WHEN
    run = run_lane_transition(
        "ticket-1",
        "Done",
        "token-1",
        lane_transition_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(0, 0, 0, 0, 0, 0), ""),
        HookResult(1, "", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert "fake-get-lane" not in run.called_hooks
    assert run.called_hooks.count("fake-system-move") == 1


def test_transition_out_of_first_state_into_terminal_checks_default_lane(
    run_lane_transition: RunLaneTransition,
) -> None:
    # WHEN
    run = run_lane_transition(
        "ticket-1",
        "Done",
        "token-1",
        lane_transition_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, NO_WORKING_LANE_VIEW, ""),
        HookResult(0, lane_count(0, 0, 0, 0, 0, 0), ""),
        HookResult(0, "Feature\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == (
        "transition is not allowed: ticket cannot start in the default lane\n"
    )
    assert run.called_hooks.count("fake-get-lane") == 1
    assert "fake-transition" not in run.called_hooks


def test_pull_already_counted_candidate_moves_at_lane_limit(
    run_lane_pull: RunLanePull,
) -> None:
    # GIVEN
    counts = _multi_count_by_state(
        lane_count(0, 1, 0, 1, 0, 0),
        lane_count(1, 0, 0, 0, 0, 0),
    )
    waiting = {
        "Backlog": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(0, "tickets = []\n", ""),
        "Review": HookResult(0, 'tickets = ["ticket-bug"]\n', ""),
        "Done": HookResult(0, "tickets = []\n", ""),
    }
    # WHEN
    run = run_lane_pull(
        lane_pull_env(),
        HookResult(0, MULTI_LANE_VIEW, ""),
        counts,
        waiting,
        {"ticket-bug": HookResult(0, "Bug\n", "")},
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-bug\n"
    assert run.moved == ("ticket-bug",)


def test_pull_skips_lane_whose_total_is_full_in_other_state(
    run_lane_pull: RunLanePull,
) -> None:
    # GIVEN
    counts = _multi_count_by_state(
        lane_count(2, 0, 0, 0, 0, 0),
        lane_count(0, 1, 0, 1, 0, 0),
    )
    waiting = {
        "Backlog": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(
            0, 'tickets = ["ticket-bug", "ticket-feature"]\n', ""
        ),
        "Review": HookResult(0, "tickets = []\n", ""),
        "Done": HookResult(0, "tickets = []\n", ""),
    }
    # WHEN
    run = run_lane_pull(
        lane_pull_env(),
        HookResult(0, MULTI_LANE_VIEW, ""),
        counts,
        waiting,
        {
            "ticket-bug": HookResult(0, "Bug\n", ""),
            "ticket-feature": HookResult(0, "Feature\n", ""),
        },
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-feature\n"
    assert run.moved == ("ticket-feature",)


def test_pull_into_working_state_without_predecessors_checks_lane_total(
    run_lane_pull: RunLanePull,
) -> None:
    # GIVEN
    view = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug"]

[transitions]
"In Progress" = "Done"

[wip_limits]
Backlog = {work = inf, wait = 3}
"In Progress" = {work = 2, wait = 1}
Done = {work = inf, wait = inf}

[lane_limits]
Bug = {work = 2, wait = 1}
"""
    counts = {
        "Backlog": HookResult(
            0, 'wait = 0\nwork = 0\nlanes = {"Bug" = {work = 0, wait = 0}}\n', ""
        ),
        "In Progress": HookResult(
            0, 'wait = 1\nwork = 1\nlanes = {"Bug" = {work = 2, wait = 0}}\n', ""
        ),
        "Done": HookResult(
            0, 'wait = 0\nwork = 0\nlanes = {"Bug" = {work = 0, wait = 0}}\n', ""
        ),
    }
    waiting = {
        "Backlog": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(0, 'tickets = ["ticket-1"]\n', ""),
        "Done": HookResult(0, "tickets = []\n", ""),
    }
    # WHEN
    run = run_lane_pull(
        lane_pull_env(),
        HookResult(0, view, ""),
        counts,
        waiting,
        {"ticket-1": HookResult(0, "Bug\n", "")},
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == ""
    assert run.moved == ()


def _run_multi_adopt(
    runner: CliRunner,
    target_state: str,
    count_by_state: dict[str, HookResult],
    lane: str,
) -> LaneAdoptRun:
    env = lane_adopt_env()
    called_hooks: list[str] = []
    captured_env: dict[str, str] = {}

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        called_hooks.append(hook)
        if hook == "fake-get-state":
            if hook_env != {"WORKPULL_TICKET": "ticket-1"}:
                return HookResult(1, "", "")
            return HookResult(0, target_state + "\n", "")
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
            return HookResult(0, lane + "\n", "")
        if hook == "fake-adopt":
            captured_env.update(hook_env)
            if hook_env.get("WORKPULL_TICKET") != "ticket-1":
                return HookResult(1, "", "")
            return HookResult(0, "ticket-1\n", "")
        return HookResult(1, "", "")

    result = runner.invoke(
        cli, ["adopt", "ticket-1"], env=env, obj={"run_hook": _fake_run_hook}
    )
    return LaneAdoptRun(
        result=result,
        called_hooks=tuple(called_hooks),
        adopt_env=dict(captured_env),
    )


def test_adopt_into_working_state_blocked_by_lane_total_from_other_state(
    runner: CliRunner,
) -> None:
    # WHEN
    run = _run_multi_adopt(
        runner,
        "Review",
        _multi_count_by_state(
            lane_count(0, 1, 0, 1, 0, 0),
            lane_count(0, 0, 0, 0, 0, 0),
        ),
        "Bug",
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == "adopt refused: lane 'Bug' is at its work limit\n"
    assert "fake-adopt" not in run.called_hooks
    assert run.adopt_env == {}


def test_adopt_into_terminal_state_skips_lane_total_check(
    runner: CliRunner,
) -> None:
    # WHEN
    run = _run_multi_adopt(
        runner,
        "Done",
        _multi_count_by_state(
            lane_count(0, 1, 0, 1, 0, 0),
            lane_count(0, 0, 0, 0, 0, 0),
        ),
        "Bug",
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.adopt_env == {
        "WORKPULL_TICKET": "ticket-1",
        "WORKPULL_TO_STATE": "Done",
    }
