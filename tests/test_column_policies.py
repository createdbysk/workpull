"""Tests for column policies (design 041), through Click's runner."""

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
    '"Options" = inf\n'
    '"Backlog" = 5\n'
    '"In Progress" = 2\n'
    '"Done" = inf\n'
)

POLICIES = (
    "\n"
    "[policies]\n"
    '"Backlog" = ["Triage complete before entry", "One owner named"]\n'
    '"In Progress" = ["Work started only after review"]\n'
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
            case_name="declared_policies_render_in_state_order",
            body=DESCRIBE + POLICIES,
            expected_output=(
                'states = ["Options", "Backlog", "In Progress", "Done"]\n'
                "\n"
                "[wip_limits]\n"
                '"Options" = inf\n'
                '"Backlog" = 5\n'
                '"In Progress" = 2\n'
                '"Done" = inf\n'
                "\n"
                "[policies]\n"
                '"Backlog" = ["Triage complete before entry", "One owner named"]\n'
                '"In Progress" = ["Work started only after review"]\n'
            ),
        ),
        DescribeCase(
            case_name="policies_not_a_table",
            body=DESCRIBE.replace(
                "[wip_limits]",
                'policies = ["Triage complete"]\n\n[wip_limits]',
            ),
            expected_output=("invalid describe output: policies must be a table\n"),
        ),
        DescribeCase(
            case_name="empty_policies_table",
            body=DESCRIBE + "\n[policies]\n",
            expected_output=(
                "invalid describe output: policies must declare " "at least one state\n"
            ),
        ),
        DescribeCase(
            case_name="policies_name_undeclared_state",
            body=DESCRIBE + "\n[policies]\n" + '"Elsewhere" = ["Triage complete"]\n',
            expected_output=(
                "invalid describe output: policies must contain "
                "only declared states; unknown key: 'Elsewhere'\n"
            ),
        ),
        DescribeCase(
            case_name="policies_value_not_a_list",
            body=DESCRIBE + '\n[policies]\n"Backlog" = "Triage complete"\n',
            expected_output=(
                "invalid describe output: policies for 'Backlog' " "must be a list\n"
            ),
        ),
        DescribeCase(
            case_name="policies_value_empty_list",
            body=DESCRIBE + "\n[policies]\n" + '"Backlog" = []\n',
            expected_output=(
                "invalid describe output: policies for 'Backlog' "
                "must declare at least one policy\n"
            ),
        ),
        DescribeCase(
            case_name="policy_entry_not_a_string",
            body=DESCRIBE + "\n[policies]\n" + '"Backlog" = [1]\n',
            expected_output=(
                "invalid describe output: invalid policy for " "'Backlog': 1\n"
            ),
        ),
        DescribeCase(
            case_name="policy_entry_empty_string",
            body=DESCRIBE + "\n[policies]\n" + '"Backlog" = [""]\n',
            expected_output=(
                "invalid describe output: invalid policy for " "'Backlog': ''\n"
            ),
        ),
        DescribeCase(
            case_name="policy_entry_whitespace_only",
            body=DESCRIBE + "\n[policies]\n" + '"Backlog" = ["   "]\n',
            expected_output=(
                "invalid describe output: invalid policy for " "'Backlog': '   '\n"
            ),
        ),
    ],
    ids=_describe_case_id,
)
def test_column_policies_declaration(runner: CliRunner, case: DescribeCase) -> None:
    # WHEN
    result = run_cli(
        runner, ["describe"], {"DESCRIBE_HOOK": HookResult(0, case.body, "")}
    )
    # THEN
    assert result.output == case.expected_output


def test_board_shows_column_policies(runner: CliRunner) -> None:
    # GIVEN a board declaring policies on two columns
    counts = {
        "Options": "count = 0\n",
        "Backlog": "count = 0\n",
        "In Progress": "count = 0\n",
        "Done": "count = 0\n",
    }
    env = dict(os.environ)
    for name in ("DESCRIBE_HOOK", "COUNT_HOOK", "LIST_STATE_HOOK"):
        env[name] = name.lower()

    def fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        if hook == "describe_hook":
            return HookResult(0, DESCRIBE + POLICIES, "")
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
        '<td class="policies"><ul>'
        "<li>Triage complete before entry</li>"
        "<li>One owner named</li></ul></td>" in result.output
    )
    assert (
        '<td class="policies"><ul>'
        "<li>Work started only after review</li></ul></td>" in result.output
    )
    assert result.output.count('<td class="policies"><ul>') == 2
    assert result.output.count('<td class="policies"></td>') == 2


def test_board_policies_row_lines_up_on_a_laned_board(
    runner: CliRunner,
) -> None:
    # GIVEN a board with swimlanes and a policy on one column
    describe = (
        'states = ["Options", "Backlog", "In Progress", "Done"]\n'
        'swimlanes = ["Standard", "Expedite"]\n'
        'default_lane = "Standard"\n'
        'expedite_lane = "Expedite"\n'
        "\n"
        "[wip_limits]\n"
        '"Options" = inf\n'
        '"Backlog" = 5\n'
        '"In Progress" = 2\n'
        '"Done" = inf\n'
        "\n"
        "[lane_limits]\n"
        '"Standard" = 7\n'
        '"Expedite" = 1\n'
        "\n"
        "[policies]\n"
        '"Backlog" = ["Triage complete before entry"]\n'
    )
    counts = {
        state: 'count = 0\nlanes = {"Standard" = 0, "Expedite" = 0}\n'
        for state in ("Options", "Backlog", "In Progress", "Done")
    }
    env = dict(os.environ)
    for name in ("DESCRIBE_HOOK", "COUNT_HOOK", "LIST_STATE_HOOK"):
        env[name] = name.lower()

    def fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        if hook == "describe_hook":
            return HookResult(0, describe, "")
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
    # THEN the policies row carries the same corner cell
    # as the header row above it, so the columns line up
    assert result.exception is None
    assert result.output.count('<th class="corner"></th>') == 2
    assert "<li>Triage complete before entry</li>" in result.output


def test_board_without_policies_has_no_policies_row(runner: CliRunner) -> None:
    # GIVEN a board declaring no policies
    counts = {
        "Options": "count = 0\n",
        "Backlog": "count = 0\n",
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
    # THEN the board is exactly the page it was before
    assert result.exception is None
    assert "policies" not in result.output


def test_board_escapes_policy_text(runner: CliRunner) -> None:
    # GIVEN a policy carrying markup
    describe = DESCRIBE + '\n[policies]\n"Backlog" = ["Owner <b>named</b>"]\n'
    counts = {
        "Options": "count = 0\n",
        "Backlog": "count = 0\n",
        "In Progress": "count = 0\n",
        "Done": "count = 0\n",
    }
    env = dict(os.environ)
    for name in ("DESCRIBE_HOOK", "COUNT_HOOK", "LIST_STATE_HOOK"):
        env[name] = name.lower()

    def fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        if hook == "describe_hook":
            return HookResult(0, describe, "")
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
    assert "Owner &lt;b&gt;named&lt;/b&gt;" in result.output
    assert "<b>named</b>" not in result.output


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


def test_adapter_describe_passes_policies_through() -> None:
    # GIVEN policies declared out of state order
    store = FakeStore(
        CONFIG
        + "\n[policies]\n"
        + '"Backlog" = ["Triage complete before entry"]\n'
        + '"Options" = ["One owner named"]\n'
    )
    # WHEN
    actual = backend.describe_output(store)
    # THEN sorted by state, like lower_limits
    assert actual == (
        'states = ["Options", "Backlog", "Done"]\n'
        "\n"
        "[wip_limits]\n"
        '"Options" = inf\n'
        '"Backlog" = 5\n'
        '"Done" = inf\n'
        "\n"
        "[policies]\n"
        '"Backlog" = ["Triage complete before entry"]\n'
        '"Options" = ["One owner named"]\n'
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
            case_name="policies_not_a_table",
            config=CONFIG.replace("[wip_limits]", 'policies = ["x"]\n\n[wip_limits]'),
        ),
        AdapterCase(
            case_name="empty_policies_table",
            config=CONFIG + "\n[policies]\n",
        ),
        AdapterCase(
            case_name="policies_name_undeclared_state",
            config=CONFIG + '\n[policies]\n"Elsewhere" = ["Triage complete"]\n',
        ),
        AdapterCase(
            case_name="policies_value_not_a_list",
            config=CONFIG + '\n[policies]\n"Backlog" = "Triage complete"\n',
        ),
        AdapterCase(
            case_name="policies_value_empty_list",
            config=CONFIG + '\n[policies]\n"Backlog" = []\n',
        ),
        AdapterCase(
            case_name="policy_entry_not_a_string",
            config=CONFIG + '\n[policies]\n"Backlog" = [1]\n',
        ),
        AdapterCase(
            case_name="policy_entry_empty_string",
            config=CONFIG + '\n[policies]\n"Backlog" = [""]\n',
        ),
        AdapterCase(
            case_name="policy_entry_whitespace_only",
            config=CONFIG + '\n[policies]\n"Backlog" = ["   "]\n',
        ),
    ],
    ids=_adapter_case_id,
)
def test_adapter_partial_policies_refuse(case: AdapterCase) -> None:
    # GIVEN
    store = FakeStore(case.config)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match="malformed workpull.toml"):
        backend.describe_output(store)
