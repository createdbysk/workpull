"""Entry-point tests: the scripts an operator actually runs.

Every adapter hook is a small script that calls one run
function in the backend and exits with its code. These
tests execute each script as __main__ with the backend
operation faked, pinning that the script prints exactly
the operation's output and exits with its code. The
installed workpull command gets one subprocess smoke
run, so packaging or entry-point breakage is caught.
"""

import runpy
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

import pytest

ROOT = Path(__file__).resolve().parents[1]
ADAPTER_DIR = ROOT / "plugins" / "github_adapter"
sys.path.insert(0, str(ROOT))

from plugins.github_adapter import github_backend as backend


class HookScriptCase(NamedTuple):
    case_name: str
    script: str
    run_function: str


def _hook_script_id(case: HookScriptCase) -> str:
    return case.case_name


HOOK_SCRIPTS = [
    HookScriptCase(case_name=name, script=f"{name}.py", run_function=f"run_{name}")
    for name in (
        "adopt",
        "claim_ticket",
        "continue",
        "count",
        "describe",
        "discard",
        "finish",
        "get_lane",
        "get_state",
        "get_times",
        "get_type",
        "list_done",
        "list_intervals",
        "list_state",
        "prioritize",
        "release",
        "set_lane",
        "stop",
        "system_move",
    )
]


@pytest.mark.parametrize("case", HOOK_SCRIPTS, ids=_hook_script_id)
def test_adapter_hook_script_prints_output_and_exits_with_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case: HookScriptCase,
) -> None:
    # GIVEN the backend operation answers exit 3 with one line
    seen_envs: list[Mapping[str, str]] = []

    def _run(env: Mapping[str, str]) -> tuple[int, str]:
        seen_envs.append(env)
        return (3, "hook output\n")

    monkeypatch.setattr(backend, case.run_function, _run)
    # WHEN the script runs as __main__
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(ADAPTER_DIR / case.script), run_name="__main__")
    # THEN
    assert exit_info.value.code == 3
    assert capsys.readouterr().out == "hook output\n"
    assert len(seen_envs) == 1


def test_installed_workpull_command_answers_help() -> None:
    # GIVEN the workpull script installed beside this interpreter
    script_name = "workpull.exe" if sys.platform == "win32" else "workpull"
    script = Path(sys.executable).parent / script_name
    if not script.exists():
        pytest.skip(f"workpull entry point not installed beside {sys.executable}")
    # WHEN
    result = subprocess.run(
        [str(script), "--help"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    # THEN
    assert result.returncode == 0
    assert result.stdout.startswith("Usage: workpull")
    assert result.stderr == ""
