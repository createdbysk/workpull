"""Tests for lower limits (design 037), through Click's runner."""

import os
import sys
from pathlib import Path
from typing import NamedTuple, override

import pytest
from click.testing import CliRunner, Result

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from plugins.github_adapter import github_backend as backend
from workpull.cli import HookResult, cli

from conftest import make_fake_run_hook

DESCRIBE = (
    'states = ["Options", "Backlog", "In Progress", "Done"]\n'
    "\n"
    "[wip_limits]\n"
    "Options = inf\n"
    "Backlog = 5\n"
    '"In Progress" = 2\n'
    "Done = inf\n"
    "\n"
    "[lower_limits]\n"
    "Options = 3\n"
    "Backlog = 4\n"
)


def run_cli(
    runner: CliRunner,
    args: list[str],
    results: dict[str, HookResult],
) -> Result:
    env = dict(os.environ)
    for name in results:
        env[name] = name.lower()
    by_hook = {name.lower(): result for name, result in results.items()}
    fake_run_hook = make_fake_run_hook(by_hook, [])
    return runner.invoke(cli, args, env=env, obj={"run_hook": fake_run_hook})


class DescribeCase(NamedTuple):
    case_name: str
    body: str
    expected_output: str


def _describe_case_id(case: DescribeCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        DescribeCase(
            case_name="declared_lower_limits_render_in_state_order",
            body=DESCRIBE,
            expected_output=(
                'states = ["Options", "Backlog", "In Progress", "Done"]\n'
                "\n"
                "[wip_limits]\n"
                '"Options" = inf\n'
                '"Backlog" = 5\n'
                '"In Progress" = 2\n'
                '"Done" = inf\n'
                "\n"
                "[lower_limits]\n"
                '"Options" = 3\n'
                '"Backlog" = 4\n'
            ),
        ),
        DescribeCase(
            case_name="zero_lower_limit_is_declared_no_signal",
            body=DESCRIBE.replace("Backlog = 4", "Backlog = 0"),
            expected_output=(
                'states = ["Options", "Backlog", "In Progress", "Done"]\n'
                "\n"
                "[wip_limits]\n"
                '"Options" = inf\n'
                '"Backlog" = 5\n'
                '"In Progress" = 2\n'
                '"Done" = inf\n'
                "\n"
                "[lower_limits]\n"
                '"Options" = 3\n'
                '"Backlog" = 0\n'
            ),
        ),
        DescribeCase(
            case_name="lower_limits_not_a_table",
            body=DESCRIBE.replace(
                "[lower_limits]\nOptions = 3\nBacklog = 4\n",
                "",
            ).replace(
                "[wip_limits]",
                "lower_limits = 3\n\n[wip_limits]",
            ),
            expected_output=("invalid describe output: lower_limits must be a table\n"),
        ),
        DescribeCase(
            case_name="empty_lower_limits_table",
            body=DESCRIBE.replace("Options = 3\nBacklog = 4\n", ""),
            expected_output=(
                "invalid describe output: lower_limits must declare "
                "at least one state\n"
            ),
        ),
        DescribeCase(
            case_name="lower_limit_names_undeclared_state",
            body=DESCRIBE.replace("Backlog = 4", "Elsewhere = 4"),
            expected_output=(
                "invalid describe output: lower_limits must contain "
                "only declared states; unknown key: 'Elsewhere'\n"
            ),
        ),
        DescribeCase(
            case_name="lower_limit_negative",
            body=DESCRIBE.replace("Backlog = 4", "Backlog = -1"),
            expected_output=(
                "invalid describe output: invalid lower limit: " "'Backlog' -> -1\n"
            ),
        ),
        DescribeCase(
            case_name="lower_limit_not_an_integer",
            body=DESCRIBE.replace("Backlog = 4", "Backlog = 1.5"),
            expected_output=(
                "invalid describe output: invalid lower limit: " "'Backlog' -> 1.5\n"
            ),
        ),
        DescribeCase(
            case_name="lower_limit_boolean",
            body=DESCRIBE.replace("Backlog = 4", "Backlog = true"),
            expected_output=(
                "invalid describe output: invalid lower limit: " "'Backlog' -> True\n"
            ),
        ),
        DescribeCase(
            case_name="lower_limit_infinite",
            body=DESCRIBE.replace("Backlog = 4", "Backlog = inf"),
            expected_output=(
                "invalid describe output: lower limit must be finite: " "'Backlog'\n"
            ),
        ),
        DescribeCase(
            case_name="lower_limit_above_wip_limit",
            body=DESCRIBE.replace("Backlog = 4", "Backlog = 6"),
            expected_output=(
                "invalid describe output: lower limit for 'Backlog' "
                "(6) must not exceed its wip limit (5)\n"
            ),
        ),
    ],
    ids=_describe_case_id,
)
def test_lower_limits_declaration(runner: CliRunner, case: DescribeCase) -> None:
    # WHEN
    result = run_cli(
        runner, ["describe"], {"DESCRIBE_HOOK": HookResult(0, case.body, "")}
    )
    # THEN
    assert result.output == case.expected_output


class CountCase(NamedTuple):
    case_name: str
    state: str
    count_stdout: str
    expected_output: str


def _count_case_id(case: CountCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        CountCase(
            case_name="below_lower_limit_signals",
            state="Backlog",
            count_stdout="count = 2\n",
            expected_output="count = 2\nbelow_lower_limit = true\n",
        ),
        CountCase(
            case_name="at_lower_limit_does_not_signal",
            state="Backlog",
            count_stdout="count = 4\n",
            expected_output="count = 4\nbelow_lower_limit = false\n",
        ),
        CountCase(
            case_name="state_without_lower_limit_unchanged",
            state="In Progress",
            count_stdout="count = 0\n",
            expected_output="count = 0\n",
        ),
    ],
    ids=_count_case_id,
)
def test_count_lower_limit_signal(runner: CliRunner, case: CountCase) -> None:
    # WHEN
    result = run_cli(
        runner,
        ["count", case.state],
        {
            "DESCRIBE_HOOK": HookResult(0, DESCRIBE, ""),
            "COUNT_HOOK": HookResult(0, case.count_stdout, ""),
        },
    )
    # THEN
    assert result.exception is None
    assert result.output == case.expected_output


def test_board_below_lower_limit_signals(runner: CliRunner) -> None:
    # GIVEN counts: Options below its lower limit, Backlog at it
    counts = {
        "Options": "count = 1\n",
        "Backlog": "count = 4\n",
        "In Progress": "count = 0\n",
        "Done": "count = 0\n",
    }
    env = dict(os.environ)
    for name in ("DESCRIBE_HOOK", "COUNT_HOOK", "LIST_STATE_HOOK"):
        env[name] = name.lower()

    def fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        if hook == "describe_hook":
            return HookResult(0, DESCRIBE, "")
        if hook == "count_hook":
            return HookResult(0, counts[hook_env["WORKPULL_STATE"]], "")
        return HookResult(0, "tickets = []\n", "")

    # WHEN
    result = runner.invoke(
        cli,
        ["board"],
        env=env,
        obj={"run_hook": fake_run_hook, "clock": lambda: "2026-12-10T12:00:00.000000Z"},
    )
    # THEN
    assert result.exception is None
    assert (
        '<th class="state below-lower-limit collapsible" data-state="Options">'
        in result.output
    )
    assert '<span class="lower-limit">below lower limit 3</span>' in result.output
    assert "th.below-lower-limit { background: #fff3cd; }" in result.output
    assert '<th class="state">Backlog' in result.output
    assert "below lower limit 4" not in result.output


def test_board_custom_css_keeps_signal_without_tint(
    runner: CliRunner, tmp_path: Path
) -> None:
    # GIVEN Options below its lower limit and a custom
    # stylesheet replacing the default style whole
    counts = {
        "Options": "count = 1\n",
        "Backlog": "count = 4\n",
        "In Progress": "count = 0\n",
        "Done": "count = 0\n",
    }
    env = dict(os.environ)
    for name in ("DESCRIBE_HOOK", "COUNT_HOOK", "LIST_STATE_HOOK"):
        env[name] = name.lower()

    def fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        if hook == "describe_hook":
            return HookResult(0, DESCRIBE, "")
        if hook == "count_hook":
            return HookResult(0, counts[hook_env["WORKPULL_STATE"]], "")
        return HookResult(0, "tickets = []\n", "")

    custom_style = "body { background: black; }"
    css_file = tmp_path / "custom.css"
    css_file.write_text(custom_style)
    # WHEN
    result = runner.invoke(
        cli,
        ["board", "--css", str(css_file)],
        env=env,
        obj={"run_hook": fake_run_hook, "clock": lambda: "2026-12-10T12:00:00.000000Z"},
    )
    # THEN the marker class and words still ride the
    # header for the operator's own stylesheet to
    # style, and the default tint rule is withheld
    assert result.exception is None
    assert custom_style in result.output
    assert (
        '<th class="state below-lower-limit collapsible" data-state="Options">'
        in result.output
    )
    assert '<span class="lower-limit">below lower limit 3</span>' in result.output
    assert "th.below-lower-limit { background: #fff3cd; }" not in result.output
    assert "#fff3cd" not in result.output


def test_count_explicit_zero_lower_limit_prints_false(runner: CliRunner) -> None:
    # GIVEN Backlog declares a lower limit of zero:
    # declared, so the signal line prints, and no
    # count is below zero, so it reads false
    # WHEN
    result = run_cli(
        runner,
        ["count", "Backlog"],
        {
            "DESCRIBE_HOOK": HookResult(
                0, DESCRIBE.replace("Backlog = 4", "Backlog = 0"), ""
            ),
            "COUNT_HOOK": HookResult(0, "count = 0\n", ""),
        },
    )
    # THEN
    assert result.exception is None
    assert result.output == "count = 0\nbelow_lower_limit = false\n"
    # AND the same on a capacities board, whose count
    # core renders itself
    describe = (
        'states = ["Backlog", "In Progress", "Done"]\n'
        'swimlanes = ["Bug", "Feature"]\n'
        "\n"
        "[wip_limits]\n"
        "Backlog = inf\n"
        '"In Progress" = 2\n'
        "Done = inf\n"
        "\n"
        "[lower_limits]\n"
        "Backlog = 0\n"
        "\n"
        '[lane_capacities."In Progress"]\n'
        "Bug = 1\n"
        "Feature = 1\n"
        "\n"
        "[slack]\n"
        '"In Progress" = 1\n'
        "\n"
        '[lane_slack."In Progress"]\n'
        'Bug = { mode = "column" }\n'
        'Feature = { mode = "column" }\n'
    )
    result = run_cli(
        runner,
        ["count", "Backlog"],
        {
            "DESCRIBE_HOOK": HookResult(0, describe, ""),
            "COUNT_HOOK": HookResult(
                0, 'count = 0\nlanes = {"Bug" = 0, "Feature" = 0}\n', ""
            ),
        },
    )
    assert result.exception is None
    assert result.output == (
        "count = 0\n"
        'lanes = {"Bug" = 0, "Feature" = 0}\n'
        "below_lower_limit = false\n"
    )


class FakeStore(backend.GithubStore):
    def __init__(self, config: str) -> None:
        self._config = config

    @override
    def read_config(self) -> str:
        return self._config

    @override
    def get_issue(self, number: str) -> backend.Issue | None:
        return None

    @override
    def list_issues(self) -> list[backend.Issue]:
        return []

    @override
    def list_closed_issues(self) -> list[backend.Issue]:
        return []

    @override
    def update_issue(self, issue: backend.Issue) -> None:
        pass


CONFIG = (
    'states = ["Options", "Backlog", "Done"]\n'
    "\n"
    "[wip_limits]\n"
    '"Options" = inf\n'
    '"Backlog" = 5\n'
    '"Done" = inf\n'
)


def test_adapter_describe_passes_lower_limits_through() -> None:
    # GIVEN
    store = FakeStore(CONFIG + "\n[lower_limits]\nBacklog = 4\nOptions = 3\n")
    # WHEN
    actual = backend.describe_output(store)
    # THEN
    assert actual == (
        'states = ["Options", "Backlog", "Done"]\n'
        "\n"
        "[wip_limits]\n"
        '"Options" = inf\n'
        '"Backlog" = 5\n'
        '"Done" = inf\n'
        "\n"
        "[lower_limits]\n"
        '"Backlog" = 4\n'
        '"Options" = 3\n'
    )


class AdapterCase(NamedTuple):
    case_name: str
    config: str


def _adapter_case_id(case: AdapterCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        AdapterCase(
            case_name="lower_limits_not_a_table",
            config=CONFIG.replace("[wip_limits]", "lower_limits = 3\n\n[wip_limits]"),
        ),
        AdapterCase(
            case_name="empty_lower_limits_table",
            config=CONFIG + "\n[lower_limits]\n",
        ),
        AdapterCase(
            case_name="lower_limit_names_undeclared_state",
            config=CONFIG + "\n[lower_limits]\nElsewhere = 1\n",
        ),
        AdapterCase(
            case_name="lower_limit_negative",
            config=CONFIG + "\n[lower_limits]\nBacklog = -1\n",
        ),
        AdapterCase(
            case_name="lower_limit_not_an_integer",
            config=CONFIG + "\n[lower_limits]\nBacklog = 1.5\n",
        ),
        AdapterCase(
            case_name="lower_limit_boolean",
            config=CONFIG + "\n[lower_limits]\nBacklog = true\n",
        ),
        AdapterCase(
            case_name="lower_limit_infinite",
            config=CONFIG + "\n[lower_limits]\nBacklog = inf\n",
        ),
        AdapterCase(
            case_name="lower_limit_above_wip_limit",
            config=CONFIG + "\n[lower_limits]\nBacklog = 6\n",
        ),
    ],
    ids=_adapter_case_id,
)
def test_adapter_partial_lower_limits_refuse(case: AdapterCase) -> None:
    # GIVEN
    store = FakeStore(case.config)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match="malformed workpull.toml"):
        backend.describe_output(store)


def test_count_lower_limit_signal_under_capacities(runner: CliRunner) -> None:
    # GIVEN a capacities board watching Backlog
    describe = (
        'states = ["Backlog", "In Progress", "Done"]\n'
        'swimlanes = ["Bug", "Feature"]\n'
        "\n"
        "[wip_limits]\n"
        "Backlog = inf\n"
        '"In Progress" = 2\n'
        "Done = inf\n"
        "\n"
        "[lower_limits]\n"
        "Backlog = 4\n"
        "\n"
        '[lane_capacities."In Progress"]\n'
        "Bug = 1\n"
        "Feature = 1\n"
        "\n"
        "[slack]\n"
        '"In Progress" = 1\n'
        "\n"
        '[lane_slack."In Progress"]\n'
        'Bug = { mode = "column" }\n'
        'Feature = { mode = "column" }\n'
    )
    # WHEN
    result = run_cli(
        runner,
        ["count", "Backlog"],
        {
            "DESCRIBE_HOOK": HookResult(0, describe, ""),
            "COUNT_HOOK": HookResult(
                0, 'count = 2\nlanes = {"Bug" = 1, "Feature" = 1}\n', ""
            ),
        },
    )
    # THEN
    assert result.exception is None
    assert result.output == (
        "count = 2\n"
        'lanes = {"Bug" = 1, "Feature" = 1}\n'
        "below_lower_limit = true\n"
    )
