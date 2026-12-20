"""Tests for lane policies (design 045), through Click's runner."""

import json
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
)

LANE_POLICIES = (
    "\n"
    "[lane_policies]\n"
    '"Expedite" = ["One at a time, pulled first"]\n'
    '"Standard" = ["First in, first out", "One owner named"]\n'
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
            case_name="declared_lane_policies_render_in_lane_order",
            body=DESCRIBE + LANE_POLICIES,
            expected_output=(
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
                "[lane_policies]\n"
                '"Standard" = ["First in, first out", "One owner named"]\n'
                '"Expedite" = ["One at a time, pulled first"]\n'
                "\n"
                "[lane_limits]\n"
                '"Standard" = 7\n'
                '"Expedite" = 1\n'
            ),
        ),
        DescribeCase(
            case_name="lane_policies_not_a_table",
            body=DESCRIBE.replace(
                "[wip_limits]",
                'lane_policies = ["First in, first out"]\n\n[wip_limits]',
            ),
            expected_output=(
                "invalid describe output: lane_policies must be a table\n"
            ),
        ),
        DescribeCase(
            case_name="empty_lane_policies_table",
            body=DESCRIBE + "\n[lane_policies]\n",
            expected_output=(
                "invalid describe output: lane_policies must declare "
                "at least one lane\n"
            ),
        ),
        DescribeCase(
            case_name="lane_policies_name_undeclared_lane",
            body=DESCRIBE
            + "\n[lane_policies]\n"
            + '"Elsewhere" = ["First in, first out"]\n',
            expected_output=(
                "invalid describe output: lane_policies must contain "
                "only declared lanes; unknown key: 'Elsewhere'\n"
            ),
        ),
        DescribeCase(
            case_name="lane_policies_without_swimlanes",
            body=(
                'states = ["Options", "Backlog", "Done"]\n'
                "\n"
                "[wip_limits]\n"
                '"Options" = inf\n'
                '"Backlog" = 5\n'
                '"Done" = inf\n'
                "\n"
                "[lane_policies]\n"
                '"Standard" = ["First in, first out"]\n'
            ),
            expected_output=(
                "invalid describe output: lane_policies requires swimlanes\n"
            ),
        ),
        DescribeCase(
            case_name="lane_policies_value_not_a_list",
            body=DESCRIBE + '\n[lane_policies]\n"Standard" = "First in, first out"\n',
            expected_output=(
                "invalid describe output: lane_policies for 'Standard' "
                "must be a list\n"
            ),
        ),
        DescribeCase(
            case_name="lane_policies_value_empty_list",
            body=DESCRIBE + "\n[lane_policies]\n" + '"Standard" = []\n',
            expected_output=(
                "invalid describe output: lane_policies for 'Standard' "
                "must declare at least one policy\n"
            ),
        ),
        DescribeCase(
            case_name="lane_policy_entry_not_a_string",
            body=DESCRIBE + "\n[lane_policies]\n" + '"Standard" = [1]\n',
            expected_output=(
                "invalid describe output: invalid lane policy for " "'Standard': 1\n"
            ),
        ),
        DescribeCase(
            case_name="lane_policy_entry_empty_string",
            body=DESCRIBE + "\n[lane_policies]\n" + '"Standard" = [""]\n',
            expected_output=(
                "invalid describe output: invalid lane policy for " "'Standard': ''\n"
            ),
        ),
        DescribeCase(
            case_name="lane_policy_entry_whitespace_only",
            body=DESCRIBE + "\n[lane_policies]\n" + '"Standard" = ["   "]\n',
            expected_output=(
                "invalid describe output: invalid lane policy for "
                "'Standard': '   '\n"
            ),
        ),
    ],
    ids=_describe_case_id,
)
def test_lane_policies_declaration(runner: CliRunner, case: DescribeCase) -> None:
    # WHEN
    result = run_cli(
        runner, ["describe"], {"DESCRIBE_HOOK": HookResult(0, case.body, "")}
    )
    # THEN
    assert result.output == case.expected_output


def run_board(runner: CliRunner, describe: str, args: list[str]) -> Result:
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

    return runner.invoke(
        cli,
        args,
        env=env,
        obj={"run_hook": fake_run_hook, "clock": lambda: "2026-12-19T12:00:00.000000Z"},
    )


def test_board_shows_lane_policies_in_the_lane_header(
    runner: CliRunner,
) -> None:
    # GIVEN a board declaring policies on one lane only
    describe = (
        DESCRIBE
        + "\n[lane_policies]\n"
        + '"Standard" = ["First in, first out", "One owner named"]\n'
    )
    # WHEN
    result = run_board(runner, describe, ["board"])
    # THEN the lane header carries its policies as a list,
    # and the lane without policies carries none
    assert result.exception is None
    assert (
        '<th class="lane">Standard <span class="wip">0/7</span>'
        '<ul class="lane-policies">'
        "<li>First in, first out</li>"
        "<li>One owner named</li></ul></th>" in result.output
    )
    assert (
        '<th class="lane">Expedite <span class="wip">0/1</span></th>' in result.output
    )
    assert result.output.count('<ul class="lane-policies">') == 1


def test_board_shows_column_and_lane_policies_together(
    runner: CliRunner,
) -> None:
    # GIVEN a board declaring both kinds of policies
    describe = (
        DESCRIBE
        + '\n[policies]\n"Backlog" = ["Triage complete before entry"]\n'
        + '\n[lane_policies]\n"Expedite" = ["One at a time, pulled first"]\n'
    )
    # WHEN
    result = run_board(runner, describe, ["board"])
    # THEN each renders where its column or lane is read
    assert result.exception is None
    assert (
        '<td class="policies"><ul>'
        "<li>Triage complete before entry</li></ul></td>" in result.output
    )
    assert (
        '<th class="lane">Expedite <span class="wip">0/1</span>'
        '<ul class="lane-policies">'
        "<li>One at a time, pulled first</li></ul></th>" in result.output
    )


def test_board_without_lane_policies_has_no_lane_policies(
    runner: CliRunner,
) -> None:
    # GIVEN a laned board declaring no lane policies
    # WHEN
    result = run_board(runner, DESCRIBE, ["board"])
    # THEN the board is exactly the page it was before
    assert result.exception is None
    assert "lane-policies" not in result.output


def test_board_escapes_lane_policy_text(runner: CliRunner) -> None:
    # GIVEN a lane policy carrying markup
    describe = DESCRIBE + '\n[lane_policies]\n"Standard" = ["Owner <b>named</b>"]\n'
    # WHEN
    result = run_board(runner, describe, ["board"])
    # THEN
    assert result.exception is None
    assert "Owner &lt;b&gt;named&lt;/b&gt;" in result.output
    assert "<b>named</b>" not in result.output


def test_board_model_carries_lane_policies(runner: CliRunner) -> None:
    # GIVEN a board declaring policies on one lane only
    describe = (
        DESCRIBE
        + "\n[lane_policies]\n"
        + '"Standard" = ["First in, first out", "One owner named"]\n'
    )
    # WHEN
    result = run_board(runner, describe, ["board", "--format", "json"])
    # THEN the lane entry carries its policies, and the
    # lane without policies carries no policies key
    assert result.exception is None
    model = json.loads(result.output)
    assert model["lanes"] == [
        {
            "name": "Standard",
            "limit": 7,
            "total": 0,
            "at_limit": False,
            "default": True,
            "expedite": False,
            "policies": ["First in, first out", "One owner named"],
        },
        {
            "name": "Expedite",
            "limit": 1,
            "total": 0,
            "at_limit": False,
            "default": False,
            "expedite": True,
        },
    ]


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
    'swimlanes = ["Standard", "Expedite"]\n'
    'default_lane = "Standard"\n'
    'expedite_lane = "Expedite"\n'
    "\n"
    "[wip_limits]\n"
    '"Options" = inf\n'
    '"Backlog" = 5\n'
    '"Done" = inf\n'
    "\n"
    "[lane_limits]\n"
    '"Standard" = 7\n'
    '"Expedite" = 1\n'
)


def test_adapter_describe_passes_lane_policies_through() -> None:
    # GIVEN lane policies declared out of lane order
    store = FakeStore(
        CONFIG
        + "\n[lane_policies]\n"
        + '"Standard" = ["First in, first out"]\n'
        + '"Expedite" = ["One at a time, pulled first"]\n'
    )
    # WHEN
    actual = backend.describe_output(store)
    # THEN sorted by lane, like policies by state
    assert actual == (
        'states = ["Options", "Backlog", "Done"]\n'
        'swimlanes = ["Standard", "Expedite"]\n'
        'default_lane = "Standard"\n'
        'expedite_lane = "Expedite"\n'
        "\n"
        "[wip_limits]\n"
        '"Options" = inf\n'
        '"Backlog" = 5\n'
        '"Done" = inf\n'
        "\n"
        "[lane_policies]\n"
        '"Expedite" = ["One at a time, pulled first"]\n'
        '"Standard" = ["First in, first out"]\n'
        "\n"
        "[lane_limits]\n"
        '"Standard" = 7\n'
        '"Expedite" = 1\n'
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
            case_name="lane_policies_not_a_table",
            config=CONFIG.replace(
                "[wip_limits]", 'lane_policies = ["x"]\n\n[wip_limits]'
            ),
        ),
        AdapterCase(
            case_name="empty_lane_policies_table",
            config=CONFIG + "\n[lane_policies]\n",
        ),
        AdapterCase(
            case_name="lane_policies_name_undeclared_lane",
            config=CONFIG
            + '\n[lane_policies]\n"Elsewhere" = ["First in, first out"]\n',
        ),
        AdapterCase(
            case_name="lane_policies_without_swimlanes",
            config=(
                'states = ["Options", "Backlog", "Done"]\n'
                "\n"
                "[wip_limits]\n"
                '"Options" = inf\n'
                '"Backlog" = 5\n'
                '"Done" = inf\n'
                "\n"
                "[lane_policies]\n"
                '"Standard" = ["First in, first out"]\n'
            ),
        ),
        AdapterCase(
            case_name="lane_policies_value_not_a_list",
            config=CONFIG + '\n[lane_policies]\n"Standard" = "First in, first out"\n',
        ),
        AdapterCase(
            case_name="lane_policies_value_empty_list",
            config=CONFIG + '\n[lane_policies]\n"Standard" = []\n',
        ),
        AdapterCase(
            case_name="lane_policy_entry_not_a_string",
            config=CONFIG + '\n[lane_policies]\n"Standard" = [1]\n',
        ),
        AdapterCase(
            case_name="lane_policy_entry_empty_string",
            config=CONFIG + '\n[lane_policies]\n"Standard" = [""]\n',
        ),
        AdapterCase(
            case_name="lane_policy_entry_whitespace_only",
            config=CONFIG + '\n[lane_policies]\n"Standard" = ["   "]\n',
        ),
    ],
    ids=_adapter_case_id,
)
def test_adapter_partial_lane_policies_refuse(case: AdapterCase) -> None:
    # GIVEN
    store = FakeStore(case.config)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match="malformed workpull.toml"):
        backend.describe_output(store)
