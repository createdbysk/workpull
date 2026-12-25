"""Tests for the single backend config, workpull-hooks.toml.

An operator configures a backend once and every hook
command resolves from that config, instead of exporting
twenty-two WORKPULL_* env vars by hand (design 040).
"""

import os
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from workpull.cli import HOOK_COMMANDS, HookResult, RunHook, _hook_command, cli

from conftest import IsolatedFilesystem

TRIVIAL_VIEW = """states = ["Backlog", "Done"]

[wip_limits]
Backlog = inf
Done = inf
"""

ALL_COMMANDS = """[hooks]
describe = "describe-hook"
adopt = "adopt-hook"
claim-ticket = "claim-ticket-hook"
prioritize = "prioritize-hook"
discard = "discard-hook"
count = "count-hook"
get-state = "get-state-hook"
get-times = "get-times-hook"
list-intervals = "list-intervals-hook"
list-done = "list-done-hook"
list-state = "list-state-hook"
system-move = "system-move-hook"
set-lane = "set-lane-hook"
finish = "finish-hook"
continue = "continue-hook"
stop = "stop-hook"
get-lane = "get-lane-hook"
get-type = "get-type-hook"
release = "release-hook"
pre-mutation = "pre-mutation-hook"
post-mutation = "post-mutation-hook"
depends-on-behind = "depends-on-behind-hook"
"""


def _env(**hooks: str) -> dict[str, str]:
    env = dict(os.environ)
    for name in list(env):
        if name.endswith("_HOOK"):
            env.pop(name)
    env.pop("WORKPULL_HOOKS_CONFIG", None)
    env.update(hooks)
    return env


def _recording_hook(result: HookResult) -> tuple[RunHook, list[str]]:
    seen: list[str] = []

    def _run(hook: str, env: dict[str, str]) -> HookResult:
        seen.append(hook)
        return result

    return _run, seen


def test_describe_resolves_from_config_file(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN a config file and no env var
    with isolated_filesystem():
        Path("workpull-hooks.toml").write_text('[hooks]\ndescribe = "describe-hook"\n')
        run_hook, seen = _recording_hook(HookResult(0, TRIVIAL_VIEW, ""))
        # WHEN
        result = runner.invoke(
            cli, ["describe"], env=_env(), obj={"run_hook": run_hook}
        )
        # THEN
        assert result.exit_code == 0
        assert seen == ["describe-hook"]
        assert "Backlog" in result.output


def test_env_var_wins_over_config_file(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the same hook in env and in the file
    with isolated_filesystem():
        Path("workpull-hooks.toml").write_text('[hooks]\ndescribe = "file-hook"\n')
        run_hook, seen = _recording_hook(HookResult(0, TRIVIAL_VIEW, ""))
        # WHEN
        result = runner.invoke(
            cli,
            ["describe"],
            env=_env(DESCRIBE_HOOK="env-hook"),
            obj={"run_hook": run_hook},
        )
        # THEN
        assert result.exit_code == 0
        assert seen == ["env-hook"]


def test_missing_config_file_means_env_only(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN no config file and no env var
    with isolated_filesystem():
        run_hook, seen = _recording_hook(HookResult(0, TRIVIAL_VIEW, ""))
        # WHEN
        result = runner.invoke(
            cli, ["describe"], env=_env(), obj={"run_hook": run_hook}
        )
        # THEN
        assert result.exit_code == 2
        assert result.output == "DESCRIBE_HOOK is not set\n"
        assert seen == []


def test_malformed_toml_refuses_before_any_hook_runs(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN a config file that is not valid TOML
    with isolated_filesystem():
        Path("workpull-hooks.toml").write_text("[hooks\ndescribe = 1\n")
        run_hook, seen = _recording_hook(HookResult(0, TRIVIAL_VIEW, ""))
        # WHEN
        result = runner.invoke(
            cli, ["describe"], env=_env(), obj={"run_hook": run_hook}
        )
        # THEN
        assert result.exit_code == 2
        assert "invalid hooks config" in result.output
        assert "workpull-hooks.toml" in result.output
        assert seen == []


@pytest.mark.parametrize(
    "body, named",
    [
        ('[hooks]\nbogus = "x"\n', "bogus"),
        ("[hooks]\ndescribe = 1\n", "describe"),
        ('[hooks]\ndescribe = ""\n', "describe"),
        ('[hooks]\ndescribe = "   "\n', "describe"),
        ('[other]\ndescribe = "x"\n', "other"),
    ],
)
def test_malformed_config_names_the_command(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    body: str,
    named: str,
) -> None:
    # GIVEN a config file with a bad entry
    with isolated_filesystem():
        Path("workpull-hooks.toml").write_text(body)
        run_hook, seen = _recording_hook(HookResult(0, TRIVIAL_VIEW, ""))
        # WHEN
        result = runner.invoke(
            cli, ["describe"], env=_env(), obj={"run_hook": run_hook}
        )
        # THEN
        assert result.exit_code == 2
        assert "invalid hooks config" in result.output
        assert named in result.output
        assert seen == []


def test_malformed_config_refuses_even_when_env_var_set(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN a malformed config file and the hook in env
    with isolated_filesystem():
        Path("workpull-hooks.toml").write_text("[hooks]\ndescribe = 1\n")
        run_hook, seen = _recording_hook(HookResult(0, TRIVIAL_VIEW, ""))
        # WHEN
        result = runner.invoke(
            cli,
            ["describe"],
            env=_env(DESCRIBE_HOOK="env-hook"),
            obj={"run_hook": run_hook},
        )
        # THEN
        assert result.exit_code == 2
        assert "invalid hooks config" in result.output
        assert "describe" in result.output
        assert seen == []


def test_config_override_path_is_honored(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the config at a path named by the override
    with isolated_filesystem():
        Path("elsewhere.toml").write_text('[hooks]\ndescribe = "override-hook"\n')
        run_hook, seen = _recording_hook(HookResult(0, TRIVIAL_VIEW, ""))
        # WHEN
        result = runner.invoke(
            cli,
            ["describe"],
            env=_env(WORKPULL_HOOKS_CONFIG="elsewhere.toml"),
            obj={"run_hook": run_hook},
        )
        # THEN
        assert result.exit_code == 0
        assert seen == ["override-hook"]


def test_missing_override_path_refuses(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN an override naming a file that does not exist
    with isolated_filesystem():
        run_hook, seen = _recording_hook(HookResult(0, TRIVIAL_VIEW, ""))
        # WHEN
        result = runner.invoke(
            cli,
            ["describe"],
            env=_env(WORKPULL_HOOKS_CONFIG="gone.toml"),
            obj={"run_hook": run_hook},
        )
        # THEN
        assert result.exit_code == 2
        assert "invalid hooks config" in result.output
        assert "gone.toml" in result.output
        assert seen == []


def test_empty_hooks_table_means_env_only(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN a config file with an empty [hooks] table
    with isolated_filesystem():
        Path("workpull-hooks.toml").write_text("[hooks]\n")
        run_hook, seen = _recording_hook(HookResult(0, TRIVIAL_VIEW, ""))
        # WHEN
        result = runner.invoke(
            cli, ["describe"], env=_env(), obj={"run_hook": run_hook}
        )
        # THEN
        assert result.exit_code == 2
        assert result.output == "DESCRIBE_HOOK is not set\n"
        assert seen == []


@pytest.mark.parametrize("command", sorted(HOOK_COMMANDS))
def test_every_command_resolves_from_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str
) -> None:
    # GIVEN a config file naming all twenty-two commands
    monkeypatch.chdir(tmp_path)
    (tmp_path / "workpull-hooks.toml").write_text(ALL_COMMANDS)
    for env_var in HOOK_COMMANDS.values():
        monkeypatch.delenv(env_var, raising=False)
    monkeypatch.delenv("WORKPULL_HOOKS_CONFIG", raising=False)
    # WHEN the hook for the command is resolved
    # THEN it is the config entry
    assert _hook_command(command) == f"{command}-hook"


@pytest.mark.parametrize("command", sorted(HOOK_COMMANDS))
def test_env_wins_for_every_command(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str
) -> None:
    # GIVEN the same hook in env and in the file
    monkeypatch.chdir(tmp_path)
    (tmp_path / "workpull-hooks.toml").write_text(ALL_COMMANDS)
    env_var = HOOK_COMMANDS[command]
    monkeypatch.setenv(env_var, "env-hook")
    monkeypatch.delenv("WORKPULL_HOOKS_CONFIG", raising=False)
    # WHEN the hook for the command is resolved
    # THEN the env var wins
    assert _hook_command(command) == "env-hook"


def test_hook_command_names_cover_twenty_two_commands() -> None:
    # The mapping is the whole surface: one entry per
    # hook env var, no more, no fewer.
    assert len(HOOK_COMMANDS) == 22
    assert set(HOOK_COMMANDS.values()) == {
        f"{name}_HOOK"
        for name in (
            "DESCRIBE",
            "ADOPT",
            "CLAIM_TICKET",
            "PRIORITIZE",
            "DISCARD",
            "COUNT",
            "GET_STATE",
            "GET_TIMES",
            "LIST_INTERVALS",
            "LIST_DONE",
            "LIST_STATE",
            "SYSTEM_MOVE",
            "SET_LANE",
            "FINISH",
            "CONTINUE",
            "STOP",
            "GET_LANE",
            "GET_TYPE",
            "RELEASE",
            "PRE_MUTATION",
            "POST_MUTATION",
            "DEPENDS_ON_BEHIND",
        )
    }


def test_count_resolves_from_config_file(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN describe and count both in the config file
    with isolated_filesystem():
        Path("workpull-hooks.toml").write_text(
            '[hooks]\ndescribe = "describe-hook"\ncount = "count-hook"\n'
        )

        def _run(hook: str, env: dict[str, str]) -> HookResult:
            if hook == "describe-hook":
                return HookResult(0, TRIVIAL_VIEW, "")
            return HookResult(0, "count = 0\n", "")

        # WHEN
        result = runner.invoke(
            cli, ["count", "Backlog"], env=_env(), obj={"run_hook": _run}
        )
        # THEN
        assert result.exit_code == 0
        assert result.output == "count = 0\n"


def test_hooks_table_must_be_a_table(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN a config file whose hooks value is not a table
    with isolated_filesystem():
        Path("workpull-hooks.toml").write_text('hooks = "describe-hook"\n')
        run_hook, seen = _recording_hook(HookResult(0, TRIVIAL_VIEW, ""))
        # WHEN
        result = runner.invoke(
            cli, ["describe"], env=_env(), obj={"run_hook": run_hook}
        )
        # THEN
        assert result.exit_code == 2
        assert "invalid hooks config" in result.output
        assert "[hooks] must be a table" in result.output
        assert seen == []


def test_unreadable_config_file_refuses(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN an override naming a directory, not a file
    with isolated_filesystem():
        Path("adir").mkdir()
        run_hook, seen = _recording_hook(HookResult(0, TRIVIAL_VIEW, ""))
        # WHEN
        result = runner.invoke(
            cli,
            ["describe"],
            env=_env(WORKPULL_HOOKS_CONFIG="adir"),
            obj={"run_hook": run_hook},
        )
        # THEN
        assert result.exit_code == 2
        assert "invalid hooks config" in result.output
        assert "adir" in result.output
        assert seen == []


def test_pull_candidates_without_list_done_hook_refuses(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # GIVEN no list-done hook in env or config
    import click

    from workpull.cli import _fetch_pull_candidates

    monkeypatch.chdir(tmp_path)
    for env_var in HOOK_COMMANDS.values():
        monkeypatch.delenv(env_var, raising=False)
    monkeypatch.delenv("WORKPULL_HOOKS_CONFIG", raising=False)
    # WHEN the pull walk asks for candidates
    # THEN it refuses instead of calling a missing hook
    with pytest.raises(click.exceptions.Exit) as excinfo:
        _fetch_pull_candidates("Backlog", lambda hook, env: HookResult(0, "", ""))
    assert excinfo.value.exit_code == 2
