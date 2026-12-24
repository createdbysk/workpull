"""Tests for work item types (design 038), through Click's runner."""

import json
import os
import sys
from pathlib import Path
from typing import NamedTuple, override

import pytest
from click.testing import CliRunner, Result

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from plugins.github_adapter import github_backend as backend
from workpull.cli import HookResult, cli

DESCRIBE = (
    'states = ["Backlog", "In Progress", "Done"]\n'
    'types = ["Bug", "Feature"]\n'
    "\n"
    "[wip_limits]\n"
    "Backlog = inf\n"
    '"In Progress" = 2\n'
    "Done = inf\n"
)

UNTYPED_DESCRIBE = DESCRIBE.replace('types = ["Bug", "Feature"]\n', "")

RENDERED = (
    'states = ["Backlog", "In Progress", "Done"]\n'
    'types = ["Bug", "Feature"]\n'
    "\n"
    "[wip_limits]\n"
    '"Backlog" = inf\n'
    '"In Progress" = 2\n'
    '"Done" = inf\n'
)


def run_cli(
    runner: CliRunner,
    args: list[str],
    results: dict[str, HookResult],
    captured: list[dict[str, str]] | None = None,
) -> Result:
    env = dict(os.environ)
    for name in results:
        env[name] = name.lower()

    def fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        if captured is not None and hook == "adopt_hook":
            captured.append(dict(hook_env))
        return results[hook.upper().replace("-", "_")]

    return runner.invoke(cli, args, env=env, obj={"run_hook": fake_run_hook})


class DescribeCase(NamedTuple):
    case_name: str
    body: str
    expected_output: str


def _describe_case_id(case: DescribeCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        DescribeCase(
            case_name="declared_types_render",
            body=DESCRIBE,
            expected_output=RENDERED,
        ),
        DescribeCase(
            case_name="types_not_a_list",
            body=DESCRIBE.replace('types = ["Bug", "Feature"]', 'types = "Bug"'),
            expected_output="invalid describe output: types must be a non-empty list\n",
        ),
        DescribeCase(
            case_name="empty_types_list",
            body=DESCRIBE.replace('types = ["Bug", "Feature"]', "types = []"),
            expected_output="invalid describe output: types must be a non-empty list\n",
        ),
        DescribeCase(
            case_name="duplicate_types",
            body=DESCRIBE.replace(
                'types = ["Bug", "Feature"]', 'types = ["Bug", "Bug"]'
            ),
            expected_output="invalid describe output: types must be unique\n",
        ),
        DescribeCase(
            case_name="type_not_a_string",
            body=DESCRIBE.replace('types = ["Bug", "Feature"]', "types = [1]"),
            expected_output="invalid describe output: invalid type name: 1\n",
        ),
        DescribeCase(
            case_name="type_name_with_dot",
            body=DESCRIBE.replace('"Feature"', '"Feat.ure"'),
            expected_output="invalid describe output: invalid type name: 'Feat.ure'\n",
        ),
        DescribeCase(
            case_name="type_name_leading_space",
            body=DESCRIBE.replace('"Feature"', '" Feature"'),
            expected_output="invalid describe output: invalid type name: ' Feature'\n",
        ),
    ],
    ids=_describe_case_id,
)
def test_types_declaration(runner: CliRunner, case: DescribeCase) -> None:
    # WHEN
    result = run_cli(
        runner, ["describe"], {"DESCRIBE_HOOK": HookResult(0, case.body, "")}
    )
    # THEN
    assert result.exit_code == (2 if case.expected_output.startswith("invalid") else 0)
    assert result.output == case.expected_output


def test_adopt_with_declared_type_passes_type_to_hook(runner: CliRunner) -> None:
    # GIVEN
    captured: list[dict[str, str]] = []
    # WHEN
    result = run_cli(
        runner,
        ["adopt", "ticket-1", "WORKPULL_NO_LANE", "Bug"],
        {
            "DESCRIBE_HOOK": HookResult(0, DESCRIBE, ""),
            "ADOPT_HOOK": HookResult(0, "ticket-1\n", ""),
            "PRIORITIZE_HOOK": HookResult(0, "ticket-1\n", ""),
        },
        captured,
    )
    # THEN
    assert result.exception is None
    assert result.output == "ticket-1\n"
    assert len(captured) == 1
    assert captured[0]["WORKPULL_TYPE"] == "Bug"


class AdoptCase(NamedTuple):
    case_name: str
    describe: str
    args: list[str]
    expected_output: str


def _adopt_case_id(case: AdoptCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        AdoptCase(
            case_name="missing_type_when_declared",
            describe=DESCRIBE,
            args=["adopt", "ticket-1", "WORKPULL_NO_LANE"],
            expected_output=(
                "adopt refused: a type is required when describe " "declares types\n"
            ),
        ),
        AdoptCase(
            case_name="unknown_type_named",
            describe=DESCRIBE,
            args=["adopt", "ticket-1", "WORKPULL_NO_LANE", "Chore"],
            expected_output="adopt refused: 'Chore' is not a declared type\n",
        ),
        AdoptCase(
            case_name="type_when_undeclared",
            describe=UNTYPED_DESCRIBE,
            args=["adopt", "ticket-1", "WORKPULL_NO_LANE", "Bug"],
            expected_output=(
                "adopt refused: type must be omitted when describe "
                "declares no types\n"
            ),
        ),
    ],
    ids=_adopt_case_id,
)
def test_adopt_type_refusals(runner: CliRunner, case: AdoptCase) -> None:
    # WHEN
    result = run_cli(
        runner,
        case.args,
        {
            "DESCRIBE_HOOK": HookResult(0, case.describe, ""),
            "ADOPT_HOOK": HookResult(0, "ticket-1\n", ""),
        },
    )
    # THEN
    assert result.exit_code == 2
    assert result.output == case.expected_output


def test_adopt_untyped_board_sends_no_type_env(runner: CliRunner) -> None:
    # GIVEN
    captured: list[dict[str, str]] = []
    # WHEN
    result = run_cli(
        runner,
        ["adopt", "ticket-1", "WORKPULL_NO_LANE"],
        {
            "DESCRIBE_HOOK": HookResult(0, UNTYPED_DESCRIBE, ""),
            "ADOPT_HOOK": HookResult(0, "ticket-1\n", ""),
            "PRIORITIZE_HOOK": HookResult(0, "ticket-1\n", ""),
        },
        captured,
    )
    # THEN
    assert result.exception is None
    assert result.output == "ticket-1\n"
    assert "WORKPULL_TYPE" not in captured[0]


def test_get_type_returns_declared_type(runner: CliRunner) -> None:
    # WHEN
    result = run_cli(
        runner,
        ["get-type", "ticket-1"],
        {
            "DESCRIBE_HOOK": HookResult(0, DESCRIBE, ""),
            "GET_TYPE_HOOK": HookResult(0, "Bug\n", ""),
        },
    )
    # THEN
    assert result.exception is None
    assert result.output == "Bug\n"


class GetTypeCase(NamedTuple):
    case_name: str
    describe: str
    hook_result: HookResult
    expected_output: str


def _get_type_case_id(case: GetTypeCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        GetTypeCase(
            case_name="types_undeclared",
            describe=UNTYPED_DESCRIBE,
            hook_result=HookResult(0, "Bug\n", ""),
            expected_output="get-type refused: describe declares no types\n",
        ),
        GetTypeCase(
            case_name="hook_returns_undeclared_type",
            describe=DESCRIBE,
            hook_result=HookResult(0, "Chore\n", ""),
            expected_output=(
                "get-type hook returned a type not in describe: 'Chore'\n"
            ),
        ),
        GetTypeCase(
            case_name="hook_returns_no_type",
            describe=DESCRIBE,
            hook_result=HookResult(0, "\n", ""),
            expected_output="get-type hook returned no type\n",
        ),
    ],
    ids=_get_type_case_id,
)
def test_get_type_refusals(runner: CliRunner, case: GetTypeCase) -> None:
    # WHEN
    result = run_cli(
        runner,
        ["get-type", "ticket-1"],
        {
            "DESCRIBE_HOOK": HookResult(0, case.describe, ""),
            "GET_TYPE_HOOK": case.hook_result,
        },
    )
    # THEN
    assert result.exit_code == 2
    assert result.output == case.expected_output


def test_get_type_missing_hook_and_hook_failure(runner: CliRunner) -> None:
    # WHEN the hook is unset
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "describe_hook"

    def fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
        return HookResult(0, DESCRIBE, "")

    result = runner.invoke(
        cli, ["get-type", "ticket-1"], env=env, obj={"run_hook": fake_run_hook}
    )
    # THEN
    assert result.exit_code == 2
    assert result.output == "GET_TYPE_HOOK is not set\n"
    # WHEN the hook fails
    result = run_cli(
        runner,
        ["get-type", "ticket-1"],
        {
            "DESCRIBE_HOOK": HookResult(0, DESCRIBE, ""),
            "GET_TYPE_HOOK": HookResult(3, "", "no such ticket\n"),
        },
    )
    # THEN
    assert result.exit_code == 3
    assert result.output == "GET_TYPE_HOOK failed with exit code 3:\nno such ticket\n"


def _board_results(describe: str, entry: str) -> dict[str, HookResult]:
    return {
        "DESCRIBE_HOOK": HookResult(0, describe, ""),
        "COUNT_HOOK": HookResult(0, "count = 1\n", ""),
        "LIST_STATE_HOOK": HookResult(0, entry, ""),
    }


def test_board_shows_type_beside_ticket(runner: CliRunner) -> None:
    # WHEN
    result = run_cli(
        runner,
        ["board"],
        _board_results(
            DESCRIBE,
            '[[tickets]]\nid = "ticket-1"\nsubstate = "wait"\ntype = "Bug"\n',
        ),
    )
    # THEN
    assert result.exception is None
    assert '<li>ticket-1 <span class="type">Bug</span></li>' in result.output


def test_board_legacy_ticket_without_type_renders_plain(
    runner: CliRunner,
) -> None:
    # WHEN
    result = run_cli(
        runner,
        ["board"],
        _board_results(
            DESCRIBE,
            '[[tickets]]\nid = "ticket-1"\nsubstate = "wait"\n',
        ),
    )
    # THEN
    assert result.exception is None
    assert "<li>ticket-1</li>" in result.output
    assert 'class="type"' not in result.output


class BoardCase(NamedTuple):
    case_name: str
    describe: str
    entry: str
    expected_output: str


def _board_case_id(case: BoardCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        BoardCase(
            case_name="undeclared_type_in_entry",
            describe=DESCRIBE,
            entry=(
                '[[tickets]]\nid = "ticket-1"\nsubstate = "wait"\n' 'type = "Chore"\n'
            ),
            expected_output="invalid list-state output: invalid type\n",
        ),
        BoardCase(
            case_name="type_entry_when_types_undeclared",
            describe=UNTYPED_DESCRIBE,
            entry=(
                '[[tickets]]\nid = "ticket-1"\nsubstate = "wait"\n' 'type = "Bug"\n'
            ),
            expected_output=(
                "invalid list-state output: expected id, substate; "
                "unknown key: 'type'\n"
            ),
        ),
    ],
    ids=_board_case_id,
)
def test_board_type_refusals(runner: CliRunner, case: BoardCase) -> None:
    # WHEN
    result = run_cli(runner, ["board"], _board_results(case.describe, case.entry))
    # THEN
    assert result.exit_code == 2
    assert result.output == case.expected_output


TIMES = (
    'type = "Bug"\n'
    "\n"
    "[[intervals]]\n"
    'state = "Backlog"\n'
    'substate = "wait"\n'
    'entered = "2026-12-10T00:00:00.000000Z"\n'
)


def test_times_carry_type(runner: CliRunner) -> None:
    # WHEN
    result = run_cli(
        runner,
        ["times", "ticket-1"],
        {
            "DESCRIBE_HOOK": HookResult(0, DESCRIBE, ""),
            "GET_TIMES_HOOK": HookResult(0, TIMES, ""),
        },
    )
    # THEN
    assert result.exception is None
    assert result.output == (
        'type = "Bug"\n'
        "\n"
        "[[intervals]]\n"
        'state = "Backlog"\n'
        'substate = "wait"\n'
        'entered = "2026-12-10T00:00:00.000000Z"\n'
    )


class TimesCase(NamedTuple):
    case_name: str
    describe: str
    body: str
    expected_output: str


def _times_case_id(case: TimesCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        TimesCase(
            case_name="undeclared_type_in_times",
            describe=DESCRIBE,
            body=TIMES.replace('"Bug"', '"Chore"'),
            expected_output="invalid get-times output: invalid type\n",
        ),
        TimesCase(
            case_name="type_in_times_when_types_undeclared",
            describe=UNTYPED_DESCRIBE,
            body=TIMES,
            expected_output=(
                "invalid get-times output: expected intervals; " "unknown key: 'type'\n"
            ),
        ),
        TimesCase(
            case_name="legacy_times_without_type",
            describe=DESCRIBE,
            body=TIMES.replace('type = "Bug"\n\n', ""),
            expected_output=(
                "[[intervals]]\n"
                'state = "Backlog"\n'
                'substate = "wait"\n'
                'entered = "2026-12-10T00:00:00.000000Z"\n'
            ),
        ),
    ],
    ids=_times_case_id,
)
def test_times_type_cases(runner: CliRunner, case: TimesCase) -> None:
    # WHEN
    result = run_cli(
        runner,
        ["times", "ticket-1"],
        {
            "DESCRIBE_HOOK": HookResult(0, case.describe, ""),
            "GET_TIMES_HOOK": HookResult(0, case.body, ""),
        },
    )
    # THEN
    assert result.output == case.expected_output


class FakeStore(backend.GithubStore):
    def __init__(self, config: str, issues: list[backend.Issue] | None = None) -> None:
        self._config = config
        self.issues = issues if issues is not None else []

    @override
    def read_config(self) -> str:
        return self._config

    @override
    def get_issue(self, number: str) -> backend.Issue | None:
        for issue in self.issues:
            if issue.number == number:
                return issue
        return None

    @override
    def list_issues(self) -> list[backend.Issue]:
        return [issue for issue in self.issues if issue.state == "open"]

    @override
    def list_closed_issues(self) -> list[backend.Issue]:
        return [issue for issue in self.issues if issue.state == "closed"]

    @override
    def update_issue(self, issue: backend.Issue) -> None:
        self.issues = [
            issue if existing.number == issue.number else existing
            for existing in self.issues
        ]


CONFIG = (
    'states = ["Backlog", "In Progress", "Done"]\n'
    'types = ["Bug", "Feature"]\n'
    "\n"
    "[wip_limits]\n"
    '"Backlog" = inf\n'
    '"In Progress" = 2\n'
    '"Done" = inf\n'
)

UNTYPED_CONFIG = CONFIG.replace('types = ["Bug", "Feature"]\n', "")

AT = "2026-12-10T00:00:00.000000Z"


def _issue(number: str, labels: tuple[str, ...] = ()) -> backend.Issue:
    return backend.Issue(
        number=number, body="", labels=labels, state="open", state_reason=None
    )


def test_adapter_describe_passes_types_through() -> None:
    # GIVEN
    store = FakeStore(CONFIG)
    # WHEN
    actual = backend.describe_output(store)
    # THEN
    assert actual == RENDERED


class AdapterConfigCase(NamedTuple):
    case_name: str
    config: str


def _adapter_config_case_id(case: AdapterConfigCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        AdapterConfigCase(
            case_name="types_not_a_list",
            config=CONFIG.replace('types = ["Bug", "Feature"]', 'types = "Bug"'),
        ),
        AdapterConfigCase(
            case_name="empty_types_list",
            config=CONFIG.replace('types = ["Bug", "Feature"]', "types = []"),
        ),
        AdapterConfigCase(
            case_name="duplicate_types",
            config=CONFIG.replace(
                'types = ["Bug", "Feature"]', 'types = ["Bug", "Bug"]'
            ),
        ),
        AdapterConfigCase(
            case_name="type_not_a_string",
            config=CONFIG.replace('types = ["Bug", "Feature"]', "types = [1]"),
        ),
        AdapterConfigCase(
            case_name="type_name_with_dot",
            config=CONFIG.replace('"Feature"', '"Feat.ure"'),
        ),
    ],
    ids=_adapter_config_case_id,
)
def test_adapter_partial_types_refuse(case: AdapterConfigCase) -> None:
    # GIVEN
    store = FakeStore(case.config)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match="malformed workpull.toml"):
        backend.describe_output(store)


def test_adapter_adopt_applies_type_label() -> None:
    # GIVEN
    store = FakeStore(CONFIG, [_issue("1")])
    # WHEN
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", "Bug", AT)
    # THEN
    assert "workpull-type:Bug" in store.issues[0].labels
    assert backend.get_type(store, "1") == "Bug"


def test_adapter_adopt_keeps_agreeing_type_label() -> None:
    # GIVEN
    store = FakeStore(CONFIG, [_issue("1", ("workpull-type:Bug",))])
    # WHEN
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", "Bug", AT)
    # THEN
    assert store.issues[0].labels.count("workpull-type:Bug") == 1


class AdapterAdoptCase(NamedTuple):
    case_name: str
    config: str
    labels: tuple[str, ...]
    work_type: str | None
    expected_message: str


def _adapter_adopt_case_id(case: AdapterAdoptCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        AdapterAdoptCase(
            case_name="missing_type_when_declared",
            config=CONFIG,
            labels=(),
            work_type=None,
            expected_message="type is required: 1",
        ),
        AdapterAdoptCase(
            case_name="unknown_type_named",
            config=CONFIG,
            labels=(),
            work_type="Chore",
            expected_message="type is not declared: Chore",
        ),
        AdapterAdoptCase(
            case_name="type_when_undeclared",
            config=UNTYPED_CONFIG,
            labels=(),
            work_type="Bug",
            expected_message="type is not declared: Bug",
        ),
        AdapterAdoptCase(
            case_name="type_label_when_undeclared",
            config=UNTYPED_CONFIG,
            labels=("workpull-type:Bug",),
            work_type=None,
            expected_message="ticket already carries a type: 1",
        ),
        AdapterAdoptCase(
            case_name="disagreeing_type_label",
            config=CONFIG,
            labels=("workpull-type:Feature",),
            work_type="Bug",
            expected_message="ticket is another type: 1",
        ),
        AdapterAdoptCase(
            case_name="undeclared_type_label",
            config=CONFIG,
            labels=("workpull-type:Chore",),
            work_type="Chore",
            expected_message="type is not declared: Chore",
        ),
    ],
    ids=_adapter_adopt_case_id,
)
def test_adapter_adopt_type_refusals(case: AdapterAdoptCase) -> None:
    # GIVEN
    store = FakeStore(case.config, [_issue("1", case.labels)])
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match=case.expected_message):
        backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", case.work_type, AT)


def test_adapter_list_state_and_times_carry_type(tmp_path: Path) -> None:
    # GIVEN
    store = FakeStore(CONFIG, [_issue("1")])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", "Bug", AT)
    # WHEN
    listed = backend.list_state(store, "Backlog")
    # THEN
    assert listed[0].work_type == "Bug"
    # AND the hook runners emit the type for board and times
    state_file = tmp_path / "github_state.json"
    issue = store.issues[0]
    state_file.write_text(
        json.dumps(
            {
                "config": CONFIG,
                "issues": [
                    {
                        "number": issue.number,
                        "body": issue.body,
                        "labels": list(issue.labels),
                        "state": issue.state,
                        "state_reason": issue.state_reason,
                    }
                ],
            }
        )
    )
    env = {"WORKPULL_GITHUB_STATE_FILE": str(state_file)}
    assert backend.run_list_state({**env, "WORKPULL_STATE": "Backlog"}) == (
        0,
        '[[tickets]]\nid = "1"\nsubstate = "wait"\ntype = "Bug"\n'
        f'entered = "{AT}"\n',
    )
    assert backend.run_get_times({**env, "WORKPULL_TICKET": "1"}) == (
        0,
        'type = "Bug"\n\n[[intervals]]\nstate = "Backlog"\n'
        f'substate = "wait"\nentered = "{AT}"\n',
    )
    assert backend.run_get_type({**env, "WORKPULL_TICKET": "1"}) == (0, "Bug\n")
    assert backend.run_adopt(
        {
            **env,
            "WORKPULL_TICKET": "1",
            "WORKPULL_LANE": "WORKPULL_NO_LANE",
            "WORKPULL_TYPE": "Bug",
            "WORKPULL_TIMESTAMP": AT,
        }
    ) == (
        1,
        "",
    )  # already adopted: the env shape is accepted


def test_adapter_get_type_without_label_refuses() -> None:
    # GIVEN a legacy ticket adopted before types were declared
    store = FakeStore(UNTYPED_CONFIG, [_issue("1")])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    typed = FakeStore(CONFIG, store.issues)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match="ticket reports no type: 1"):
        backend.get_type(typed, "1")
    assert backend.list_state(typed, "Backlog")[0].work_type is None
