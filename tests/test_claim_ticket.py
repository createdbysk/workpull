"""Tests for workpull claim-ticket, through Click's runner."""

import errno
import os
from pathlib import Path
from typing import NamedTuple, TextIO, TypedDict, cast

import contextlib

import pytest
from click.testing import CliRunner, Result
from collections.abc import Callable

from workpull.cli import HookResult, cli


class ClaimRun(NamedTuple):
    result: Result
    claim_path: Path


RunClaimTicket = Callable[[str, dict[str, str], HookResult], ClaimRun]
IsolatedFilesystem = Callable[[], contextlib.AbstractContextManager[str]]
HookCommand = Callable[[str], str]
NormalizeHelp = Callable[[str], str]


class ClaimOutcome(TypedDict, total=False):
    exit_code: int
    output: str
    claim_file: str | None


class HelpOutcome(TypedDict, total=False):
    exit_code: int
    help_text: str


class ClaimInvalidCase(NamedTuple):
    case_name: str
    hook_stdout: str
    expected_output: str


def write_mock_hook(ticket_id: str, token: str, hook_command: HookCommand) -> str:
    hook = Path("mock_claim_ticket.py")
    hook.write_text(
        "import os, sys\n"
        "if os.environ.get('WORKPULL_STATE') != 'Develop':\n"
        "    sys.exit(1)\n"
        "if {key for key in os.environ if key.startswith('WORKPULL_')} != {'WORKPULL_STATE', 'WORKPULL_TIMESTAMP'}:\n"
        "    sys.exit(1)\n"
        f'sys.stdout.write(\'ticket = "{ticket_id}"\\ntoken = "{token}"\\n\')\n'
    )
    return hook_command("mock_claim_ticket.py")


def claim_ticket_outcome(run: ClaimRun) -> ClaimOutcome:
    outcome: ClaimOutcome = {
        "exit_code": run.result.exit_code,
        "output": run.result.output,
    }
    outcome["claim_file"] = (
        run.claim_path.read_text(encoding="utf-8") if run.claim_path.exists() else None
    )
    return outcome


@pytest.fixture
def run_claim_ticket(runner: CliRunner, tmp_path: Path) -> RunClaimTicket:
    def _run(state: str, env: dict[str, str], hook_result: HookResult) -> ClaimRun:
        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
            # Core stamps mutating hooks with
            # WORKPULL_TIMESTAMP (design 029); the
            # exact stamp is pinned in test_times.py.
            hook_env.pop("WORKPULL_TIMESTAMP", None)
            if hook != env.get("CLAIM_TICKET_HOOK"):
                return HookResult(1, "", "")
            if hook_env != {"WORKPULL_STATE": state}:
                return HookResult(1, "", "")
            return hook_result

        claim_path = tmp_path / "claim.toml"
        result = runner.invoke(
            cli,
            ["claim-ticket", state, str(claim_path)],
            env=env,
            obj={"run_hook": _fake_run_hook},
        )
        return ClaimRun(result=result, claim_path=claim_path)

    return _run


@pytest.mark.parametrize("ticket_id", ["ticket-1", "0"])
def test_claim_ticket_happy_path(
    run_claim_ticket: RunClaimTicket, ticket_id: str
) -> None:
    # GIVEN
    expected: ClaimOutcome = {
        "exit_code": 0,
        "output": f"{ticket_id}\n",
        "claim_file": f'ticket = "{ticket_id}"\ntoken = "token-1"\n',
    }
    # WHEN
    env = dict(os.environ)
    env["CLAIM_TICKET_HOOK"] = "fake-hook"
    run = run_claim_ticket(
        "Develop",
        env,
        HookResult(0, f'ticket = "{ticket_id}"\ntoken = "token-1"\n', ""),
    )
    # THEN
    assert run.result.exception is None
    actual: ClaimOutcome = claim_ticket_outcome(run)
    assert expected == actual


def test_claim_ticket_reversed_output_strips_surrounding_whitespace(
    run_claim_ticket: RunClaimTicket,
) -> None:
    # GIVEN
    expected: ClaimOutcome = {
        "exit_code": 0,
        "output": "ticket-1\n",
        "claim_file": '# claimed\ntoken = "token-1"\nticket = "ticket-1"\n',
    }
    # WHEN
    env = dict(os.environ)
    env["CLAIM_TICKET_HOOK"] = "fake-hook"
    run = run_claim_ticket(
        "Develop",
        env,
        HookResult(
            0,
            '\n# claimed\ntoken = "token-1"\nticket = "ticket-1"\n\n',
            "",
        ),
    )
    # THEN
    assert run.result.exception is None
    actual: ClaimOutcome = claim_ticket_outcome(run)
    assert expected == actual


def test_claim_ticket_real_hook(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    expected: ClaimOutcome = {
        "exit_code": 0,
        "output": "ticket-1\n",
        "claim_file": 'ticket = "ticket-1"\ntoken = "token-1"\n',
    }
    # WHEN
    with isolated_filesystem():
        hook = write_mock_hook("ticket-1", "token-1", hook_command)
        env = dict(os.environ)
        env["CLAIM_TICKET_HOOK"] = hook
        result = runner.invoke(
            cli, ["claim-ticket", "Develop", "claim.toml"], env=env, obj={}
        )
        run = ClaimRun(result=result, claim_path=Path("claim.toml"))
        actual: ClaimOutcome = claim_ticket_outcome(run)
    # THEN
    assert result.exception is None
    assert expected == actual


def test_claim_ticket_missing_hook(run_claim_ticket: RunClaimTicket) -> None:
    # GIVEN
    expected: ClaimOutcome = {
        "exit_code": 2,
        "output": "CLAIM_TICKET_HOOK is not set\n",
        "claim_file": None,
    }
    # WHEN
    env = dict(os.environ)
    env.pop("CLAIM_TICKET_HOOK", None)
    run = run_claim_ticket(
        "Develop", env, HookResult(0, 'ticket = "ticket-1"\ntoken = "token-1"\n', "")
    )
    # THEN
    actual: ClaimOutcome = claim_ticket_outcome(run)
    assert expected == actual


def test_claim_ticket_failing_hook(run_claim_ticket: RunClaimTicket) -> None:
    # GIVEN
    expected: ClaimOutcome = {
        "exit_code": 3,
        "output": "CLAIM_TICKET_HOOK failed with exit code 3: hook wrote nothing to stderr\n",
        "claim_file": None,
    }
    # WHEN
    env = dict(os.environ)
    env["CLAIM_TICKET_HOOK"] = "fake-hook"
    run = run_claim_ticket("Develop", env, HookResult(3, "", ""))
    # THEN
    actual: ClaimOutcome = claim_ticket_outcome(run)
    assert expected == actual


def _invalid_case_id(case: ClaimInvalidCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        ClaimInvalidCase(
            case_name="empty_ticket",
            hook_stdout='ticket = ""\ntoken = "token-1"\n',
            expected_output=(
                "invalid claim-ticket output: expected ticket and token\n"
            ),
        ),
        ClaimInvalidCase(
            case_name="empty_token",
            hook_stdout='ticket = "ticket-1"\ntoken = ""\n',
            expected_output=(
                "invalid claim-ticket output: expected ticket and token\n"
            ),
        ),
        ClaimInvalidCase(
            case_name="invalid_toml",
            hook_stdout="ticket = \n",
            expected_output=(
                "claim-ticket hook output is not valid TOML: "
                "Invalid value (at line 1, column 10)\n"
            ),
        ),
        ClaimInvalidCase(
            case_name="missing_token",
            hook_stdout='ticket = "ticket-1"\n',
            expected_output=(
                "invalid claim-ticket output: expected ticket and token\n"
            ),
        ),
        ClaimInvalidCase(
            case_name="extra_field",
            hook_stdout='ticket = "ticket-1"\ntoken = "token-1"\nextra = 1\n',
            expected_output=(
                "invalid claim-ticket output: expected ticket and token; "
                "unknown key: 'extra'\n"
            ),
        ),
        ClaimInvalidCase(
            case_name="non_string_ticket",
            hook_stdout='ticket = 1\ntoken = "token-1"\n',
            expected_output=(
                "invalid claim-ticket output: expected ticket and token\n"
            ),
        ),
        ClaimInvalidCase(
            case_name="non_string_token",
            hook_stdout='ticket = "ticket-1"\ntoken = 1\n',
            expected_output=(
                "invalid claim-ticket output: expected ticket and token\n"
            ),
        ),
    ],
    ids=_invalid_case_id,
)
def test_claim_ticket_invalid_output(
    run_claim_ticket: RunClaimTicket, case: ClaimInvalidCase
) -> None:
    # GIVEN
    expected: ClaimOutcome = {
        "exit_code": 2,
        "output": case.expected_output,
        "claim_file": None,
    }
    # WHEN
    env = dict(os.environ)
    env["CLAIM_TICKET_HOOK"] = "fake-hook"
    run = run_claim_ticket("Develop", env, HookResult(0, case.hook_stdout, ""))
    # THEN
    actual: ClaimOutcome = claim_ticket_outcome(run)
    assert expected == actual


def test_claim_ticket_extra_field_is_named(
    run_claim_ticket: RunClaimTicket,
) -> None:
    # GIVEN
    expected: ClaimOutcome = {
        "exit_code": 2,
        "output": (
            "invalid claim-ticket output: expected ticket and token; "
            "unknown key: 'extra'\n"
        ),
        "claim_file": None,
    }
    # WHEN
    env = dict(os.environ)
    env["CLAIM_TICKET_HOOK"] = "fake-hook"
    result = run_claim_ticket(
        "Develop",
        env,
        HookResult(0, 'ticket = "ticket-1"\ntoken = "token-1"\nextra = 1\n', ""),
    )
    # THEN
    actual: ClaimOutcome = claim_ticket_outcome(result)
    assert expected == actual


def test_claim_ticket_help(runner: CliRunner, normalize_help: NormalizeHelp) -> None:
    # GIVEN
    expected: HelpOutcome = {
        "exit_code": 0,
        "help_text": normalize_help(
            """Usage: cli claim-ticket [OPTIONS] STATE CLAIM_FILE

            Claim a single ticket in a state.

            The claim TOML, ticket and token, is written to CLAIM_FILE, a new file
            created mode 600; only the ticket id is printed. CLAIM_FILE must not exist
            yet and must not be '-': the token never goes to stdout.

            Options:
              --help  Show this message and exit.
            """
        ),
    }
    # WHEN
    result = runner.invoke(cli, ["claim-ticket", "--help"])
    # THEN
    actual: HelpOutcome = {
        "exit_code": result.exit_code,
        "help_text": normalize_help(result.output),
    }
    assert expected == actual


def test_claim_ticket_writes_token_to_claim_file_not_stdout(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN
    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        assert hook == "fake-hook"
        # Core stamps mutating hooks with
        # WORKPULL_TIMESTAMP (design 029); the
        # exact stamp is pinned in test_times.py.
        hook_env.pop("WORKPULL_TIMESTAMP", None)
        assert hook_env == {"WORKPULL_STATE": "Develop"}
        claim_path = Path("claim.toml")
        assert claim_path.exists()
        if os.name == "posix":
            assert claim_path.stat().st_mode & 0o777 == 0o600
        return HookResult(0, 'ticket = "ticket-1"\ntoken = "token-1"\n', "")

    # WHEN
    with isolated_filesystem():
        env = dict(os.environ)
        env["CLAIM_TICKET_HOOK"] = "fake-hook"
        previous_umask = os.umask(0) if os.name == "posix" else None
        try:
            result = runner.invoke(
                cli,
                ["claim-ticket", "Develop", "claim.toml"],
                env=env,
                obj={"run_hook": _fake_run_hook},
            )
        finally:
            if previous_umask is not None:
                os.umask(previous_umask)
        claim_path = Path("claim.toml")
        claim_text = claim_path.read_text(encoding="utf-8")
        claim_mode = claim_path.stat().st_mode & 0o777
    # THEN
    assert result.exception is None
    assert result.exit_code == 0
    assert result.output == "ticket-1\n"
    assert claim_text == 'ticket = "ticket-1"\ntoken = "token-1"\n'
    if os.name == "posix":
        assert claim_mode == 0o600


def test_claim_ticket_refuses_existing_claim_file(
    runner: CliRunner, tmp_path: Path
) -> None:
    # GIVEN a claim file that already holds a claim
    claim_path = tmp_path / "claim.toml"
    claim_path.write_text('ticket = "ticket-9"\ntoken = "token-9"\n', encoding="utf-8")
    called_hooks: list[str] = []

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        called_hooks.append(hook)
        return HookResult(0, 'ticket = "ticket-1"\ntoken = "token-1"\n', "")

    # WHEN
    env = dict(os.environ)
    env["CLAIM_TICKET_HOOK"] = "fake-hook"
    result = runner.invoke(
        cli,
        ["claim-ticket", "Develop", str(claim_path)],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    # THEN no claim is made and the existing claim is intact
    assert result.exit_code == 2
    assert result.output == (
        "Usage: cli claim-ticket [OPTIONS] STATE CLAIM_FILE\n"
        "Try 'cli claim-ticket --help' for help.\n"
        "\n"
        "Error: Invalid value for 'CLAIM_FILE': "
        f"claim file {str(claim_path)!r} already exists\n"
    )
    assert called_hooks == []
    assert claim_path.read_text(encoding="utf-8") == (
        'ticket = "ticket-9"\ntoken = "token-9"\n'
    )


def test_claim_ticket_refuses_stdout_claim_file(runner: CliRunner) -> None:
    # GIVEN
    called_hooks: list[str] = []

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        called_hooks.append(hook)
        return HookResult(0, 'ticket = "ticket-1"\ntoken = "token-1"\n', "")

    # WHEN
    env = dict(os.environ)
    env["CLAIM_TICKET_HOOK"] = "fake-hook"
    result = runner.invoke(
        cli,
        ["claim-ticket", "Develop", "-"],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    # THEN
    assert result.exit_code == 2
    assert result.output == (
        "Usage: cli claim-ticket [OPTIONS] STATE CLAIM_FILE\n"
        "Try 'cli claim-ticket --help' for help.\n"
        "\n"
        "Error: Invalid value for 'CLAIM_FILE': "
        "claim file must be a file path, not '-' (stdout)\n"
    )
    assert called_hooks == []


def test_claim_ticket_refuses_uncreatable_claim_file(
    runner: CliRunner, tmp_path: Path
) -> None:
    # GIVEN a claim path whose parent does not exist
    claim_path = tmp_path / "missing" / "claim.toml"
    called_hooks: list[str] = []

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        called_hooks.append(hook)
        return HookResult(0, 'ticket = "ticket-1"\ntoken = "token-1"\n', "")

    # WHEN
    env = dict(os.environ)
    env["CLAIM_TICKET_HOOK"] = "fake-hook"
    result = runner.invoke(
        cli,
        ["claim-ticket", "Develop", str(claim_path)],
        env=env,
        obj={"run_hook": _fake_run_hook},
    )
    # THEN
    assert result.exit_code == 2
    assert result.output == (
        "Usage: cli claim-ticket [OPTIONS] STATE CLAIM_FILE\n"
        "Try 'cli claim-ticket --help' for help.\n"
        "\n"
        "Error: Invalid value for 'CLAIM_FILE': "
        f"cannot create claim file {str(claim_path)!r}: "
        f"{os.strerror(errno.ENOENT)}\n"
    )
    assert called_hooks == []
    assert not claim_path.exists()


def test_claim_ticket_write_failure_names_ticket_not_token(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # GIVEN a claim file whose stream fails on write, after
    # the backend has claimed the ticket
    from workpull.cli import ClaimFile, claim_ticket

    class FailingStream:
        def write(self, text: str) -> int:
            raise OSError("disk full")

        def flush(self) -> None:
            raise AssertionError("flush after a failed write")

        def close(self) -> None:
            return None

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        assert hook == "fake-hook"
        assert hook_env == {
            "WORKPULL_STATE": "Develop",
            "WORKPULL_TIMESTAMP": "2026-12-09T18:00:00.000000Z",
        }
        return HookResult(0, 'ticket = "ticket-1"\ntoken = "token-1"\n', "")

    claim_path = tmp_path / "claim.toml"
    claim_path.write_text("", encoding="utf-8")
    # WHEN
    import click

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("CLAIM_TICKET_HOOK", "fake-hook")
        with pytest.raises(click.exceptions.Exit) as raised:
            claim_ticket(
                "Develop",
                ClaimFile(path=claim_path, stream=cast(TextIO, FailingStream())),
                _fake_run_hook,
                lambda: "2026-12-09T18:00:00.000000Z",
            )
    # THEN the ticket is named, the token is not printed
    captured = capsys.readouterr()
    assert raised.value.exit_code == 2
    assert captured.out == ""
    assert captured.err == (
        "claim succeeded for ticket 'ticket-1' but writing "
        "the claim file failed: disk full\n"
    )


def test_claim_ticket_close_failure_names_ticket_not_token(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # GIVEN a claim file whose stream fails on close, after
    # the backend has claimed the ticket and the claim was
    # written and flushed
    from workpull.cli import ClaimFile, claim_ticket

    class CloseFailingStream:
        def write(self, text: str) -> int:
            return len(text)

        def flush(self) -> None:
            return None

        def close(self) -> None:
            raise OSError("close failed")

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        assert hook == "fake-hook"
        assert hook_env == {
            "WORKPULL_STATE": "Develop",
            "WORKPULL_TIMESTAMP": "2026-12-09T18:00:00.000000Z",
        }
        return HookResult(0, 'ticket = "ticket-1"\ntoken = "token-1"\n', "")

    claim_path = tmp_path / "claim.toml"
    claim_path.write_text("", encoding="utf-8")
    # WHEN
    import click

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("CLAIM_TICKET_HOOK", "fake-hook")
        with pytest.raises(click.exceptions.Exit) as raised:
            claim_ticket(
                "Develop",
                ClaimFile(path=claim_path, stream=cast(TextIO, CloseFailingStream())),
                _fake_run_hook,
                lambda: "2026-12-09T18:00:00.000000Z",
            )
    # THEN the ticket is named, the token is not printed, and
    # the claim file is left for the caller to inspect
    captured = capsys.readouterr()
    assert raised.value.exit_code == 2
    assert captured.out == ""
    assert captured.err == (
        "claim succeeded for ticket 'ticket-1' but writing "
        "the claim file failed: close failed\n"
    )
    assert claim_path.exists()


def test_claim_ticket_cleanup_close_failure_does_not_mask_refusal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # GIVEN a missing hook and a claim stream whose close
    # also fails during cleanup
    from workpull.cli import ClaimFile, claim_ticket

    class CloseFailingStream:
        def close(self) -> None:
            raise OSError("close failed")

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        raise AssertionError("hook must not run without CLAIM_TICKET_HOOK")

    claim_path = tmp_path / "claim.toml"
    claim_path.write_text("", encoding="utf-8")
    # WHEN
    import click

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.delenv("CLAIM_TICKET_HOOK", raising=False)
        with pytest.raises(click.exceptions.Exit) as raised:
            claim_ticket(
                "Develop",
                ClaimFile(path=claim_path, stream=cast(TextIO, CloseFailingStream())),
                _fake_run_hook,
                lambda: "2026-12-09T18:00:00.000000Z",
            )
    # THEN the original refusal stands and the file is removed
    captured = capsys.readouterr()
    assert raised.value.exit_code == 2
    assert captured.out == ""
    assert captured.err == "CLAIM_TICKET_HOOK is not set\n"
    assert not claim_path.exists()
