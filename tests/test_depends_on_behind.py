"""Tests for the depends-on-behind pull question (design 049)."""

import os
from pathlib import Path
from typing import NamedTuple

import pytest
from click.testing import CliRunner, Result

from workpull.cli import HookResult, cli

from conftest import IsolatedFilesystem, THREE_STATE_VIEW


class Run(NamedTuple):
    result: Result
    moves: tuple[str, ...]
    asked: tuple[tuple[str, str], ...]


def _run(
    runner: CliRunner,
    answers: dict[str, HookResult],
    *,
    hook: bool = True,
    command: list[str] | None = None,
    stdin: str | None = None,
    view: str = THREE_STATE_VIEW,
    count: str = "count = 0\n",
    lanes: dict[str, str] | None = None,
    offered_state: str = "In Progress",
) -> Run:
    env = dict(os.environ)
    for name in list(env):
        if name.endswith("_HOOK"):
            del env[name]
    env["DESCRIBE_HOOK"] = "fake-describe"
    env["COUNT_HOOK"] = "fake-count"
    env["LIST_DONE_HOOK"] = "fake-list-done"
    env["SYSTEM_MOVE_HOOK"] = "fake-system-move"
    env["FINISH_HOOK"] = "fake-finish"
    env["GET_LANE_HOOK"] = "fake-get-lane"
    env["GET_STATE_HOOK"] = "fake-get-state"
    if hook:
        env["DEPENDS_ON_BEHIND_HOOK"] = "fake-depends-on-behind"
    moves: list[str] = []
    asked: list[tuple[str, str]] = []
    offered = {offered_state: ["B", "C"]}

    def fake(hook_command: str, hook_env: dict[str, str]) -> HookResult:
        hook_env.pop("WORKPULL_TIMESTAMP", None)
        if hook_command == "fake-describe":
            assert hook_env == {}
            return HookResult(0, view, "")
        if hook_command == "fake-count":
            return HookResult(0, count, "")
        if hook_command == "fake-list-done":
            names = offered.get(hook_env["WORKPULL_STATE"], [])
            listed = ", ".join(f'"{name}"' for name in names)
            return HookResult(0, f"tickets = [{listed}]\n", "")
        if hook_command == "fake-depends-on-behind":
            assert set(hook_env) == {"WORKPULL_TICKET", "WORKPULL_TO_STATE"}
            asked.append((hook_env["WORKPULL_TICKET"], hook_env["WORKPULL_TO_STATE"]))
            return answers[hook_env["WORKPULL_TICKET"]]
        if hook_command == "fake-system-move":
            ticket = hook_env["WORKPULL_TICKET"]
            moves.append(ticket)
            offered[offered_state].remove(ticket)
            return HookResult(0, f"{ticket}\n", "")
        if hook_command == "fake-get-lane":
            return HookResult(0, f"{(lanes or {})[hook_env['WORKPULL_TICKET']]}\n", "")
        if hook_command == "fake-get-state":
            return HookResult(0, "Backlog\n", "")
        if hook_command == "fake-finish":
            return HookResult(0, "X\n", "")
        raise AssertionError(hook_command)

    result = runner.invoke(
        cli,
        command or ["pull"],
        env=env,
        input=stdin,
        obj={"run_hook": fake, "clock": lambda: "2026-12-25T00:00:00Z"},
    )
    return Run(result=result, moves=tuple(moves), asked=tuple(asked))


def test_nothing_behind_moves(runner: CliRunner) -> None:
    run = _run(
        runner,
        {
            "B": HookResult(0, "behind = []\n", ""),
            "C": HookResult(0, "behind = []\n", ""),
        },
    )
    assert run.result.exception is None
    assert run.result.exit_code == 0
    assert run.result.output == "B\nC\n"
    assert run.moves == ("B", "C")
    assert run.asked == (("B", "In Progress"), ("C", "In Progress"))


def test_behind_refuses_that_ticket_and_pull_continues(runner: CliRunner) -> None:
    run = _run(
        runner,
        {
            "B": HookResult(0, 'behind = ["A"]\n', ""),
            "C": HookResult(0, "behind = []\n", ""),
        },
    )
    assert run.result.exit_code == 0
    assert run.moves == ("C",)
    assert "C\n" in run.result.output
    assert (
        "pull refused for B: B depends on A, and A is behind B\n" in run.result.output
    )


def test_multiple_behind_names_all(runner: CliRunner) -> None:
    run = _run(
        runner,
        {
            "B": HookResult(0, 'behind = ["A", "D"]\n', ""),
            "C": HookResult(0, "behind = []\n", ""),
        },
    )
    assert "pull refused for B: B depends on A, D, and each is behind B\n" in (
        run.result.output
    )


def test_absent_hook_never_asks(runner: CliRunner) -> None:
    run = _run(runner, {}, hook=False)
    assert run.result.exit_code == 0
    assert run.result.output == "B\nC\n"
    assert run.asked == ()


def test_hook_failure_names_hook_exit_and_stderr(runner: CliRunner) -> None:
    run = _run(runner, {"B": HookResult(3, "", "backend down\n")})
    assert run.result.exit_code == 3
    assert run.moves == ()
    assert "DEPENDS_ON_BEHIND_HOOK failed with exit code 3:\nbackend down" in (
        run.result.output
    )


class BadAnswer(NamedTuple):
    case_name: str
    stdout: str
    expected: str


@pytest.mark.parametrize(
    "case",
    [
        BadAnswer(
            "not_toml",
            "behind = [\n",
            "depends-on-behind hook output is not valid TOML",
        ),
        BadAnswer("missing", "", "invalid depends-on-behind output: expected behind"),
        BadAnswer(
            "unknown_key",
            "behind = []\nextra = 1\n",
            "invalid depends-on-behind output: expected behind; unknown key: 'extra'",
        ),
        BadAnswer(
            "not_list",
            'behind = "A"\n',
            "invalid depends-on-behind output: expected behind",
        ),
        BadAnswer(
            "empty_name",
            'behind = [""]\n',
            "invalid depends-on-behind output: expected behind",
        ),
        BadAnswer(
            "non_string",
            "behind = [1]\n",
            "invalid depends-on-behind output: expected behind",
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_bad_answer_refuses(runner: CliRunner, case: BadAnswer) -> None:
    run = _run(runner, {"B": HookResult(0, case.stdout, "")})
    assert run.result.exit_code == 2
    assert run.moves == ()
    assert case.expected in run.result.output


def test_hooks_config_name(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    with isolated_filesystem():
        Path("workpull-hooks.toml").write_text(
            '[hooks]\ndepends-on-behind = "fake-depends-on-behind"\n'
        )
        run = _run(
            runner,
            {
                "B": HookResult(0, 'behind = ["A"]\n', ""),
                "C": HookResult(0, "behind = []\n", ""),
            },
            hook=False,
        )
    assert run.moves == ("C",)
    assert run.asked == (("B", "In Progress"), ("C", "In Progress"))


def test_finish_auto_pull_refusal_surfaces_and_finish_succeeds(
    runner: CliRunner,
) -> None:
    run = _run(
        runner,
        {
            "B": HookResult(0, 'behind = ["A"]\n', ""),
            "C": HookResult(0, "behind = []\n", ""),
        },
        command=["finish", "X", "-"],
        stdin="raw-token\n",
    )
    assert run.result.exit_code == 0
    assert run.moves == ("C",)
    assert (
        "pull refused for B: B depends on A, and A is behind B\n" in run.result.output
    )
    assert run.result.output.endswith("X\n")


LANE_VIEW = """states = ["Backlog", "In Progress", "Done"]
swimlanes = ["Feature", "Expedite", "Unassigned"]
default_lane = "Unassigned"
expedite_lane = "Expedite"

[wip_limits]
Backlog = inf
"In Progress" = 1
Done = inf

[lane_limits]
Feature = 1
Expedite = 1
Unassigned = 0
"""

LANE_COUNT = 'count = 0\nlanes = {"Feature" = 0, "Expedite" = 0, "Unassigned" = 0}\n'


def test_swimlane_refusal_continues(runner: CliRunner) -> None:
    run = _run(
        runner,
        {
            "B": HookResult(0, 'behind = ["A"]\n', ""),
            "C": HookResult(0, "behind = []\n", ""),
        },
        view=LANE_VIEW,
        count=LANE_COUNT,
        lanes={"B": "Feature", "C": "Feature"},
    )
    assert run.result.exit_code == 0
    assert run.moves == ("C",)
    assert "pull refused for B" in run.result.output


def test_expedite_at_limit_refusal_continues(runner: CliRunner) -> None:
    # Backlog stands at its limit of 1 and Backlog is
    # not a working state, so only an expedite
    # candidate may move. B refuses; C moves.
    view = LANE_VIEW.replace("Backlog = inf", "Backlog = 1")
    run = _run(
        runner,
        {
            "B": HookResult(0, 'behind = ["A"]\n', ""),
            "C": HookResult(0, "behind = []\n", ""),
        },
        view=view,
        count='count = 1\nlanes = {"Feature" = 1, "Expedite" = 0, "Unassigned" = 0}\n',
        lanes={"B": "Expedite", "C": "Expedite"},
        offered_state="Backlog",
    )
    assert run.result.exit_code == 0
    assert run.moves == ("C",)
    assert "pull refused for B" in run.result.output
