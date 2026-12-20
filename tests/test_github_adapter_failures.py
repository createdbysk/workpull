"""Failure-path tests for the GitHub adapter backend.

The happy paths live in test_github_adapter.py and the
component flows. These tests pin what the adapter does
when GitHub, the state file, the configuration, or the
per-ticket record answers with a shape it cannot use:
every such answer is an AdapterFailure with an exact
message, never a guess and never a crash of another
kind. No live GitHub call is made.
"""

import email.message
import hashlib
import io
import json
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple, override

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from plugins.github_adapter import github_backend as backend

AT = "2026-12-09T18:00:00.000000Z"
CONFIG_HEAD = 'states = ["Backlog", "In Progress", "Done"]\n'
CONFIG_WIP = (
    "\n" "[wip_limits]\n" '"Backlog" = inf\n' '"In Progress" = 1\n' '"Done" = inf\n'
)
CONFIG = CONFIG_HEAD + CONFIG_WIP


class FakeStore(backend.GithubStore):
    """In-memory GitHub layer: config text plus issues."""

    def __init__(self, config: str, issues: list[backend.Issue]) -> None:
        self._config = config
        self._issues = {issue.number: issue for issue in issues}

    @override
    def read_config(self) -> str:
        return self._config

    @override
    def get_issue(self, number: str) -> backend.Issue | None:
        return self._issues.get(number)

    @override
    def list_issues(self) -> list[backend.Issue]:
        return [issue for issue in self._issues.values() if issue.state == "open"]

    @override
    def list_closed_issues(self) -> list[backend.Issue]:
        return [issue for issue in self._issues.values() if issue.state == "closed"]

    @override
    def update_issue(self, issue: backend.Issue) -> None:
        self._issues[issue.number] = issue

    @override
    def set_project_status(self, number: str, project_number: int, status: str) -> None:
        raise AssertionError("no project status expected")


def issue(
    number: str,
    body: str = "Body",
    labels: tuple[str, ...] = (),
    state: str = "open",
) -> backend.Issue:
    return backend.Issue(
        number=number, body=body, labels=labels, state=state, state_reason=None
    )


def record_body(
    key: str = "5",
    finished: bool = False,
    token: str | None = None,
    history: tuple[backend.HistoryEntry, ...] = (),
) -> str:
    record = backend.Record(
        key=key,
        finished=finished,
        token_hash=(
            hashlib.sha256(token.encode()).hexdigest() if token is not None else None
        ),
        history=history,
    )
    return backend.render_body("Body", record)


def _read_config(store: backend.GithubStore) -> object:
    return store.read_config()


def _get_issue_one(store: backend.GithubStore) -> object:
    return store.get_issue("1")


def _list_issues(store: backend.GithubStore) -> object:
    return store.list_issues()


def _list_closed_issues(store: backend.GithubStore) -> object:
    return store.list_closed_issues()


def _update_issue_one(store: backend.GithubStore) -> object:
    return store.update_issue(issue("1"))


def _set_project_status_one(store: backend.GithubStore) -> object:
    return store.set_project_status("1", 1, "In Progress")


def _describe(store: FakeStore) -> object:
    return backend.describe_output(store)


def _list_state_backlog(store: FakeStore) -> object:
    return backend.list_state(store, "Backlog")


def _list_done_done(store: FakeStore) -> object:
    return backend.list_done(store, "Done")


def _adopt_one(store: FakeStore) -> object:
    return backend.adopt_ticket(
        FakeStore(store.read_config(), [issue("1")]),
        "1",
        None,
        "WORKPULL_NO_LANE",
        None,
        AT,
    )


class BaseStoreCase(NamedTuple):
    case_name: str
    call: Callable[[backend.GithubStore], object]


def _base_store_id(case: BaseStoreCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        BaseStoreCase(case_name="read_config", call=_read_config),
        BaseStoreCase(case_name="get_issue", call=_get_issue_one),
        BaseStoreCase(case_name="list_issues", call=_list_issues),
        BaseStoreCase(
            case_name="list_closed_issues",
            call=_list_closed_issues,
        ),
        BaseStoreCase(case_name="update_issue", call=_update_issue_one),
        BaseStoreCase(
            case_name="set_project_status",
            call=_set_project_status_one,
        ),
    ],
    ids=_base_store_id,
)
def test_base_store_operations_are_not_implemented(case: BaseStoreCase) -> None:
    # GIVEN / WHEN / THEN
    with pytest.raises(NotImplementedError):
        case.call(backend.GithubStore())


class StateFileCase(NamedTuple):
    case_name: str
    content: str | None
    call: Callable[[backend.FileGithubStore], object]
    expected_message: str


def _state_file_id(case: StateFileCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        StateFileCase(
            case_name="missing_file",
            content=None,
            call=_read_config,
            expected_message="cannot read GitHub state file",
        ),
        StateFileCase(
            case_name="invalid_json",
            content="{not json",
            call=_read_config,
            expected_message="cannot read GitHub state file",
        ),
        StateFileCase(
            case_name="top_level_not_a_table",
            content='["config"]',
            call=_read_config,
            expected_message="unexpected GitHub state file",
        ),
        StateFileCase(
            case_name="config_not_a_string",
            content=json.dumps({"config": 5, "issues": []}),
            call=_read_config,
            expected_message="unexpected GitHub value",
        ),
        StateFileCase(
            case_name="issues_not_a_list",
            content=json.dumps({"config": CONFIG, "issues": {}}),
            call=_list_issues,
            expected_message="unexpected GitHub state file",
        ),
        StateFileCase(
            case_name="issue_not_a_table",
            content=json.dumps({"config": CONFIG, "issues": [42]}),
            call=_list_issues,
            expected_message="unexpected GitHub issue",
        ),
        StateFileCase(
            case_name="labels_not_a_list",
            content=json.dumps(
                {
                    "config": CONFIG,
                    "issues": [{"number": 1, "body": "B", "labels": "workpull:Done"}],
                }
            ),
            call=_list_issues,
            expected_message="unexpected GitHub labels",
        ),
        StateFileCase(
            case_name="update_with_issues_not_a_list",
            content=json.dumps({"config": CONFIG, "issues": {}}),
            call=_update_issue_one,
            expected_message="unexpected GitHub state file",
        ),
        StateFileCase(
            case_name="project_status_with_issues_not_a_list",
            content=json.dumps({"config": CONFIG, "issues": {}}),
            call=_set_project_status_one,
            expected_message="unexpected GitHub state file",
        ),
    ],
    ids=_state_file_id,
)
def test_state_file_shapes_are_refused(tmp_path: Path, case: StateFileCase) -> None:
    # GIVEN
    path = tmp_path / "state.json"
    if case.content is not None:
        path.write_text(case.content, encoding="utf-8")
    store = backend.FileGithubStore(path)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match=f"^{case.expected_message}$"):
        case.call(store)


def test_state_file_unknown_issue_answers_none(tmp_path: Path) -> None:
    # GIVEN
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"config": CONFIG, "issues": []}), encoding="utf-8")
    store = backend.FileGithubStore(path)
    # WHEN / THEN
    assert store.get_issue("99") is None


class FakeResponse:
    """One HTTP response body, as the opener answers it."""

    def __init__(self, body: bytes) -> None:
        self._body = body

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self) -> bytes:
        return self._body


def _invalid_json_response(request: urllib.request.Request) -> FakeResponse:
    return FakeResponse(b"{not json")


def http_store(
    opener: Callable[[urllib.request.Request], Any],
    repo: str = "owner/repo",
) -> backend.HttpGithubStore:
    return backend.HttpGithubStore(
        repo=repo,
        token="",
        api_url="https://api.example.test",
        opener=opener,
        config_branch=None,
    )


def answering(payload: object) -> Callable[[urllib.request.Request], FakeResponse]:
    def _opener(request: urllib.request.Request) -> FakeResponse:
        return FakeResponse(json.dumps(payload).encode())

    return _opener


def raising(error: Exception) -> Callable[[urllib.request.Request], FakeResponse]:
    def _opener(request: urllib.request.Request) -> FakeResponse:
        raise error

    return _opener


class HttpCase(NamedTuple):
    case_name: str
    opener: Callable[[urllib.request.Request], Any]
    call: Callable[[backend.HttpGithubStore], object]
    expected_message: str


def _http_id(case: HttpCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        HttpCase(
            case_name="request_url_error",
            opener=raising(urllib.error.URLError("down")),
            call=_read_config,
            expected_message="GitHub request failed",
        ),
        HttpCase(
            case_name="request_invalid_json",
            opener=_invalid_json_response,
            call=_read_config,
            expected_message="GitHub request failed",
        ),
        HttpCase(
            case_name="config_payload_not_a_table",
            opener=answering(["workpull.toml"]),
            call=_read_config,
            expected_message="unexpected GitHub config",
        ),
        HttpCase(
            case_name="issues_payload_not_a_list",
            opener=answering({"issues": []}),
            call=_list_issues,
            expected_message="unexpected GitHub issues",
        ),
        HttpCase(
            case_name="graphql_http_error",
            opener=raising(
                urllib.error.HTTPError(
                    "https://api.example.test/graphql",
                    500,
                    "Server Error",
                    hdrs=email.message.Message(),
                    fp=io.BytesIO(b""),
                )
            ),
            call=_set_project_status_one,
            expected_message="GitHub request failed",
        ),
        HttpCase(
            case_name="graphql_url_error",
            opener=raising(urllib.error.URLError("down")),
            call=_set_project_status_one,
            expected_message="GitHub request failed",
        ),
        HttpCase(
            case_name="graphql_invalid_json",
            opener=_invalid_json_response,
            call=_set_project_status_one,
            expected_message="GitHub request failed",
        ),
        HttpCase(
            case_name="graphql_data_not_a_table",
            opener=answering({"data": []}),
            call=_set_project_status_one,
            expected_message="unexpected GitHub response",
        ),
        HttpCase(
            case_name="graphql_repository_not_a_table",
            opener=answering({"data": {"repository": []}}),
            call=_set_project_status_one,
            expected_message="unexpected GitHub response",
        ),
        HttpCase(
            case_name="graphql_project_nodes_not_a_list",
            opener=answering(
                {
                    "data": {
                        "repository": {
                            "projectsV2": {"nodes": {}},
                            "issue": {"id": "I1"},
                        }
                    }
                }
            ),
            call=_set_project_status_one,
            expected_message="unexpected GitHub response",
        ),
    ],
    ids=_http_id,
)
def test_http_shapes_are_refused(case: HttpCase) -> None:
    # GIVEN
    store = http_store(case.opener)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match=f"^{case.expected_message}$"):
        case.call(store)


class ProjectStatusCase(NamedTuple):
    case_name: str
    repo: str
    number: str
    expected_message: str


def _project_status_id(case: ProjectStatusCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        ProjectStatusCase(
            case_name="repository_without_owner",
            repo="repo",
            number="1",
            expected_message="unexpected GitHub repository",
        ),
        ProjectStatusCase(
            case_name="repository_without_name",
            repo="owner/",
            number="1",
            expected_message="unexpected GitHub repository",
        ),
        ProjectStatusCase(
            case_name="issue_number_not_a_number",
            repo="owner/repo",
            number="one",
            expected_message="unexpected GitHub issue number",
        ),
    ],
    ids=_project_status_id,
)
def test_project_status_refuses_unusable_names(case: ProjectStatusCase) -> None:
    # GIVEN
    store = http_store(answering({}), repo=case.repo)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match=f"^{case.expected_message}$"):
        store.set_project_status(case.number, 1, "In Progress")


def test_no_store_configured_is_refused() -> None:
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match="^no GitHub store is configured$"):
        backend.store_from_env({})


class RecordCase(NamedTuple):
    case_name: str
    body: str
    expected: backend.Record | None
    expected_message: str | None


def _record_id(case: RecordCase) -> str:
    return case.case_name


def _block(inner: str) -> str:
    return (
        "Body\n\n<!-- workpull:record:start -->\n"
        f"{inner}\n"
        "<!-- workpull:record:end -->\n"
    )


@pytest.mark.parametrize(
    "case",
    [
        RecordCase(
            case_name="start_without_end_answers_none",
            body='Body\n\n<!-- workpull:record:start -->\n```toml\nkey = "5"\n```\n',
            expected=None,
            expected_message=None,
        ),
        RecordCase(
            case_name="no_toml_fence",
            body=_block('key = "5"'),
            expected=None,
            expected_message="malformed workpull record",
        ),
        RecordCase(
            case_name="invalid_toml",
            body=_block("```toml\nkey = \n```"),
            expected=None,
            expected_message="malformed workpull record",
        ),
        RecordCase(
            case_name="key_not_a_string",
            body=_block("```toml\nkey = 5\n```"),
            expected=None,
            expected_message="malformed workpull record",
        ),
        RecordCase(
            case_name="finished_not_a_boolean",
            body=_block('```toml\nkey = "5"\nfinished = "yes"\n```'),
            expected=None,
            expected_message="malformed workpull record",
        ),
        RecordCase(
            case_name="token_hash_not_a_string",
            body=_block('```toml\nkey = "5"\ntoken_hash = 5\n```'),
            expected=None,
            expected_message="malformed workpull record",
        ),
        RecordCase(
            case_name="history_entry_not_a_timestamp",
            body=_block(
                '```toml\nkey = "5"\n\n[[history]]\nstate = "Backlog"\n'
                'substate = "wait"\nentered = "2026-13-01T00:00:00.000000Z"\n```'
            ),
            expected=None,
            expected_message="malformed workpull record",
        ),
    ],
    ids=_record_id,
)
def test_record_shapes(case: RecordCase) -> None:
    # WHEN / THEN
    if case.expected_message is None:
        assert backend.parse_record(case.body) == case.expected
    else:
        with pytest.raises(backend.AdapterFailure, match=f"^{case.expected_message}$"):
            backend.parse_record(case.body)


def test_render_body_without_record_or_block_is_unchanged() -> None:
    # WHEN / THEN
    assert backend.render_body("Body\n", None) == "Body\n"


class ConfigCase(NamedTuple):
    case_name: str
    config: str
    call: Callable[[FakeStore], object]


def _config_id(case: ConfigCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        ConfigCase(
            case_name="invalid_toml",
            config="states = [",
            call=_describe,
        ),
        ConfigCase(
            case_name="routes_without_default_route",
            config=CONFIG
            + '\n[routes]\nstandard = ["Backlog", "In Progress", "Done"]\n',
            call=_describe,
        ),
        ConfigCase(
            case_name="states_missing",
            config="[wip_limits]\n",
            call=_adopt_one,
        ),
        ConfigCase(
            case_name="routes_with_invalid_states",
            config=(
                "states = [1, 2]\n"
                + CONFIG_WIP
                + '\n[routes]\nstandard = ["Backlog", "Done"]\n'
            ),
            call=_describe,
        ),
        ConfigCase(
            case_name="states_not_strings",
            config="states = [1, 2]\n\n[wip_limits]\n",
            call=_adopt_one,
        ),
        ConfigCase(
            case_name="swimlanes_not_a_list",
            config=CONFIG_HEAD + "swimlanes = 5\n" + CONFIG_WIP,
            call=_list_state_backlog,
        ),
        ConfigCase(
            case_name="default_lane_not_a_string",
            config=CONFIG_HEAD + "swimlanes = [5]\ndefault_lane = 5\n" + CONFIG_WIP,
            call=_list_done_done,
        ),
        ConfigCase(
            case_name="expedite_lane_not_a_string",
            config=(
                CONFIG_HEAD
                + 'swimlanes = [5, "Standard"]\n'
                + 'default_lane = "Standard"\nexpedite_lane = 5\n'
                + CONFIG_WIP
            ),
            call=_list_done_done,
        ),
        ConfigCase(
            case_name="wip_limit_is_a_datetime",
            config=CONFIG.replace(
                '"In Progress" = 1', '"In Progress" = 2026-12-09T18:00:00Z'
            ),
            call=_describe,
        ),
        ConfigCase(
            case_name="lane_limits_not_a_table",
            config=CONFIG_HEAD + "lane_limits = 5\n" + CONFIG_WIP,
            call=_describe,
        ),
        ConfigCase(
            case_name="lane_capacities_not_a_table",
            config=CONFIG_HEAD + "lane_capacities = 5\n" + CONFIG_WIP,
            call=_describe,
        ),
        ConfigCase(
            case_name="lane_capacity_slices_not_a_table",
            config=CONFIG + '\n[lane_capacities]\n"Backlog" = 5\n',
            call=_describe,
        ),
        ConfigCase(
            case_name="slack_not_a_table",
            config=CONFIG_HEAD + "slack = 5\n" + CONFIG_WIP,
            call=_describe,
        ),
    ],
    ids=_config_id,
)
def test_config_shapes_are_refused(case: ConfigCase) -> None:
    # GIVEN
    store = FakeStore(case.config, [])
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match=r"^malformed workpull\.toml$"):
        case.call(store)


class DescribeRenderCase(NamedTuple):
    case_name: str
    config: str
    expected_line: str


def _describe_render_id(case: DescribeRenderCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        DescribeRenderCase(
            case_name="nan_wip_limit",
            config=CONFIG.replace('"In Progress" = 1', '"In Progress" = nan'),
            expected_line='"In Progress" = nan',
        ),
        DescribeRenderCase(
            case_name="table_wip_limit",
            config=CONFIG.replace('"In Progress" = 1', '"In Progress" = {x = 1}'),
            expected_line='"In Progress" = {"x" = 1}',
        ),
        DescribeRenderCase(
            case_name="fractional_wip_limit",
            config=CONFIG.replace('"In Progress" = 1', '"In Progress" = 1.5'),
            expected_line='"In Progress" = 1.5',
        ),
    ],
    ids=_describe_render_id,
)
def test_describe_renders_float_wip_limits(case: DescribeRenderCase) -> None:
    # GIVEN
    store = FakeStore(case.config, [])
    # WHEN
    output = backend.describe_output(store)
    # THEN
    assert case.expected_line in output.splitlines()


LANED_CONFIG = (
    CONFIG_HEAD
    + 'swimlanes = ["Expedite", "Standard", "Unassigned"]\n'
    + 'default_lane = "Unassigned"\nexpedite_lane = "Expedite"\n'
    + CONFIG_WIP
    + "\n[lane_limits]\nExpedite = 1\nStandard = 1\nUnassigned = 0\n"
)

ROUTED_CONFIG = (
    CONFIG_HEAD
    + 'default_route = "standard"\n'
    + CONFIG_WIP
    + "\n[routes]\n"
    + 'standard = ["Backlog", "In Progress", "Done"]\n'
    + 'shortcut = ["Backlog", "Done"]\n'
)


def test_list_done_ranks_unlaned_ticket_by_default_lane() -> None:
    # GIVEN a finished ticket carrying no lane label
    store = FakeStore(
        LANED_CONFIG,
        [
            issue(
                "1",
                body=record_body(finished=True),
                labels=("workpull:Backlog",),
            )
        ],
    )
    # WHEN / THEN
    assert backend.list_done(store, "In Progress") == ("1",)


def test_list_state_refuses_unlaned_ticket_without_default_lane() -> None:
    # GIVEN swimlanes declared, no default lane, a ticket with no lane label
    config = (
        CONFIG_HEAD
        + 'swimlanes = ["Standard"]\n'
        + CONFIG_WIP
        + "\n[lane_limits]\nStandard = 1\n"
    )
    store = FakeStore(
        config,
        [issue("1", body=record_body(), labels=("workpull:Backlog",))],
    )
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match="^ticket reports no lane: 1$"):
        backend.list_state(store, "Backlog")


def test_list_done_skips_ticket_off_its_route() -> None:
    # GIVEN a finished ticket whose state is not on its route
    store = FakeStore(
        ROUTED_CONFIG,
        [
            issue(
                "1",
                body=record_body(finished=True),
                labels=("workpull:In Progress", "workpull-route:shortcut"),
            )
        ],
    )
    # WHEN / THEN
    assert backend.list_done(store, "Done") == ()


def test_list_done_uses_default_route_without_a_route_label() -> None:
    # GIVEN a finished ticket carrying no route label
    store = FakeStore(
        ROUTED_CONFIG,
        [
            issue(
                "1",
                body=record_body(finished=True),
                labels=("workpull:Backlog",),
            )
        ],
    )
    # WHEN / THEN
    assert backend.list_done(store, "In Progress") == ("1",)


def test_adopt_closed_issue_with_other_state_label_is_refused() -> None:
    # GIVEN a closed issue labelled with a non-terminal state
    store = FakeStore(
        CONFIG,
        [issue("1", labels=("workpull:Backlog",), state="closed")],
    )
    # WHEN / THEN
    with pytest.raises(
        backend.AdapterFailure, match="^ticket is already in progress: 1$"
    ):
        backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)


def _state_file_env(tmp_path: Path, issues: list[dict[str, Any]]) -> dict[str, str]:
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"config": CONFIG, "issues": issues}), encoding="utf-8")
    return {"WORKPULL_GITHUB_STATE_FILE": str(path)}


def _adopted_issue(
    number: str, token: str | None = None, finished: bool = False
) -> dict[str, Any]:
    return {
        "number": int(number),
        "body": record_body(token=token, finished=finished),
        "labels": ["workpull:In Progress"],
        "state": "open",
        "state_reason": None,
    }


class RunFailureCase(NamedTuple):
    case_name: str
    run: Callable[[dict[str, str]], tuple[int, str]]


def _run_failure_id(case: RunFailureCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        RunFailureCase(case_name="describe", run=backend.run_describe),
        RunFailureCase(case_name="adopt", run=backend.run_adopt),
        RunFailureCase(case_name="prioritize", run=backend.run_prioritize),
        RunFailureCase(case_name="claim_ticket", run=backend.run_claim_ticket),
        RunFailureCase(case_name="stop", run=backend.run_stop),
        RunFailureCase(case_name="release", run=backend.run_release),
        RunFailureCase(case_name="finish", run=backend.run_finish),
        RunFailureCase(case_name="continue", run=backend.run_continue),
        RunFailureCase(case_name="discard", run=backend.run_discard),
        RunFailureCase(case_name="count", run=backend.run_count),
        RunFailureCase(case_name="get_lane", run=backend.run_get_lane),
        RunFailureCase(case_name="get_type", run=backend.run_get_type),
        RunFailureCase(case_name="set_lane", run=backend.run_set_lane),
        RunFailureCase(case_name="get_state", run=backend.run_get_state),
        RunFailureCase(case_name="list_done", run=backend.run_list_done),
        RunFailureCase(case_name="list_state", run=backend.run_list_state),
        RunFailureCase(case_name="system_move", run=backend.run_system_move),
        RunFailureCase(case_name="get_times", run=backend.run_get_times),
    ],
    ids=_run_failure_id,
)
def test_run_entry_points_refuse_without_context(case: RunFailureCase) -> None:
    # WHEN / THEN exit 1 with no output: the operation did not happen
    assert case.run({}) == (1, "")


def test_run_prioritize_moves_ticket_to_top(tmp_path: Path) -> None:
    # GIVEN
    env = _state_file_env(tmp_path, [_adopted_issue("1")])
    env.update({"WORKPULL_TICKET": "1", "WORKPULL_AFTER": "WORKPULL_TOP"})
    # WHEN / THEN
    assert backend.run_prioritize(env) == (0, "1\n")


class TokenCommandCase(NamedTuple):
    case_name: str
    run: Callable[[dict[str, str]], tuple[int, str]]
    finished: bool


def _token_command_id(case: TokenCommandCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        TokenCommandCase(case_name="stop", run=backend.run_stop, finished=False),
        TokenCommandCase(case_name="continue", run=backend.run_continue, finished=True),
        TokenCommandCase(case_name="discard", run=backend.run_discard, finished=False),
    ],
    ids=_token_command_id,
)
def test_run_token_commands(tmp_path: Path, case: TokenCommandCase) -> None:
    # GIVEN a claimed ticket and its token presented by core
    env = _state_file_env(
        tmp_path,
        [_adopted_issue("1", token="secret-token", finished=case.finished)],
    )
    env.update(
        {
            "WORKPULL_TICKET": "1",
            "WORKPULL_TOKEN": "secret-token",
            "WORKPULL_TIMESTAMP": AT,
        }
    )
    # WHEN / THEN
    assert case.run(env) == (0, "1\n")


def test_run_get_times_without_history_answers_empty_intervals(
    tmp_path: Path,
) -> None:
    # GIVEN an adopted ticket whose record predates history
    env = _state_file_env(tmp_path, [_adopted_issue("1")])
    env.update({"WORKPULL_TICKET": "1"})
    # WHEN / THEN
    assert backend.run_get_times(env) == (0, "intervals = []\n")


def test_list_done_skips_ticket_with_undeclared_route_label() -> None:
    # GIVEN a finished ticket whose route label names no declared route
    store = FakeStore(
        ROUTED_CONFIG,
        [
            issue(
                "1",
                body=record_body(finished=True),
                labels=("workpull:Backlog", "workpull-route:unknown"),
            )
        ],
    )
    # WHEN / THEN
    assert backend.list_done(store, "In Progress") == ()


def test_list_done_skips_ticket_in_terminal_state() -> None:
    # GIVEN a finished ticket already in the terminal state
    store = FakeStore(
        CONFIG,
        [
            issue(
                "1",
                body=record_body(finished=True),
                labels=("workpull:Done",),
            )
        ],
    )
    # WHEN / THEN
    assert backend.list_done(store, "Done") == ()
