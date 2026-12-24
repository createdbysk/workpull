"""Tests for swimlanes (design 023), through Click's runner."""

import os
import tomllib
from pathlib import Path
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

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf

[lane_limits]
Bug = 1
Feature = 2
"""

LANE_VIEW_NORMALIZED = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]
default_lane = "Feature"

[wip_limits]
"Backlog" = inf
"In Progress" = 3
"Done" = inf

[lane_limits]
"Bug" = 1
"Feature" = 2"""

NO_DEFAULT_LANE_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature"]

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf

[lane_limits]
Bug = 1
Feature = 2
"""

MULTI_LANE_VIEW = """states = ["Backlog", "In Progress", "Review", "Done"]
swimlanes = ["Bug", "Feature"]
default_lane = "Feature"

[wip_limits]
Backlog = inf
"In Progress" = 2
Review = 2
Done = inf

[lane_limits]
Bug = 1
Feature = 3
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
    assert parsed["lane_limits"] == {"Bug": 1, "Feature": 2}


def test_describe_swimlanes_without_default_lane(run_describe: RunDescribe) -> None:
    # GIVEN
    body = """states = ["Backlog", "Done"]
swimlanes = ["Bug"]

[wip_limits]
Backlog = inf
Done = inf

[lane_limits]
Bug = 1
"""
    expected_output = """states = ["Backlog", "Done"]
swimlanes = ["Bug"]

[wip_limits]
"Backlog" = inf
"Done" = inf

[lane_limits]
"Bug" = 1"""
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

[wip_limits]
Backlog = inf
Done = inf

[lane_limits]
Bug = 5
Feature = 7
"""
    # WHEN
    result = run_describe(describe_env(), HookResult(0, body, ""))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    parsed = tomllib.loads(result.output)
    assert parsed["lane_limits"] == {"Bug": 5, "Feature": 7}


def test_describe_zero_lane_limit_accepted_when_sums_match(
    run_describe: RunDescribe,
) -> None:
    # GIVEN
    body = LANE_VIEW.replace("Bug = 1", "Bug = 0").replace("Feature = 2", "Feature = 3")
    # WHEN
    result = run_describe(describe_env(), HookResult(0, body, ""))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    parsed = tomllib.loads(result.output)
    assert parsed["lane_limits"] == {"Bug": 0, "Feature": 3}


def test_describe_lane_limit_above_one_state_limit_accepted_when_sums_match(
    run_describe: RunDescribe,
) -> None:
    # GIVEN
    body = """states = ["Backlog", "In Progress", "Review", "Done"]
swimlanes = ["Bug", "Feature"]

[wip_limits]
Backlog = inf
"In Progress" = 2
Review = 2
Done = inf

[lane_limits]
Bug = 3
Feature = 1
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
    "invalid describe output: describe output must contain states "
    "and wip_limits, and may contain swimlanes, "
    "default_lane, expedite_lane, lane_limits, slack, "
    "lane_capacities, lane_slack, features, lower_limits, types, policies, and lane_policies"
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
            case_name="missing_states_key",
            body="""transitions = {}
wip_limits = {}
""",
            expected_output=_KEYS_MESSAGE + "; unknown key: 'transitions'\n",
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

[wip_limits]
Backlog = inf
Done = inf

[lane_limits]
Bug = 1
""",
            expected_output=(
                "invalid describe output: lane_limits requires swimlanes\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limits_missing_when_swimlanes_declared",
            body=LANE_VIEW.replace(
                "[lane_limits]\nBug = 1\n" "Feature = 2\n",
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
                "[lane_limits]\nBug = 1\n" "Feature = 2\n",
                "",
            ),
            expected_output=("invalid describe output: lane_limits must be a table\n"),
        ),
        DescribeInvalidCase(
            case_name="lane_limits_missing_a_lane",
            body=LANE_VIEW.replace("Feature = 2\n", ""),
            expected_output=(
                "invalid describe output: lane_limits must contain "
                "exactly one entry per swimlane\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limits_extra_lane",
            body=LANE_VIEW.replace(
                "Feature = 2",
                "Feature = 2\nOther = 1",
            ),
            expected_output=(
                "invalid describe output: lane_limits must contain "
                "exactly one entry per swimlane; unknown key: 'Other'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limits_entry_table",
            body=LANE_VIEW.replace("Bug = 1", "Bug = {work = 1, wait = 1}"),
            expected_output=(
                "invalid describe output: invalid wip_limit: 'Bug' "
                "-> {'work': 1, 'wait': 1}\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limit_negative",
            body=LANE_VIEW.replace("Bug = 1", "Bug = -1"),
            expected_output=(
                "invalid describe output: invalid wip_limit: 'Bug' -> -1\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limit_bool",
            body=LANE_VIEW.replace("Bug = 1", "Bug = true"),
            expected_output=(
                "invalid describe output: invalid wip_limit: 'Bug' -> True\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limit_finite_float",
            body=LANE_VIEW.replace("Bug = 1", "Bug = 1.5"),
            expected_output=(
                "invalid describe output: invalid wip_limit: 'Bug' -> 1.5\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limit_string",
            body=LANE_VIEW.replace("Bug = 1", 'Bug = "one"'),
            expected_output=(
                "invalid describe output: invalid wip_limit: 'Bug' -> 'one'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_limit_inf",
            body=LANE_VIEW.replace("Bug = 1", "Bug = inf"),
            expected_output=(
                "invalid describe output: wip_limit must be finite when "
                "swimlanes are declared: 'Bug'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="working_state_inf_with_lanes",
            body=LANE_VIEW.replace(
                '"In Progress" = 3',
                '"In Progress" = inf',
            ),
            expected_output=(
                "invalid describe output: wip_limit must be finite when "
                "swimlanes are declared: 'In Progress'\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_entry_invalid_and_working_state_inf",
            body=LANE_VIEW.replace("Bug = 1", "Bug = -1").replace(
                '"In Progress" = 3',
                '"In Progress" = inf',
            ),
            expected_output=(
                "invalid describe output: invalid wip_limit: 'Bug' -> -1\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="lane_sum_mismatch",
            body=LANE_VIEW.replace("Bug = 1", "Bug = 2"),
            expected_output=(
                "invalid describe output: sum of lane limits (4) "
                "must equal sum of working-state limits (3)\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="wip_entry_table_rejected",
            body=LANE_VIEW.replace(
                '"In Progress" = 3',
                '"In Progress" = {work = 3, wait = 2, ' "lanes = {Bug = 1}}",
            ),
            expected_output=(
                "invalid describe output: invalid wip_limit: "
                "'In Progress' -> {'work': 3, 'wait': 2, "
                "'lanes': {'Bug': 1}}\n"
            ),
        ),
        DescribeInvalidCase(
            case_name="wip_entry_extra_field",
            body=LANE_VIEW.replace(
                "Backlog = inf",
                "Backlog = {work = inf, wait = 3, extra = 1}",
            ),
            expected_output=(
                "invalid describe output: invalid wip_limit: 'Backlog' "
                "-> {'work': inf, 'wait': 3, 'extra': 1}\n"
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

LANE_COUNT = "count = 3\n" 'lanes = {"Bug" = 1, "Feature" = 2}\n'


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
    body = "count = 9\n" 'lanes = {"Bug" = 1, "Feature" = 2}\n'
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
            count_stdout="count = 3\n",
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
            count_stdout=("count = 3\n" 'lanes = {"Bug" = 1}\n'),
            expected_exit_code=2,
        ),
        CountLaneCase(
            case_name="breakdown_extra_lane",
            state="In Progress",
            describe_stdout=LANE_VIEW,
            count_stdout=(
                "count = 3\n" 'lanes = {"Bug" = 1, ' '"Feature" = 2, ' '"Other" = 0}\n'
            ),
            expected_exit_code=2,
        ),
        CountLaneCase(
            case_name="breakdown_empty_when_lanes_declared",
            state="In Progress",
            describe_stdout=LANE_VIEW,
            count_stdout="count = 3\nlanes = {}\n",
            expected_exit_code=2,
        ),
        CountLaneCase(
            case_name="lane_free_bare_count_still_accepted",
            state="In Progress",
            describe_stdout=LANE_FREE_VIEW,
            count_stdout="count = 3\n",
            expected_exit_code=0,
        ),
        CountLaneCase(
            case_name="first_state_bare_count_rejected",
            state="Backlog",
            describe_stdout=LANE_VIEW,
            count_stdout="count = 3\n",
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


def test_count_breakdown_extra_lane_is_named(run_count: RunCount) -> None:
    # WHEN
    result = run_count(
        "In Progress",
        count_env(),
        HookResult(0, LANE_VIEW, ""),
        HookResult(
            0,
            "count = 3\n" 'lanes = {"Bug" = 1, "Feature" = 2, "Other" = 0}\n',
            "",
        ),
    )
    # THEN
    assert result.exit_code == 2
    assert result.output == (
        "invalid count output: invalid lanes breakdown; " "unknown key: 'Other'\n"
    )


class CountBreakdownUnknownKeyCase(NamedTuple):
    case_name: str
    describe_stdout: str
    count_stdout: str
    expected_output: str


def _count_breakdown_unknown_key_case_id(
    case: CountBreakdownUnknownKeyCase,
) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        CountBreakdownUnknownKeyCase(
            case_name="unknown_lane_with_invalid_value_is_named",
            describe_stdout=LANE_VIEW,
            count_stdout=(
                "count = 3\n" 'lanes = {"Bug" = 1, "Feature" = 2, "Other" = -1}\n'
            ),
            expected_output=(
                "invalid count output: invalid lanes breakdown; "
                "unknown key: 'Other'\n"
            ),
        ),
        CountBreakdownUnknownKeyCase(
            case_name="breakdown_on_laneless_board_names_lanes",
            describe_stdout=LANE_FREE_VIEW,
            count_stdout='count = 3\nlanes = {"Bug" = 3}\n',
            expected_output=(
                "invalid count output: invalid lanes breakdown; "
                "unknown key: 'lanes'\n"
            ),
        ),
        CountBreakdownUnknownKeyCase(
            case_name="breakdown_with_invalid_value_on_laneless_board_names_lanes",
            describe_stdout=LANE_FREE_VIEW,
            count_stdout='count = 3\nlanes = {"Bug" = -1}\n',
            expected_output=(
                "invalid count output: invalid lanes breakdown; "
                "unknown key: 'lanes'\n"
            ),
        ),
    ],
    ids=_count_breakdown_unknown_key_case_id,
)
def test_count_breakdown_unknown_keys_named_regardless_of_values(
    run_count: RunCount, case: CountBreakdownUnknownKeyCase
) -> None:
    # WHEN
    result = run_count(
        "In Progress",
        count_env(),
        HookResult(0, case.describe_stdout, ""),
        HookResult(0, case.count_stdout, ""),
    )
    # THEN
    assert result.exit_code == 2
    assert result.output == case.expected_output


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
            count_stdout='count = 3\nlanes = "Bug"\n',
        ),
        CountShapeCase(
            case_name="lane_entry_table",
            count_stdout='count = 3\nlanes = {"Bug" = {work = 1, wait = 1}}\n',
        ),
        CountShapeCase(
            case_name="lane_entry_list",
            count_stdout='count = 3\nlanes = {"Bug" = [1]}\n',
        ),
        CountShapeCase(
            case_name="lane_entry_bool",
            count_stdout='count = 3\nlanes = {"Bug" = true}\n',
        ),
        CountShapeCase(
            case_name="lane_entry_negative",
            count_stdout='count = 3\nlanes = {"Bug" = -1}\n',
        ),
        CountShapeCase(
            case_name="lane_entry_string",
            count_stdout='count = 3\nlanes = {"Bug" = "1"}\n',
        ),
        CountShapeCase(
            case_name="lane_entry_float",
            count_stdout='count = 3\nlanes = {"Bug" = 1.5}\n',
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

[wip_limits]
Backlog = inf
Done = inf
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


class LaneFinishRun(NamedTuple):
    result: Result
    called_hooks: tuple[str, ...]


RunLaneFinish = Callable[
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
    LaneFinishRun,
]


def lane_count(count: int, bug: int, feature: int) -> str:
    return f"count = {count}\n" f'lanes = {{"Bug" = {bug}, "Feature" = {feature}}}\n'


def lane_finish_env() -> dict[str, str]:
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
def run_lane_finish(runner: CliRunner) -> RunLaneFinish:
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
    ) -> LaneFinishRun:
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
        return LaneFinishRun(result=result, called_hooks=tuple(called_hooks))

    return _run


def test_finish_with_lane_room_pulls(
    run_lane_finish: RunLaneFinish,
) -> None:
    # WHEN
    run = run_lane_finish(
        "ticket-1",
        "In Progress",
        "token-1",
        lane_finish_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(1, 0, 0), ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-get-lane") == 1
    assert run.called_hooks.count("fake-finish") == 1
    assert run.called_hooks.count("fake-system-move") == 1


class LaneFinishBlockedCase(NamedTuple):
    case_name: str
    get_lane_result: HookResult


def _lane_finish_blocked_case_id(case: LaneFinishBlockedCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        LaneFinishBlockedCase(
            case_name="no_lane_reported",
            get_lane_result=HookResult(1, "", ""),
        ),
        LaneFinishBlockedCase(
            case_name="default_lane_cannot_start",
            get_lane_result=HookResult(0, "Feature\n", ""),
        ),
    ],
    ids=_lane_finish_blocked_case_id,
)
def test_finish_lane_blockers_leave_ticket_done_without_pull(
    run_lane_finish: RunLaneFinish, case: LaneFinishBlockedCase
) -> None:
    # WHEN
    run = run_lane_finish(
        "ticket-1",
        "In Progress",
        "token-1",
        lane_finish_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(1, 0, 0), ""),
        case.get_lane_result,
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-finish") == 1
    assert run.called_hooks.count("fake-get-lane") == 1
    assert "fake-system-move" not in run.called_hooks


def test_finish_lane_full_stays_done_without_pull(
    run_lane_finish: RunLaneFinish,
) -> None:
    # WHEN
    run = run_lane_finish(
        "ticket-1",
        "In Progress",
        "token-1",
        lane_finish_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(1, 1, 0), ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-finish") == 1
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
def test_finish_get_lane_contract_breaks(
    run_lane_finish: RunLaneFinish, case: GetLaneFailureCase
) -> None:
    # GIVEN
    env = lane_finish_env()
    if not case.get_lane_hook_set:
        env.pop("GET_LANE_HOOK", None)
    # WHEN
    run = run_lane_finish(
        "ticket-1",
        "In Progress",
        "token-1",
        env,
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(1, 0, 0), ""),
        case.get_lane_result,
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == case.expected_output
    assert "fake-finish" in run.called_hooks
    assert "fake-system-move" not in run.called_hooks


def test_finish_missing_lane_breakdown_on_decision_path(
    run_lane_finish: RunLaneFinish,
) -> None:
    # WHEN
    run = run_lane_finish(
        "ticket-1",
        "In Progress",
        "token-1",
        lane_finish_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, "count = 1\n", ""),
        HookResult(0, "Bug\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == "invalid count output: invalid lanes breakdown\n"
    assert "fake-finish" in run.called_hooks
    assert "fake-system-move" not in run.called_hooks


def test_finish_lane_free_backend_never_calls_get_lane(
    run_lane_finish: RunLaneFinish,
) -> None:
    # GIVEN
    lane_free_view = """states = ["Backlog", "In Progress", "Done"]

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf
"""
    # WHEN
    run = run_lane_finish(
        "ticket-1",
        "In Progress",
        "token-1",
        lane_finish_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, lane_free_view, ""),
        HookResult(0, "count = 1\n", ""),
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


def test_finish_default_lane_past_first_state_pulls(
    run_lane_finish: RunLaneFinish,
) -> None:
    # A started ticket in the default lane is unreachable
    # through core moves; backend-reported state can still
    # present one. The blocker bars starting in the default
    # lane, so a later finish still pulls.
    # WHEN
    run = run_lane_finish(
        "ticket-1",
        "Done",
        "token-1",
        lane_finish_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(0, 0, 0), ""),
        HookResult(0, "Feature\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-finish") == 1
    assert run.called_hooks.count("fake-system-move") == 1
    assert "fake-get-lane" not in run.called_hooks


def test_finish_without_default_lane_pulls_from_first_state(
    run_lane_finish: RunLaneFinish,
) -> None:
    # WHEN
    run = run_lane_finish(
        "ticket-1",
        "In Progress",
        "token-1",
        lane_finish_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, NO_DEFAULT_LANE_VIEW, ""),
        HookResult(0, lane_count(1, 0, 0), ""),
        HookResult(0, "Feature\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-finish") == 1
    assert run.called_hooks.count("fake-system-move") == 1


def test_claim_in_default_lane_then_finish_then_set_lane_then_continue_then_finish(
    runner: CliRunner, tmp_path: Path
) -> None:
    # GIVEN
    env = lane_finish_env()
    env["CLAIM_TICKET_HOOK"] = "fake-claim-ticket"
    env["SET_LANE_HOOK"] = "fake-set-lane"
    env["CONTINUE_HOOK"] = "fake-continue"
    ticket_lane = {"lane": "Feature"}
    ticket_moved = {"moved": False}
    called_hooks: list[str] = []

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        # Core stamps mutating hooks with
        # WORKPULL_TIMESTAMP (design 029); the
        # exact stamp is pinned in test_times.py.
        hook_env.pop("WORKPULL_TIMESTAMP", None)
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
            return HookResult(0, lane_count(0, 0, 0), "")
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
        if hook == "fake-finish":
            if hook_env != {
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-1",
            }:
                return HookResult(1, "", "")
            return HookResult(0, "ticket-1\n", "")
        if hook == "fake-continue":
            if hook_env != {
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-1",
            }:
                return HookResult(1, "", "")
            return HookResult(0, "ticket-1\n", "")
        if hook == "fake-list-done":
            if set(hook_env) != {"WORKPULL_STATE"}:
                return HookResult(1, "", "")
            if (
                hook_env["WORKPULL_STATE"] == "In Progress"
                and not ticket_moved["moved"]
            ):
                return HookResult(0, 'tickets = ["ticket-1"]\n', "")
            return HookResult(0, "tickets = []\n", "")
        if hook == "fake-system-move":
            if hook_env != {
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TO_STATE": "In Progress",
            }:
                return HookResult(1, "", "")
            ticket_moved["moved"] = True
            return HookResult(0, "ticket-1\n", "")
        return HookResult(1, "", "")

    # WHEN
    claim_file = str(tmp_path / "claim.toml")
    claim = runner.invoke(
        cli,
        ["claim-ticket", "Backlog", claim_file],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    finished = runner.invoke(
        cli,
        ["finish", "ticket-1", claim_file],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    reclaim_file = str(tmp_path / "reclaim.toml")
    reclaim = runner.invoke(
        cli,
        ["claim-ticket", "Backlog", reclaim_file],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    set_lane = runner.invoke(
        cli,
        ["set-lane", "ticket-1", "Bug", reclaim_file],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    continued = runner.invoke(
        cli,
        ["continue", "ticket-1", reclaim_file],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    pulled = runner.invoke(
        cli,
        ["finish", "ticket-1", reclaim_file],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    # THEN
    assert claim.exception is None
    assert claim.exit_code == 0
    assert claim.output == "ticket-1\n"
    assert finished.exception is None
    assert finished.exit_code == 0
    assert finished.output == "ticket-1\n"
    assert reclaim.exception is None
    assert reclaim.exit_code == 0
    assert reclaim.output == "ticket-1\n"
    assert set_lane.exception is None
    assert set_lane.exit_code == 0
    assert set_lane.output == "ticket-1\n"
    assert continued.exception is None
    assert continued.exit_code == 0
    assert continued.output == "ticket-1\n"
    assert pulled.exception is None
    assert pulled.exit_code == 0
    assert pulled.output == "ticket-1\n"
    assert called_hooks.count("fake-claim-ticket") == 2
    assert called_hooks.count("fake-set-lane") == 1
    assert called_hooks.count("fake-finish") == 2
    assert called_hooks.count("fake-continue") == 1
    assert called_hooks.count("fake-system-move") == 1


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
    env["LIST_DONE_HOOK"] = "fake-list-done"
    env["SYSTEM_MOVE_HOOK"] = "fake-system-move"
    env["GET_LANE_HOOK"] = "fake-get-lane"
    env["GET_STATE_HOOK"] = "fake-get-state"
    return env


@pytest.fixture
def run_lane_pull(runner: CliRunner) -> RunLanePull:
    def _run(
        env: dict[str, str],
        describe_result: HookResult,
        count_by_state: dict[str, HookResult],
        done_by_state: dict[str, HookResult],
        lane_by_ticket: dict[str, HookResult],
    ) -> LanePullRun:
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
        return LanePullRun(
            result=result, moved=tuple(moved), called_hooks=tuple(called_hooks)
        )

    return _run


def _pull_counts() -> dict[str, HookResult]:
    return {
        "Done": HookResult(0, lane_count(0, 0, 0), ""),
        "In Progress": HookResult(0, lane_count(1, 1, 0), ""),
        "Backlog": HookResult(0, lane_count(2, 0, 0), ""),
    }


def _pull_done() -> dict[str, HookResult]:
    return {
        "Done": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(0, "tickets = []\n", ""),
        "Backlog": HookResult(0, 'tickets = ["ticket-bug", "ticket-feature"]\n', ""),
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
            in_progress_count_stdout=lane_count(1, 1, 0),
            lane_by_ticket={
                "ticket-bug": HookResult(0, "Bug\n", ""),
                "ticket-feature": HookResult(0, "Feature\n", ""),
            },
            expected_output="ticket-feature\n",
            expected_moved=("ticket-feature",),
        ),
        PullLaneCase(
            case_name="no_lane",
            in_progress_count_stdout=lane_count(1, 1, 0),
            lane_by_ticket={
                "ticket-bug": HookResult(1, "", ""),
                "ticket-feature": HookResult(0, "Feature\n", ""),
            },
            expected_output="ticket-feature\n",
            expected_moved=("ticket-feature",),
        ),
        PullLaneCase(
            case_name="both_lanes_have_room",
            in_progress_count_stdout=lane_count(1, 0, 0),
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
        HookResult(0, NO_DEFAULT_LANE_VIEW, ""),
        counts,
        _pull_done(),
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
        "count = 1\n" 'lanes = {"Bug" = 1, ' '"Feature" = 2}\n',
        "",
    )
    # WHEN
    run = run_lane_pull(
        lane_pull_env(),
        HookResult(0, NO_DEFAULT_LANE_VIEW, ""),
        counts,
        _pull_done(),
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


def test_pull_skips_default_lane_ticket_out_of_first_state(
    run_lane_pull: RunLanePull,
) -> None:
    # GIVEN
    counts = _pull_counts()
    counts["In Progress"] = HookResult(0, lane_count(1, 0, 0), "")
    # WHEN
    run = run_lane_pull(
        lane_pull_env(),
        HookResult(0, LANE_VIEW, ""),
        counts,
        _pull_done(),
        {
            "ticket-bug": HookResult(0, "Bug\n", ""),
            "ticket-feature": HookResult(0, "Feature\n", ""),
        },
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-bug\n"
    assert run.moved == ("ticket-bug",)


def test_pull_undeclared_lane_stops_sweep_with_earlier_moves_standing(
    run_lane_pull: RunLanePull,
) -> None:
    # GIVEN
    counts = {
        "Done": HookResult(0, lane_count(0, 0, 0), ""),
        "In Progress": HookResult(0, lane_count(1, 0, 0), ""),
        "Backlog": HookResult(0, lane_count(0, 0, 0), ""),
    }
    done = {
        "Done": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(0, 'tickets = ["ticket-done"]\n', ""),
        "Backlog": HookResult(0, 'tickets = ["ticket-bad"]\n', ""),
    }
    # WHEN
    run = run_lane_pull(
        lane_pull_env(),
        HookResult(0, LANE_VIEW, ""),
        counts,
        done,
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

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf
"""
    counts = {
        "Done": HookResult(0, "count = 0\n", ""),
        "In Progress": HookResult(0, "count = 1\n", ""),
        "Backlog": HookResult(0, "count = 1\n", ""),
    }
    done = {
        "Done": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(0, "tickets = []\n", ""),
        "Backlog": HookResult(0, 'tickets = ["ticket-1"]\n', ""),
    }
    # WHEN
    run = run_lane_pull(
        lane_pull_env(),
        HookResult(0, lane_free_view, ""),
        counts,
        done,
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
            in_progress_count_stdout=lane_count(1, 1, 0),
            expected_moved=("ticket-1", "ticket-feature"),
        ),
        CascadeLaneCase(
            case_name="first_lane_has_room_moves_in_priority_order",
            in_progress_count_stdout=lane_count(1, 0, 0),
            expected_moved=("ticket-1", "ticket-bug", "ticket-feature"),
        ),
    ],
    ids=_cascade_lane_case_id,
)
def test_finish_walk_lane_room_in_priority_order(
    runner: CliRunner, case: CascadeLaneCase
) -> None:
    # GIVEN
    env = lane_finish_env()
    count_by_state = {
        "Done": HookResult(0, lane_count(0, 0, 0), ""),
        "In Progress": HookResult(0, case.in_progress_count_stdout, ""),
        "Backlog": HookResult(0, lane_count(0, 0, 0), ""),
    }
    # Done tickets by the state they sit in; the fake
    # backend routes along the linear chain, so the
    # candidates for a state are the done tickets in
    # the state before it. Finishing ticket-1 makes it
    # done in In Progress.
    done_in: dict[str, list[str]] = {
        "In Progress": ["ticket-1"],
        "Backlog": ["ticket-bug", "ticket-feature"],
    }
    lane_by_ticket = {
        "ticket-1": HookResult(0, "Bug\n", ""),
        "ticket-bug": HookResult(0, "Bug\n", ""),
        "ticket-feature": HookResult(0, "Feature\n", ""),
    }
    moved: list[str] = []

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        # Core stamps mutating hooks with
        # WORKPULL_TIMESTAMP (design 029); the
        # exact stamp is pinned in test_times.py.
        hook_env.pop("WORKPULL_TIMESTAMP", None)
        if hook == "fake-get-state":
            if set(hook_env) != {"WORKPULL_TICKET"}:
                return HookResult(1, "", "")
            for state, tickets in done_in.items():
                if hook_env["WORKPULL_TICKET"] in tickets:
                    return HookResult(0, state + "\n", "")
            return HookResult(1, "", "")
        if hook == "fake-describe":
            if hook_env != {}:
                return HookResult(1, "", "")
            return HookResult(0, NO_DEFAULT_LANE_VIEW, "")
        if hook == "fake-count":
            if set(hook_env) != {"WORKPULL_STATE"}:
                return HookResult(1, "", "")
            return count_by_state[hook_env["WORKPULL_STATE"]]
        if hook == "fake-get-lane":
            if set(hook_env) != {"WORKPULL_TICKET"}:
                return HookResult(1, "", "")
            return lane_by_ticket[hook_env["WORKPULL_TICKET"]]
        if hook == "fake-finish":
            if hook_env != {
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-1",
            }:
                return HookResult(1, "", "")
            return HookResult(0, "ticket-1\n", "")
        if hook == "fake-list-done":
            if set(hook_env) != {"WORKPULL_STATE"}:
                return HookResult(1, "", "")
            target = hook_env["WORKPULL_STATE"]
            predecessor = {"Done": "In Progress", "In Progress": "Backlog"}.get(target)
            tickets = done_in.get(predecessor, []) if predecessor else []
            names = ", ".join(f'"{ticket}"' for ticket in tickets)
            return HookResult(0, f"tickets = [{names}]\n", "")
        if hook == "fake-system-move":
            if set(hook_env) != {"WORKPULL_TICKET", "WORKPULL_TO_STATE"}:
                return HookResult(1, "", "")
            ticket = hook_env["WORKPULL_TICKET"]
            for tickets in done_in.values():
                if ticket in tickets:
                    tickets.remove(ticket)
            moved.append(ticket)
            return HookResult(0, ticket + "\n", "")
        return HookResult(1, "", "")

    # WHEN
    result = runner.invoke(
        cli,
        ["finish", "ticket-1", "-"],
        env=env,
        obj={"run_hook": _fake_run_hook},
        input="token-1\n",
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
    [str, str, dict[str, str], HookResult, HookResult, HookResult, HookResult],
    LaneAdoptRun,
]


def lane_adopt_env() -> dict[str, str]:
    env = dict(os.environ)
    env["GET_STATE_HOOK"] = "fake-get-state"
    env["DESCRIBE_HOOK"] = "fake-describe"
    env["COUNT_HOOK"] = "fake-count"
    env["GET_LANE_HOOK"] = "fake-get-lane"
    env["ADOPT_HOOK"] = "fake-adopt"
    env["PRIORITIZE_HOOK"] = "fake-prioritize"
    return env


@pytest.fixture
def run_lane_adopt(runner: CliRunner) -> RunLaneAdopt:
    def _run(
        ticket: str,
        lane: str,
        env: dict[str, str],
        get_state_result: HookResult,
        describe_result: HookResult,
        count_result: HookResult,
        adopt_result: HookResult,
    ) -> LaneAdoptRun:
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
        "Bug",
        lane_adopt_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(1, 0, 0), ""),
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


class LaneAdoptRefusalCase(NamedTuple):
    case_name: str
    lane: str
    get_state_stdout: str
    count_stdout: str
    expected_output: str
    expected_count_calls: int


def _lane_adopt_refusal_case_id(case: LaneAdoptRefusalCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        LaneAdoptRefusalCase(
            case_name="lane_full",
            lane="Bug",
            get_state_stdout="In Progress\n",
            count_stdout=lane_count(1, 1, 0),
            expected_output="adopt refused: lane 'Bug' is at its limit\n",
            expected_count_calls=1,
        ),
        LaneAdoptRefusalCase(
            case_name="state_full_skips_lane_total_fetch",
            lane="Bug",
            get_state_stdout="In Progress\n",
            count_stdout=lane_count(3, 0, 0),
            expected_output="adopt refused: 'In Progress' is at its limit\n",
            expected_count_calls=1,
        ),
        LaneAdoptRefusalCase(
            case_name="default_lane_cannot_start",
            lane="Feature",
            get_state_stdout="In Progress\n",
            count_stdout=lane_count(1, 0, 0),
            expected_output="adopt refused: ticket cannot start in the default lane\n",
            expected_count_calls=1,
        ),
        LaneAdoptRefusalCase(
            case_name="default_lane_refusal_precedes_lane_limit",
            lane="Feature",
            get_state_stdout="In Progress\n",
            count_stdout=lane_count(2, 0, 2),
            expected_output="adopt refused: ticket cannot start in the default lane\n",
            expected_count_calls=1,
        ),
    ],
    ids=_lane_adopt_refusal_case_id,
)
def test_adopt_in_progress_lane_refusals(
    run_lane_adopt: RunLaneAdopt, case: LaneAdoptRefusalCase
) -> None:
    # WHEN
    run = run_lane_adopt(
        "ticket-1",
        case.lane,
        lane_adopt_env(),
        HookResult(0, case.get_state_stdout, ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, case.count_stdout, ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == case.expected_output
    assert "fake-adopt" not in run.called_hooks
    assert "fake-get-lane" not in run.called_hooks
    assert run.adopt_env == {}
    assert run.called_hooks.count("fake-count") == case.expected_count_calls


def test_adopt_into_terminal_state_with_default_lane(
    run_lane_adopt: RunLaneAdopt,
) -> None:
    # WHEN
    run = run_lane_adopt(
        "ticket-1",
        "Feature",
        lane_adopt_env(),
        HookResult(0, "Done\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(0, 0, 0), ""),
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
        "WORKPULL_LANE": "Feature",
        "WORKPULL_TO_STATE": "Done",
    }


def test_adopt_first_state_stays_ungated_with_lanes(
    run_lane_adopt: RunLaneAdopt,
) -> None:
    # WHEN
    run = run_lane_adopt(
        "ticket-1",
        "Bug",
        lane_adopt_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(0, 0, 0), ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks == (
        "fake-describe",
        "fake-get-state",
        "fake-adopt",
        "fake-prioritize",
    )
    assert run.adopt_env == {"WORKPULL_TICKET": "ticket-1", "WORKPULL_LANE": "Bug"}


def test_adopt_in_progress_without_default_lane(run_lane_adopt: RunLaneAdopt) -> None:
    # WHEN
    run = run_lane_adopt(
        "ticket-1",
        "Feature",
        lane_adopt_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, NO_DEFAULT_LANE_VIEW, ""),
        HookResult(0, lane_count(1, 0, 0), ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert "fake-get-lane" not in run.called_hooks
    assert run.adopt_env == {
        "WORKPULL_TICKET": "ticket-1",
        "WORKPULL_LANE": "Feature",
        "WORKPULL_TO_STATE": "In Progress",
    }


def test_adopt_first_state_in_default_lane_stays_ungated(
    run_lane_adopt: RunLaneAdopt,
) -> None:
    # WHEN
    run = run_lane_adopt(
        "ticket-1",
        "Feature",
        lane_adopt_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(0, 0, 0), ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks == (
        "fake-describe",
        "fake-get-state",
        "fake-adopt",
        "fake-prioritize",
    )
    assert run.adopt_env == {
        "WORKPULL_TICKET": "ticket-1",
        "WORKPULL_LANE": "Feature",
    }


def test_adopt_lane_free_backend_never_calls_get_lane(
    run_lane_adopt: RunLaneAdopt,
) -> None:
    # GIVEN
    lane_free_view = """states = ["Backlog", "In Progress", "Done"]

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf
"""
    # WHEN
    run = run_lane_adopt(
        "ticket-1",
        "WORKPULL_NO_LANE",
        lane_adopt_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, lane_free_view, ""),
        HookResult(0, "count = 1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert "fake-get-lane" not in run.called_hooks
    assert run.adopt_env == {
        "WORKPULL_TICKET": "ticket-1",
        "WORKPULL_LANE": "WORKPULL_NO_LANE",
        "WORKPULL_TO_STATE": "In Progress",
    }


NO_WORKING_LANE_VIEW = """states = ["Backlog", "Done"]
swimlanes = ["Bug", "Feature"]
default_lane = "Feature"

[wip_limits]
Backlog = inf
Done = inf

[lane_limits]
Bug = 1
Feature = 1
"""


def _multi_count_by_state(in_progress: str, review: str) -> dict[str, HookResult]:
    return {
        "Backlog": HookResult(0, lane_count(0, 0, 0), ""),
        "In Progress": HookResult(0, in_progress, ""),
        "Review": HookResult(0, review, ""),
        "Done": HookResult(0, lane_count(0, 0, 0), ""),
    }


def _run_multi_finish(
    runner: CliRunner,
    current_state: str,
    next_state: str,
    count_by_state: dict[str, HookResult],
    lane: str,
) -> LaneFinishRun:
    env = lane_finish_env()
    called_hooks: list[str] = []
    ticket_moved = {"moved": False}

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        # Core stamps mutating hooks with
        # WORKPULL_TIMESTAMP (design 029); the
        # exact stamp is pinned in test_times.py.
        hook_env.pop("WORKPULL_TIMESTAMP", None)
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
        if hook == "fake-finish":
            if hook_env != {
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-1",
            }:
                return HookResult(1, "", "")
            return HookResult(0, "ticket-1\n", "")
        if hook == "fake-list-done":
            if set(hook_env) != {"WORKPULL_STATE"}:
                return HookResult(1, "", "")
            if hook_env["WORKPULL_STATE"] == next_state and not ticket_moved["moved"]:
                return HookResult(0, 'tickets = ["ticket-1"]\n', "")
            return HookResult(0, "tickets = []\n", "")
        if hook == "fake-system-move":
            if hook_env != {
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TO_STATE": next_state,
            }:
                return HookResult(1, "", "")
            ticket_moved["moved"] = True
            return HookResult(0, "ticket-1\n", "")
        return HookResult(1, "", "")

    result = runner.invoke(
        cli,
        ["finish", "ticket-1", "-"],
        env=env,
        obj={"run_hook": _fake_run_hook},
        input="token-1\n",
    )
    return LaneFinishRun(result=result, called_hooks=tuple(called_hooks))


def test_finish_stays_done_when_lane_total_full_in_other_state(
    runner: CliRunner,
) -> None:
    # WHEN
    run = _run_multi_finish(
        runner,
        "Backlog",
        "In Progress",
        _multi_count_by_state(
            lane_count(0, 0, 0),
            lane_count(1, 1, 0),
        ),
        "Bug",
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-finish") == 1
    assert "fake-system-move" not in run.called_hooks


def test_finish_working_to_working_pulls_at_lane_limit(
    runner: CliRunner,
) -> None:
    # WHEN
    run = _run_multi_finish(
        runner,
        "In Progress",
        "Review",
        _multi_count_by_state(
            lane_count(1, 1, 0),
            lane_count(0, 0, 0),
        ),
        "Bug",
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert run.called_hooks.count("fake-finish") == 1
    assert run.called_hooks.count("fake-system-move") == 1


def test_finish_into_terminal_state_needs_no_lane(
    run_lane_finish: RunLaneFinish,
) -> None:
    # WHEN
    run = run_lane_finish(
        "ticket-1",
        "Done",
        "token-1",
        lane_finish_env(),
        HookResult(0, "In Progress\n", ""),
        HookResult(0, LANE_VIEW, ""),
        HookResult(0, lane_count(0, 0, 0), ""),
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


def test_finish_out_of_first_state_into_terminal_pulls_without_lane_check(
    run_lane_finish: RunLaneFinish,
) -> None:
    # A pull into a terminal state fetches no lane, so
    # the default-lane blocker does not apply when the
    # first state's successor is terminal: lanes gate
    # working states only.
    # WHEN
    run = run_lane_finish(
        "ticket-1",
        "Done",
        "token-1",
        lane_finish_env(),
        HookResult(0, "Backlog\n", ""),
        HookResult(0, NO_WORKING_LANE_VIEW, ""),
        HookResult(0, lane_count(0, 0, 0), ""),
        HookResult(0, "Feature\n", ""),
        HookResult(0, "ticket-1\n", ""),
        HookResult(0, "ticket-1\n", ""),
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-1\n"
    assert "fake-get-lane" not in run.called_hooks
    assert run.called_hooks.count("fake-system-move") == 1


def test_pull_already_counted_candidate_moves_at_lane_limit(
    run_lane_pull: RunLanePull,
) -> None:
    # GIVEN
    counts = _multi_count_by_state(
        lane_count(1, 1, 0),
        lane_count(0, 0, 0),
    )
    done = {
        "Backlog": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(0, 'tickets = ["ticket-bug"]\n', ""),
        "Review": HookResult(0, "tickets = []\n", ""),
        "Done": HookResult(0, "tickets = []\n", ""),
    }
    # WHEN
    run = run_lane_pull(
        lane_pull_env(),
        HookResult(0, MULTI_LANE_VIEW, ""),
        counts,
        done,
        {"ticket-bug": HookResult(0, "Bug\n", "")},
    )
    # THEN
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "ticket-bug\n"
    assert run.moved == ("ticket-bug",)


def test_pull_working_to_working_moves_despite_unrelated_count_failure(
    run_lane_pull: RunLanePull,
) -> None:
    # GIVEN
    counts = {
        "Backlog": HookResult(0, lane_count(0, 0, 0), ""),
        "In Progress": HookResult(3, "", ""),
        "Review": HookResult(0, lane_count(0, 0, 0), ""),
        "Done": HookResult(0, lane_count(0, 0, 0), ""),
    }
    done = {
        "Backlog": HookResult(0, "tickets = []\n", ""),
        "In Progress": HookResult(0, 'tickets = ["ticket-bug"]\n', ""),
        "Review": HookResult(0, "tickets = []\n", ""),
        "Done": HookResult(0, "tickets = []\n", ""),
    }
    # WHEN
    run = run_lane_pull(
        lane_pull_env(),
        HookResult(0, MULTI_LANE_VIEW, ""),
        counts,
        done,
        {"ticket-bug": HookResult(0, "Bug\n", "")},
    )
    # THEN
    assert run.result.exit_code == 3
    assert run.result.output == (
        "ticket-bug\n"
        "COUNT_HOOK failed with exit code 3: hook wrote nothing to stderr\n"
    )
    assert run.moved == ("ticket-bug",)


def test_pull_skips_lane_whose_total_is_full_in_other_state(
    run_lane_pull: RunLanePull,
) -> None:
    # GIVEN
    view = """states = ["Backlog", "In Progress", "Review", "Done"]
swimlanes = ["Bug", "Feature"]

[wip_limits]
Backlog = inf
"In Progress" = 2
Review = 2
Done = inf

[lane_limits]
Bug = 1
Feature = 3
"""
    counts = _multi_count_by_state(
        lane_count(0, 0, 0),
        lane_count(1, 1, 0),
    )
    done = {
        "Backlog": HookResult(0, 'tickets = ["ticket-bug", "ticket-feature"]\n', ""),
        "In Progress": HookResult(0, "tickets = []\n", ""),
        "Review": HookResult(0, "tickets = []\n", ""),
        "Done": HookResult(0, "tickets = []\n", ""),
    }
    # WHEN
    run = run_lane_pull(
        lane_pull_env(),
        HookResult(0, view, ""),
        counts,
        done,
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
        # Core stamps mutating hooks with
        # WORKPULL_TIMESTAMP (design 029); the
        # exact stamp is pinned in test_times.py.
        hook_env.pop("WORKPULL_TIMESTAMP", None)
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
        if hook == "fake-adopt":
            captured_env.update(hook_env)
            if hook_env.get("WORKPULL_TICKET") != "ticket-1":
                return HookResult(1, "", "")
            return HookResult(0, "ticket-1\n", "")
        if hook == "fake-prioritize":
            if hook_env != {
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_AFTER": "WORKPULL_BOTTOM",
            }:
                return HookResult(1, "", "")
            return HookResult(0, "ticket-1\n", "")
        return HookResult(1, "", "")

    result = runner.invoke(
        cli, ["adopt", "ticket-1", lane], env=env, obj={"run_hook": _fake_run_hook}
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
            lane_count(1, 1, 0),
            lane_count(0, 0, 0),
        ),
        "Bug",
    )
    # THEN
    assert run.result.exit_code == 2
    assert run.result.output == "adopt refused: lane 'Bug' is at its limit\n"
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
            lane_count(1, 1, 0),
            lane_count(0, 0, 0),
        ),
        "Bug",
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
