"""Tests for workpull stop, through Click's runner."""

import os
from pathlib import Path
from typing import NamedTuple, TypedDict

import contextlib

import pytest
from click.testing import CliRunner, Result
from collections.abc import Callable

from workpull.cli import HookResult, cli

RunStop = Callable[[str, str, dict[str, str], HookResult], Result]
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
    hook = Path("mock_stop.py")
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
    return hook_command("mock_stop.py")


def stop_outcome(result: Result) -> TicketOutcome:
    outcome: TicketOutcome = {"exit_code": result.exit_code}
    if result.exit_code == 0:
        outcome["ticket_id"] = result.output.strip()
    else:
        outcome["ticket_id"] = None
    return outcome


@pytest.fixture
def run_stop(runner: CliRunner) -> RunStop:
    def _run(
        ticket: str, token: str, env: dict[str, str], hook_result: HookResult
    ) -> Result:
        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
            # Core stamps mutating hooks with
            # WORKPULL_TIMESTAMP (design 029); the
            # exact stamp is pinned in test_times.py.
            hook_env.pop("WORKPULL_TIMESTAMP", None)
            if hook != env.get("STOP_HOOK"):
                return HookResult(1, "", "")
            if hook_env != {"WORKPULL_TICKET": ticket, "WORKPULL_TOKEN": token}:
                return HookResult(1, "", "")
            return hook_result

        return runner.invoke(
            cli,
            ["stop", ticket, "-"],
            env=env,
            obj={"run_hook": _fake_run_hook},
            input=token + "\n",
        )

    return _run


@pytest.mark.parametrize("ticket_id", ["ticket-1", "0"])
def test_stop_happy_path(run_stop: RunStop, ticket_id: str) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 0, "ticket_id": ticket_id}
    # WHEN
    env = dict(os.environ)
    env["STOP_HOOK"] = "fake-hook"
    result = run_stop("ticket-1", "token-1", env, HookResult(0, f"{ticket_id}\n", ""))
    # THEN
    assert result.exception is None
    actual: TicketOutcome = stop_outcome(result)
    assert expected == actual


def test_stop_real_hook(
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
        env["STOP_HOOK"] = hook
        result = runner.invoke(
            cli, ["stop", "ticket-1", "-"], env=env, obj={}, input="token-1\n"
        )
    # THEN
    assert result.exception is None
    actual: TicketOutcome = stop_outcome(result)
    assert expected == actual


def test_stop_missing_hook(run_stop: RunStop) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 2, "ticket_id": None}
    # WHEN
    env = dict(os.environ)
    env.pop("STOP_HOOK", None)
    result = run_stop("ticket-1", "token-1", env, HookResult(0, "ticket-1\n", ""))
    # THEN
    actual: TicketOutcome = stop_outcome(result)
    assert expected == actual


def test_stop_failing_hook(run_stop: RunStop) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 3, "ticket_id": None}
    # WHEN
    env = dict(os.environ)
    env["STOP_HOOK"] = "fake-hook"
    result = run_stop("ticket-1", "token-1", env, HookResult(3, "", ""))
    # THEN
    actual: TicketOutcome = stop_outcome(result)
    assert expected == actual


def test_stop_empty_ticket_id(run_stop: RunStop) -> None:
    # GIVEN
    expected: TicketOutcome = {"exit_code": 2, "ticket_id": None}
    # WHEN
    env = dict(os.environ)
    env["STOP_HOOK"] = "fake-hook"
    result = run_stop("ticket-1", "token-1", env, HookResult(0, "", ""))
    # THEN
    actual: TicketOutcome = stop_outcome(result)
    assert expected == actual


def test_stop_help(runner: CliRunner, normalize_help: NormalizeHelp) -> None:
    # GIVEN
    expected: HelpOutcome = {
        "exit_code": 0,
        "help_text": normalize_help("""Usage: cli stop [OPTIONS] TICKET TOKEN_FILE

            Stop work on a ticket.

            TOKEN_FILE holds the claim TOML claim-ticket wrote, or the raw token
            alone; '-' reads it from stdin. The token never travels in argv.

            Options:
              --help  Show this message and exit.
            """),
    }
    # WHEN
    result = runner.invoke(cli, ["stop", "--help"])
    # THEN
    actual: HelpOutcome = {
        "exit_code": result.exit_code,
        "help_text": normalize_help(result.output),
    }
    assert expected == actual


def test_stop_reads_token_from_stdin(runner: CliRunner) -> None:
    # GIVEN
    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        assert hook == "fake-hook"
        # Core stamps mutating hooks with
        # WORKPULL_TIMESTAMP (design 029); the
        # exact stamp is pinned in test_times.py.
        hook_env.pop("WORKPULL_TIMESTAMP", None)
        assert hook_env == {"WORKPULL_TICKET": "ticket-1", "WORKPULL_TOKEN": "token-1"}
        return HookResult(0, "ticket-1\n", "")

    # WHEN
    env = dict(os.environ)
    env["STOP_HOOK"] = "fake-hook"
    result = runner.invoke(
        cli,
        ["stop", "ticket-1", "-"],
        env=env,
        obj={"run_hook": _fake_run_hook},
        input="token-1\n",
    )
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert result.output == "ticket-1\n"


class TokenFileCase(NamedTuple):
    case_name: str
    token_file_text: str
    expected_exit_code: int
    expected_output: str
    expected_hook_calls: int


def _token_file_case_id(case: TokenFileCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        TokenFileCase(
            case_name="raw_token_file",
            token_file_text="token-1\n",
            expected_exit_code=0,
            expected_output="ticket-1\n",
            expected_hook_calls=1,
        ),
        TokenFileCase(
            case_name="claim_toml_file",
            token_file_text='ticket = "ticket-1"\ntoken = "token-1"\n',
            expected_exit_code=0,
            expected_output="ticket-1\n",
            expected_hook_calls=1,
        ),
        TokenFileCase(
            case_name="empty_token_file",
            token_file_text="  \n",
            expected_exit_code=2,
            expected_output="token file is empty\n",
            expected_hook_calls=0,
        ),
        TokenFileCase(
            case_name="claim_file_for_another_ticket",
            token_file_text='ticket = "ticket-2"\ntoken = "token-1"\n',
            expected_exit_code=2,
            expected_output=("claim file is for ticket 'ticket-2', not 'ticket-1'\n"),
            expected_hook_calls=0,
        ),
        TokenFileCase(
            case_name="malformed_claim_file",
            token_file_text='ticket = "ticket-1"\n',
            expected_exit_code=2,
            expected_output="invalid claim file: expected ticket and token\n",
            expected_hook_calls=0,
        ),
        TokenFileCase(
            case_name="duplicate_key_claim_file",
            token_file_text=(
                'ticket = "ticket-1"\n' 'ticket = "ticket-1"\n' 'token = "token-1"\n'
            ),
            expected_exit_code=2,
            expected_output="invalid claim file: expected ticket and token\n",
            expected_hook_calls=0,
        ),
        TokenFileCase(
            case_name="token_key_without_value_claim_file",
            token_file_text="token =\n",
            expected_exit_code=2,
            expected_output="invalid claim file: expected ticket and token\n",
            expected_hook_calls=0,
        ),
        TokenFileCase(
            case_name="claim_table_file",
            token_file_text=("[claim]\n" 'ticket = "ticket-1"\n' 'token = "token-1"\n'),
            expected_exit_code=2,
            expected_output="invalid claim file: expected ticket and token\n",
            expected_hook_calls=0,
        ),
    ],
    ids=_token_file_case_id,
)
def test_stop_token_file_forms(
    runner: CliRunner, tmp_path: Path, case: TokenFileCase
) -> None:
    # GIVEN
    token_path = tmp_path / "claim.toml"
    token_path.write_text(case.token_file_text, encoding="utf-8")
    called_hooks: list[str] = []

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        called_hooks.append(hook)
        assert hook == "fake-hook"
        # Core stamps mutating hooks with
        # WORKPULL_TIMESTAMP (design 029); the
        # exact stamp is pinned in test_times.py.
        hook_env.pop("WORKPULL_TIMESTAMP", None)
        assert hook_env == {"WORKPULL_TICKET": "ticket-1", "WORKPULL_TOKEN": "token-1"}
        return HookResult(0, "ticket-1\n", "")

    # WHEN
    env = dict(os.environ)
    env["STOP_HOOK"] = "fake-hook"
    result = runner.invoke(
        cli,
        ["stop", "ticket-1", str(token_path)],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    # THEN
    if case.expected_exit_code == 0:
        assert result.exception is None
    assert result.exit_code == case.expected_exit_code
    assert result.output == case.expected_output
    assert len(called_hooks) == case.expected_hook_calls


def test_stop_refuses_non_utf8_token_file(runner: CliRunner, tmp_path: Path) -> None:
    # GIVEN
    token_path = tmp_path / "claim.toml"
    token_path.write_bytes(b"\xff\xfetoken-1\n")
    called_hooks: list[str] = []

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        called_hooks.append(hook)
        return HookResult(0, "ticket-1\n", "")

    # WHEN
    env = dict(os.environ)
    env["STOP_HOOK"] = "fake-hook"
    result = runner.invoke(
        cli,
        ["stop", "ticket-1", str(token_path)],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    # THEN
    assert result.exit_code == 2
    assert result.output == "token file could not be read as UTF-8 text\n"
    assert called_hooks == []


def test_stop_raw_token_that_parses_as_other_toml(runner: CliRunner) -> None:
    # GIVEN a raw token that happens to parse as TOML with
    # neither claim key: it is the token, presented unchanged
    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        assert hook == "fake-hook"
        hook_env.pop("WORKPULL_TIMESTAMP", None)
        assert hook_env == {
            "WORKPULL_TICKET": "ticket-1",
            "WORKPULL_TOKEN": 'foo = "token-1"',
        }
        return HookResult(0, "ticket-1\n", "")

    # WHEN
    env = dict(os.environ)
    env["STOP_HOOK"] = "fake-hook"
    result = runner.invoke(
        cli,
        ["stop", "ticket-1", "-"],
        env=env,
        obj={"run_hook": _fake_run_hook},
        input='foo = "token-1"\n',
    )
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert result.output == "ticket-1\n"
