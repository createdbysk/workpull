"""Shared pytest fixtures for workpull tests."""

import contextlib
import os
import sys
import tempfile
from collections.abc import Callable, Generator
from pathlib import Path
from typing import NamedTuple

import pytest
from click.testing import CliRunner

from workpull.cli import HookResult, RunHook


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def normalize_help() -> Callable[[str], str]:
    def _normalize_help(text: str) -> str:
        """Collapse consecutive whitespace to a single space.

        The expected string in a help test stays human-readable,
        formatted like Click output. This turns it, and the
        actual Click output, into the same compressed form,
        so minor format changes do not become test failures.
        """
        return " ".join(text.split())

    return _normalize_help


@pytest.fixture
def isolated_filesystem() -> Callable[[], contextlib.AbstractContextManager[str]]:
    @contextlib.contextmanager
    def _isolated_filesystem() -> Generator[str, None, None]:
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                yield tmp
            finally:
                os.chdir(old)

    return _isolated_filesystem


@pytest.fixture
def hook_command() -> Callable[[str], str]:
    def _hook_command(script: str) -> str:
        return f"{Path(sys.executable).as_posix()} {script}"

    return _hook_command


# Shared test scaffolding. One home for the describe
# views and the fake-hook builder that test files used
# to copy per file, so a contract change edits one
# place and the exact-env guards in each file still
# catch semantic drift.

IsolatedFilesystem = Callable[[], contextlib.AbstractContextManager[str]]

THREE_STATE_VIEW = """states = ["Backlog", "In Progress", "Done"]

[wip_limits]
Backlog = inf
"In Progress" = 3
Done = inf
"""

FOUR_STATE_VIEW = """states = ["Backlog", "In Progress", "In Work", "Done"]

[wip_limits]
Backlog = inf
"In Progress" = 3
"In Work" = 3
Done = inf
"""


class HookCall(NamedTuple):
    """One recorded fake-hook call: command and presented env."""

    hook: str
    env: dict[str, str]


def make_fake_run_hook(
    results: dict[str, HookResult], calls: list[HookCall]
) -> RunHook:
    """A run_hook fake answering by hook command, recording calls.

    An unexpected hook command raises KeyError: the fake
    enforces the contract by failing loudly, never by
    silently answering.
    """

    def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        calls.append(HookCall(hook=hook, env=dict(hook_env)))
        return results[hook]

    return _fake_run_hook
