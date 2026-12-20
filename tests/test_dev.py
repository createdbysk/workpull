"""Tests for the developer tasks, scripts/dev.py.

The dev tasks run as a subprocess in CI, so these tests
drive them in process with the subprocess boundary
faked: every command line a task would run is asserted
exactly, and no real venv, pip, or linter runs here.
The lint and release-notes tasks also have subprocess
tests of their own (test_lint.py, test_release_notes.py).
"""

import argparse
import sys
import venv as venv_module
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import dev

RunRecorder = Callable[..., int]


class RecordedRun(NamedTuple):
    command: list[str]
    cwd: Path


@pytest.fixture
def recorded_runs(monkeypatch: pytest.MonkeyPatch) -> list[RecordedRun]:
    """Fake dev.run, recording each command, answering 0."""
    calls: list[RecordedRun] = []

    def _run(command: list[str], **kwargs: object) -> int:
        assert kwargs == {}
        calls.append(RecordedRun(command=command, cwd=dev.ROOT))
        return 0

    monkeypatch.setattr(dev, "run", _run)
    return calls


def test_venv_python_posix_layout(monkeypatch: pytest.MonkeyPatch) -> None:
    # GIVEN
    monkeypatch.setattr(sys, "platform", "linux")
    expected = dev.ROOT / ".venv" / "bin" / "python"
    # WHEN
    actual = dev.venv_python()
    # THEN
    assert expected == actual


def test_venv_python_windows_layout(monkeypatch: pytest.MonkeyPatch) -> None:
    # GIVEN
    monkeypatch.setattr(sys, "platform", "win32")
    expected = dev.ROOT / ".venv" / "Scripts" / "python.exe"
    # WHEN
    actual = dev.venv_python()
    # THEN
    assert expected == actual


def test_run_executes_in_repo_root(monkeypatch: pytest.MonkeyPatch) -> None:
    # GIVEN
    seen: list[tuple[list[str], Path]] = []

    class Completed(NamedTuple):
        returncode: int

    def _subprocess_run(command: list[str], cwd: Path) -> Completed:
        seen.append((command, cwd))
        return Completed(returncode=7)

    monkeypatch.setattr(dev.subprocess, "run", _subprocess_run)
    # WHEN
    actual = dev.run(["tool", "arg"])
    # THEN
    assert actual == 7
    assert seen == [(["tool", "arg"], dev.ROOT)]


class SetupCase(NamedTuple):
    case_name: str
    venv_exists: bool
    platform: str
    run_codes: list[int]
    expected_code: int
    expected_commands: int
    expected_message: str


def _setup_case_id(case: SetupCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        SetupCase(
            case_name="fresh_venv_posix",
            venv_exists=False,
            platform="linux",
            run_codes=[0, 0],
            expected_code=0,
            expected_commands=2,
            expected_message="Venv ready. Activate it with: source .venv/bin/activate\n",
        ),
        SetupCase(
            case_name="existing_venv_windows",
            venv_exists=True,
            platform="win32",
            run_codes=[0, 0],
            expected_code=0,
            expected_commands=2,
            expected_message=(
                "Venv ready. Activate it with: .venv\\Scripts\\activate\n"
            ),
        ),
        SetupCase(
            case_name="pip_upgrade_fails",
            venv_exists=True,
            platform="linux",
            run_codes=[3],
            expected_code=3,
            expected_commands=1,
            expected_message="",
        ),
        SetupCase(
            case_name="install_fails",
            venv_exists=True,
            platform="linux",
            run_codes=[0, 4],
            expected_code=4,
            expected_commands=2,
            expected_message="",
        ),
    ],
    ids=_setup_case_id,
)
def test_setup(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    case: SetupCase,
) -> None:
    # GIVEN
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "platform", case.platform)
    if case.venv_exists:
        (tmp_path / ".venv").mkdir()
    created: list[tuple[Path, bool]] = []

    def _create(path: Path, with_pip: bool) -> None:
        created.append((path, with_pip))

    monkeypatch.setattr(venv_module, "create", _create)
    commands: list[list[str]] = []
    codes = iter(case.run_codes)

    def _run(command: list[str]) -> int:
        commands.append(command)
        return next(codes)

    monkeypatch.setattr(dev, "run", _run)
    python = str(dev.venv_python())
    # WHEN
    actual = dev.cmd_setup(argparse.Namespace())
    # THEN
    assert actual == case.expected_code
    assert created == ([] if case.venv_exists else [(tmp_path / ".venv", True)])
    assert (
        commands
        == [
            [python, "-m", "pip", "install", "-q", "--upgrade", "pip"],
            [python, "-m", "pip", "install", "-q", "-e", ".[dev]"],
        ][: case.expected_commands]
    )
    assert capsys.readouterr().out == case.expected_message


def test_in_venv_by_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    # GIVEN
    monkeypatch.setattr(sys, "prefix", "/venv")
    monkeypatch.setattr(sys, "base_prefix", "/usr")
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    # WHEN / THEN
    assert dev.in_venv() is True


def test_in_venv_by_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    # GIVEN
    monkeypatch.setattr(sys, "prefix", "/usr")
    monkeypatch.setattr(sys, "base_prefix", "/usr")
    monkeypatch.setenv("VIRTUAL_ENV", "/venv")
    # WHEN / THEN
    assert dev.in_venv() is True


def test_not_in_venv(monkeypatch: pytest.MonkeyPatch) -> None:
    # GIVEN
    monkeypatch.setattr(sys, "prefix", "/usr")
    monkeypatch.setattr(sys, "base_prefix", "/usr")
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    # WHEN / THEN
    assert dev.in_venv() is False


def test_install_refuses_outside_venv(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    recorded_runs: list[RecordedRun],
) -> None:
    # GIVEN
    monkeypatch.setattr(dev, "in_venv", lambda: False)
    expected_err = (
        "error: activate a venv first: source .venv/bin/activate "
        "(or .venv\\Scripts\\activate on Windows)\n"
        "or run: python scripts/dev.py setup\n"
    )
    # WHEN
    actual = dev.cmd_install(argparse.Namespace())
    # THEN
    assert actual == 1
    assert recorded_runs == []
    assert capsys.readouterr().err == expected_err


def test_install_inside_venv(
    monkeypatch: pytest.MonkeyPatch, recorded_runs: list[RecordedRun]
) -> None:
    # GIVEN
    monkeypatch.setattr(dev, "in_venv", lambda: True)
    # WHEN
    actual = dev.cmd_install(argparse.Namespace())
    # THEN
    assert actual == 0
    assert [call.command for call in recorded_runs] == [
        [sys.executable, "-m", "pip", "install", "-e", ".[dev]"]
    ]


class PythonChoiceCase(NamedTuple):
    case_name: str
    venv_exists: bool


def _python_choice_id(case: PythonChoiceCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        PythonChoiceCase(case_name="venv_python", venv_exists=True),
        PythonChoiceCase(case_name="system_python", venv_exists=False),
    ],
    ids=_python_choice_id,
)
def test_test_command(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    recorded_runs: list[RecordedRun],
    case: PythonChoiceCase,
) -> None:
    # GIVEN
    venv_python = tmp_path / "python"
    if case.venv_exists:
        venv_python.touch()
    monkeypatch.setattr(dev, "venv_python", lambda: venv_python)
    expected_python = str(venv_python) if case.venv_exists else sys.executable
    # WHEN
    actual = dev.cmd_test(argparse.Namespace())
    # THEN
    assert actual == 0
    assert [call.command for call in recorded_runs] == [
        [expected_python, "-m", "pytest", "tests", "-q"]
    ]


@pytest.mark.parametrize(
    "case",
    [
        PythonChoiceCase(case_name="venv_python", venv_exists=True),
        PythonChoiceCase(case_name="system_python", venv_exists=False),
    ],
    ids=_python_choice_id,
)
def test_coverage_command_gates_core_adapter_and_dev_tasks(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    recorded_runs: list[RecordedRun],
    case: PythonChoiceCase,
) -> None:
    # GIVEN
    venv_python = tmp_path / "python"
    if case.venv_exists:
        venv_python.touch()
    monkeypatch.setattr(dev, "venv_python", lambda: venv_python)
    expected_python = str(venv_python) if case.venv_exists else sys.executable
    # WHEN
    actual = dev.cmd_coverage(argparse.Namespace())
    # THEN
    assert actual == 0
    assert [call.command for call in recorded_runs] == [
        [
            expected_python,
            "-m",
            "pytest",
            "tests",
            "-q",
            "--cov=workpull",
            "--cov=plugins",
            "--cov=scripts",
            "--cov-report=term-missing",
            "--cov-fail-under=100",
        ]
    ]


class ToolLookupCase(NamedTuple):
    case_name: str
    on_path: str | None
    in_venv: bool
    expected_code: int


def _tool_lookup_id(case: ToolLookupCase) -> str:
    return case.case_name


TOOL_LOOKUP_CASES = [
    ToolLookupCase(
        case_name="tool_on_path",
        on_path="/usr/bin/tool",
        in_venv=False,
        expected_code=0,
    ),
    ToolLookupCase(
        case_name="tool_in_venv", on_path=None, in_venv=True, expected_code=0
    ),
    ToolLookupCase(
        case_name="tool_missing", on_path=None, in_venv=False, expected_code=1
    ),
]


def _arrange_tool(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    tool: str,
    case: ToolLookupCase,
) -> str:
    """Place one tool per the case; answer its expected path."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    monkeypatch.setattr(dev, "venv_python", lambda: bin_dir / "python")

    def _which(name: str) -> str | None:
        return case.on_path if name == tool else None

    monkeypatch.setattr(dev.shutil, "which", _which)
    if case.in_venv:
        (bin_dir / tool).touch()
        return str(bin_dir / tool)
    return case.on_path or ""


@pytest.mark.parametrize("case", TOOL_LOOKUP_CASES, ids=_tool_lookup_id)
def test_type_command(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    recorded_runs: list[RecordedRun],
    case: ToolLookupCase,
) -> None:
    # GIVEN
    expected_tool = _arrange_tool(monkeypatch, tmp_path, "pyrefly", case)
    # WHEN
    actual = dev.cmd_type(argparse.Namespace())
    # THEN
    assert actual == case.expected_code
    if case.expected_code == 0:
        assert [call.command for call in recorded_runs] == [
            [expected_tool, "check", *dev.PYTHON_FILES]
        ]
        assert capsys.readouterr().err == ""
    else:
        assert recorded_runs == []
        assert capsys.readouterr().err == (
            "error: pyrefly not found. Run: python scripts/dev.py setup\n"
        )


class LintCase(NamedTuple):
    case_name: str
    missing_tool: str | None
    run_codes: list[int]
    expected_code: int


def _lint_case_id(case: LintCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        LintCase(
            case_name="all_tools_clean",
            missing_tool=None,
            run_codes=[0, 0, 0],
            expected_code=0,
        ),
        LintCase(
            case_name="markdown_fails",
            missing_tool=None,
            run_codes=[1, 0, 0],
            expected_code=1,
        ),
        LintCase(
            case_name="ruff_fails",
            missing_tool=None,
            run_codes=[0, 1, 0],
            expected_code=1,
        ),
        LintCase(
            case_name="black_fails",
            missing_tool=None,
            run_codes=[0, 0, 1],
            expected_code=1,
        ),
        LintCase(
            case_name="pymarkdown_missing",
            missing_tool="pymarkdown",
            run_codes=[],
            expected_code=1,
        ),
        LintCase(
            case_name="ruff_missing",
            missing_tool="ruff",
            run_codes=[],
            expected_code=1,
        ),
        LintCase(
            case_name="black_missing",
            missing_tool="black",
            run_codes=[],
            expected_code=1,
        ),
    ],
    ids=_lint_case_id,
)
def test_lint_command(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    case: LintCase,
) -> None:
    # GIVEN
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setattr(dev, "venv_python", lambda: bin_dir / "python")
    tools = ("pymarkdown", "ruff", "black")
    for tool in tools:
        if tool != case.missing_tool:
            (bin_dir / tool).touch()

    def _which_none(name: str) -> None:
        return None

    monkeypatch.setattr(dev.shutil, "which", _which_none)
    commands: list[list[str]] = []
    codes = iter(case.run_codes)

    def _run(command: list[str]) -> int:
        commands.append(command)
        return next(codes)

    monkeypatch.setattr(dev, "run", _run)
    # WHEN
    actual = dev.cmd_lint(argparse.Namespace())
    # THEN
    assert actual == case.expected_code
    if case.missing_tool is not None:
        assert commands == []
        assert capsys.readouterr().err == (
            f"error: {case.missing_tool} not found. "
            "Run: python scripts/dev.py setup\n"
        )
    else:
        assert commands == [
            [
                str(bin_dir / "pymarkdown"),
                "--config",
                ".pymarkdown.json",
                "scan",
                *dev.LINT_FILES,
            ],
            [
                str(bin_dir / "ruff"),
                "check",
                "--output-format",
                "concise",
                *dev.PYTHON_FILES,
            ],
            [str(bin_dir / "black"), "--check", *dev.PYTHON_FILES],
        ]


def test_lint_tools_on_path_win_over_venv(
    monkeypatch: pytest.MonkeyPatch, recorded_runs: list[RecordedRun]
) -> None:
    # GIVEN
    def _which_on_path(name: str) -> str:
        return f"/usr/bin/{name}"

    monkeypatch.setattr(dev.shutil, "which", _which_on_path)
    # WHEN
    actual = dev.cmd_lint(argparse.Namespace())
    # THEN
    assert actual == 0
    assert [call.command[0] for call in recorded_runs] == [
        "/usr/bin/pymarkdown",
        "/usr/bin/ruff",
        "/usr/bin/black",
    ]


CHANGELOG = """# Changelog

## Unreleased

### Added

- New thing.

## [0.2.0]

### Added

- Released thing.
"""


class ReleaseNotesCase(NamedTuple):
    case_name: str
    version: str
    changelog: str | None
    expected_code: int
    expected_out: str
    expected_err: str


def _release_notes_id(case: ReleaseNotesCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        ReleaseNotesCase(
            case_name="version_block",
            version="0.2.0",
            changelog=CHANGELOG,
            expected_code=0,
            expected_out="### Added\n\n- Released thing.\n",
            expected_err="",
        ),
        ReleaseNotesCase(
            case_name="v_prefixed_version",
            version="v0.2.0",
            changelog=CHANGELOG,
            expected_code=0,
            expected_out="### Added\n\n- Released thing.\n",
            expected_err="",
        ),
        ReleaseNotesCase(
            case_name="unreleased_block",
            version="unreleased",
            changelog=CHANGELOG,
            expected_code=0,
            expected_out="### Added\n\n- New thing.\n",
            expected_err="",
        ),
        ReleaseNotesCase(
            case_name="malformed_version",
            version="0.2",
            changelog=CHANGELOG,
            expected_code=1,
            expected_out="",
            expected_err=(
                "error: version must look like 0.2.0 or v0.2.0, " "or be 'unreleased'\n"
            ),
        ),
        ReleaseNotesCase(
            case_name="missing_changelog_file",
            version="0.2.0",
            changelog=None,
            expected_code=1,
            expected_out="",
            expected_err="error: no such changelog file: {path}\n",
        ),
        ReleaseNotesCase(
            case_name="no_unreleased_section",
            version="0.2.0",
            changelog="# Changelog\n\n## [0.2.0]\n\n- Thing.\n",
            expected_code=1,
            expected_out="",
            expected_err="error: no Unreleased section\n",
        ),
        ReleaseNotesCase(
            case_name="duplicate_unreleased_section",
            version="0.2.0",
            changelog=(
                "## Unreleased\n\n- One.\n\n## Unreleased\n\n- Two.\n\n"
                "## [0.2.0]\n\n- Thing.\n"
            ),
            expected_code=1,
            expected_out="",
            expected_err="error: duplicate Unreleased section\n",
        ),
        ReleaseNotesCase(
            case_name="unreleased_not_first",
            version="0.2.0",
            changelog="## [0.2.0]\n\n- Thing.\n\n## Unreleased\n\n- New.\n",
            expected_code=1,
            expected_out="",
            expected_err="error: Unreleased section must be first\n",
        ),
        ReleaseNotesCase(
            case_name="missing_version_section",
            version="0.3.0",
            changelog=CHANGELOG,
            expected_code=1,
            expected_out="",
            expected_err="error: no [0.3.0] section in CHANGELOG\n",
        ),
        ReleaseNotesCase(
            case_name="duplicate_version_section",
            version="0.2.0",
            changelog=CHANGELOG + "\n## [0.2.0]\n\n- Again.\n",
            expected_code=1,
            expected_out="",
            expected_err="error: duplicate [0.2.0] section\n",
        ),
        ReleaseNotesCase(
            case_name="empty_version_section",
            version="0.2.0",
            changelog="## Unreleased\n\n- New.\n\n## [0.2.0]\n",
            expected_code=1,
            expected_out="",
            expected_err="error: [0.2.0] section is empty\n",
        ),
    ],
    ids=_release_notes_id,
)
def test_release_notes_command(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, case: ReleaseNotesCase
) -> None:
    # GIVEN
    changelog = tmp_path / "CHANGELOG.md"
    if case.changelog is not None:
        changelog.write_text(case.changelog, encoding="utf-8")
    args = argparse.Namespace(version=case.version, changelog=str(changelog))
    # WHEN
    actual = dev.cmd_release_notes(args)
    # THEN
    captured = capsys.readouterr()
    assert actual == case.expected_code
    assert captured.out == case.expected_out
    assert captured.err == case.expected_err.format(path=changelog)


class MainCase(NamedTuple):
    case_name: str
    argv: list[str]
    command: str


def _main_case_id(case: MainCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        MainCase(case_name="setup", argv=["setup"], command="cmd_setup"),
        MainCase(case_name="install", argv=["install"], command="cmd_install"),
        MainCase(case_name="test", argv=["test"], command="cmd_test"),
        MainCase(case_name="lint", argv=["lint"], command="cmd_lint"),
        MainCase(case_name="type", argv=["type"], command="cmd_type"),
        MainCase(case_name="coverage", argv=["coverage"], command="cmd_coverage"),
        MainCase(
            case_name="release_notes",
            argv=["release-notes", "0.2.0"],
            command="cmd_release_notes",
        ),
    ],
    ids=_main_case_id,
)
def test_main_dispatches_each_command(
    monkeypatch: pytest.MonkeyPatch, case: MainCase
) -> None:
    # GIVEN
    seen: list[argparse.Namespace] = []

    def _command(args: argparse.Namespace) -> int:
        seen.append(args)
        return 5

    monkeypatch.setattr(dev, case.command, _command)
    # WHEN
    actual = dev.main(case.argv)
    # THEN
    assert actual == 5
    assert len(seen) == 1
    assert seen[0].command == case.argv[0]
