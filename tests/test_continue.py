"""Tests for workpull continue, through Click's runner."""

import os
from pathlib import Path
from typing import TypedDict

import contextlib

import pytest
from click.testing import CliRunner, Result
from collections.abc import Callable

from workpull.cli import HookResult, cli

RunContinue = Callable[[str, str, dict[str, str], HookResult], Result]
IsolatedFilesystem = Callable[[], contextlib.AbstractContextManager[str]]
HookCommand = Callable[[str], str]
NormalizeHelp = Callable[[str], str]


class TicketOutcome(TypedDict, total=False):
    exit_code: int
    ticket_id: str | None


class HelpOutcome(TypedDict, total=False):
    exit_code: int
    help_text: str


def write_mock_hook(ticket_id: str, token: str, hook_command: HookCommand) -> str:
    hook = Path("mock_continue.py")
    hook.write_text(
        "import os, sys\n"
        "if os.environ.get('WORKPULL_TICKET') != 'ticket-1':\n"
        "    sys.exit(1)\n"
        "if os.environ.get('WORKPULL_TOKEN') != 'token-1':\n"
        "    sys.exit(1)\n"
        "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_TICKET', 'WORKPULL_TOKEN', 'WORKPULL_TIMESTAMP'}:\n"
        "    sys.exit(1)\n"
        f"sys.stdout.write('{ticket_id}\\n')\n"
    )
    return hook_command("mock_continue.py")


def continue_outcome(result: Result) -> TicketOutcome:
    outcome: TicketOutcome = {"exit_code": result.exit_code}
    if result.exit_code == 0:
        outcome["ticket_id"] = result.output.strip()
    else:
        outcome["ticket_id"] = None
    return outcome


@pytest.fixture
def run_continue(runner: CliRunner) -> RunContinue:
    def _run(
        ticket: str, token: str, env: dict[str, str], hook_result: HookResult
    ) -> Result:
        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
            # Core stamps mutating hooks with
            # WORKPULL_TIMESTAMP (design 029); the
            # exact stamp is pinned in test_times.py.
            hook_env.pop("WORKPULL_TIMESTAMP", None)
            if hook != env.get("CONTINUE_HOOK"):
                return HookResult(1, "", "")
            if hook_env != {"WORKPULL_TICKET": ticket, "WORKPULL_TOKEN": token}:
                return HookResult(1, "", "")
            return hook_result

        return runner.invoke(
            cli,
            ["continue", ticket, "-"],
            env=env,
            obj={"run_hook": _fake_run_hook},
            input=token + "\n",
        )

    return _run


@pytest.mark.parametrize("ticket_id", ["ticket-1", "0"])
def test_continue_happy_path(run_continue: RunContinue, ticket_id: str) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": ticket_id}
    # WHEN
    env = dict(os.environ)
    env["CONTINUE_HOOK"] = "fake-hook"
    result = run_continue(
        "ticket-1", "token-1", env, HookResult(0, f"{ticket_id}\n", "")
    )
    # THEN
    assert result.exception is None
    actual: TicketOutcome = continue_outcome(result)
    assert expected == actual


def test_continue_real_hook(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": "ticket-1"}
    # WHEN
    with isolated_filesystem():
        hook = write_mock_hook("ticket-1", "token-1", hook_command)
        env = dict(os.environ)
        env["CONTINUE_HOOK"] = hook
        result = runner.invoke(
            cli, ["continue", "ticket-1", "-"], env=env, obj={}, input="token-1\n"
        )
    # THEN
    assert result.exception is None
    actual: TicketOutcome = continue_outcome(result)
    assert expected == actual


def test_continue_missing_hook(run_continue: RunContinue) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 2, "ticket_id": None}
    # WHEN
    env = dict(os.environ)
    env.pop("CONTINUE_HOOK", None)
    result = run_continue("ticket-1", "token-1", env, HookResult(0, "ticket-1\n", ""))
    # THEN
    actual: TicketOutcome = continue_outcome(result)
    assert expected == actual


def test_continue_failing_hook(run_continue: RunContinue) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 3, "ticket_id": None}
    # WHEN
    env = dict(os.environ)
    env["CONTINUE_HOOK"] = "fake-hook"
    result = run_continue("ticket-1", "token-1", env, HookResult(3, "", ""))
    # THEN
    actual: TicketOutcome = continue_outcome(result)
    assert expected == actual


def test_continue_empty_ticket_id(run_continue: RunContinue) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 2, "ticket_id": None}
    # WHEN
    env = dict(os.environ)
    env["CONTINUE_HOOK"] = "fake-hook"
    result = run_continue("ticket-1", "token-1", env, HookResult(0, "", ""))
    # THEN
    actual: TicketOutcome = continue_outcome(result)
    assert expected == actual


def test_continue_help(runner: CliRunner, normalize_help: NormalizeHelp) -> None:
    # GIVEN
    expected: HelpOutcome = {
        "exit_code": 0,
        "help_text": normalize_help("""Usage: cli continue [OPTIONS] TICKET TOKEN_FILE

            Continue work on a ticket.

            TOKEN_FILE holds the claim TOML claim-ticket wrote, or the raw token
            alone; '-' reads it from stdin. The token never travels in argv.

            Options:
              --help  Show this message and exit.
            """),
    }
    # WHEN
    result = runner.invoke(cli, ["continue", "--help"])
    # THEN
    actual: HelpOutcome = {
        "exit_code": result.exit_code,
        "help_text": normalize_help(result.output),
    }
    assert expected == actual
