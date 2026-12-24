"""Tests for pre- and post-mutation hooks (design 044).

A client is notified once before a board change lands
and once after it has landed, for every command that
mutates the board. Read-only commands never fire
either hook.
"""

import os
import sys
from pathlib import Path
from typing import NamedTuple

import pytest
from click.testing import CliRunner, Result

from workpull.cli import HookResult, RunHook, cli, run_hook

from conftest import IsolatedFilesystem

PRE = "pre-mutation-hook"
POST = "post-mutation-hook"
TOKEN = "token-1"
STAMP = "2026-12-19T12:00:00.000000Z"

TRIVIAL_VIEW = """states = ["Backlog", "Done"]

[wip_limits]
Backlog = inf
Done = inf
"""

LANED_VIEW = """states = ["Backlog", "Doing", "Done"]
swimlanes = ["Standard", "Intangible"]

[wip_limits]
Backlog = inf
Doing = 2
Done = inf

[lane_limits]
Standard = 1
Intangible = 1
"""

TYPED_VIEW = """states = ["Backlog", "Done"]
types = ["Bug"]

[wip_limits]
Backlog = inf
Done = inf
"""

ALL_HOOK_VARS = (
    "DESCRIBE_HOOK",
    "ADOPT_HOOK",
    "CLAIM_TICKET_HOOK",
    "PRIORITIZE_HOOK",
    "DISCARD_HOOK",
    "COUNT_HOOK",
    "GET_STATE_HOOK",
    "GET_TIMES_HOOK",
    "LIST_INTERVALS_HOOK",
    "LIST_DONE_HOOK",
    "LIST_STATE_HOOK",
    "SYSTEM_MOVE_HOOK",
    "SET_LANE_HOOK",
    "FINISH_HOOK",
    "CONTINUE_HOOK",
    "STOP_HOOK",
    "GET_LANE_HOOK",
    "GET_TYPE_HOOK",
    "RELEASE_HOOK",
    "PRE_MUTATION_HOOK",
    "POST_MUTATION_HOOK",
)


class Call(NamedTuple):
    hook: str
    env: dict[str, str]


class CommandCase(NamedTuple):
    name: str
    args: list[str]
    results: dict[str, HookResult]
    mutation_hook: str
    ticket: str | None
    output: str


def _ok(stdout: str) -> HookResult:
    return HookResult(0, stdout, "")


MUTATING_CASES = [
    CommandCase(
        name="adopt",
        args=["adopt", "ticket-1", "WORKPULL_NO_LANE"],
        results={
            "describe-hook": _ok(TRIVIAL_VIEW),
            "adopt-hook": _ok("ticket-1\n"),
            "prioritize-hook": _ok("ticket-1\n"),
        },
        mutation_hook="adopt-hook",
        ticket="ticket-1",
        output="ticket-1\n",
    ),
    CommandCase(
        name="prioritize",
        args=["prioritize", "ticket-1", "WORKPULL_TOP"],
        results={"prioritize-hook": _ok("ticket-1\n")},
        mutation_hook="prioritize-hook",
        ticket="ticket-1",
        output="ticket-1\n",
    ),
    CommandCase(
        name="claim-ticket",
        args=["claim-ticket", "Backlog", "claim.toml"],
        results={"claim-ticket-hook": _ok(f'ticket = "ticket-1"\ntoken = "{TOKEN}"\n')},
        mutation_hook="claim-ticket-hook",
        ticket=None,
        output="ticket-1\n",
    ),
    CommandCase(
        name="stop",
        args=["stop", "ticket-1", "token.txt"],
        results={"stop-hook": _ok("ticket-1\n")},
        mutation_hook="stop-hook",
        ticket="ticket-1",
        output="ticket-1\n",
    ),
    CommandCase(
        name="finish",
        args=["finish", "ticket-1", "token.txt"],
        results={
            "describe-hook": _ok(TRIVIAL_VIEW),
            "finish-hook": _ok("ticket-1\n"),
        },
        mutation_hook="finish-hook",
        ticket="ticket-1",
        output="ticket-1\n",
    ),
    CommandCase(
        name="continue",
        args=["continue", "ticket-1", "token.txt"],
        results={"continue-hook": _ok("ticket-1\n")},
        mutation_hook="continue-hook",
        ticket="ticket-1",
        output="ticket-1\n",
    ),
    CommandCase(
        name="discard",
        args=["discard", "ticket-1", "token.txt"],
        results={"discard-hook": _ok("ticket-1\n")},
        mutation_hook="discard-hook",
        ticket="ticket-1",
        output="ticket-1\n",
    ),
    CommandCase(
        name="pull",
        args=["pull"],
        results={
            "describe-hook": _ok(TRIVIAL_VIEW),
            "count-hook": _ok("count = 0\n"),
            "list-done-hook": _ok('tickets = ["ticket-1"]\n'),
            "system-move-hook": _ok("ticket-1\n"),
        },
        mutation_hook="system-move-hook",
        ticket=None,
        output="ticket-1\n",
    ),
    CommandCase(
        name="set-lane",
        args=["set-lane", "ticket-1", "Standard", "token.txt"],
        results={
            "get-state-hook": _ok("Doing\n"),
            "describe-hook": _ok(LANED_VIEW),
            "get-lane-hook": _ok("Intangible\n"),
            "count-hook": _ok(
                'count = 1\nlanes = {"Standard" = 0, "Intangible" = 1}\n'
            ),
            "set-lane-hook": _ok("ticket-1\n"),
        },
        mutation_hook="set-lane-hook",
        ticket="ticket-1",
        output="ticket-1\n",
    ),
    CommandCase(
        name="release",
        args=["release", "ticket-1"],
        results={"release-hook": _ok("ticket-1\n")},
        mutation_hook="release-hook",
        ticket="ticket-1",
        output="ticket-1\n",
    ),
]

READ_ONLY_CASES = [
    CommandCase(
        name="describe",
        args=["describe"],
        results={"describe-hook": _ok(TRIVIAL_VIEW)},
        mutation_hook="describe-hook",
        ticket=None,
        output="",
    ),
    CommandCase(
        name="count",
        args=["count", "Backlog"],
        results={
            "describe-hook": _ok(TRIVIAL_VIEW),
            "count-hook": _ok("count = 0\n"),
        },
        mutation_hook="count-hook",
        ticket=None,
        output="count = 0\n",
    ),
    CommandCase(
        name="get-state",
        args=["get-state", "ticket-1"],
        results={"get-state-hook": _ok("Backlog\n")},
        mutation_hook="get-state-hook",
        ticket=None,
        output="Backlog\n",
    ),
    CommandCase(
        name="get-type",
        args=["get-type", "ticket-1"],
        results={
            "describe-hook": _ok(TYPED_VIEW),
            "get-type-hook": _ok("Bug\n"),
        },
        mutation_hook="get-type-hook",
        ticket=None,
        output="Bug\n",
    ),
    CommandCase(
        name="times",
        args=["times", "ticket-1"],
        results={
            "describe-hook": _ok(TRIVIAL_VIEW),
            "get-times-hook": _ok("intervals = []\n"),
        },
        mutation_hook="get-times-hook",
        ticket=None,
        output="intervals = []\n",
    ),
    CommandCase(
        name="board",
        args=["board", "--format", "json"],
        results={
            "describe-hook": _ok(TRIVIAL_VIEW),
            "count-hook": _ok("count = 0\n"),
            "list-state-hook": _ok("tickets = []\n"),
        },
        mutation_hook="list-state-hook",
        ticket=None,
        output="",
    ),
    CommandCase(
        name="metrics",
        args=["metrics"],
        results={
            "describe-hook": _ok(TRIVIAL_VIEW),
            "list-intervals-hook": _ok("tickets = []\n"),
        },
        mutation_hook="list-intervals-hook",
        ticket=None,
        output="",
    ),
]


def _env(results: dict[str, HookResult]) -> dict[str, str]:
    env = {name: "" for name in ALL_HOOK_VARS}
    env.pop("WORKPULL_HOOKS_CONFIG", None)
    for hook in results:
        env[hook.upper().replace("-", "_")] = hook
    env["PRE_MUTATION_HOOK"] = PRE
    env["POST_MUTATION_HOOK"] = POST
    return env


def _invoke(
    runner: CliRunner,
    case: CommandCase,
    pre_result: HookResult,
    post_result: HookResult,
    mutation_result: HookResult | None,
) -> tuple[Result, list[Call]]:
    calls: list[Call] = []
    results = dict(case.results)
    if mutation_result is not None:
        results[case.mutation_hook] = mutation_result
    results[PRE] = pre_result
    results[POST] = post_result

    listed: set[str] = set()

    def _run(hook: str, env: dict[str, str]) -> HookResult:
        calls.append(Call(hook, dict(env)))
        if hook == "list-done-hook":
            # A moved ticket leaves the candidate list:
            # each state offers its candidates once.
            state = env.get("WORKPULL_STATE", "")
            if state != "Done" or state in listed:
                return _ok("tickets = []\n")
            listed.add(state)
        return results[hook]

    run_hook_fn: RunHook = _run
    Path("token.txt").write_text(TOKEN + "\n")
    result = runner.invoke(
        cli,
        case.args,
        env=_env(results),
        obj={"run_hook": run_hook_fn, "clock": lambda: STAMP},
    )
    return result, calls


def _mutation_env(case: CommandCase) -> dict[str, str]:
    env = {"WORKPULL_COMMAND": case.name, "WORKPULL_TIMESTAMP": STAMP}
    if case.ticket is not None:
        env["WORKPULL_TICKET"] = case.ticket
    return env


@pytest.mark.parametrize("case", MUTATING_CASES, ids=lambda case: case.name)
def test_mutating_command_fires_pre_then_post(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    case: CommandCase,
) -> None:
    # GIVEN both mutation hooks wired, answering noisily
    with isolated_filesystem():
        # WHEN
        result, calls = _invoke(
            runner, case, _ok("pre noise\n"), _ok("post noise\n"), None
        )
        # THEN the command succeeds, hook stdout discarded
        assert result.exception is None
        assert result.exit_code == 0
        assert result.output == case.output
        hooks = [call.hook for call in calls]
        assert hooks.count(PRE) == 1
        assert hooks.count(POST) == 1
        assert hooks.index(PRE) < hooks.index(case.mutation_hook)
        assert hooks[-1] == POST
        for call in calls:
            if call.hook in (PRE, POST):
                assert call.env == _mutation_env(case)


@pytest.mark.parametrize("case", READ_ONLY_CASES, ids=lambda case: case.name)
def test_read_only_command_fires_neither_hook(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    case: CommandCase,
) -> None:
    # GIVEN both mutation hooks wired
    with isolated_filesystem():
        # WHEN
        result, calls = _invoke(runner, case, _ok(""), _ok(""), None)
        # THEN
        assert result.exception is None
        assert result.exit_code == 0
        if case.output:
            assert result.output == case.output
        hooks = [call.hook for call in calls]
        assert PRE not in hooks
        assert POST not in hooks


@pytest.mark.parametrize("case", MUTATING_CASES, ids=lambda case: case.name)
def test_pre_mutation_failure_refuses_before_mutation(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    case: CommandCase,
) -> None:
    # GIVEN a pre-mutation hook that refuses
    with isolated_filesystem():
        # WHEN
        result, calls = _invoke(
            runner, case, HookResult(3, "", "not now\n"), _ok(""), None
        )
        # THEN the command refuses in the hook-failure
        # shape, the board did not change, no post hook
        assert result.exit_code == 3
        assert result.output == (
            "PRE_MUTATION_HOOK failed with exit code 3:\nnot now\n"
        )
        hooks = [call.hook for call in calls]
        assert case.mutation_hook not in hooks
        assert POST not in hooks
        if case.name == "claim-ticket":
            assert not Path("claim.toml").exists()


@pytest.mark.parametrize("case", MUTATING_CASES, ids=lambda case: case.name)
def test_post_mutation_failure_keeps_command_success(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    case: CommandCase,
) -> None:
    # GIVEN a post-mutation hook that fails, echoing a
    # token in its stderr
    with isolated_filesystem():
        # WHEN
        result, calls = _invoke(
            runner,
            case,
            _ok(""),
            HookResult(4, "", f"refresh failed for {TOKEN}\n"),
            None,
        )
        # THEN the mutation stands, exit stays success,
        # the failure is reported with the token redacted
        assert result.exception is None
        assert result.exit_code == 0
        # Redaction covers a token core holds: the
        # presented claim token, or the one claim-ticket
        # just minted. Commands with no token in play
        # have nothing to redact.
        shown = (
            "[redacted]"
            if case.name
            in ("claim-ticket", "stop", "finish", "continue", "discard", "set-lane")
            else TOKEN
        )
        assert result.output == case.output + (
            "POST_MUTATION_HOOK failed with exit code 4:\n"
            f"refresh failed for {shown}\n"
        )
        hooks = [call.hook for call in calls]
        assert hooks[-1] == POST


@pytest.mark.parametrize("case", MUTATING_CASES, ids=lambda case: case.name)
def test_failed_mutation_fires_no_post_hook(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    case: CommandCase,
) -> None:
    # GIVEN the mutation itself fails
    with isolated_filesystem():
        # WHEN
        result, calls = _invoke(
            runner,
            case,
            _ok(""),
            _ok(""),
            HookResult(3, "", "backend refused\n"),
        )
        # THEN pre fired, post did not
        assert result.exit_code == 3
        hooks = [call.hook for call in calls]
        assert PRE in hooks
        assert POST not in hooks


def test_absent_mutation_hooks_are_a_no_op(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN neither mutation hook wired
    case = MUTATING_CASES[9]
    with isolated_filesystem():
        calls: list[Call] = []

        def _run(hook: str, env: dict[str, str]) -> HookResult:
            calls.append(Call(hook, dict(env)))
            return case.results[hook]

        env = _env(case.results)
        env["PRE_MUTATION_HOOK"] = ""
        env["POST_MUTATION_HOOK"] = ""
        # WHEN
        result = runner.invoke(
            cli,
            case.args,
            env=env,
            obj={"run_hook": _run, "clock": lambda: STAMP},
        )
        # THEN behavior is exactly as before the hooks
        assert result.exception is None
        assert result.exit_code == 0
        assert result.output == "ticket-1\n"
        assert [call.hook for call in calls] == ["release-hook"]


def test_mutation_hooks_resolve_from_hooks_config(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN both mutation hooks in workpull-hooks.toml
    case = MUTATING_CASES[9]
    with isolated_filesystem():
        Path("workpull-hooks.toml").write_text(
            "[hooks]\n"
            'release = "release-hook"\n'
            f'pre-mutation = "{PRE}"\n'
            f'post-mutation = "{POST}"\n'
        )
        calls: list[Call] = []

        def _run(hook: str, env: dict[str, str]) -> HookResult:
            calls.append(Call(hook, dict(env)))
            if hook in (PRE, POST):
                return _ok("")
            return case.results[hook]

        env = {name: "" for name in ALL_HOOK_VARS}
        # WHEN
        result = runner.invoke(
            cli,
            case.args,
            env=env,
            obj={"run_hook": _run, "clock": lambda: STAMP},
        )
        # THEN
        assert result.exception is None
        assert result.exit_code == 0
        assert [call.hook for call in calls] == [PRE, "release-hook", POST]


def test_pre_mutation_empty_stderr_is_named(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN a pre-mutation hook failing silently
    case = MUTATING_CASES[9]
    with isolated_filesystem():
        # WHEN
        result, _calls = _invoke(runner, case, HookResult(3, "", "  \n"), _ok(""), None)
        # THEN
        assert result.exit_code == 3
        assert result.output == (
            "PRE_MUTATION_HOOK failed with exit code 3: "
            "hook wrote nothing to stderr\n"
        )


TOKEN_CASES = [MUTATING_CASES[index] for index in (3, 4, 5, 6, 8)]


@pytest.mark.parametrize("case", TOKEN_CASES, ids=lambda case: case.name)
def test_pre_mutation_failure_redacts_presented_token(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    case: CommandCase,
) -> None:
    # GIVEN a pre-mutation hook echoing the presented
    # claim token in its refusal
    with isolated_filesystem():
        # WHEN
        result, _calls = _invoke(
            runner,
            case,
            HookResult(3, "", f"refused for {TOKEN}\n"),
            _ok(""),
            None,
        )
        # THEN
        assert result.exit_code == 3
        assert result.output == (
            "PRE_MUTATION_HOOK failed with exit code 3:\n" "refused for [redacted]\n"
        )


def test_post_mutation_empty_stderr_is_named(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN a post-mutation hook failing silently
    case = MUTATING_CASES[9]
    with isolated_filesystem():
        # WHEN
        result, _calls = _invoke(runner, case, _ok(""), HookResult(4, "", ""), None)
        # THEN
        assert result.exception is None
        assert result.exit_code == 0
        assert result.output == "ticket-1\n" + (
            "POST_MUTATION_HOOK failed with exit code 4: "
            "hook wrote nothing to stderr\n"
        )


PRESENTED_CONTEXT = (
    "WORKPULL_AFTER",
    "WORKPULL_COMMAND",
    "WORKPULL_LANE",
    "WORKPULL_STATE",
    "WORKPULL_TICKET",
    "WORKPULL_TIMESTAMP",
    "WORKPULL_TO_STATE",
    "WORKPULL_TOKEN",
    "WORKPULL_TYPE",
)


def test_run_hook_never_inherits_presented_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # GIVEN an operator environment carrying stale values
    # for every context name core presents, plus config
    # a hook legitimately inherits
    for name in PRESENTED_CONTEXT:
        monkeypatch.setenv(name, "stale")
    monkeypatch.setenv("WORKPULL_HOOKS_CONFIG", "hooks.toml")
    watched = PRESENTED_CONTEXT + ("WORKPULL_HOOKS_CONFIG",)
    script = (
        "import os, sys; "
        f"sys.stdout.write(repr(sorted(k for k in os.environ if k in {watched!r})))"
    )
    # WHEN a hook runs with no context of its own
    result = run_hook(f'{Path(sys.executable).as_posix()} -c "{script}"', {})
    # THEN no presented-context name reaches the hook,
    # and inherited config still does
    assert result == HookResult(0, "['WORKPULL_HOOKS_CONFIG']", "")
    # AND a hook presented the context still receives it
    presented = run_hook(
        f'{Path(sys.executable).as_posix()} -c "{script}"',
        {name: "fresh" for name in PRESENTED_CONTEXT},
    )
    assert presented == HookResult(0, repr(sorted(watched)), "")


def test_finish_fires_hooks_once_despite_automatic_pull(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN finish whose automatic pull moves a ticket
    case = CommandCase(
        name="finish",
        args=["finish", "ticket-1", "token.txt"],
        results={
            "describe-hook": _ok(TRIVIAL_VIEW),
            "finish-hook": _ok("ticket-1\n"),
            "count-hook": _ok("count = 0\n"),
            "list-done-hook": _ok('tickets = ["ticket-1"]\n'),
            "system-move-hook": _ok("ticket-1\n"),
        },
        mutation_hook="finish-hook",
        ticket="ticket-1",
        output="ticket-1\n",
    )
    with isolated_filesystem():
        # WHEN
        result, calls = _invoke(runner, case, _ok(""), _ok(""), None)
        # THEN once per user command, named finish
        assert result.exception is None
        assert result.exit_code == 0
        hooks = [call.hook for call in calls]
        assert hooks.count(PRE) == 1
        assert hooks.count(POST) == 1
        assert hooks.index(POST) > hooks.index("system-move-hook")
        for call in calls:
            if call.hook in (PRE, POST):
                assert call.env == _mutation_env(case)


def test_pull_with_no_candidates_fires_both_hooks(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN a pull with zero candidates to move
    case = CommandCase(
        name="pull",
        args=["pull"],
        results={
            "describe-hook": _ok(TRIVIAL_VIEW),
            "count-hook": _ok("count = 0\n"),
            "list-done-hook": _ok("tickets = []\n"),
        },
        mutation_hook="list-done-hook",
        ticket=None,
        output="",
    )
    with isolated_filesystem():
        # WHEN
        result, calls = _invoke(runner, case, _ok(""), _ok(""), None)
        # THEN nothing moves, and both hooks still fire
        assert result.exception is None
        assert result.exit_code == 0
        assert result.output == ""
        hooks = [call.hook for call in calls]
        assert hooks.count(PRE) == 1
        assert hooks.count(POST) == 1
        assert hooks.index(PRE) < hooks.index("list-done-hook")
        assert hooks[-1] == POST
        for call in calls:
            if call.hook in (PRE, POST):
                assert call.env == _mutation_env(case)


def test_os_environ_hook_vars_do_not_leak_into_cases() -> None:
    # The cases wire hooks explicitly; an ambient
    # mutation hook in the test environment would make
    # every other suite fire it. Guard the assumption.
    assert os.environ.get("PRE_MUTATION_HOOK") in (None, "")
    assert os.environ.get("POST_MUTATION_HOOK") in (None, "")
