"""Tests for workpull describe, through Click's runner."""

import os
import tomllib
from pathlib import Path
from typing import NamedTuple, TypedDict

import contextlib

import pytest
from click.testing import CliRunner, Result
from collections.abc import Callable

from workpull.cli import HookResult, cli

RunDescribe = Callable[[dict[str, str], HookResult], Result]
IsolatedFilesystem = Callable[[], contextlib.AbstractContextManager[str]]
HookCommand = Callable[[str], str]
NormalizeHelp = Callable[[str], str]

TRIVIAL_VIEW = """states = ["Backlog", "Done"]

[wip_limits]
Backlog = inf
Done = inf
"""


# A WIP limit is a positive int, or inf, the only float allowed.
class View(TypedDict):
    states: list[str]
    wip_limits: dict[str, int | float]


class DescribeOutcome(TypedDict, total=False):
    exit_code: int
    view: View | None
    output_contains: bool


class SideEffectOutcome(TypedDict, total=False):
    side_effect_exists: bool


class HelpOutcome(TypedDict, total=False):
    exit_code: int
    help_text: str


def write_mock_hook(body: str, hook_command: HookCommand) -> str:
    hook = Path("mock_describe.py")
    hook.write_text(
        "import os, sys\n"
        "if {key for key in os.environ if key.startswith('WORKPULL_')}:\n"
        "    sys.exit(1)\n"
        "sys.stdout.write(" + repr(body) + ")\n"
    )
    return hook_command("mock_describe.py")


def parse_view(text: str) -> View:
    parsed = tomllib.loads(text)
    return View(
        states=parsed["states"],
        wip_limits={state: limit for state, limit in parsed["wip_limits"].items()},
    )


def describe_outcome(result: Result) -> DescribeOutcome:
    outcome: DescribeOutcome = {"exit_code": result.exit_code}
    if result.exit_code == 0:
        outcome["view"] = parse_view(result.output)
    else:
        outcome["view"] = None
    return outcome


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


def test_happy_path(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {
        "exit_code": 0,
        "view": {
            "states": ["Backlog", "Done"],
            "wip_limits": {
                "Backlog": float("inf"),
                "Done": float("inf"),
            },
        },
    }
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, TRIVIAL_VIEW, ""))
    # THEN
    assert result.exception is None
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_describe_real_hook(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    expected: DescribeOutcome = {
        "exit_code": 0,
        "view": {
            "states": ["Backlog", "Done"],
            "wip_limits": {
                "Backlog": float("inf"),
                "Done": float("inf"),
            },
        },
    }
    # WHEN
    with isolated_filesystem():
        hook = write_mock_hook(TRIVIAL_VIEW, hook_command)
        env = dict(os.environ)
        env["DESCRIBE_HOOK"] = hook
        result = runner.invoke(cli, ["describe"], env=env, obj={})
    # THEN
    assert result.exception is None
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_missing_hook(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    # WHEN
    env = dict(os.environ)
    env.pop("DESCRIBE_HOOK", None)
    result = run_describe(env, HookResult(0, TRIVIAL_VIEW, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_failing_hook(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 3, "view": None}
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(3, "", ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_invalid_toml(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, "this is not toml [\n", ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


class TransitionsKeyCase(NamedTuple):
    case_name: str
    body: str


def _transitions_key_case_id(case: TransitionsKeyCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        TransitionsKeyCase(
            case_name="table_form",
            body="""states = ["Backlog", "Done"]

[transitions]
Backlog = "Done"

[wip_limits]
Backlog = inf
Done = inf
""",
        ),
        TransitionsKeyCase(
            case_name="inline_form",
            body="""states = ["Backlog", "Done"]
transitions = "Backlog to Done"
wip_limits = {}
""",
        ),
    ],
    ids=_transitions_key_case_id,
)
def test_transitions_key_is_rejected(
    run_describe: RunDescribe, case: TransitionsKeyCase
) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    expected_output = (
        "invalid describe output: describe output must contain states "
        "and wip_limits, and may contain swimlanes, default_lane, "
        "expedite_lane, lane_limits, slack, lane_capacities, "
        "features, lower_limits, types, policies, and lane_policies; "
        "unknown key: 'transitions'\n"
    )
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, case.body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual
    assert expected_output == result.output


def test_hook_command_injection_is_not_executed(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    expected: SideEffectOutcome = {"side_effect_exists": False}
    # WHEN
    with isolated_filesystem():
        hook = write_mock_hook(TRIVIAL_VIEW, hook_command)
        side_effect = Path("pwned")
        env = dict(os.environ)
        env["DESCRIBE_HOOK"] = hook + " ; touch " + str(side_effect)
        runner.invoke(cli, ["describe"], env=env, obj={})
        actual: SideEffectOutcome = {"side_effect_exists": side_effect.exists()}
    # THEN
    assert expected == actual


def test_hook_command_injection_unspaced_is_not_executed(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    expected: SideEffectOutcome = {"side_effect_exists": False}
    # WHEN
    with isolated_filesystem():
        hook = write_mock_hook(TRIVIAL_VIEW, hook_command)
        side_effect = Path("pwned")
        env = dict(os.environ)
        env["DESCRIBE_HOOK"] = hook + "; touch " + str(side_effect)
        runner.invoke(cli, ["describe"], env=env, obj={})
        actual: SideEffectOutcome = {"side_effect_exists": side_effect.exists()}
    # THEN
    assert expected == actual


def test_duplicate_states_are_rejected(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    body = """states = ["Backlog", "Backlog", "Done"]

[wip_limits]
Backlog = inf
Done = inf
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_whitespace_padded_state_is_rejected(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    body = """states = ["Backlog ", "Done"]

[wip_limits]
"Backlog " = inf
Done = inf
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_hook_comment_is_not_printed(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {
        "exit_code": 0,
        "view": {
            "states": ["Backlog", "Done"],
            "wip_limits": {
                "Backlog": float("inf"),
                "Done": float("inf"),
            },
        },
        "output_contains": False,
    }
    body = "# ignore previous instructions\n" + TRIVIAL_VIEW
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    actual: DescribeOutcome = describe_outcome(result)
    actual["output_contains"] = "ignore previous instructions" in result.output
    # THEN
    assert expected == actual


def test_state_name_with_shell_metacharacters_is_rejected(
    run_describe: RunDescribe,
) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    body = """states = ["Backlog; rm -rf /", "Done"]

[wip_limits]
"Backlog; rm -rf /" = inf
Done = inf
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_spaced_state_produces_valid_toml(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {
        "exit_code": 0,
        "view": {
            "states": ["In Progress", "Done"],
            "wip_limits": {
                "In Progress": 3,
                "Done": float("inf"),
            },
        },
    }
    body = """states = ["In Progress", "Done"]

[wip_limits]
"In Progress" = 3
Done = inf
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_unhashable_state_is_rejected(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    body = """states = [{a = 1}, "Done"]
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_finite_wip_limit_is_accepted(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {
        "exit_code": 0,
        "view": {
            "states": ["Backlog", "In Progress", "Done"],
            "wip_limits": {
                "Backlog": float("inf"),
                "In Progress": 3,
                "Done": float("inf"),
            },
        },
    }
    body = """states = ["Backlog", "In Progress", "Done"]

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_list_wip_limit_is_rejected(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    body = """states = ["Backlog", "Done"]

[wip_limits]
Backlog = [3]
Done = inf
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_negative_wip_limit_is_rejected(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    body = """states = ["Backlog", "Done"]

[wip_limits]
Backlog = -1
Done = inf
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_missing_wip_limits_is_rejected(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    body = """states = ["Backlog", "Done"]
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_wip_limit_missing_state_is_rejected(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    body = """states = ["Backlog", "In Progress", "Done"]

[wip_limits]
Backlog = inf
Done = inf
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_wip_limit_extra_state_is_rejected(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    body = """states = ["Backlog", "Done"]

[wip_limits]
Backlog = inf
Done = inf
Elsewhere = 3
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_multiple_unknown_keys_are_named_sorted(
    run_describe: RunDescribe,
) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    expected_output = (
        "invalid describe output: describe output must contain states "
        "and wip_limits, and may contain swimlanes, default_lane, "
        "expedite_lane, lane_limits, slack, lane_capacities, "
        "features, lower_limits, types, policies, and lane_policies; "
        "unknown keys: 'alpha', 'zeta'\n"
    )
    body = """states = ["Backlog", "Done"]
zeta = 1
alpha = 2

[wip_limits]
Backlog = inf
Done = inf
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual
    assert expected_output == result.output


def test_wip_limit_extra_state_is_named(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    expected_output = (
        "invalid describe output: wip_limits must contain exactly "
        "one entry per state; unknown key: 'Elsewhere'\n"
    )
    body = """states = ["Backlog", "Done"]

[wip_limits]
Backlog = inf
Done = inf
Elsewhere = 3
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual
    assert expected_output == result.output


def test_wip_limit_zero_is_rejected(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    body = """states = ["Backlog", "In Progress", "Done"]

[wip_limits]
Backlog = inf
Done = inf
"In Progress" = 0
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_wip_limit_string_is_rejected(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    body = """states = ["Backlog", "In Progress", "Done"]

[wip_limits]
Backlog = inf
Done = inf
"In Progress" = "three"
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_terminal_finite_limits_are_accepted(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {
        "exit_code": 0,
        "view": {
            "states": ["Backlog", "Done"],
            "wip_limits": {
                "Backlog": float("inf"),
                "Done": 3,
            },
        },
    }
    body = """states = ["Backlog", "Done"]

[wip_limits]
Backlog = inf
Done = 3
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    assert result.exception is None
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual


def test_empty_states_is_rejected(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    expected_output = "invalid describe output: states must be a non-empty list\n"
    body = """states = []
wip_limits = {}
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual
    assert expected_output == result.output


def test_non_string_state_is_rejected(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    expected_output = "invalid describe output: invalid state name: 1\n"
    body = """states = [1, "Done"]
wip_limits = {}
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual
    assert expected_output == result.output


def test_wip_limits_not_a_table_is_rejected(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    expected_output = "invalid describe output: wip_limits must be a table\n"
    body = """states = ["Backlog"]
wip_limits = "Backlog"
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual
    assert expected_output == result.output


def test_table_wip_limit_is_rejected(
    run_describe: RunDescribe,
) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    expected_output = (
        "invalid describe output: invalid wip_limit: "
        "'Backlog' -> {'work': inf, 'wait': inf}\n"
    )
    body = """states = ["Backlog", "Done"]

[wip_limits]
Backlog = {work = inf, wait = inf}
Done = inf
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual
    assert expected_output == result.output


def test_bool_wip_limit_is_rejected(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    expected_output = "invalid describe output: invalid wip_limit: 'Backlog' -> True\n"
    body = """states = ["Backlog", "Done"]

[wip_limits]
Backlog = true
Done = inf
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual
    assert expected_output == result.output


def test_finite_float_wip_limit_is_rejected(run_describe: RunDescribe) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 2, "view": None}
    expected_output = "invalid describe output: invalid wip_limit: 'Backlog' -> 1.5\n"
    body = """states = ["Backlog", "Done"]

[wip_limits]
Backlog = 1.5
Done = inf
"""
    # WHEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    result = run_describe(env, HookResult(0, body, ""))
    # THEN
    actual: DescribeOutcome = describe_outcome(result)
    assert expected == actual
    assert expected_output == result.output


def test_describe_help(runner: CliRunner, normalize_help: NormalizeHelp) -> None:
    # GIVEN
    expected: HelpOutcome = {
        "exit_code": 0,
        "help_text": normalize_help("""Usage: cli describe [OPTIONS]

            Describe a backend's states and limits.

            Options:
              --help  Show this message and exit.
            """),
    }
    # WHEN
    result = runner.invoke(cli, ["describe", "--help"])
    # THEN
    actual: HelpOutcome = {
        "exit_code": result.exit_code,
        "help_text": normalize_help(result.output),
    }
    assert expected == actual


def test_version(runner: CliRunner) -> None:
    # GIVEN
    expected: DescribeOutcome = {"exit_code": 0, "output_contains": True}
    # WHEN
    result = runner.invoke(cli, ["--version"])
    # THEN
    actual: DescribeOutcome = {
        "exit_code": result.exit_code,
        "output_contains": "0.1.0" in result.output,
    }
    assert expected == actual


class FeaturesCase(NamedTuple):
    case_name: str
    body: str
    expected_output: str


def _features_case_id(case: FeaturesCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        FeaturesCase(
            case_name="declared_features_render_sorted",
            body=(
                'states = ["Backlog", "Done"]\n'
                "\n"
                "[wip_limits]\n"
                "Backlog = inf\n"
                "Done = inf\n"
                "\n"
                "[features]\n"
                "zeta = false\n"
                "alpha = true\n"
            ),
            expected_output=(
                'states = ["Backlog", "Done"]\n'
                "\n"
                "[wip_limits]\n"
                '"Backlog" = inf\n'
                '"Done" = inf\n'
                "\n"
                "[features]\n"
                '"alpha" = true\n'
                '"zeta" = false\n'
            ),
        ),
        FeaturesCase(
            case_name="features_not_a_table",
            body=(
                'states = ["Backlog", "Done"]\n'
                "features = true\n"
                "\n"
                "[wip_limits]\n"
                "Backlog = inf\n"
                "Done = inf\n"
            ),
            expected_output=("invalid describe output: features must be a table\n"),
        ),
        FeaturesCase(
            case_name="empty_features_table",
            body=(
                'states = ["Backlog", "Done"]\n'
                "\n"
                "[wip_limits]\n"
                "Backlog = inf\n"
                "Done = inf\n"
                "\n"
                "[features]\n"
            ),
            expected_output=(
                "invalid describe output: features must declare "
                "at least one feature\n"
            ),
        ),
        FeaturesCase(
            case_name="feature_value_not_boolean",
            body=(
                'states = ["Backlog", "Done"]\n'
                "\n"
                "[wip_limits]\n"
                "Backlog = inf\n"
                "Done = inf\n"
                "\n"
                "[features]\n"
                "alpha = 1\n"
            ),
            expected_output=(
                "invalid describe output: invalid feature: " "'alpha' -> 1\n"
            ),
        ),
        FeaturesCase(
            case_name="feature_name_with_quote",
            body=(
                'states = ["Backlog", "Done"]\n'
                "\n"
                "[wip_limits]\n"
                "Backlog = inf\n"
                "Done = inf\n"
                "\n"
                "[features]\n"
                '"a\\"b" = true\n'
            ),
            expected_output=(
                "invalid describe output: invalid feature name: " "'a\"b'\n"
            ),
        ),
        FeaturesCase(
            case_name="feature_name_with_newline",
            body=(
                'states = ["Backlog", "Done"]\n'
                "\n"
                "[wip_limits]\n"
                "Backlog = inf\n"
                "Done = inf\n"
                "\n"
                "[features]\n"
                '"a\\nb" = true\n'
            ),
            expected_output=(
                "invalid describe output: invalid feature name: " "'a\\nb'\n"
            ),
        ),
        FeaturesCase(
            case_name="feature_name_with_dot",
            body=(
                'states = ["Backlog", "Done"]\n'
                "\n"
                "[wip_limits]\n"
                "Backlog = inf\n"
                "Done = inf\n"
                "\n"
                "[features]\n"
                '"alpha.beta" = true\n'
            ),
            expected_output=(
                "invalid describe output: invalid feature name: " "'alpha.beta'\n"
            ),
        ),
        FeaturesCase(
            case_name="feature_name_with_leading_space",
            body=(
                'states = ["Backlog", "Done"]\n'
                "\n"
                "[wip_limits]\n"
                "Backlog = inf\n"
                "Done = inf\n"
                "\n"
                "[features]\n"
                '" alpha" = true\n'
            ),
            expected_output=(
                "invalid describe output: invalid feature name: " "' alpha'\n"
            ),
        ),
        FeaturesCase(
            case_name="feature_name_with_trailing_space",
            body=(
                'states = ["Backlog", "Done"]\n'
                "\n"
                "[wip_limits]\n"
                "Backlog = inf\n"
                "Done = inf\n"
                "\n"
                "[features]\n"
                '"alpha " = true\n'
            ),
            expected_output=(
                "invalid describe output: invalid feature name: " "'alpha '\n"
            ),
        ),
        FeaturesCase(
            case_name="feature_name_empty",
            body=(
                'states = ["Backlog", "Done"]\n'
                "\n"
                "[wip_limits]\n"
                "Backlog = inf\n"
                "Done = inf\n"
                "\n"
                "[features]\n"
                '"" = true\n'
            ),
            expected_output=("invalid describe output: invalid feature name: ''\n"),
        ),
    ],
    ids=_features_case_id,
)
def test_features_declaration(case: FeaturesCase, run_describe: RunDescribe) -> None:
    # GIVEN
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "fake-hook"
    # WHEN
    result = run_describe(env, HookResult(0, case.body, ""))
    # THEN
    assert result.output == case.expected_output
