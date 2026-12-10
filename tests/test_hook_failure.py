"""Tests for hook-failure refusals, through Click's runner.

A hook that exits non-zero never leaves Workpull silent:
the refusal names the hook's env var and the exit code,
carries the hook's stderr, and says so when stderr is
empty (design 033).
"""

import contextlib
import os
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import pytest
from click.testing import CliRunner

from workpull.cli import HookResult, RunHook, cli

IsolatedFilesystem = Callable[[], contextlib.AbstractContextManager[str]]


def _failing_hook(result: HookResult) -> RunHook:
    def _run(hook: str, env: dict[str, str]) -> HookResult:
        return result

    return _run


def _env(**hooks: str) -> dict[str, str]:
    env = dict(os.environ)
    for name in list(env):
        if name.endswith("_HOOK"):
            env.pop(name)
    env.update(hooks)
    return env


def test_describe_failure_carries_stderr(runner: CliRunner) -> None:
    # GIVEN
    expected_output = (
        "DESCRIBE_HOOK failed with exit code 3:\n" "backend exploded\nsecond line\n"
    )
    # WHEN
    result = runner.invoke(
        cli,
        ["describe"],
        env=_env(DESCRIBE_HOOK="fake-hook"),
        obj={
            "run_hook": _failing_hook(
                HookResult(3, "", "backend exploded\nsecond line\n")
            )
        },
    )
    # THEN
    assert result.exit_code == 3
    assert result.output == expected_output


@pytest.mark.parametrize("stderr", ["", "  \n\t\n"])
def test_describe_failure_without_stderr_says_so(
    runner: CliRunner, stderr: str
) -> None:
    # GIVEN
    expected_output = (
        "DESCRIBE_HOOK failed with exit code 3: " "hook wrote nothing to stderr\n"
    )
    # WHEN
    result = runner.invoke(
        cli,
        ["describe"],
        env=_env(DESCRIBE_HOOK="fake-hook"),
        obj={"run_hook": _failing_hook(HookResult(3, "", stderr))},
    )
    # THEN
    assert result.exit_code == 3
    assert result.output == expected_output


class RedactionCase(NamedTuple):
    args: tuple[str, ...]
    results: dict[str, HookResult]
    hook_name: str


_TOKEN_ECHO_FAILURE = HookResult(3, "", "bad token token-1 (again token-1)\n")

_TRIVIAL_VIEW = """states = ["Backlog", "Done"]

[wip_limits]
Backlog = inf
Done = inf
"""

_LANE_VIEW = """states = ["Backlog", "In Progress", "Done"]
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


def _dispatching_hook(results: dict[str, HookResult]) -> RunHook:
    def _run(hook: str, env: dict[str, str]) -> HookResult:
        return results[hook]

    return _run


@pytest.mark.parametrize(
    "case",
    [
        RedactionCase(
            args=("finish", "ticket-1", "-"),
            results={
                "DESCRIBE_HOOK": HookResult(0, _TRIVIAL_VIEW, ""),
                "FINISH_HOOK": _TOKEN_ECHO_FAILURE,
            },
            hook_name="FINISH_HOOK",
        ),
        RedactionCase(
            args=("stop", "ticket-1", "-"),
            results={"STOP_HOOK": _TOKEN_ECHO_FAILURE},
            hook_name="STOP_HOOK",
        ),
        RedactionCase(
            args=("continue", "ticket-1", "-"),
            results={"CONTINUE_HOOK": _TOKEN_ECHO_FAILURE},
            hook_name="CONTINUE_HOOK",
        ),
        RedactionCase(
            args=("discard", "ticket-1", "-"),
            results={"DISCARD_HOOK": _TOKEN_ECHO_FAILURE},
            hook_name="DISCARD_HOOK",
        ),
        RedactionCase(
            args=("set-lane", "ticket-1", "Feature", "-"),
            results={
                "GET_STATE_HOOK": HookResult(0, "Backlog\n", ""),
                "DESCRIBE_HOOK": HookResult(0, _LANE_VIEW, ""),
                "GET_LANE_HOOK": HookResult(0, "Feature\n", ""),
                "SET_LANE_HOOK": _TOKEN_ECHO_FAILURE,
            },
            hook_name="SET_LANE_HOOK",
        ),
    ],
    ids=["finish", "stop", "continue", "discard", "set-lane"],
)
def test_token_hook_failure_redacts_token_from_stderr(
    runner: CliRunner, case: RedactionCase
) -> None:
    # GIVEN: the hook echoes the token it was presented;
    # each hook env var holds its own name, so the fake
    # dispatches on it
    expected_output = (
        f"{case.hook_name} failed with exit code 3:\n"
        "bad token [redacted] (again [redacted])\n"
    )
    # WHEN
    result = runner.invoke(
        cli,
        list(case.args),
        env=_env(**{name: name for name in case.results}),
        obj={"run_hook": _dispatching_hook(case.results)},
        input="token-1\n",
    )
    # THEN
    assert result.exit_code == 3
    assert result.output == expected_output
    assert "token-1" not in result.output


def test_claim_hook_failure_withholds_stderr(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN: the claim hook mints the token, so its
    # stderr may carry a token core has never seen
    expected_output = (
        "CLAIM_TICKET_HOOK failed with exit code 3: "
        "hook stderr withheld because it may contain "
        "the claim token\n"
    )
    # WHEN
    with isolated_filesystem():
        result = runner.invoke(
            cli,
            ["claim-ticket", "Develop", "claim.toml"],
            env=_env(CLAIM_TICKET_HOOK="fake-hook"),
            obj={
                "run_hook": _failing_hook(
                    HookResult(3, "", "minted token-1 then died\n")
                )
            },
        )
        claim_file_exists = Path("claim.toml").exists()
    # THEN
    assert result.exit_code == 3
    assert result.output == expected_output
    assert "token-1" not in result.output
    assert not claim_file_exists
