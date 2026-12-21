"""Tests for per-lane slack modes (design 047), through Click's runner."""

import json
import os
import tomllib
from typing import NamedTuple

import pytest
from click.testing import CliRunner, Result
from collections.abc import Callable

from workpull.cli import HookResult, cli

RunCli = Callable[[list[str], dict[str, HookResult]], Result]

# Column slack 1 in In Progress. Bug mode lane amount 1,
# Feature mode column, Chore mode none; slices 1 each.
MODE_VIEW = """states = ["Backlog", "In Progress", "Done"]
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
"In Progress" = 1

[lane_slack."In Progress"]
Bug = { mode = "lane", amount = 1 }
Feature = { mode = "column" }
Chore = { mode = "none" }
"""


def _count(count: int, bug: int, feature: int, chore: int) -> str:
    return (
        f"count = {count}\n"
        f'lanes = {{"Bug" = {bug}, "Feature" = {feature}, '
        f'"Chore" = {chore}}}\n'
    )


@pytest.fixture
def run_cli(runner: CliRunner) -> RunCli:
    def _run(args: list[str], hooks: dict[str, HookResult]) -> Result:
        env = dict(os.environ)
        for name in hooks:
            env[name] = "fake-" + name.lower()

        moved: list[str] = []

        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
            hook_env.pop("WORKPULL_TIMESTAMP", None)
            if hook == env.get("LIST_DONE_HOOK") and (
                moved or hook_env.get("WORKPULL_STATE") != "In Progress"
            ):
                return HookResult(0, "tickets = []\n", "")
            if hook == env.get("SYSTEM_MOVE_HOOK"):
                moved.append(hook_env.get("WORKPULL_TICKET", ""))
            for name, result in hooks.items():
                if hook == env[name]:
                    return result
            return HookResult(1, "", "")

        return runner.invoke(cli, args, env=env, obj={"run_hook": _fake_run_hook})

    return _run


def _pull_hooks(in_progress: str, candidate: str, lane: str) -> dict[str, HookResult]:
    return {
        "DESCRIBE_HOOK": HookResult(0, MODE_VIEW, ""),
        "COUNT_HOOK": HookResult(0, in_progress, ""),
        "LIST_DONE_HOOK": HookResult(0, f'tickets = ["{candidate}"]\n', ""),
        "GET_LANE_HOOK": HookResult(0, lane + "\n", ""),
        "GET_STATE_HOOK": HookResult(0, "Backlog\n", ""),
        "SYSTEM_MOVE_HOOK": HookResult(0, candidate + "\n", ""),
    }


class ModePullCase(NamedTuple):
    case_name: str
    in_progress: str
    candidate: str
    lane: str
    expected_output: str


def _mode_pull_case_id(case: ModePullCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        # Each lane at its slice; Bug enters on its own
        # slack, Feature on the column's, Chore refuses.
        ModePullCase(
            "lane_mode_uses_own", _count(3, 1, 1, 1), "bug-2", "Bug", "bug-2\n"
        ),
        ModePullCase(
            "column_mode_uses_column",
            _count(3, 1, 1, 1),
            "feature-2",
            "Feature",
            "feature-2\n",
        ),
        ModePullCase("none_mode_refuses", _count(3, 1, 1, 1), "chore-2", "Chore", ""),
        # Bug's own slack spent, column slack unused:
        # no double dip.
        ModePullCase("lane_mode_no_double_dip", _count(4, 2, 1, 1), "bug-3", "Bug", ""),
        # Column slack spent by Feature; Bug still enters
        # on its own slack — the jam cannot recur.
        ModePullCase(
            "lane_slack_not_consumed_by_others",
            _count(4, 1, 2, 1),
            "bug-2",
            "Bug",
            "bug-2\n",
        ),
        # Column slack spent; Feature refuses even though
        # Bug's lane slack is unused.
        ModePullCase(
            "column_mode_cannot_use_lane_slack",
            _count(4, 1, 2, 1),
            "feature-3",
            "Feature",
            "",
        ),
    ],
    ids=_mode_pull_case_id,
)
def test_pull_slack_mode_decides_the_pool(run_cli: RunCli, case: ModePullCase) -> None:
    # GIVEN the mode board and counts per case
    # WHEN
    result = run_cli(["pull"], _pull_hooks(case.in_progress, case.candidate, case.lane))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert result.output == case.expected_output


class DescribeInvalidCase(NamedTuple):
    case_name: str
    view: str
    expected_error: str


def _describe_invalid_case_id(case: DescribeInvalidCase) -> str:
    return case.case_name


def _view_with_lane_slack(lane_slack: str) -> str:
    head = MODE_VIEW.split("[lane_slack.")[0]
    return head + lane_slack


@pytest.mark.parametrize(
    "case",
    [
        DescribeInvalidCase(
            "undeclared_mode_names_lane_and_column",
            _view_with_lane_slack(
                '[lane_slack."In Progress"]\n'
                'Bug = { mode = "lane", amount = 1 }\n'
                'Feature = { mode = "column" }\n'
            ),
            "invalid describe output: lane 'Chore' must declare "
            "a slack mode in 'In Progress'",
        ),
        DescribeInvalidCase(
            "lane_mode_zero_amount_refuses",
            MODE_VIEW.replace("amount = 1", "amount = 0"),
            "invalid describe output: lane slack amount must be "
            "non-zero: 'In Progress' -> 'Bug'",
        ),
        DescribeInvalidCase(
            "lane_slack_missing_entirely",
            MODE_VIEW.split("[lane_slack.")[0],
            "invalid describe output: lane_slack is required "
            "when lane_capacities are declared",
        ),
        DescribeInvalidCase(
            "unknown_mode_refuses",
            MODE_VIEW.replace('mode = "none"', 'mode = "shared"'),
            "invalid describe output: invalid lane slack: "
            "'In Progress' -> 'Chore' -> {'mode': 'shared'}",
        ),
        DescribeInvalidCase(
            "amount_on_column_mode_refuses",
            MODE_VIEW.replace(
                'Feature = { mode = "column" }',
                'Feature = { mode = "column", amount = 1 }',
            ),
            "invalid describe output: invalid lane slack: "
            "'In Progress' -> 'Feature' -> "
            "{'mode': 'column', 'amount': 1}",
        ),
        DescribeInvalidCase(
            "lane_mode_without_amount_refuses",
            MODE_VIEW.replace(
                'Bug = { mode = "lane", amount = 1 }', 'Bug = { mode = "lane" }'
            ),
            "invalid describe output: invalid lane slack: "
            "'In Progress' -> 'Bug' -> {'mode': 'lane'}",
        ),
        DescribeInvalidCase(
            "lane_slack_without_swimlanes",
            'states = ["Backlog", "Done"]\nlane_slack = {}\n'
            "[wip_limits]\nBacklog = inf\nDone = inf\n",
            "invalid describe output: lane_slack requires swimlanes",
        ),
        DescribeInvalidCase(
            "lane_slack_without_capacities",
            MODE_VIEW.replace(
                '[lane_capacities."In Progress"]\n' "Bug = 1\nFeature = 1\nChore = 1\n",
                "",
            ).replace('[slack]\n"In Progress" = 1\n', ""),
            "invalid describe output: lane_slack requires lane_capacities",
        ),
        DescribeInvalidCase(
            "lane_slack_not_a_table",
            MODE_VIEW.split("[lane_slack.")[0].replace(
                'swimlanes = ["Bug", "Feature", "Chore"]\n',
                'swimlanes = ["Bug", "Feature", "Chore"]\nlane_slack = 1\n',
            ),
            "invalid describe output: lane_slack must be a table",
        ),
        DescribeInvalidCase(
            "lane_slack_wrong_states",
            _view_with_lane_slack(
                '[lane_slack."Review"]\n'
                'Bug = { mode = "column" }\n'
                'Feature = { mode = "column" }\n'
                'Chore = { mode = "column" }\n'
            ),
            "invalid describe output: lane_slack must contain "
            "exactly one entry per working state; "
            "unknown key: 'Review'",
        ),
        DescribeInvalidCase(
            "lane_slack_state_not_a_table",
            _view_with_lane_slack('[lane_slack]\n"In Progress" = 1\n'),
            "invalid describe output: lane slack for " "'In Progress' must be a table",
        ),
        DescribeInvalidCase(
            "lane_slack_extra_lane",
            MODE_VIEW + 'Extra = { mode = "column" }\n',
            "invalid describe output: lane slack for "
            "'In Progress' must contain exactly one entry "
            "per swimlane; unknown key: 'Extra'",
        ),
        DescribeInvalidCase(
            "lane_mode_amount_inf",
            MODE_VIEW.replace("amount = 1", "amount = inf"),
            "invalid describe output: lane slack amount must "
            "be finite: 'In Progress' -> 'Bug'",
        ),
        DescribeInvalidCase(
            "lane_mode_amount_bool",
            MODE_VIEW.replace("amount = 1", "amount = true"),
            "invalid describe output: invalid lane slack: "
            "'In Progress' -> 'Bug' -> "
            "{'mode': 'lane', 'amount': True}",
        ),
        DescribeInvalidCase(
            "lane_mode_amount_negative",
            MODE_VIEW.replace("amount = 1", "amount = -1"),
            "invalid describe output: invalid lane slack: "
            "'In Progress' -> 'Bug' -> "
            "{'mode': 'lane', 'amount': -1}",
        ),
        DescribeInvalidCase(
            "amount_on_none_mode_refuses",
            MODE_VIEW.replace(
                'Chore = { mode = "none" }',
                'Chore = { mode = "none", amount = 1 }',
            ),
            "invalid describe output: invalid lane slack: "
            "'In Progress' -> 'Chore' -> "
            "{'mode': 'none', 'amount': 1}",
        ),
        DescribeInvalidCase(
            "expedite_lane_named_in_lane_slack_refuses",
            MODE_VIEW.replace(
                'swimlanes = ["Bug", "Feature", "Chore"]',
                'swimlanes = ["Expedite", "Bug", "Feature", "Chore"]\n'
                'expedite_lane = "Expedite"',
            )
            + 'Expedite = { mode = "column" }\n',
            "invalid describe output: lane slack for "
            "'In Progress' must contain exactly one entry "
            "per swimlane; unknown key: 'Expedite'",
        ),
        DescribeInvalidCase(
            "lane_mode_extra_key",
            MODE_VIEW.replace(
                'Bug = { mode = "lane", amount = 1 }',
                'Bug = { mode = "lane", amount = 1, extra = 1 }',
            ),
            "invalid describe output: invalid lane slack: "
            "'In Progress' -> 'Bug' -> "
            "{'mode': 'lane', 'amount': 1, 'extra': 1}",
        ),
    ],
    ids=_describe_invalid_case_id,
)
def test_describe_lane_slack_refusals(
    run_cli: RunCli, case: DescribeInvalidCase
) -> None:
    # GIVEN a capacities view with a broken lane_slack
    # WHEN
    result = run_cli(["describe"], {"DESCRIBE_HOOK": HookResult(0, case.view, "")})
    # THEN
    assert result.exit_code == 2
    assert result.output.strip() == case.expected_error


def test_describe_renders_lane_slack_modes(run_cli: RunCli) -> None:
    # GIVEN the mode board
    # WHEN
    result = run_cli(["describe"], {"DESCRIBE_HOOK": HookResult(0, MODE_VIEW, "")})
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    parsed = tomllib.loads(result.output)
    assert parsed["lane_slack"] == {
        "In Progress": {
            "Bug": {"mode": "lane", "amount": 1},
            "Feature": {"mode": "column"},
            "Chore": {"mode": "none"},
        }
    }
    assert '[lane_slack."In Progress"."Bug"]\nmode = "lane"\namount = 1' in (
        result.output
    )


def test_count_reports_both_slack_pools(run_cli: RunCli) -> None:
    # GIVEN Bug borrowing its own slack and Feature the
    # column's
    hooks = {
        "DESCRIBE_HOOK": HookResult(0, MODE_VIEW, ""),
        "COUNT_HOOK": HookResult(0, _count(5, 2, 2, 1), ""),
    }
    # WHEN
    result = run_cli(["count", "In Progress"], hooks)
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert result.output == (
        "count = 5\n"
        'lanes = {"Bug" = 2, "Feature" = 2, "Chore" = 1}\n'
        "slack_borrowed = 1\n"
        "lane_slack_borrowed = 1\n"
    )


def _board_hooks(in_progress: str) -> dict[str, HookResult]:
    empty = "tickets = []\n"
    return {
        "DESCRIBE_HOOK": HookResult(0, MODE_VIEW, ""),
        "COUNT_HOOK": HookResult(0, in_progress, ""),
        "LIST_STATE_HOOK": HookResult(0, empty, ""),
    }


def test_board_model_carries_modes_and_breaches(run_cli: RunCli) -> None:
    # GIVEN Chore over its slice with mode none, Bug over
    # slice plus own slack, Feature borrowing column slack
    # within the pool
    result = run_cli(["board", "--format", "json"], _board_hooks(_count(7, 3, 2, 2)))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    model = json.loads(result.output)
    state = model["states"][1]
    assert state["hard_cap"] == 5
    assert state["slack"] == 1
    assert state["slack_borrowed"] == 1
    assert state["slack_unused"] == 0
    assert state["lane_slack_borrowed"] == 2
    lanes = {lane["name"]: lane for lane in model["lanes"]}
    assert lanes["Bug"]["slack"] == {
        "In Progress": {"mode": "lane", "amount": 1, "borrowed": 2}
    }
    assert lanes["Feature"]["slack"] == {
        "In Progress": {"mode": "column", "borrowed": 1}
    }
    assert lanes["Chore"]["slack"] == {"In Progress": {"mode": "none", "borrowed": 1}}
    assert model["breaches"] == [
        {
            "kind": "over_hard_cap",
            "state": "In Progress",
            "count": 7,
            "hard_cap": 5,
        },
        {
            "kind": "lane_over_lane_slack",
            "state": "In Progress",
            "lane": "Bug",
            "count": 3,
            "slice": 1,
            "amount": 1,
        },
        {
            "kind": "lane_over_slice",
            "state": "In Progress",
            "lane": "Chore",
            "count": 2,
            "slice": 1,
        },
    ]


def test_board_html_renders_lane_slack_modes(run_cli: RunCli) -> None:
    # GIVEN the mode board
    result = run_cli(["board"], _board_hooks(_count(3, 1, 1, 1)))
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert '<span class="lane-slack">slack: In Progress lane 1</span>' in (
        result.output
    )
    assert '<span class="lane-slack">slack: In Progress column</span>' in (
        result.output
    )
    assert '<span class="lane-slack">slack: In Progress none</span>' in (result.output)
    assert '<span class="wip">3/5</span>' in result.output


# Adapter side: the same declaration in workpull.toml
# refuses malformed there, before core ever sees it.
import sys
from pathlib import Path
from typing import override

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from plugins.github_adapter import github_backend as backend


class _ConfigStore(backend.GithubStore):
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
        raise AssertionError("describe must not write")

    @override
    def set_project_status(self, number: str, project_number: int, status: str) -> None:
        raise AssertionError("describe must not write")


_ADAPTER_CONFIG = MODE_VIEW


class AdapterMalformedCase(NamedTuple):
    case_name: str
    config: str


def _adapter_malformed_case_id(case: AdapterMalformedCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        AdapterMalformedCase(
            "lane_slack_missing",
            _ADAPTER_CONFIG.split("[lane_slack.")[0],
        ),
        AdapterMalformedCase(
            "undeclared_lane_mode",
            _ADAPTER_CONFIG.replace('Chore = { mode = "none" }\n', ""),
        ),
        AdapterMalformedCase(
            "lane_mode_zero_amount",
            _ADAPTER_CONFIG.replace("amount = 1", "amount = 0"),
        ),
        AdapterMalformedCase(
            "unknown_mode",
            _ADAPTER_CONFIG.replace('mode = "none"', 'mode = "shared"'),
        ),
        AdapterMalformedCase(
            "lane_slack_without_capacities",
            _ADAPTER_CONFIG.replace(
                '[lane_capacities."In Progress"]\n' "Bug = 1\nFeature = 1\nChore = 1\n",
                "",
            ),
        ),
        AdapterMalformedCase(
            "lane_slack_not_a_table",
            _ADAPTER_CONFIG.split("[lane_slack.")[0].replace(
                'swimlanes = ["Bug", "Feature", "Chore"]\n',
                'swimlanes = ["Bug", "Feature", "Chore"]\nlane_slack = 1\n',
            ),
        ),
        AdapterMalformedCase(
            "lane_slack_state_not_a_table",
            _ADAPTER_CONFIG.split("[lane_slack.")[0]
            + '[lane_slack]\n"In Progress" = 1\n',
        ),
        AdapterMalformedCase(
            "lane_mode_amount_negative",
            _ADAPTER_CONFIG.replace("amount = 1", "amount = -1"),
        ),
        AdapterMalformedCase(
            "lane_slack_without_swimlanes",
            _ADAPTER_CONFIG.replace('swimlanes = ["Bug", "Feature", "Chore"]\n', ""),
        ),
        AdapterMalformedCase(
            "lane_mode_amount_bool",
            _ADAPTER_CONFIG.replace("amount = 1", "amount = true"),
        ),
        AdapterMalformedCase(
            "lane_mode_extra_key",
            _ADAPTER_CONFIG.replace(
                'Bug = { mode = "lane", amount = 1 }',
                'Bug = { mode = "lane", amount = 1, extra = 1 }',
            ),
        ),
        AdapterMalformedCase(
            "none_mode_extra_key",
            _ADAPTER_CONFIG.replace(
                'Chore = { mode = "none" }',
                'Chore = { mode = "none", amount = 1 }',
            ),
        ),
        AdapterMalformedCase(
            "expedite_lane_named_in_lane_slack",
            _ADAPTER_CONFIG.replace(
                'swimlanes = ["Bug", "Feature", "Chore"]',
                'swimlanes = ["Expedite", "Bug", "Feature", "Chore"]\n'
                'expedite_lane = "Expedite"',
            )
            + 'Expedite = { mode = "column" }\n',
        ),
        AdapterMalformedCase(
            "column_mode_extra_key",
            _ADAPTER_CONFIG.replace(
                'Feature = { mode = "column" }',
                'Feature = { mode = "column", amount = 1 }',
            ),
        ),
    ],
    ids=_adapter_malformed_case_id,
)
def test_adapter_refuses_malformed_lane_slack(
    case: AdapterMalformedCase,
) -> None:
    # GIVEN a workpull.toml with a broken lane_slack
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match="^malformed workpull.toml$"):
        backend.describe_output(_ConfigStore(case.config))


def test_adapter_renders_lane_slack_modes() -> None:
    # GIVEN the mode board as adapter config
    # WHEN
    actual = backend.describe_output(_ConfigStore(_ADAPTER_CONFIG))
    # THEN
    parsed = tomllib.loads(actual)
    assert parsed["lane_slack"] == {
        "In Progress": {
            "Bug": {"mode": "lane", "amount": 1},
            "Feature": {"mode": "column"},
            "Chore": {"mode": "none"},
        }
    }
