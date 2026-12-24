"""Tests for adopt ranks the ticket at once (design 048).

Scenario: Adopt into an empty state
Given an empty state
When the product owner adopts a ticket into it
Then the ticket stands first in line and a worker can claim it

Scenario: Adopt behind tickets in line
Given tickets in line in a state
When the product owner adopts a new ticket
Then the new ticket joins behind them

Scenario: Adopt straight into a working state
Given a working state with tickets in line
When the product owner adopts a ticket straight into it
Then the ticket joins behind that state's tickets

Scenario: Adopt a closed ticket
Given a closed ticket
When the product owner adopts it into Done
Then it takes a rank no other ticket on the board holds
"""

import os

import pytest
from click.testing import CliRunner, Result

from workpull.cli import HookResult, cli

from conftest import THREE_STATE_VIEW


def _run_adopt(
    runner: CliRunner,
    env: dict[str, str],
    calls: list[tuple[str, dict[str, str]]],
    prioritize_result: HookResult,
) -> Result:
    def _fake(hook: str, hook_env: dict[str, str]) -> HookResult:
        calls.append((hook, dict(hook_env)))
        if hook == "describe-hook":
            return HookResult(0, THREE_STATE_VIEW, "")
        if hook == "adopt-hook":
            return HookResult(0, "ticket-1\n", "")
        if hook == "prioritize-hook":
            return prioritize_result
        return HookResult(1, "", "unexpected hook")

    return runner.invoke(
        cli,
        ["adopt", "ticket-1", "WORKPULL_NO_LANE"],
        env=env,
        obj={"run_hook": _fake},
    )


@pytest.mark.parametrize(
    "prioritize_result,expected_exit,expected_output",
    [
        (HookResult(0, "ticket-1\n", ""), 0, "ticket-1\n"),
        (HookResult(0, "", ""), 2, "prioritize hook returned no ticket id\n"),
    ],
    ids=["ranked", "prioritize-returns-no-id"],
)
def test_adopt_ranks_below_the_line(
    runner: CliRunner,
    prioritize_result: HookResult,
    expected_exit: int,
    expected_output: str,
) -> None:
    # GIVEN
    env = dict(os.environ)
    env.update(
        {
            "DESCRIBE_HOOK": "describe-hook",
            "ADOPT_HOOK": "adopt-hook",
            "PRIORITIZE_HOOK": "prioritize-hook",
        }
    )
    calls: list[tuple[str, dict[str, str]]] = []
    # WHEN
    result = _run_adopt(runner, env, calls, prioritize_result)
    # THEN
    assert result.exit_code == expected_exit
    assert result.output == expected_output
    prioritize_calls = [env_ for hook, env_ in calls if hook == "prioritize-hook"]
    assert prioritize_calls == [
        {"WORKPULL_TICKET": "ticket-1", "WORKPULL_AFTER": "WORKPULL_BOTTOM"}
    ]


def test_adopt_refuses_before_mutation_without_prioritize_hook(
    runner: CliRunner,
) -> None:
    # GIVEN
    env = dict(os.environ)
    env.update({"DESCRIBE_HOOK": "describe-hook", "ADOPT_HOOK": "adopt-hook"})
    env.pop("PRIORITIZE_HOOK", None)
    calls: list[tuple[str, dict[str, str]]] = []
    # WHEN
    result = _run_adopt(runner, env, calls, HookResult(0, "ticket-1\n", ""))
    # THEN
    assert result.exit_code == 2
    assert result.output == "PRIORITIZE_HOOK is not set\n"
    assert [hook for hook, _ in calls if hook == "adopt-hook"] == []


def test_adopt_surfaces_prioritize_hook_failure(runner: CliRunner) -> None:
    # GIVEN
    env = dict(os.environ)
    env.update(
        {
            "DESCRIBE_HOOK": "describe-hook",
            "ADOPT_HOOK": "adopt-hook",
            "PRIORITIZE_HOOK": "prioritize-hook",
        }
    )
    calls: list[tuple[str, dict[str, str]]] = []
    # WHEN
    result = _run_adopt(runner, env, calls, HookResult(3, "", "rank store down"))
    # THEN
    assert result.exit_code == 3
    assert "PRIORITIZE_HOOK" in result.output
    assert "rank store down" in result.output
