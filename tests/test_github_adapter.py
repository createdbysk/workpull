"""Tests for the live GitHub adapter, against a fake GitHub layer.

No live GitHub call is made: operations run against an
in-memory store, and the hook entry points run against
the file-backed store in an isolated filesystem.
"""

import base64
import email.message
import hashlib
import io
import json
import os
import subprocess
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple, override

import pytest

from conftest import IsolatedFilesystem

ROOT = Path(__file__).resolve().parents[1]
ADAPTER_DIR = ROOT / "plugins" / "github_adapter"
sys.path.insert(0, str(ROOT))

from plugins.github_adapter import github_backend as backend

CONFIG = (
    'states = ["Backlog", "In Progress", "Done"]\n'
    "\n"
    "[wip_limits]\n"
    '"Backlog" = inf\n'
    '"In Progress" = 1\n'
    '"Done" = inf\n'
)


# The stamp core sends on every mutating hook call
# (design 029); existing scenarios use one fixed time.
AT = "2026-12-09T18:00:00.000000Z"


def entered(state: str, substate: str) -> backend.HistoryEntry:
    return backend.HistoryEntry(state=state, substate=substate, entered=AT)


class FakeGithubStore(backend.GithubStore):
    """In-memory GitHub layer: config text plus issues by number."""

    def __init__(self, config: str, issues: list[backend.Issue]) -> None:
        self._config = config
        self._issues = {issue.number: issue for issue in issues}
        self.project_statuses: dict[str, str] = {}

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
        if number not in self._issues:
            raise backend.AdapterFailure(f"unknown issue: {number}")
        self.project_statuses[number] = status


def make_store(numbers: list[str]) -> FakeGithubStore:
    return FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number=number,
                body=f"Body of {number}",
                labels=(),
                state="open",
                state_reason=None,
            )
            for number in numbers
        ],
    )


def record_of(store: FakeGithubStore, number: str) -> backend.Record:
    issue = store.get_issue(number)
    assert issue is not None
    record = backend.parse_record(issue.body)
    assert record is not None
    return record


class KeyBetweenCase(NamedTuple):
    case_name: str
    low_key: str | None
    high_key: str | None
    expected_key: str


def _key_between_case_id(case: KeyBetweenCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        KeyBetweenCase(
            case_name="no_neighbours",
            low_key=None,
            high_key=None,
            expected_key="5",
        ),
        KeyBetweenCase(
            case_name="after_last",
            low_key="5",
            high_key=None,
            expected_key="75",
        ),
        KeyBetweenCase(
            case_name="before_first",
            low_key=None,
            high_key="5",
            expected_key="25",
        ),
        KeyBetweenCase(
            case_name="between_neighbours",
            low_key="5",
            high_key="75",
            expected_key="625",
        ),
        KeyBetweenCase(
            case_name="between_close_neighbours",
            low_key="25",
            high_key="5",
            expected_key="375",
        ),
    ],
    ids=_key_between_case_id,
)
def test_key_between_computes_fractional_midpoint(case: KeyBetweenCase) -> None:
    # GIVEN
    expected = case.expected_key
    # WHEN
    actual = backend.key_between(case.low_key, case.high_key)
    # THEN
    assert actual == expected


def test_describe_prints_repository_config() -> None:
    # GIVEN
    store = make_store([])
    # WHEN
    actual = backend.describe_output(store)
    # THEN
    assert actual == CONFIG


CONFIG_PROJECT = "github_project = 3\n" + CONFIG

CONFIG_LANES_PROJECT = (
    'states = ["Backlog", "In Progress", "Done"]\n'
    'swimlanes = ["Bug", "Feature"]\n'
    'default_lane = "Feature"\n'
    "github_project = 3\n"
    "\n"
    "[wip_limits]\n"
    "Backlog = inf\n"
    '"In Progress" = 3\n'
    "Done = inf\n"
    "\n"
    "[lane_limits]\n"
    "Bug = 1\n"
    "Feature = 2\n"
)


def test_describe_omits_github_project_key() -> None:
    # GIVEN
    store = FakeGithubStore(CONFIG_PROJECT, [])
    # WHEN
    actual = backend.describe_output(store)
    # THEN
    assert actual == (
        'states = ["Backlog", "In Progress", "Done"]\n'
        "\n"
        "[wip_limits]\n"
        '"Backlog" = inf\n'
        '"In Progress" = 1\n'
        '"Done" = inf\n'
    )


def test_describe_omits_github_project_key_with_lanes() -> None:
    # GIVEN
    store = FakeGithubStore(CONFIG_LANES_PROJECT, [])
    # WHEN
    actual = backend.describe_output(store)
    # THEN
    assert actual == (
        'states = ["Backlog", "In Progress", "Done"]\n'
        'swimlanes = ["Bug", "Feature"]\n'
        'default_lane = "Feature"\n'
        "\n"
        "[wip_limits]\n"
        '"Backlog" = inf\n'
        '"In Progress" = 3\n'
        '"Done" = inf\n'
        "\n"
        "[lane_limits]\n"
        '"Bug" = 1\n'
        '"Feature" = 2\n'
    )


def test_describe_with_github_project_and_unknown_key_fails() -> None:
    # GIVEN
    store = FakeGithubStore("unknown_key = 1\n" + CONFIG_PROJECT, [])
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.describe_output(store)


CONFIG_CAPACITIES = (
    'states = ["Backlog", "In Progress", "Done"]\n'
    'swimlanes = ["Bug", "Feature"]\n'
    "\n"
    "[wip_limits]\n"
    "Backlog = inf\n"
    '"In Progress" = 2\n'
    "Done = inf\n"
    "\n"
    '[lane_capacities."In Progress"]\n'
    "Bug = 1\n"
    "Feature = 1\n"
    "\n"
    "[slack]\n"
    '"In Progress" = 1\n'
    "\n"
    '[lane_slack."In Progress"]\n'
    'Bug = { mode = "column" }\n'
    'Feature = { mode = "column" }\n'
)


def test_describe_renders_lane_capacities_and_slack() -> None:
    # GIVEN
    store = FakeGithubStore(CONFIG_CAPACITIES, [])
    # WHEN
    actual = backend.describe_output(store)
    # THEN
    assert actual == (
        'states = ["Backlog", "In Progress", "Done"]\n'
        'swimlanes = ["Bug", "Feature"]\n'
        "\n"
        "[wip_limits]\n"
        '"Backlog" = inf\n'
        '"In Progress" = 2\n'
        '"Done" = inf\n'
        "\n"
        '[lane_capacities."In Progress"]\n'
        '"Bug" = 1\n'
        '"Feature" = 1\n'
        "\n"
        "[slack]\n"
        '"In Progress" = 1\n'
        "\n"
        '[lane_slack."In Progress"]\n'
        '"Bug" = {"mode" = "column"}\n'
        '"Feature" = {"mode" = "column"}\n'
    )


class DescribeCapacitiesMalformedCase(NamedTuple):
    case_name: str
    config: str


def _describe_capacities_malformed_case_id(
    case: DescribeCapacitiesMalformedCase,
) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        DescribeCapacitiesMalformedCase(
            case_name="lane_capacities_not_a_table",
            config=CONFIG_CAPACITIES.replace(
                '[lane_capacities."In Progress"]\n' "Bug = 1\n" "Feature = 1\n",
                "",
            ).replace(
                'swimlanes = ["Bug", "Feature"]\n',
                'swimlanes = ["Bug", "Feature"]\nlane_capacities = 1\n',
            ),
        ),
        DescribeCapacitiesMalformedCase(
            case_name="lane_capacities_state_not_a_table",
            config=CONFIG_CAPACITIES.replace(
                '[lane_capacities."In Progress"]\n' "Bug = 1\n" "Feature = 1\n",
                '[lane_capacities]\n"In Progress" = 1\n',
            ),
        ),
        DescribeCapacitiesMalformedCase(
            case_name="slack_not_a_table",
            config=CONFIG_CAPACITIES.replace(
                "[slack]\n" '"In Progress" = 1\n',
                "",
            ).replace(
                'swimlanes = ["Bug", "Feature"]\n',
                'swimlanes = ["Bug", "Feature"]\nslack = 1\n',
            ),
        ),
    ],
    ids=_describe_capacities_malformed_case_id,
)
def test_describe_with_malformed_lane_capacities_fails(
    case: DescribeCapacitiesMalformedCase,
) -> None:
    # GIVEN
    store = FakeGithubStore(case.config, [])
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.describe_output(store)


class DescribeMalformedCase(NamedTuple):
    case_name: str
    config: str


def _describe_malformed_case_id(case: DescribeMalformedCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        DescribeMalformedCase(
            case_name="transitions_table",
            config=(
                "github_project = 3\n"
                'states = ["Backlog", "Done"]\n'
                "\n"
                "[transitions]\n"
                'Backlog = "Done"\n'
                "\n"
                "[wip_limits]\n"
                "Backlog = inf\n"
                "Done = inf\n"
            ),
        ),
        DescribeMalformedCase(
            case_name="states_not_a_list",
            config=(
                "github_project = 3\n"
                'states = "Backlog"\n'
                "\n"
                "[wip_limits]\n"
                "Backlog = inf\n"
            ),
        ),
        DescribeMalformedCase(
            case_name="lane_limits_not_a_table",
            config=(
                "github_project = 3\n"
                'states = ["Backlog", "Done"]\n'
                'swimlanes = ["Bug"]\n'
                "lane_limits = 1\n"
                "\n"
                "[wip_limits]\n"
                "Backlog = inf\n"
                "Done = inf\n"
            ),
        ),
    ],
    ids=_describe_malformed_case_id,
)
def test_describe_with_github_project_and_malformed_config_fails(
    case: DescribeMalformedCase,
) -> None:
    # GIVEN
    store = FakeGithubStore(case.config, [])
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.describe_output(store)


def test_adopt_appends_record_and_first_state_label() -> None:
    # GIVEN
    store = make_store(["1"])
    # WHEN
    adopted = backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    issue = store.get_issue("1")
    # THEN
    assert adopted == "1"
    assert issue is not None
    assert issue.labels == ("workpull:Backlog",)
    assert issue.body == (
        "Body of 1\n"
        "\n"
        "<!-- workpull:record:start -->\n"
        "```toml\n"
        'key = "5"\n'
        "[[history]]\n"
        'state = "Backlog"\n'
        'substate = "wait"\n'
        'entered = "2026-12-09T18:00:00.000000Z"\n'
        "```\n"
        "<!-- workpull:record:end -->\n"
    )
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=False,
        token_hash=None,
        history=(entered("Backlog", "wait"),),
    )


def test_adopt_second_ticket_gets_key_after_first() -> None:
    # GIVEN
    store = make_store(["1", "2"])
    # WHEN
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    backend.adopt_ticket(store, "2", None, "WORKPULL_NO_LANE", None, AT)
    # THEN
    assert record_of(store, "1").key == "5"
    assert record_of(store, "2").key == "75"


def test_adopt_after_a_ticket_closes_does_not_reuse_its_key() -> None:
    # GIVEN
    store = make_store(["1", "2", "3", "4", "5", "6"])
    for number in ["1", "2", "3", "4", "5"]:
        backend.adopt_ticket(store, number, None, "WORKPULL_NO_LANE", None, AT)
    closed = store.get_issue("5")
    assert closed is not None
    store.update_issue(
        backend.Issue(
            number=closed.number,
            body=closed.body,
            labels=closed.labels,
            state="closed",
            state_reason="completed",
        )
    )
    # WHEN
    backend.adopt_ticket(store, "6", None, "WORKPULL_NO_LANE", None, AT)
    # THEN
    keys = [record_of(store, number).key for number in ["1", "2", "3", "4", "5", "6"]]
    assert keys == ["5", "75", "875", "9375", "96875", "984375"]
    assert len(set(keys)) == len(keys)


def test_adopt_many_tickets_rebalances_keys_that_grow_too_long() -> None:
    # GIVEN
    numbers = [str(index + 1) for index in range(60)]
    store = make_store(numbers)
    # WHEN
    for number in numbers:
        backend.adopt_ticket(store, number, None, "WORKPULL_NO_LANE", None, AT)
    keys = [record_of(store, number).key for number in numbers]
    claimed = [backend.claim_ticket(store, "Backlog", AT).ticket for _ in numbers]
    # THEN
    assert max(len(key) for key in keys) <= 24
    assert len(set(keys)) == len(numbers)
    assert claimed == numbers


def test_adopt_rebalance_does_not_reuse_a_closed_ticket_key() -> None:
    # GIVEN
    numbers = [str(index + 1) for index in range(25)]
    store = make_store(numbers + ["26"])
    for number in numbers[:24]:
        backend.adopt_ticket(store, number, None, "WORKPULL_NO_LANE", None, AT)
    closed = store.get_issue("26")
    assert closed is not None
    store.update_issue(
        backend.Issue(
            number=closed.number,
            body=(
                "Body of 26\n"
                "\n"
                "<!-- workpull:record:start -->\n"
                "```toml\n"
                'key = "03"\n'
                "finished = true\n"
                "```\n"
                "<!-- workpull:record:end -->\n"
            ),
            labels=("workpull:Done",),
            state="closed",
            state_reason="completed",
        )
    )
    # WHEN
    backend.adopt_ticket(store, "25", None, "WORKPULL_NO_LANE", None, AT)
    # THEN
    keys = [record_of(store, number).key for number in numbers + ["26"]]
    assert max(len(key) for key in keys) <= 24
    assert len(set(keys)) == len(keys)


def test_adopt_rebalance_preserves_claims_and_finished_states() -> None:
    # GIVEN
    numbers = [str(index + 1) for index in range(60)]
    store = make_store(numbers)
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    backend.adopt_ticket(store, "2", None, "WORKPULL_NO_LANE", None, AT)
    first_claim = backend.claim_ticket(store, "Backlog", AT)
    second_claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "2", second_claim.token, AT)
    first_hash = hashlib.sha256(first_claim.token.encode()).hexdigest()
    # WHEN
    for number in numbers[2:]:
        backend.adopt_ticket(store, number, None, "WORKPULL_NO_LANE", None, AT)
    keys = [record_of(store, number).key for number in numbers]
    first_issue = store.get_issue("1")
    second_issue = store.get_issue("2")
    # THEN
    assert max(len(key) for key in keys) <= 24
    assert len(set(keys)) == len(numbers)
    assert record_of(store, "1").finished is False
    assert record_of(store, "1").token_hash == first_hash
    assert record_of(store, "2").finished is True
    assert record_of(store, "2").token_hash is None
    assert first_issue is not None
    assert first_issue.labels == ("workpull:Backlog",)
    assert second_issue is not None
    assert second_issue.labels == ("workpull:Backlog",)
    assert backend.list_done(store, "In Progress") == ("2",)
    # The rebalance rewrites keys, never history: every
    # ticket's intervals survive it unchanged.
    assert backend.get_times(store, "1") == (
        backend.Interval("Backlog", "wait", AT, AT),
        backend.Interval("Backlog", "in_work", AT, None),
    )
    assert backend.get_times(store, "2") == (
        backend.Interval("Backlog", "wait", AT, AT),
        backend.Interval("Backlog", "in_work", AT, AT),
        backend.Interval("Backlog", "done", AT, None),
    )
    assert [backend.get_times(store, number) for number in numbers[2:]] == [
        (backend.Interval("Backlog", "wait", AT, None),)
    ] * len(numbers[2:])
    assert backend.stop_ticket(store, "1", first_claim.token, AT) == "1"


class AdoptFailureCase(NamedTuple):
    case_name: str
    pre_adopted: str | None
    ticket: str
    expected_labels: tuple[str, ...]
    expected_body: str
    expected_record: backend.Record | None


def _adopt_failure_case_id(case: AdoptFailureCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        AdoptFailureCase(
            case_name="already_adopted",
            pre_adopted="1",
            ticket="1",
            expected_labels=("workpull:Backlog",),
            expected_body=(
                "Body of 1\n"
                "\n"
                "<!-- workpull:record:start -->\n"
                "```toml\n"
                'key = "5"\n'
                "[[history]]\n"
                'state = "Backlog"\n'
                'substate = "wait"\n'
                'entered = "2026-12-09T18:00:00.000000Z"\n'
                "```\n"
                "<!-- workpull:record:end -->\n"
            ),
            expected_record=backend.Record(
                key="5",
                finished=False,
                token_hash=None,
                history=(entered("Backlog", "wait"),),
            ),
        ),
        AdoptFailureCase(
            case_name="unknown_issue",
            pre_adopted=None,
            ticket="9",
            expected_labels=(),
            expected_body="Body of 1",
            expected_record=None,
        ),
    ],
    ids=_adopt_failure_case_id,
)
def test_adopt_failures_change_nothing(case: AdoptFailureCase) -> None:
    # GIVEN
    store = make_store(["1"])
    if case.pre_adopted is not None:
        backend.adopt_ticket(
            store, case.pre_adopted, None, "WORKPULL_NO_LANE", None, AT
        )
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.adopt_ticket(store, case.ticket, None, "WORKPULL_NO_LANE", None, AT)
    issue = store.get_issue("1")
    assert issue is not None
    assert issue.labels == case.expected_labels
    assert issue.body == case.expected_body
    assert backend.parse_record(issue.body) == case.expected_record


class AdoptClosedCase(NamedTuple):
    case_name: str
    state_reason: str
    to_state: str | None


def _adopt_closed_case_id(case: AdoptClosedCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        AdoptClosedCase(
            case_name="closed_completed_first_state_call",
            state_reason="completed",
            to_state=None,
        ),
        AdoptClosedCase(
            case_name="closed_not_planned_terminal_call",
            state_reason="not_planned",
            to_state="Done",
        ),
    ],
    ids=_adopt_closed_case_id,
)
def test_adopt_closed_issue_enters_terminal_state(case: AdoptClosedCase) -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=(),
                state="closed",
                state_reason=case.state_reason,
            )
        ],
    )
    # WHEN
    adopted = backend.adopt_ticket(
        store, "1", case.to_state, "WORKPULL_NO_LANE", None, AT
    )
    issue = store.get_issue("1")
    # THEN
    assert adopted == "1"
    assert issue is not None
    assert issue.labels == ("workpull:Done",)
    assert issue.state == "closed"
    assert issue.state_reason == case.state_reason
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=False,
        token_hash=None,
        history=(entered("Done", "wait"),),
    )
    assert backend.get_state(store, "1") == "Done"


def test_adopt_closed_issue_with_terminal_label_enters_terminal_state() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=("workpull:Done",),
                state="closed",
                state_reason="completed",
            )
        ],
    )
    # WHEN
    adopted = backend.adopt_ticket(store, "1", "Done", "WORKPULL_NO_LANE", None, AT)
    issue = store.get_issue("1")
    # THEN
    assert adopted == "1"
    assert issue is not None
    assert issue.labels == ("workpull:Done",)
    assert issue.state == "closed"
    assert issue.state_reason == "completed"
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=False,
        token_hash=None,
        history=(entered("Done", "wait"),),
    )


class AdoptClosedRefusalCase(NamedTuple):
    case_name: str
    labels: tuple[str, ...]
    to_state: str | None


def _adopt_closed_refusal_case_id(case: AdoptClosedRefusalCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        AdoptClosedRefusalCase(
            case_name="closed_nonterminal_label",
            labels=("workpull:In Progress",),
            to_state="In Progress",
        ),
        AdoptClosedRefusalCase(
            case_name="closed_wrong_to_state",
            labels=(),
            to_state="Backlog",
        ),
    ],
    ids=_adopt_closed_refusal_case_id,
)
def test_adopt_closed_issue_refusals_write_nothing(
    case: AdoptClosedRefusalCase,
) -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=case.labels,
                state="closed",
                state_reason="completed",
            )
        ],
    )
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.adopt_ticket(store, "1", case.to_state, "WORKPULL_NO_LANE", None, AT)
    issue = store.get_issue("1")
    assert issue is not None
    assert issue.labels == case.labels
    assert issue.body == "Body of 1"
    assert backend.parse_record(issue.body) is None


def test_adopt_closed_already_adopted_issue_fails() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    adopted = store.get_issue("1")
    assert adopted is not None
    store.update_issue(
        backend.Issue(
            number=adopted.number,
            body=adopted.body,
            labels=adopted.labels,
            state="closed",
            state_reason="completed",
        )
    )
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.adopt_ticket(store, "1", "Done", "WORKPULL_NO_LANE", None, AT)
    assert record_of(store, "1").key == "5"


def test_adopt_in_progress_into_terminal_state_closes_issue_as_completed() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=("workpull:Done",),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN
    adopted = backend.adopt_ticket(store, "1", "Done", "WORKPULL_NO_LANE", None, AT)
    issue = store.get_issue("1")
    # THEN
    assert adopted == "1"
    assert issue is not None
    assert issue.state == "closed"
    assert issue.state_reason == "completed"
    assert backend.get_state(store, "1") == "Done"
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=False,
        token_hash=None,
        history=(entered("Done", "wait"),),
    )


def test_adopt_in_progress_issue_enters_label_state() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number="1", body="Body of 1", labels=(), state="open", state_reason=None
            ),
            backend.Issue(
                number="2",
                body="Body of 2",
                labels=("workpull:In Progress",),
                state="open",
                state_reason=None,
            ),
        ],
    )
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    # WHEN
    adopted = backend.adopt_ticket(
        store, "2", "In Progress", "WORKPULL_NO_LANE", None, AT
    )
    issue = store.get_issue("2")
    # THEN
    assert adopted == "2"
    assert issue is not None
    assert issue.labels == ("workpull:In Progress",)
    assert record_of(store, "2") == backend.Record(
        key="75",
        finished=False,
        token_hash=None,
        history=(entered("In Progress", "wait"),),
    )
    assert backend.get_state(store, "2") == "In Progress"
    assert backend.count_state(store, "In Progress") == backend.StateCount(
        count=1, lanes=()
    )
    claim = backend.claim_ticket(store, "In Progress", AT)
    assert claim.ticket == "2"


def test_adopt_first_state_label_only_issue_adds_record_only() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=("workpull:Backlog",),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN
    adopted = backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    issue = store.get_issue("1")
    # THEN
    assert adopted == "1"
    assert issue is not None
    assert issue.labels == ("workpull:Backlog",)
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=False,
        token_hash=None,
        history=(entered("Backlog", "wait"),),
    )


class AdoptInProgressFailureCase(NamedTuple):
    case_name: str
    labels: tuple[str, ...]
    to_state: str | None


def _adopt_in_progress_failure_case_id(case: AdoptInProgressFailureCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        AdoptInProgressFailureCase(
            case_name="non_first_label_without_to_state",
            labels=("workpull:In Progress",),
            to_state=None,
        ),
        AdoptInProgressFailureCase(
            case_name="to_state_does_not_match_label",
            labels=("workpull:In Progress",),
            to_state="Done",
        ),
        AdoptInProgressFailureCase(
            case_name="to_state_without_label",
            labels=(),
            to_state="In Progress",
        ),
    ],
    ids=_adopt_in_progress_failure_case_id,
)
def test_adopt_in_progress_failures_change_nothing(
    case: AdoptInProgressFailureCase,
) -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=case.labels,
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.adopt_ticket(store, "1", case.to_state, "WORKPULL_NO_LANE", None, AT)
    issue = store.get_issue("1")
    assert issue is not None
    assert issue.labels == case.labels
    assert issue.body == "Body of 1"
    assert backend.parse_record(issue.body) is None


def test_adopt_already_adopted_issue_with_to_state_fails() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.adopt_ticket(store, "1", "Backlog", "WORKPULL_NO_LANE", None, AT)
    assert record_of(store, "1").key == "5"


def test_count_and_get_state_of_label_only_issue() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=("workpull:In Progress",),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN / THEN
    assert backend.get_state(store, "1") == "In Progress"
    assert backend.count_state(store, "In Progress") == backend.StateCount(
        count=0, lanes=()
    )


def test_claim_and_list_done_skip_label_only_issue() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number="1", body="Body of 1", labels=(), state="open", state_reason=None
            ),
            backend.Issue(
                number="2",
                body="Body of 2",
                labels=("workpull:In Progress",),
                state="open",
                state_reason=None,
            ),
        ],
    )
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", claim.token, AT)
    # WHEN / THEN
    assert backend.list_done(store, "In Progress") == ("1",)
    with pytest.raises(backend.AdapterFailure):
        backend.claim_ticket(store, "In Progress", AT)


def test_adopt_in_progress_rebalances_keys_that_grow_too_long() -> None:
    # GIVEN
    numbers = [str(index + 1) for index in range(24)]
    store = FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number=number,
                body=f"Body of {number}",
                labels=(),
                state="open",
                state_reason=None,
            )
            for number in numbers
        ]
        + [
            backend.Issue(
                number="25",
                body="Body of 25",
                labels=("workpull:In Progress",),
                state="open",
                state_reason=None,
            )
        ],
    )
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    backend.adopt_ticket(store, "2", None, "WORKPULL_NO_LANE", None, AT)
    first_claim = backend.claim_ticket(store, "Backlog", AT)
    second_claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "2", second_claim.token, AT)
    first_hash = hashlib.sha256(first_claim.token.encode()).hexdigest()
    for number in numbers[2:]:
        backend.adopt_ticket(store, number, None, "WORKPULL_NO_LANE", None, AT)
    # WHEN
    backend.adopt_ticket(store, "25", "In Progress", "WORKPULL_NO_LANE", None, AT)
    keys = [record_of(store, number).key for number in numbers + ["25"]]
    first_issue = store.get_issue("1")
    second_issue = store.get_issue("2")
    issue = store.get_issue("25")
    # THEN
    assert max(len(key) for key in keys) <= 24
    assert len(set(keys)) == 25
    assert record_of(store, "1").finished is False
    assert record_of(store, "1").token_hash == first_hash
    assert record_of(store, "2").finished is True
    assert record_of(store, "2").token_hash is None
    assert first_issue is not None
    assert first_issue.labels == ("workpull:Backlog",)
    assert second_issue is not None
    assert second_issue.labels == ("workpull:Backlog",)
    assert backend.list_done(store, "In Progress") == ("2",)
    assert backend.stop_ticket(store, "1", first_claim.token, AT) == "1"
    assert issue is not None
    assert issue.labels == ("workpull:In Progress",)
    claim = backend.claim_ticket(store, "In Progress", AT)
    assert claim.ticket == "25"


def test_discard_then_adopt_reuses_key_value_but_keeps_claim_order() -> None:
    # GIVEN
    store = make_store(["1", "2", "3"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    backend.adopt_ticket(store, "2", None, "WORKPULL_NO_LANE", None, AT)
    first_claim = backend.claim_ticket(store, "Backlog", AT)
    second_claim = backend.claim_ticket(store, "Backlog", AT)
    backend.discard_ticket(store, "2", second_claim.token, AT)
    # WHEN
    backend.adopt_ticket(store, "3", None, "WORKPULL_NO_LANE", None, AT)
    backend.stop_ticket(store, "1", first_claim.token, AT)
    claimed = [
        backend.claim_ticket(store, "Backlog", AT).ticket,
        backend.claim_ticket(store, "Backlog", AT).ticket,
    ]
    # THEN
    assert record_of(store, "3").key == "75"
    assert claimed == ["1", "3"]


def test_claim_picks_highest_priority_and_stores_only_token_hash() -> None:
    # GIVEN
    store = make_store(["1", "2"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    backend.adopt_ticket(store, "2", None, "WORKPULL_NO_LANE", None, AT)
    # WHEN
    claim = backend.claim_ticket(store, "Backlog", AT)
    issue = store.get_issue("1")
    # THEN
    assert claim.ticket == "1"
    assert claim.token != ""
    assert issue is not None
    expected_hash = hashlib.sha256(claim.token.encode()).hexdigest()
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=False,
        token_hash=expected_hash,
        history=(
            entered("Backlog", "wait"),
            entered("Backlog", "in_work"),
        ),
    )
    assert claim.token not in issue.body
    assert record_of(store, "2").token_hash is None


def test_claim_includes_done_tickets_in_priority_order() -> None:
    # GIVEN
    store = make_store(["1", "2", "3"])
    for number in ("1", "2", "3"):
        backend.adopt_ticket(store, number, None, "WORKPULL_NO_LANE", None, AT)
    first = backend.claim_ticket(store, "Backlog", AT)
    second = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "2", second.token, AT)
    # WHEN
    third = backend.claim_ticket(store, "Backlog", AT)
    fourth = backend.claim_ticket(store, "Backlog", AT)
    # THEN
    assert first.ticket == "1"
    assert second.ticket == "2"
    # Ticket 2 is done and unclaimed, ahead of ticket 3
    # in priority order, so it is claimed next.
    assert third.ticket == "2"
    assert fourth.ticket == "3"


def test_claim_with_no_available_ticket_fails() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    backend.claim_ticket(store, "Backlog", AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.claim_ticket(store, "Backlog", AT)


def test_stop_with_wrong_token_fails_and_keeps_claim() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.stop_ticket(store, "1", "wrong-token", AT)
    assert (
        record_of(store, "1").token_hash
        == hashlib.sha256(claim.token.encode()).hexdigest()
    )


def test_stop_clears_only_the_claim() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    # WHEN
    released = backend.stop_ticket(store, "1", claim.token, AT)
    issue = store.get_issue("1")
    # THEN
    assert released == "1"
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=False,
        token_hash=None,
        history=(
            entered("Backlog", "wait"),
            entered("Backlog", "in_work"),
            entered("Backlog", "wait"),
        ),
    )
    assert issue is not None
    assert issue.labels == ("workpull:Backlog",)
    reclaimed = backend.claim_ticket(store, "Backlog", AT)
    assert reclaimed.ticket == "1"


def test_finish_with_wrong_token_fails_and_changes_nothing() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.finish_ticket(store, "1", "wrong-token", AT)
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=False,
        token_hash=hashlib.sha256(claim.token.encode()).hexdigest(),
        history=(
            entered("Backlog", "wait"),
            entered("Backlog", "in_work"),
        ),
    )


def test_finish_marks_finished_and_ends_claim() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    # WHEN
    moved = backend.finish_ticket(store, "1", claim.token, AT)
    issue = store.get_issue("1")
    # THEN
    assert moved == "1"
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=True,
        token_hash=None,
        history=(
            entered("Backlog", "wait"),
            entered("Backlog", "in_work"),
            entered("Backlog", "done"),
        ),
    )
    assert issue is not None
    assert issue.labels == ("workpull:Backlog",)
    # A finished ticket is still in its own state until
    # the system pulls it downstream.
    assert backend.get_state(store, "1") == "Backlog"
    assert backend.count_state(store, "Backlog") == backend.StateCount(
        count=1, lanes=()
    )
    assert backend.count_state(store, "In Progress") == backend.StateCount(
        count=0, lanes=()
    )


def test_finish_on_finished_ticket_fails() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", claim.token, AT)
    done_claim = backend.claim_ticket(store, "Backlog", AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.finish_ticket(store, "1", done_claim.token, AT)
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=True,
        token_hash=hashlib.sha256(done_claim.token.encode()).hexdigest(),
        history=(
            entered("Backlog", "wait"),
            entered("Backlog", "in_work"),
            entered("Backlog", "done"),
        ),
    )


def test_stop_on_finished_ticket_fails() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", claim.token, AT)
    done_claim = backend.claim_ticket(store, "Backlog", AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.stop_ticket(store, "1", done_claim.token, AT)
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=True,
        token_hash=hashlib.sha256(done_claim.token.encode()).hexdigest(),
        history=(
            entered("Backlog", "wait"),
            entered("Backlog", "in_work"),
            entered("Backlog", "done"),
        ),
    )


def test_release_clears_claim_and_returns_ticket_to_wait() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    backend.claim_ticket(store, "Backlog", AT)
    # WHEN
    released = backend.release_ticket(store, "1", AT)
    issue = store.get_issue("1")
    # THEN
    assert released == "1"
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=False,
        token_hash=None,
        history=(
            entered("Backlog", "wait"),
            entered("Backlog", "in_work"),
            entered("Backlog", "wait"),
        ),
    )
    assert issue is not None
    assert issue.labels == ("workpull:Backlog",)
    reclaimed = backend.claim_ticket(store, "Backlog", AT)
    assert reclaimed.ticket == "1"


def test_release_on_unclaimed_ticket_fails_and_changes_nothing() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.release_ticket(store, "1", AT)
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=False,
        token_hash=None,
        history=(entered("Backlog", "wait"),),
    )
    # A second release refuses the same way: release
    # is safe to run once, and only once.
    with pytest.raises(backend.AdapterFailure):
        backend.release_ticket(store, "1", AT)


def test_release_on_finished_claimed_ticket_keeps_done() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", claim.token, AT)
    done_claim = backend.claim_ticket(store, "Backlog", AT)
    # WHEN
    released = backend.release_ticket(store, "1", AT)
    # THEN
    assert released == "1"
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=True,
        token_hash=None,
        history=(
            entered("Backlog", "wait"),
            entered("Backlog", "in_work"),
            entered("Backlog", "done"),
        ),
    )


class OldTokenCase(NamedTuple):
    case_name: str
    act: Callable[[FakeGithubStore, str, str, str], str]


def _old_token_case_id(case: OldTokenCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        OldTokenCase(case_name="finish", act=backend.finish_ticket),
        OldTokenCase(case_name="stop", act=backend.stop_ticket),
        OldTokenCase(case_name="continue", act=backend.continue_ticket),
        OldTokenCase(case_name="discard", act=backend.discard_ticket),
    ],
    ids=_old_token_case_id,
)
def test_old_token_cannot_act_after_release(case: OldTokenCase) -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    backend.release_ticket(store, "1", AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match="token does not match the claim"):
        case.act(store, "1", claim.token, AT)
    assert record_of(store, "1").token_hash is None


def test_release_unknown_ticket_fails() -> None:
    # GIVEN
    store = make_store(["1"])
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.release_ticket(store, "9", AT)


def test_run_release_against_file_store(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        write_file_store(["1"])
        base_env = {"WORKPULL_GITHUB_STATE_FILE": "github_state.json"}
        adopt_env = dict(base_env)
        adopt_env["WORKPULL_TICKET"] = "1"
        adopt_env["WORKPULL_LANE"] = "WORKPULL_NO_LANE"
        adopt_env["WORKPULL_TIMESTAMP"] = AT
        backend.run_adopt(adopt_env)
        claim_env = dict(base_env)
        claim_env["WORKPULL_STATE"] = "Backlog"
        claim_env["WORKPULL_TIMESTAMP"] = AT
        backend.run_claim_ticket(claim_env)
        release_env = dict(base_env)
        release_env["WORKPULL_TICKET"] = "1"
        release_env["WORKPULL_TIMESTAMP"] = AT
        # WHEN
        released = backend.run_release(release_env)
        refused = backend.run_release(release_env)
        claim_code, _ = backend.run_claim_ticket(claim_env)
    # THEN
    assert released == (0, "1\n")
    assert refused == (1, "")
    assert claim_code == 0


def test_run_release_with_missing_context_fails() -> None:
    # GIVEN
    env = {"WORKPULL_GITHUB_STATE_FILE": "github_state.json"}
    # WHEN
    actual = backend.run_release(env)
    # THEN
    assert actual == (1, "")


def test_continue_returns_finished_ticket_to_work_keeping_claim() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", claim.token, AT)
    done_claim = backend.claim_ticket(store, "Backlog", AT)
    # WHEN
    continued = backend.continue_ticket(store, "1", done_claim.token, AT)
    # THEN
    assert continued == "1"
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=False,
        token_hash=hashlib.sha256(done_claim.token.encode()).hexdigest(),
        history=(
            entered("Backlog", "wait"),
            entered("Backlog", "in_work"),
            entered("Backlog", "done"),
            entered("Backlog", "in_work"),
        ),
    )
    assert backend.list_done(store, "In Progress") == ()


def test_continue_on_unfinished_ticket_fails() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.continue_ticket(store, "1", claim.token, AT)
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=False,
        token_hash=hashlib.sha256(claim.token.encode()).hexdigest(),
        history=(
            entered("Backlog", "wait"),
            entered("Backlog", "in_work"),
        ),
    )


def test_continue_with_wrong_token_fails_and_changes_nothing() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", claim.token, AT)
    done_claim = backend.claim_ticket(store, "Backlog", AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.continue_ticket(store, "1", "wrong-token", AT)
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=True,
        token_hash=hashlib.sha256(done_claim.token.encode()).hexdigest(),
        history=(
            entered("Backlog", "wait"),
            entered("Backlog", "in_work"),
            entered("Backlog", "done"),
        ),
    )


def test_system_move_swaps_label_and_clears_finished() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", claim.token, AT)
    # WHEN
    moved = backend.system_move(store, "1", "In Progress", AT)
    issue = store.get_issue("1")
    # THEN
    assert moved == "1"
    assert issue is not None
    assert issue.labels == ("workpull:In Progress",)
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=False,
        token_hash=None,
        history=(
            entered("Backlog", "wait"),
            entered("Backlog", "in_work"),
            entered("Backlog", "done"),
            entered("In Progress", "wait"),
        ),
    )
    assert backend.get_state(store, "1") == "In Progress"
    assert backend.count_state(store, "In Progress") == backend.StateCount(
        count=1, lanes=()
    )


def test_system_move_into_terminal_state_closes_issue_as_completed() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    first_claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", first_claim.token, AT)
    backend.system_move(store, "1", "In Progress", AT)
    second_claim = backend.claim_ticket(store, "In Progress", AT)
    backend.finish_ticket(store, "1", second_claim.token, AT)
    # WHEN
    moved = backend.system_move(store, "1", "Done", AT)
    issue = store.get_issue("1")
    # THEN
    assert moved == "1"
    assert issue is not None
    assert issue.labels == ("workpull:Done",)
    assert issue.state == "closed"
    assert issue.state_reason == "completed"
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=False,
        token_hash=None,
        history=(
            entered("Backlog", "wait"),
            entered("Backlog", "in_work"),
            entered("Backlog", "done"),
            entered("In Progress", "wait"),
            entered("In Progress", "in_work"),
            entered("In Progress", "done"),
            entered("Done", "wait"),
        ),
    )
    assert backend.get_state(store, "1") == "Done"
    assert backend.count_state(store, "Done") == backend.StateCount(count=0, lanes=())
    assert backend.count_state(store, "In Progress") == backend.StateCount(
        count=0, lanes=()
    )


def test_system_move_into_non_terminal_state_keeps_issue_open() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", claim.token, AT)
    # WHEN
    moved = backend.system_move(store, "1", "In Progress", AT)
    issue = store.get_issue("1")
    # THEN
    assert moved == "1"
    assert issue is not None
    assert issue.state == "open"
    assert issue.state_reason is None


def make_project_store(numbers: list[str]) -> FakeGithubStore:
    return FakeGithubStore(
        CONFIG_PROJECT,
        [
            backend.Issue(
                number=number,
                body=f"Body of {number}",
                labels=(),
                state="open",
                state_reason=None,
            )
            for number in numbers
        ],
    )


def test_system_move_into_in_progress_sets_project_status() -> None:
    # GIVEN
    store = make_project_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", claim.token, AT)
    # WHEN
    moved = backend.system_move(store, "1", "In Progress", AT)
    # THEN
    assert moved == "1"
    assert store.project_statuses == {"1": "In Progress"}
    assert backend.get_state(store, "1") == "In Progress"


def test_system_move_into_in_progress_without_project_config_sets_no_status() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", claim.token, AT)
    # WHEN
    moved = backend.system_move(store, "1", "In Progress", AT)
    # THEN
    assert moved == "1"
    assert store.project_statuses == {}


def test_system_move_into_terminal_state_sets_no_project_status() -> None:
    # GIVEN
    store = make_project_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    first_claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", first_claim.token, AT)
    backend.system_move(store, "1", "In Progress", AT)
    second_claim = backend.claim_ticket(store, "In Progress", AT)
    backend.finish_ticket(store, "1", second_claim.token, AT)
    # WHEN
    moved = backend.system_move(store, "1", "Done", AT)
    issue = store.get_issue("1")
    # THEN
    assert moved == "1"
    assert store.project_statuses == {"1": "In Progress"}
    assert issue is not None
    assert issue.state == "closed"


def test_adopt_in_progress_into_in_progress_sets_project_status() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_PROJECT,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=("workpull:In Progress",),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN
    adopted = backend.adopt_ticket(
        store, "1", "In Progress", "WORKPULL_NO_LANE", None, AT
    )
    # THEN
    assert adopted == "1"
    assert store.project_statuses == {"1": "In Progress"}


def test_system_move_into_in_progress_with_malformed_project_config_fails() -> None:
    # GIVEN
    store = FakeGithubStore(
        'github_project = "three"\n' + CONFIG,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=(),
                state="open",
                state_reason=None,
            )
        ],
    )
    # Declaration is the gate (design 035): a project
    # that is not a number refuses at config read time,
    # on the first operation, not only when a ticket
    # enters In Progress.
    with pytest.raises(backend.AdapterFailure):
        backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    issue = store.get_issue("1")
    assert issue is not None
    assert issue.labels == ()
    assert store.project_statuses == {}


def test_system_move_for_unfinished_ticket_fails() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.system_move(store, "1", "In Progress", AT)


def test_system_move_to_wrong_next_state_fails() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", claim.token, AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.system_move(store, "1", "Done", AT)
    issue = store.get_issue("1")
    assert issue is not None
    assert issue.labels == ("workpull:Backlog",)
    assert record_of(store, "1") == backend.Record(
        key="5",
        finished=True,
        token_hash=None,
        history=(
            entered("Backlog", "wait"),
            entered("Backlog", "in_work"),
            entered("Backlog", "done"),
        ),
    )


def test_system_move_of_claimed_done_ticket_fails() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", claim.token, AT)
    backend.claim_ticket(store, "Backlog", AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.system_move(store, "1", "In Progress", AT)
    issue = store.get_issue("1")
    assert issue is not None
    assert issue.labels == ("workpull:Backlog",)


def test_discard_with_wrong_token_fails_and_changes_nothing() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    backend.claim_ticket(store, "Backlog", AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.discard_ticket(store, "1", "wrong-token", AT)
    issue = store.get_issue("1")
    assert issue is not None
    assert issue.labels == ("workpull:Backlog",)
    assert backend.parse_record(issue.body) is not None


def test_discard_removes_record_and_label_together() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    # WHEN
    discarded = backend.discard_ticket(store, "1", claim.token, AT)
    issue = store.get_issue("1")
    # THEN
    assert discarded == "1"
    assert issue is not None
    assert issue.labels == ()
    assert issue.body == "Body of 1"
    assert backend.count_state(store, "Backlog") == backend.StateCount(
        count=0, lanes=()
    )
    assert backend.get_state(store, "1") == "Done"
    with pytest.raises(backend.AdapterFailure):
        backend.stop_ticket(store, "1", claim.token, AT)


def test_discard_closes_issue_as_not_planned() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    # WHEN
    discarded = backend.discard_ticket(store, "1", claim.token, AT)
    issue = store.get_issue("1")
    # THEN
    assert discarded == "1"
    assert issue is not None
    assert issue.state == "closed"
    assert issue.state_reason == "not_planned"
    assert issue.labels == ()
    assert backend.parse_record(issue.body) is None


def test_get_state_of_unadopted_ticket_fails() -> None:
    # GIVEN
    store = make_store(["1"])
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.get_state(store, "1")


class GetStateClosedCase(NamedTuple):
    case_name: str
    state_reason: str


def _get_state_closed_case_id(case: GetStateClosedCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        GetStateClosedCase(case_name="closed_completed", state_reason="completed"),
        GetStateClosedCase(case_name="closed_not_planned", state_reason="not_planned"),
    ],
    ids=_get_state_closed_case_id,
)
def test_get_state_of_closed_unadopted_issue_reports_terminal(
    case: GetStateClosedCase,
) -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=(),
                state="closed",
                state_reason=case.state_reason,
            )
        ],
    )
    # WHEN / THEN
    assert backend.get_state(store, "1") == "Done"


def test_list_done_returns_priority_order() -> None:
    # GIVEN
    store = make_store(["1", "2", "3"])
    for number in ("1", "2", "3"):
        backend.adopt_ticket(store, number, None, "WORKPULL_NO_LANE", None, AT)
    claims = [backend.claim_ticket(store, "Backlog", AT) for _ in ("1", "2", "3")]
    for claim in claims:
        backend.finish_ticket(store, claim.ticket, claim.token, AT)
    # WHEN
    done = backend.list_done(store, "In Progress")
    # THEN
    assert done == ("1", "2", "3")
    assert backend.list_done(store, "Done") == ()


def test_list_done_skips_claimed_done_tickets() -> None:
    # GIVEN
    store = make_store(["1", "2"])
    for number in ("1", "2"):
        backend.adopt_ticket(store, number, None, "WORKPULL_NO_LANE", None, AT)
    claims = [backend.claim_ticket(store, "Backlog", AT) for _ in ("1", "2")]
    for claim in claims:
        backend.finish_ticket(store, claim.ticket, claim.token, AT)
    backend.claim_ticket(store, "Backlog", AT)
    # WHEN
    done = backend.list_done(store, "In Progress")
    # THEN
    assert done == ("2",)


def test_list_state_groups_by_substate() -> None:
    # GIVEN
    store = make_store(["1", "2", "3"])
    for number in ("1", "2", "3"):
        backend.adopt_ticket(store, number, None, "WORKPULL_NO_LANE", None, AT)
    first = backend.claim_ticket(store, "Backlog", AT)
    second = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, second.ticket, second.token, AT)
    # WHEN
    listed = backend.list_state(store, "Backlog")
    # THEN
    assert first.ticket == "1"
    assert second.ticket == "2"
    assert listed == (
        backend.StateTicket(ticket="3", substate="wait", lane=None, entered=AT),
        backend.StateTicket(ticket="1", substate="in_work", lane=None, entered=AT),
        backend.StateTicket(ticket="2", substate="done", lane=None, entered=AT),
    )


def test_list_state_finished_and_claimed_renders_as_done() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, claim.ticket, claim.token, AT)
    backend.claim_ticket(store, "Backlog", AT)
    # WHEN
    listed = backend.list_state(store, "Backlog")
    # THEN
    assert listed == (
        backend.StateTicket(ticket="1", substate="done", lane=None, entered=AT),
    )


def test_list_state_returns_empty_for_empty_state() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    # WHEN
    listed = backend.list_state(store, "Done")
    # THEN
    assert listed == ()


def test_list_state_skips_unadopted_issues() -> None:
    # GIVEN
    store = make_store(["1", "2"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    # WHEN
    listed = backend.list_state(store, "Backlog")
    # THEN
    assert listed == (
        backend.StateTicket(ticket="1", substate="wait", lane=None, entered=AT),
    )


def test_list_state_reports_lanes_with_default_for_unlabeled() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_LANES,
        [
            adopted_issue("1", ("workpull:Backlog", "workpull-lane:Bug"), "5", False),
            adopted_issue(
                "2", ("workpull:Backlog", "workpull-lane:Feature"), "6", False
            ),
            adopted_issue("3", ("workpull:Backlog",), "7", False),
            adopted_issue(
                "4", ("workpull:In Progress", "workpull-lane:Bug"), "8", True
            ),
        ],
    )
    # WHEN / THEN
    assert backend.list_state(store, "Backlog") == (
        backend.StateTicket(ticket="1", substate="wait", lane="Bug"),
        backend.StateTicket(ticket="2", substate="wait", lane="Feature"),
        backend.StateTicket(ticket="3", substate="wait", lane="Feature"),
    )
    assert backend.list_state(store, "In Progress") == (
        backend.StateTicket(ticket="4", substate="done", lane="Bug"),
    )


def test_list_state_orders_expedite_first() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_EXPEDITE,
        [
            adopted_issue("1", ("workpull:Backlog", "workpull-lane:Bug"), "5", True),
            adopted_issue(
                "2", ("workpull:Backlog", "workpull-lane:Expedite"), "9", True
            ),
            adopted_issue(
                "3", ("workpull:Backlog", "workpull-lane:Feature"), "6", True
            ),
        ],
    )
    # WHEN / THEN
    assert backend.list_state(store, "Backlog") == (
        backend.StateTicket(ticket="2", substate="done", lane="Expedite"),
        backend.StateTicket(ticket="1", substate="done", lane="Bug"),
        backend.StateTicket(ticket="3", substate="done", lane="Feature"),
    )


def test_list_state_reports_when_ticket_entered_the_state() -> None:
    # GIVEN ticket 1 entered Backlog, claimed and finished
    # there (sub-state changes do not restart the column
    # age), ticket 2 has no history, and ticket 3's
    # history ends in another state than its label
    def issue(
        number: str, key: str, history: tuple[backend.HistoryEntry, ...]
    ) -> backend.Issue:
        return backend.Issue(
            number=number,
            body=backend.render_body(
                f"Body of {number}",
                backend.Record(
                    key=key, finished=False, token_hash=None, history=history
                ),
            ),
            labels=("workpull:Backlog",),
            state="open",
            state_reason=None,
        )

    store = FakeGithubStore(
        CONFIG,
        [
            issue(
                "1",
                "5",
                (
                    backend.HistoryEntry(
                        state="Options",
                        substate="wait",
                        entered="2026-12-01T09:00:00.000000Z",
                    ),
                    backend.HistoryEntry(
                        state="Backlog",
                        substate="wait",
                        entered="2026-12-08T09:00:00.000000Z",
                    ),
                    backend.HistoryEntry(
                        state="Backlog",
                        substate="in_work",
                        entered="2026-12-09T09:00:00.000000Z",
                    ),
                ),
            ),
            issue("2", "6", ()),
            issue(
                "3",
                "7",
                (
                    backend.HistoryEntry(
                        state="Options",
                        substate="wait",
                        entered="2026-12-01T09:00:00.000000Z",
                    ),
                ),
            ),
        ],
    )
    # WHEN / THEN
    assert backend.list_state(store, "Backlog") == (
        backend.StateTicket(
            ticket="1",
            substate="wait",
            lane=None,
            entered="2026-12-08T09:00:00.000000Z",
        ),
        backend.StateTicket(ticket="2", substate="wait", lane=None, entered=None),
        backend.StateTicket(ticket="3", substate="wait", lane=None, entered=None),
    )


def test_run_list_state_prints_toml(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        Path("github_state.json").write_text(
            json.dumps(
                {
                    "config": CONFIG_LANES,
                    "issues": [
                        {
                            "number": "1",
                            "body": backend.render_body(
                                "Body of 1",
                                backend.Record(
                                    key="5",
                                    finished=False,
                                    token_hash=None,
                                    history=(
                                        backend.HistoryEntry(
                                            state="Options",
                                            substate="wait",
                                            entered="2026-12-01T09:00:00.000000Z",
                                        ),
                                        backend.HistoryEntry(
                                            state="Backlog",
                                            substate="wait",
                                            entered="2026-12-08T09:00:00.000000Z",
                                        ),
                                    ),
                                ),
                            ),
                            "labels": ["workpull:Backlog", "workpull-lane:Bug"],
                        },
                        {
                            "number": "2",
                            "body": backend.render_body(
                                "Body of 2",
                                backend.Record(key="6", finished=True, token_hash=None),
                            ),
                            "labels": ["workpull:Backlog", "workpull-lane:Bug"],
                        },
                    ],
                }
            )
        )
        env = {
            "WORKPULL_GITHUB_STATE_FILE": "github_state.json",
            "WORKPULL_STATE": "Backlog",
        }
        # WHEN
        code, output = backend.run_list_state(env)
        # THEN
        assert code == 0
        assert output == (
            '[[tickets]]\nid = "1"\nsubstate = "wait"\nlane = "Bug"\n'
            'entered = "2026-12-08T09:00:00.000000Z"\n'
            '[[tickets]]\nid = "2"\nsubstate = "done"\nlane = "Bug"\n'
        )


def test_run_list_state_empty_state_prints_empty_list(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        Path("github_state.json").write_text(
            json.dumps({"config": CONFIG, "issues": []})
        )
        env = {
            "WORKPULL_GITHUB_STATE_FILE": "github_state.json",
            "WORKPULL_STATE": "Backlog",
        }
        # WHEN
        code, output = backend.run_list_state(env)
        # THEN
        assert (code, output) == (0, "tickets = []\n")


def test_run_list_state_missing_state_returns_failure() -> None:
    # GIVEN
    env = {"WORKPULL_GITHUB_STATE_FILE": "github_state.json"}
    # WHEN
    code, output = backend.run_list_state(env)
    # THEN
    assert (code, output) == (1, "")


def test_prioritize_top_moves_ticket_to_the_front() -> None:
    # GIVEN
    store = make_store(["1", "2", "3"])
    for number in ("1", "2", "3"):
        backend.adopt_ticket(store, number, None, "WORKPULL_NO_LANE", None, AT)
    claims = [backend.claim_ticket(store, "Backlog", AT) for _ in ("1", "2", "3")]
    for claim in claims:
        backend.finish_ticket(store, claim.ticket, claim.token, AT)
    # WHEN
    moved = backend.prioritize_ticket(store, "3", backend.TOP_SENTINEL)
    # THEN
    assert moved == "3"
    assert record_of(store, "3").key == "25"
    assert backend.list_done(store, "In Progress") == ("3", "1", "2")


def test_prioritize_after_anchor_uses_midpoint_to_next_ticket() -> None:
    # GIVEN
    store = make_store(["1", "2", "3"])
    for number in ("1", "2", "3"):
        backend.adopt_ticket(store, number, None, "WORKPULL_NO_LANE", None, AT)
    # WHEN
    moved = backend.prioritize_ticket(store, "1", "2")
    # THEN
    assert moved == "1"
    assert record_of(store, "1").key == "8125"
    claim = backend.claim_ticket(store, "Backlog", AT)
    assert claim.ticket == "2"


def test_prioritize_after_last_ticket_goes_last() -> None:
    # GIVEN
    store = make_store(["1", "2"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    backend.adopt_ticket(store, "2", None, "WORKPULL_NO_LANE", None, AT)
    # WHEN
    backend.prioritize_ticket(store, "1", "2")
    # THEN
    assert record_of(store, "1").key == "875"
    claim = backend.claim_ticket(store, "Backlog", AT)
    assert claim.ticket == "2"


def test_prioritize_after_anchor_does_not_reuse_a_closed_ticket_key() -> None:
    # GIVEN
    store = make_store(["1", "2", "3", "4"])
    for number in ("1", "2", "3"):
        backend.adopt_ticket(store, number, None, "WORKPULL_NO_LANE", None, AT)
    closed = store.get_issue("4")
    assert closed is not None
    store.update_issue(
        backend.Issue(
            number=closed.number,
            body=(
                "Body of 4\n"
                "\n"
                "<!-- workpull:record:start -->\n"
                "```toml\n"
                'key = "625"\n'
                "finished = true\n"
                "```\n"
                "<!-- workpull:record:end -->\n"
            ),
            labels=("workpull:Done",),
            state="closed",
            state_reason="completed",
        )
    )
    # WHEN
    moved = backend.prioritize_ticket(store, "3", "1")
    # THEN
    assert moved == "3"
    keys = [record_of(store, number).key for number in ["1", "2", "3", "4"]]
    assert keys == ["5", "75", "5625", "625"]
    assert len(set(keys)) == len(keys)


def test_prioritize_preserves_claims_and_finished_states() -> None:
    # GIVEN
    store = make_store(["1", "2", "3"])
    for number in ("1", "2", "3"):
        backend.adopt_ticket(store, number, None, "WORKPULL_NO_LANE", None, AT)
    first_claim = backend.claim_ticket(store, "Backlog", AT)
    second_claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", first_claim.token, AT)
    second_hash = hashlib.sha256(second_claim.token.encode()).hexdigest()
    # WHEN
    backend.prioritize_ticket(store, "3", "1")
    backend.prioritize_ticket(store, "2", backend.TOP_SENTINEL)
    backend.prioritize_ticket(store, "1", "2")
    # THEN
    assert record_of(store, "1").finished is True
    assert record_of(store, "1").token_hash is None
    assert record_of(store, "2").finished is False
    assert record_of(store, "2").token_hash == second_hash
    assert record_of(store, "3").finished is False
    assert record_of(store, "3").token_hash is None
    assert backend.list_done(store, "In Progress") == ("1",)
    assert backend.stop_ticket(store, "2", second_claim.token, AT) == "2"


class PrioritizeFailureCase(NamedTuple):
    case_name: str
    ticket: str
    after: str


def _prioritize_failure_case_id(case: PrioritizeFailureCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        PrioritizeFailureCase(case_name="unknown_ticket", ticket="9", after="1"),
        PrioritizeFailureCase(case_name="unknown_anchor", ticket="1", after="9"),
        PrioritizeFailureCase(case_name="after_itself", ticket="1", after="1"),
        PrioritizeFailureCase(case_name="unadopted_ticket", ticket="2", after="1"),
    ],
    ids=_prioritize_failure_case_id,
)
def test_prioritize_failures_change_nothing(case: PrioritizeFailureCase) -> None:
    # GIVEN
    store = make_store(["1", "2"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.prioritize_ticket(store, case.ticket, case.after)
    assert record_of(store, "1").key == "5"


def test_prioritize_rebalances_keys_that_grow_too_long() -> None:
    # GIVEN
    store = make_store(["1", "2"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    backend.adopt_ticket(store, "2", None, "WORKPULL_NO_LANE", None, AT)
    # WHEN
    last_moved = ""
    for index in range(200):
        last_moved = "1" if index % 2 == 0 else "2"
        backend.prioritize_ticket(store, last_moved, backend.TOP_SENTINEL)
    keys = [record_of(store, number).key for number in ("1", "2")]
    claim = backend.claim_ticket(store, "Backlog", AT)
    # THEN
    assert max(len(key) for key in keys) <= 24
    assert len(set(keys)) == 2
    assert claim.ticket == last_moved


def test_prioritize_rebalance_does_not_reuse_a_closed_ticket_key() -> None:
    # GIVEN
    store = make_store(["1", "2", "3"])
    for number, key in (("1", "0" * 23 + "1"), ("2", "5")):
        issue = store.get_issue(number)
        assert issue is not None
        store.update_issue(
            backend.Issue(
                number=issue.number,
                body=(
                    f"Body of {number}\n"
                    "\n"
                    "<!-- workpull:record:start -->\n"
                    "```toml\n"
                    f'key = "{key}"\n'
                    "```\n"
                    "<!-- workpull:record:end -->\n"
                ),
                labels=("workpull:Backlog",),
                state="open",
                state_reason=None,
            )
        )
    closed = store.get_issue("3")
    assert closed is not None
    store.update_issue(
        backend.Issue(
            number=closed.number,
            body=(
                "Body of 3\n"
                "\n"
                "<!-- workpull:record:start -->\n"
                "```toml\n"
                'key = "3"\n'
                "finished = true\n"
                "```\n"
                "<!-- workpull:record:end -->\n"
            ),
            labels=("workpull:Done",),
            state="closed",
            state_reason="completed",
        )
    )
    # WHEN
    moved = backend.prioritize_ticket(store, "2", backend.TOP_SENTINEL)
    # THEN
    assert moved == "2"
    keys = [record_of(store, number).key for number in ("1", "2", "3")]
    assert max(len(key) for key in keys) <= 24
    assert len(set(keys)) == 3
    assert record_of(store, "2").key == "2"
    assert record_of(store, "1").key == "4"


def test_prioritize_rebalance_preserves_claims_and_finished_states() -> None:
    # GIVEN
    store = make_store(["1", "2"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    backend.adopt_ticket(store, "2", None, "WORKPULL_NO_LANE", None, AT)
    first_claim = backend.claim_ticket(store, "Backlog", AT)
    second_claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "2", second_claim.token, AT)
    first_hash = hashlib.sha256(first_claim.token.encode()).hexdigest()
    # WHEN
    for index in range(200):
        moved = "1" if index % 2 == 0 else "2"
        backend.prioritize_ticket(store, moved, backend.TOP_SENTINEL)
    keys = [record_of(store, number).key for number in ("1", "2")]
    first_issue = store.get_issue("1")
    second_issue = store.get_issue("2")
    # THEN
    assert max(len(key) for key in keys) <= 24
    assert len(set(keys)) == 2
    assert record_of(store, "1").finished is False
    assert record_of(store, "1").token_hash == first_hash
    assert record_of(store, "2").finished is True
    assert record_of(store, "2").token_hash is None
    assert first_issue is not None
    assert first_issue.labels == ("workpull:Backlog",)
    assert second_issue is not None
    assert second_issue.labels == ("workpull:Backlog",)
    assert backend.list_done(store, "In Progress") == ("2",)
    # The rebalance rewrites keys, never history: both
    # tickets' intervals survive it unchanged.
    assert backend.get_times(store, "1") == (
        backend.Interval("Backlog", "wait", AT, AT),
        backend.Interval("Backlog", "in_work", AT, None),
    )
    assert backend.get_times(store, "2") == (
        backend.Interval("Backlog", "wait", AT, AT),
        backend.Interval("Backlog", "in_work", AT, AT),
        backend.Interval("Backlog", "done", AT, None),
    )
    assert backend.stop_ticket(store, "1", first_claim.token, AT) == "1"


def test_adopt_preserves_the_rest_of_the_body() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number="1",
                body="First line\nSecond line\n",
                labels=("unrelated",),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    issue = store.get_issue("1")
    # THEN
    assert issue is not None
    assert issue.body.startswith("First line\nSecond line\n")
    assert issue.labels == ("unrelated", "workpull:Backlog")


HttpHandler = Callable[[urllib.request.Request], bytes]


class FakeHttpTransport:
    """Fake HTTP opener: records requests, replies via a handler.

    The handler returns the response body bytes, or raises
    urllib.error.HTTPError to simulate an HTTP error status.
    No network is touched.
    """

    def __init__(self, handler: HttpHandler) -> None:
        self._handler = handler
        self.requests: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request) -> io.BytesIO:
        self.requests.append(request)
        return io.BytesIO(self._handler(request))


def make_http_store(
    handler: HttpHandler,
) -> tuple[backend.HttpGithubStore, FakeHttpTransport]:
    transport = FakeHttpTransport(handler)
    store = backend.HttpGithubStore(
        repo="owner/repo",
        token="test-token",
        api_url="https://api.example.test",
        opener=transport,
        config_branch=None,
    )
    return store, transport


def http_error(request: urllib.request.Request, code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        request.full_url, code, "error", email.message.Message(), None
    )


def test_http_read_config_decodes_base64_contents() -> None:
    # GIVEN
    encoded = base64.b64encode(CONFIG.encode()).decode()
    wrapped = "\n".join(
        encoded[index : index + 10] for index in range(0, len(encoded), 10)
    )

    def handler(request: urllib.request.Request) -> bytes:
        return json.dumps({"content": wrapped}).encode()

    store, transport = make_http_store(handler)
    # WHEN
    actual = store.read_config()
    # THEN
    assert actual == CONFIG
    assert len(transport.requests) == 1
    request = transport.requests[0]
    assert request.get_method() == "GET"
    assert request.full_url == (
        "https://api.example.test/repos/owner/repo/contents/workpull.toml"
    )
    assert request.get_header("Authorization") == "Bearer test-token"
    assert request.get_header("Accept") == "application/vnd.github+json"


class ConfigBranchCase(NamedTuple):
    case_name: str
    config_branch: str | None
    expected_url: str


def _config_branch_case_id(case: ConfigBranchCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        ConfigBranchCase(
            case_name="option_unset_reads_default_branch",
            config_branch=None,
            expected_url=(
                "https://api.example.test/repos/owner/repo/contents/workpull.toml"
            ),
        ),
        ConfigBranchCase(
            case_name="option_set_reads_named_branch",
            config_branch="workpull-settings",
            expected_url=(
                "https://api.example.test/repos/owner/repo/contents/workpull.toml"
                "?ref=workpull-settings"
            ),
        ),
    ],
    ids=_config_branch_case_id,
)
def test_read_config_requests_the_config_branch_named_by_the_option(
    case: ConfigBranchCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    # GIVEN
    encoded = base64.b64encode(CONFIG.encode()).decode()

    def handler(request: urllib.request.Request) -> bytes:
        return json.dumps({"content": encoded}).encode()

    transport = FakeHttpTransport(handler)
    monkeypatch.setattr(urllib.request, "urlopen", transport)
    env = {
        "GITHUB_REPOSITORY": "owner/repo",
        "GITHUB_TOKEN": "test-token",
        "GITHUB_API_URL": "https://api.example.test",
    }
    if case.config_branch is not None:
        env["WORKPULL_GITHUB_CONFIG_BRANCH"] = case.config_branch
    store = backend.store_from_env(env)
    # WHEN
    actual = store.read_config()
    # THEN
    assert actual == CONFIG
    assert len(transport.requests) == 1
    request = transport.requests[0]
    assert request.get_method() == "GET"
    assert request.full_url == case.expected_url


def test_http_get_issue_parses_issue_labels_and_body() -> None:
    # GIVEN
    def handler(request: urllib.request.Request) -> bytes:
        return json.dumps(
            {
                "number": 7,
                "body": "Seventh body",
                "labels": [{"name": "workpull:Backlog"}, {"name": "other"}],
            }
        ).encode()

    store, transport = make_http_store(handler)
    # WHEN
    actual = store.get_issue("7")
    # THEN
    assert actual == backend.Issue(
        number="7",
        body="Seventh body",
        labels=("workpull:Backlog", "other"),
        state="open",
        state_reason=None,
    )
    assert transport.requests[0].full_url == (
        "https://api.example.test/repos/owner/repo/issues/7"
    )


def test_http_get_issue_missing_issue_returns_none() -> None:
    # GIVEN
    def handler(request: urllib.request.Request) -> bytes:
        raise http_error(request, 404)

    store, _transport = make_http_store(handler)
    # WHEN / THEN
    assert store.get_issue("9") is None


def test_http_get_issue_server_error_is_a_backend_failure() -> None:
    # GIVEN
    def handler(request: urllib.request.Request) -> bytes:
        raise http_error(request, 500)

    store, _transport = make_http_store(handler)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        store.get_issue("9")


def test_http_list_issues_paginates_with_open_state_filter() -> None:
    # GIVEN
    def handler(request: urllib.request.Request) -> bytes:
        query = urllib.parse.parse_qs(urllib.parse.urlparse(request.full_url).query)
        assert query["state"] == ["open"]
        assert query["per_page"] == ["100"]
        page = int(query["page"][0])
        numbers = range(1, 101) if page == 1 else range(101, 103)
        return json.dumps(
            [
                {"number": number, "body": f"Body of {number}", "labels": []}
                for number in numbers
            ]
        ).encode()

    store, transport = make_http_store(handler)
    # WHEN
    issues = store.list_issues()
    # THEN
    assert [issue.number for issue in issues] == [
        str(number) for number in range(1, 103)
    ]
    assert len(transport.requests) == 2
    pages = [
        urllib.parse.parse_qs(urllib.parse.urlparse(request.full_url).query)["page"]
        for request in transport.requests
    ]
    assert pages == [["1"], ["2"]]


def test_http_list_closed_issues_paginates_with_closed_state_filter() -> None:
    # GIVEN
    def handler(request: urllib.request.Request) -> bytes:
        query = urllib.parse.parse_qs(urllib.parse.urlparse(request.full_url).query)
        assert query["state"] == ["closed"]
        assert query["per_page"] == ["100"]
        page = int(query["page"][0])
        numbers = range(1, 101) if page == 1 else range(101, 103)
        return json.dumps(
            [
                {"number": number, "body": f"Body of {number}", "labels": []}
                for number in numbers
            ]
        ).encode()

    store, transport = make_http_store(handler)
    # WHEN
    issues = store.list_closed_issues()
    # THEN
    assert [issue.number for issue in issues] == [
        str(number) for number in range(1, 103)
    ]
    assert len(transport.requests) == 2
    pages = [
        urllib.parse.parse_qs(urllib.parse.urlparse(request.full_url).query)["page"]
        for request in transport.requests
    ]
    assert pages == [["1"], ["2"]]


def test_http_update_issue_sends_patch_with_body_labels_and_state() -> None:
    # GIVEN
    def handler(request: urllib.request.Request) -> bytes:
        return b"{}"

    store, transport = make_http_store(handler)
    # WHEN
    store.update_issue(
        backend.Issue(
            number="7",
            body="New body",
            labels=("workpull:Backlog",),
            state="open",
            state_reason=None,
        )
    )
    # THEN
    assert len(transport.requests) == 1
    request = transport.requests[0]
    assert request.get_method() == "PATCH"
    assert request.full_url == "https://api.example.test/repos/owner/repo/issues/7"
    assert request.get_header("Content-type") == "application/json"
    assert isinstance(request.data, bytes)
    assert json.loads(request.data) == {
        "body": "New body",
        "labels": ["workpull:Backlog"],
        "state": "open",
        "state_reason": None,
    }


def test_http_update_issue_closed_sends_completed_reason() -> None:
    # GIVEN
    def handler(request: urllib.request.Request) -> bytes:
        return b"{}"

    store, transport = make_http_store(handler)
    # WHEN
    store.update_issue(
        backend.Issue(
            number="7",
            body="New body",
            labels=("workpull:Done",),
            state="closed",
            state_reason="completed",
        )
    )
    # THEN
    assert len(transport.requests) == 1
    request = transport.requests[0]
    assert request.get_method() == "PATCH"
    assert isinstance(request.data, bytes)
    assert json.loads(request.data) == {
        "body": "New body",
        "labels": ["workpull:Done"],
        "state": "closed",
        "state_reason": "completed",
    }


def test_http_get_issue_parses_native_state() -> None:
    # GIVEN
    def handler(request: urllib.request.Request) -> bytes:
        return json.dumps(
            {
                "number": 7,
                "body": "Seventh body",
                "labels": [{"name": "workpull:Done"}],
                "state": "closed",
                "state_reason": "completed",
            }
        ).encode()

    store, _transport = make_http_store(handler)
    # WHEN
    actual = store.get_issue("7")
    # THEN
    assert actual == backend.Issue(
        number="7",
        body="Seventh body",
        labels=("workpull:Done",),
        state="closed",
        state_reason="completed",
    )


def test_http_closed_adopted_issue_drops_out_of_list_operations() -> None:
    # GIVEN
    adopted_body = (
        "Closed issue\n"
        "\n"
        "<!-- workpull:record:start -->\n"
        "```toml\n"
        'key = "5"\n'
        "finished = true\n"
        "```\n"
        "<!-- workpull:record:end -->\n"
    )
    dataset = [
        {
            "number": 4,
            "body": adopted_body,
            "labels": [{"name": "workpull:Backlog"}],
            "state": "closed",
        }
    ]

    def handler(request: urllib.request.Request) -> bytes:
        parsed = urllib.parse.urlparse(request.full_url)
        if parsed.path.endswith("/contents/workpull.toml"):
            return json.dumps(
                {"content": base64.b64encode(CONFIG.encode()).decode()}
            ).encode()
        if parsed.path.endswith("/issues"):
            query = urllib.parse.parse_qs(parsed.query)
            visible = [
                item
                for item in dataset
                if query["state"] != ["open"] or item["state"] == "open"
            ]
            return json.dumps(visible).encode()
        return json.dumps(dataset[0]).encode()

    store, _transport = make_http_store(handler)
    # WHEN / THEN
    assert store.get_issue("4") is not None
    assert backend.count_state(store, "Backlog") == backend.StateCount(
        count=0, lanes=()
    )
    assert backend.list_done(store, "Backlog") == ()
    with pytest.raises(backend.AdapterFailure):
        backend.claim_ticket(store, "Backlog", AT)


def make_project_handler(
    project_nodes: list[dict[str, object]],
    status_options: list[dict[str, object]],
) -> HttpHandler:
    def handler(request: urllib.request.Request) -> bytes:
        assert request.get_method() == "POST"
        assert request.full_url == "https://api.example.test/graphql"
        assert isinstance(request.data, bytes)
        payload = json.loads(request.data)
        query = payload["query"]
        if "addProjectV2ItemById" in query:
            return json.dumps(
                {"data": {"addProjectV2ItemById": {"item": {"id": "ITEM_1"}}}}
            ).encode()
        if "updateProjectV2ItemFieldValue" in query:
            return json.dumps(
                {
                    "data": {
                        "updateProjectV2ItemFieldValue": {
                            "projectV2Item": {"id": "ITEM_1"}
                        }
                    }
                }
            ).encode()
        if "ProjectV2SingleSelectField" in query:
            return json.dumps(
                {"data": {"node": {"field": {"id": "F_1", "options": status_options}}}}
            ).encode()
        return json.dumps(
            {
                "data": {
                    "repository": {
                        "projectsV2": {"nodes": project_nodes},
                        "issue": {"id": "I_1"},
                    }
                }
            }
        ).encode()

    return handler


def test_http_set_project_status_runs_graphql_flow() -> None:
    # GIVEN
    handler = make_project_handler(
        [{"id": "PVT_1", "number": 3}],
        [
            {"id": "O_1", "name": "Todo"},
            {"id": "O_2", "name": "In Progress"},
        ],
    )
    store, transport = make_http_store(handler)
    # WHEN
    store.set_project_status("7", 3, "In Progress")
    # THEN
    assert len(transport.requests) == 4
    last = transport.requests[-1]
    assert isinstance(last.data, bytes)
    assert json.loads(last.data)["variables"] == {
        "projectId": "PVT_1",
        "itemId": "ITEM_1",
        "fieldId": "F_1",
        "optionId": "O_2",
    }


def test_http_set_project_status_missing_project_fails() -> None:
    # GIVEN
    handler = make_project_handler(
        [{"id": "PVT_9", "number": 9}],
        [{"id": "O_2", "name": "In Progress"}],
    )
    store, _transport = make_http_store(handler)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        store.set_project_status("7", 3, "In Progress")


def test_http_set_project_status_missing_status_option_fails() -> None:
    # GIVEN
    handler = make_project_handler(
        [{"id": "PVT_1", "number": 3}],
        [{"id": "O_1", "name": "Todo"}],
    )
    store, _transport = make_http_store(handler)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        store.set_project_status("7", 3, "In Progress")


def test_http_set_project_status_graphql_error_fails() -> None:
    # GIVEN
    def handler(request: urllib.request.Request) -> bytes:
        return json.dumps({"errors": [{"message": "nope"}]}).encode()

    store, _transport = make_http_store(handler)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        store.set_project_status("7", 3, "In Progress")


def test_file_store_update_issue_persists_native_state(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        write_file_store(["1"])
        store = backend.FileGithubStore(Path("github_state.json"))
        # WHEN
        store.update_issue(
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=("workpull:Done",),
                state="closed",
                state_reason="completed",
            )
        )
        stored = json.loads(Path("github_state.json").read_text())
        reloaded = store.get_issue("1")
    # THEN
    assert stored["issues"] == [
        {
            "number": "1",
            "body": "Body of 1",
            "labels": ["workpull:Done"],
            "state": "closed",
            "state_reason": "completed",
        }
    ]
    assert reloaded == backend.Issue(
        number="1",
        body="Body of 1",
        labels=("workpull:Done",),
        state="closed",
        state_reason="completed",
    )


def test_file_store_list_issues_excludes_closed_issues(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        Path("github_state.json").write_text(
            json.dumps(
                {
                    "config": CONFIG,
                    "issues": [
                        {"number": "1", "body": "Body of 1", "labels": []},
                        {
                            "number": "2",
                            "body": "Body of 2",
                            "labels": [],
                            "state": "closed",
                            "state_reason": "completed",
                        },
                    ],
                }
            )
        )
        store = backend.FileGithubStore(Path("github_state.json"))
        # WHEN
        listed = store.list_issues()
        fetched = store.get_issue("2")
    # THEN
    assert [issue.number for issue in listed] == ["1"]
    assert fetched is not None
    assert fetched.state == "closed"


def test_file_store_list_closed_issues_excludes_open_issues(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        Path("github_state.json").write_text(
            json.dumps(
                {
                    "config": CONFIG,
                    "issues": [
                        {"number": "1", "body": "Body of 1", "labels": []},
                        {
                            "number": "2",
                            "body": "Body of 2",
                            "labels": [],
                            "state": "closed",
                            "state_reason": "completed",
                        },
                    ],
                }
            )
        )
        store = backend.FileGithubStore(Path("github_state.json"))
        # WHEN
        listed = store.list_closed_issues()
    # THEN
    assert [issue.number for issue in listed] == ["2"]


def test_file_store_set_project_status_persists_status(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        write_file_store(["1"])
        store = backend.FileGithubStore(Path("github_state.json"))
        # WHEN
        store.set_project_status("1", 3, "In Progress")
        stored = json.loads(Path("github_state.json").read_text())
    # THEN
    assert stored["issues"] == [
        {
            "number": "1",
            "body": "Body of 1",
            "labels": [],
            "project_status": "In Progress",
        }
    ]


def test_file_store_set_project_status_unknown_issue_fails(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        write_file_store(["1"])
        store = backend.FileGithubStore(Path("github_state.json"))
        # WHEN / THEN
        with pytest.raises(backend.AdapterFailure):
            store.set_project_status("9", 3, "In Progress")


def write_file_store(
    numbers: list[str],
) -> None:
    Path("github_state.json").write_text(
        json.dumps(
            {
                "config": CONFIG,
                "issues": [
                    {"number": number, "body": f"Body of {number}", "labels": []}
                    for number in numbers
                ],
            }
        )
    )


def test_run_hooks_against_file_store(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        write_file_store(["1", "2"])
        base_env = {"WORKPULL_GITHUB_STATE_FILE": "github_state.json"}
        # WHEN
        describe = backend.run_describe(base_env)
        adopt_env = dict(base_env)
        adopt_env["WORKPULL_TICKET"] = "1"
        adopt_env["WORKPULL_LANE"] = "WORKPULL_NO_LANE"
        adopt_env["WORKPULL_TIMESTAMP"] = AT
        adopt = backend.run_adopt(adopt_env)
        count_env = dict(base_env)
        count_env["WORKPULL_STATE"] = "Backlog"
        count = backend.run_count(count_env)
        claim_env = dict(base_env)
        claim_env["WORKPULL_STATE"] = "Backlog"
        claim_env["WORKPULL_TIMESTAMP"] = AT
        claim_code, claim_output = backend.run_claim_ticket(claim_env)
        claim = tomllib.loads(claim_output)
        state_env = dict(base_env)
        state_env["WORKPULL_TICKET"] = "1"
        state = backend.run_get_state(state_env)
        stored = Path("github_state.json").read_text()
    # THEN
    assert describe == (0, CONFIG)
    assert adopt == (0, "1\n")
    assert count == (0, "count = 1\n")
    assert claim_code == 0
    assert claim["ticket"] == "1"
    assert claim["token"] != ""
    assert claim["token"] not in stored
    assert hashlib.sha256(claim["token"].encode()).hexdigest() in stored
    assert state == (0, "Backlog\n")


def test_run_adopt_in_progress_uses_to_state_context(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        Path("github_state.json").write_text(
            json.dumps(
                {
                    "config": CONFIG,
                    "issues": [
                        {
                            "number": "1",
                            "body": "Body of 1",
                            "labels": ["workpull:In Progress"],
                        }
                    ],
                }
            )
        )
        base_env = {"WORKPULL_GITHUB_STATE_FILE": "github_state.json"}
        without_to_state = dict(base_env)
        without_to_state["WORKPULL_TICKET"] = "1"
        without_to_state["WORKPULL_LANE"] = "WORKPULL_NO_LANE"
        without_to_state["WORKPULL_TIMESTAMP"] = AT
        with_to_state = dict(without_to_state)
        with_to_state["WORKPULL_TO_STATE"] = "In Progress"
        # WHEN
        refused = backend.run_adopt(without_to_state)
        adopted = backend.run_adopt(with_to_state)
    # THEN
    assert refused == (1, "")
    assert adopted == (0, "1\n")


def test_run_adopt_with_missing_context_fails() -> None:
    # GIVEN
    env = {"WORKPULL_GITHUB_STATE_FILE": "github_state.json"}
    # WHEN
    actual = backend.run_adopt(env)
    # THEN
    assert actual == (1, "")


def test_run_hooks_without_a_store_fail() -> None:
    # GIVEN
    env = {"WORKPULL_TICKET": "1"}
    # WHEN
    actual = backend.run_adopt(env)
    # THEN
    assert actual == (1, "")


def test_hook_script_adopt_via_subprocess(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        write_file_store(["1"])
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("WORKPULL_")
        }
        env["WORKPULL_GITHUB_STATE_FILE"] = "github_state.json"
        env["WORKPULL_TICKET"] = "1"
        env["WORKPULL_LANE"] = "WORKPULL_NO_LANE"
        env["WORKPULL_TIMESTAMP"] = AT
        # WHEN
        first = subprocess.run(
            [sys.executable, str(ADAPTER_DIR / "adopt.py")],
            env=env,
            capture_output=True,
            text=True,
        )
        second = subprocess.run(
            [sys.executable, str(ADAPTER_DIR / "adopt.py")],
            env=env,
            capture_output=True,
            text=True,
        )
    # THEN
    assert first.returncode == 0
    assert first.stdout == "1\n"
    assert second.returncode == 1
    assert second.stdout == ""


CONFIG_LANES = (
    'states = ["Backlog", "In Progress", "Done"]\n'
    'swimlanes = ["Bug", "Feature"]\n'
    'default_lane = "Feature"\n'
    "\n"
    "[wip_limits]\n"
    "Backlog = inf\n"
    '"In Progress" = 3\n'
    "Done = inf\n"
    "\n"
    "[lane_limits]\n"
    "Bug = 1\n"
    "Feature = 2\n"
)

CONFIG_LANES_NO_DEFAULT = CONFIG_LANES.replace('default_lane = "Feature"\n', "")


def make_lane_store(numbers: list[str], config: str) -> FakeGithubStore:
    return FakeGithubStore(
        config,
        [
            backend.Issue(
                number=number,
                body=f"Body of {number}",
                labels=(),
                state="open",
                state_reason=None,
            )
            for number in numbers
        ],
    )


def adopted_issue(
    number: str,
    labels: tuple[str, ...],
    key: str,
    finished: bool,
) -> backend.Issue:
    return backend.Issue(
        number=number,
        body=backend.render_body(
            f"Body of {number}",
            backend.Record(key=key, finished=finished, token_hash=None),
        ),
        labels=labels,
        state="open",
        state_reason=None,
    )


def test_get_lane_reads_lane_label() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_LANES,
        [
            adopted_issue(
                "1",
                ("workpull:Backlog", "workpull-lane:Bug"),
                "5",
                False,
            )
        ],
    )
    # WHEN / THEN
    assert backend.get_lane(store, "1") == "Bug"
    issue = store.get_issue("1")
    assert issue is not None
    assert backend.lane_of(issue) == "Bug"


def test_get_lane_unlabeled_returns_default_lane() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_LANES,
        [adopted_issue("1", ("workpull:Backlog",), "5", False)],
    )
    # WHEN / THEN
    assert backend.get_lane(store, "1") == "Feature"


def test_get_lane_unlabeled_without_default_fails() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_LANES_NO_DEFAULT,
        [adopted_issue("1", ("workpull:Backlog",), "5", False)],
    )
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.get_lane(store, "1")


def test_get_lane_label_only_issue_before_adopt() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_LANES,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=("workpull:In Progress", "workpull-lane:Bug"),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN / THEN
    assert backend.get_lane(store, "1") == "Bug"
    assert backend.get_state(store, "1") == "In Progress"


def test_get_lane_unknown_issue_fails() -> None:
    # GIVEN
    store = make_lane_store(["1"], CONFIG_LANES)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.get_lane(store, "9")


def test_lane_label_does_not_read_as_state_label() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_LANES,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=("workpull-lane:Bug", "workpull:Backlog"),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN / THEN
    issue = store.get_issue("1")
    assert issue is not None
    assert backend.state_of(issue) == "Backlog"
    assert backend.lane_of(issue) == "Bug"


def test_count_groups_by_lane_with_default_for_unlabeled() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_LANES,
        [
            adopted_issue(
                "1", ("workpull:In Progress", "workpull-lane:Bug"), "5", False
            ),
            adopted_issue(
                "2", ("workpull:In Progress", "workpull-lane:Feature"), "6", False
            ),
            adopted_issue(
                "3",
                ("workpull:Backlog", "workpull-lane:Bug"),
                "7",
                True,
            ),
            adopted_issue("4", ("workpull:In Progress",), "8", False),
            adopted_issue(
                "5", ("workpull:In Progress", "workpull-lane:Other"), "9", False
            ),
        ],
    )
    # WHEN / THEN
    assert backend.count_state(store, "In Progress") == backend.StateCount(
        count=4,
        lanes=(
            backend.LaneCount(lane="Bug", count=1),
            backend.LaneCount(lane="Feature", count=2),
        ),
    )
    assert backend.count_state(store, "Backlog") == backend.StateCount(
        count=1,
        lanes=(
            backend.LaneCount(lane="Bug", count=1),
            backend.LaneCount(lane="Feature", count=0),
        ),
    )


def test_count_lane_free_config_has_no_breakdown() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    # WHEN / THEN
    assert backend.count_state(store, "Backlog") == backend.StateCount(
        count=1, lanes=()
    )


CONFIG_EXPEDITE = (
    'states = ["Backlog", "In Progress", "Done"]\n'
    'swimlanes = ["Bug", "Feature", "Expedite"]\n'
    'default_lane = "Feature"\n'
    'expedite_lane = "Expedite"\n'
    "\n"
    "[wip_limits]\n"
    "Backlog = inf\n"
    '"In Progress" = 3\n'
    "Done = inf\n"
    "\n"
    "[lane_limits]\n"
    "Bug = 1\n"
    "Feature = 2\n"
    "Expedite = 1\n"
)

CONFIG_EXPEDITE_PROJECT = CONFIG_EXPEDITE.replace(
    'expedite_lane = "Expedite"\n',
    'expedite_lane = "Expedite"\ngithub_project = 3\n',
)


def test_count_excludes_expedite_tickets_from_total() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_EXPEDITE,
        [
            adopted_issue(
                "1", ("workpull:In Progress", "workpull-lane:Bug"), "5", False
            ),
            adopted_issue(
                "2", ("workpull:In Progress", "workpull-lane:Feature"), "6", False
            ),
            adopted_issue(
                "3", ("workpull:In Progress", "workpull-lane:Expedite"), "7", False
            ),
            adopted_issue("4", ("workpull:In Progress",), "8", False),
            adopted_issue(
                "5", ("workpull:Backlog", "workpull-lane:Expedite"), "9", True
            ),
        ],
    )
    # WHEN / THEN
    assert backend.count_state(store, "In Progress") == backend.StateCount(
        count=3,
        lanes=(
            backend.LaneCount(lane="Bug", count=1),
            backend.LaneCount(lane="Feature", count=2),
            backend.LaneCount(lane="Expedite", count=1),
        ),
    )
    assert backend.count_state(store, "Backlog") == backend.StateCount(
        count=0,
        lanes=(
            backend.LaneCount(lane="Bug", count=0),
            backend.LaneCount(lane="Feature", count=0),
            backend.LaneCount(lane="Expedite", count=1),
        ),
    )


def test_claim_picks_expedite_ticket_before_higher_priority_ordinary() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_EXPEDITE,
        [
            adopted_issue("1", ("workpull:Backlog", "workpull-lane:Bug"), "5", False),
            adopted_issue(
                "2", ("workpull:Backlog", "workpull-lane:Expedite"), "9", False
            ),
        ],
    )
    # WHEN
    claim = backend.claim_ticket(store, "Backlog", AT)
    # THEN
    assert claim.ticket == "2"
    assert record_of(store, "2").token_hash is not None
    assert record_of(store, "1").token_hash is None


def test_claim_orders_by_priority_within_expedite_then_ordinary() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_EXPEDITE,
        [
            adopted_issue("1", ("workpull:Backlog", "workpull-lane:Bug"), "5", False),
            adopted_issue(
                "2", ("workpull:Backlog", "workpull-lane:Expedite"), "9", False
            ),
            adopted_issue(
                "3", ("workpull:Backlog", "workpull-lane:Expedite"), "7", False
            ),
        ],
    )
    # WHEN / THEN
    assert backend.claim_ticket(store, "Backlog", AT).ticket == "3"
    assert backend.claim_ticket(store, "Backlog", AT).ticket == "2"
    assert backend.claim_ticket(store, "Backlog", AT).ticket == "1"


def test_list_done_orders_expedite_first() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_EXPEDITE,
        [
            adopted_issue("1", ("workpull:Backlog", "workpull-lane:Bug"), "5", True),
            adopted_issue(
                "2", ("workpull:Backlog", "workpull-lane:Expedite"), "9", True
            ),
            adopted_issue(
                "3", ("workpull:Backlog", "workpull-lane:Feature"), "6", True
            ),
        ],
    )
    # WHEN / THEN
    assert backend.list_done(store, "In Progress") == ("2", "1", "3")


def test_list_done_skips_claimed_expedite_ticket() -> None:
    # A claimed expedite ticket in done sub-state is
    # locked: the claim is the lock, and the system
    # does not move locked tickets.
    # GIVEN
    store = FakeGithubStore(
        CONFIG_EXPEDITE,
        [
            backend.Issue(
                number="1",
                body=backend.render_body(
                    "Body of 1",
                    backend.Record(key="5", finished=True, token_hash="abc"),
                ),
                labels=("workpull:Backlog", "workpull-lane:Expedite"),
                state="open",
                state_reason=None,
            ),
            adopted_issue("2", ("workpull:Backlog", "workpull-lane:Bug"), "6", True),
        ],
    )
    # WHEN / THEN
    assert backend.list_done(store, "In Progress") == ("2",)


def test_describe_omits_github_project_key_with_expedite_lane() -> None:
    # GIVEN
    store = FakeGithubStore(CONFIG_EXPEDITE_PROJECT, [])
    # WHEN
    actual = backend.describe_output(store)
    # THEN
    assert actual == (
        'states = ["Backlog", "In Progress", "Done"]\n'
        'swimlanes = ["Bug", "Feature", "Expedite"]\n'
        'default_lane = "Feature"\n'
        'expedite_lane = "Expedite"\n'
        "\n"
        "[wip_limits]\n"
        '"Backlog" = inf\n'
        '"In Progress" = 3\n'
        '"Done" = inf\n'
        "\n"
        "[lane_limits]\n"
        '"Bug" = 1\n'
        '"Feature" = 2\n'
        '"Expedite" = 1\n'
    )


def test_malformed_expedite_lane_config_fails() -> None:
    # GIVEN
    config = CONFIG_EXPEDITE.replace('expedite_lane = "Expedite"', "expedite_lane = 1")
    store = FakeGithubStore(
        config,
        [
            adopted_issue("1", ("workpull:Backlog",), "5", False),
            backend.Issue(
                number="2",
                body="Body of 2",
                labels=(),
                state="open",
                state_reason=None,
            ),
        ],
    )
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.count_state(store, "Backlog")
    with pytest.raises(backend.AdapterFailure):
        backend.claim_ticket(store, "Backlog", AT)
    with pytest.raises(backend.AdapterFailure):
        backend.list_done(store, "Backlog")
    # Declaration is the gate (design 035): the
    # malformed declaration refuses at config read
    # time, so adopt is blocked by it too.
    with pytest.raises(backend.AdapterFailure):
        backend.adopt_ticket(store, "2", None, "Bug", None, AT)


def test_adopt_applies_named_lane_label_when_unlabeled() -> None:
    # GIVEN
    store = make_lane_store(["1"], CONFIG_LANES)
    # WHEN
    adopted = backend.adopt_ticket(store, "1", None, "Bug", None, AT)
    issue = store.get_issue("1")
    # THEN
    assert adopted == "1"
    assert issue is not None
    assert issue.labels == ("workpull:Backlog", "workpull-lane:Bug")
    assert backend.get_lane(store, "1") == "Bug"


def test_adopt_keeps_existing_lane_label() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_LANES,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=("workpull-lane:Bug",),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN
    backend.adopt_ticket(store, "1", None, "Bug", None, AT)
    issue = store.get_issue("1")
    # THEN
    assert issue is not None
    assert issue.labels == ("workpull-lane:Bug", "workpull:Backlog")
    assert backend.get_lane(store, "1") == "Bug"


def test_adopt_without_default_lane_applies_named_lane_label() -> None:
    # GIVEN
    store = make_lane_store(["1"], config=CONFIG_LANES_NO_DEFAULT)
    # WHEN
    backend.adopt_ticket(store, "1", None, "Bug", None, AT)
    issue = store.get_issue("1")
    # THEN
    assert issue is not None
    assert issue.labels == ("workpull:Backlog", "workpull-lane:Bug")
    assert backend.get_lane(store, "1") == "Bug"


def test_adopt_in_progress_applies_named_lane_label() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_LANES,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=("workpull:In Progress",),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN
    backend.adopt_ticket(store, "1", "In Progress", "Bug", None, AT)
    issue = store.get_issue("1")
    # THEN
    assert issue is not None
    assert issue.labels == ("workpull:In Progress", "workpull-lane:Bug")


class AdoptLaneRefusalCase(NamedTuple):
    case_name: str
    config: str
    labels: tuple[str, ...]
    lane: str


def _adopt_lane_refusal_case_id(case: AdoptLaneRefusalCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        AdoptLaneRefusalCase(
            case_name="sentinel_on_laned_board",
            config=CONFIG_LANES,
            labels=(),
            lane="WORKPULL_NO_LANE",
        ),
        AdoptLaneRefusalCase(
            case_name="undeclared_lane_on_laned_board",
            config=CONFIG_LANES,
            labels=(),
            lane="Other",
        ),
        AdoptLaneRefusalCase(
            case_name="named_lane_disagrees_with_lane_label",
            config=CONFIG_LANES,
            labels=("workpull-lane:Bug",),
            lane="Feature",
        ),
        AdoptLaneRefusalCase(
            case_name="lane_name_on_unlaned_board",
            config=CONFIG,
            labels=(),
            lane="Bug",
        ),
        AdoptLaneRefusalCase(
            case_name="lane_label_on_unlaned_board",
            config=CONFIG,
            labels=("workpull-lane:Bug",),
            lane="WORKPULL_NO_LANE",
        ),
    ],
    ids=_adopt_lane_refusal_case_id,
)
def test_adopt_lane_refusals_write_nothing(case: AdoptLaneRefusalCase) -> None:
    # GIVEN
    store = FakeGithubStore(
        case.config,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=case.labels,
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.adopt_ticket(store, "1", None, case.lane, None, AT)
    issue = store.get_issue("1")
    assert issue is not None
    assert issue.labels == case.labels
    assert issue.body == "Body of 1"
    assert backend.parse_record(issue.body) is None


def test_discard_removes_lane_label_with_state_label() -> None:
    # GIVEN
    store = make_lane_store(["1"], CONFIG_LANES)
    backend.adopt_ticket(store, "1", None, "Feature", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    # WHEN
    discarded = backend.discard_ticket(store, "1", claim.token, AT)
    issue = store.get_issue("1")
    # THEN
    assert discarded == "1"
    assert issue is not None
    assert issue.labels == ()
    assert issue.body == "Body of 1"


def test_set_lane_swaps_lane_labels_and_keeps_claim() -> None:
    # GIVEN
    store = make_lane_store(["1"], CONFIG_LANES)
    backend.adopt_ticket(store, "1", None, "Feature", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    # WHEN
    moved = backend.set_lane(store, "1", "Bug", claim.token)
    issue = store.get_issue("1")
    # THEN
    assert moved == "1"
    assert issue is not None
    assert issue.labels == ("workpull:Backlog", "workpull-lane:Bug")
    assert backend.get_lane(store, "1") == "Bug"
    # Set-lane changes neither state nor sub-state, so
    # the history is carried unchanged.
    assert backend.get_times(store, "1") == (
        backend.Interval("Backlog", "wait", AT, AT),
        backend.Interval("Backlog", "in_work", AT, None),
    )
    assert backend.stop_ticket(store, "1", claim.token, AT) == "1"


def test_set_lane_wrong_token_fails_and_changes_nothing() -> None:
    # GIVEN
    store = make_lane_store(["1"], CONFIG_LANES)
    backend.adopt_ticket(store, "1", None, "Feature", None, AT)
    backend.claim_ticket(store, "Backlog", AT)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.set_lane(store, "1", "Bug", "wrong-token")
    issue = store.get_issue("1")
    assert issue is not None
    assert issue.labels == ("workpull:Backlog", "workpull-lane:Feature")


def test_set_lane_unadopted_fails() -> None:
    # GIVEN
    store = make_lane_store(["1"], CONFIG_LANES)
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.set_lane(store, "1", "Bug", "token-1")


def test_system_move_keeps_lane_label() -> None:
    # GIVEN
    store = make_lane_store(["1"], CONFIG_LANES)
    backend.adopt_ticket(store, "1", None, "Feature", None, AT)
    claim = backend.claim_ticket(store, "Backlog", AT)
    backend.finish_ticket(store, "1", claim.token, AT)
    # WHEN
    backend.system_move(store, "1", "In Progress", AT)
    issue = store.get_issue("1")
    # THEN
    assert issue is not None
    assert issue.labels == ("workpull:In Progress", "workpull-lane:Feature")


class MalformedLaneConfigCase(NamedTuple):
    case_name: str
    config: str


def _malformed_lane_config_case_id(case: MalformedLaneConfigCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        MalformedLaneConfigCase(
            case_name="swimlanes_not_a_list",
            config=CONFIG_LANES.replace(
                'swimlanes = ["Bug", "Feature"]', 'swimlanes = "Bug"'
            ),
        ),
        MalformedLaneConfigCase(
            case_name="swimlane_not_a_string",
            config=CONFIG_LANES.replace(
                'swimlanes = ["Bug", "Feature"]', "swimlanes = [1]"
            ),
        ),
        MalformedLaneConfigCase(
            case_name="default_lane_not_a_string",
            config=CONFIG_LANES.replace('default_lane = "Feature"', "default_lane = 1"),
        ),
    ],
    ids=_malformed_lane_config_case_id,
)
def test_malformed_lane_config_fails(case: MalformedLaneConfigCase) -> None:
    # GIVEN
    store = FakeGithubStore(
        case.config,
        [
            adopted_issue("1", ("workpull:Backlog",), "5", False),
            backend.Issue(
                number="2", body="Body of 2", labels=(), state="open", state_reason=None
            ),
        ],
    )
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.count_state(store, "Backlog")
    with pytest.raises(backend.AdapterFailure):
        backend.adopt_ticket(store, "2", None, "Bug", None, AT)


def write_lane_file_store(numbers: list[str]) -> None:
    Path("github_state.json").write_text(
        json.dumps(
            {
                "config": CONFIG_LANES,
                "issues": [
                    {"number": number, "body": f"Body of {number}", "labels": []}
                    for number in numbers
                ],
            }
        )
    )


def test_run_lane_hooks_against_file_store(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        write_lane_file_store(["1"])
        base_env = {"WORKPULL_GITHUB_STATE_FILE": "github_state.json"}
        adopt_env = dict(base_env)
        adopt_env["WORKPULL_TICKET"] = "1"
        adopt_env["WORKPULL_LANE"] = "Feature"
        adopt_env["WORKPULL_TIMESTAMP"] = AT
        backend.run_adopt(adopt_env)
        lane_env = dict(base_env)
        lane_env["WORKPULL_TICKET"] = "1"
        count_env = dict(base_env)
        count_env["WORKPULL_STATE"] = "Backlog"
        claim_env = dict(base_env)
        claim_env["WORKPULL_STATE"] = "Backlog"
        claim_env["WORKPULL_TIMESTAMP"] = AT
        _claim_code, claim_output = backend.run_claim_ticket(claim_env)
        token = tomllib.loads(claim_output)["token"]
        set_lane_env = dict(base_env)
        set_lane_env["WORKPULL_TICKET"] = "1"
        set_lane_env["WORKPULL_LANE"] = "Bug"
        set_lane_env["WORKPULL_TOKEN"] = token
        # WHEN
        lane_before = backend.run_get_lane(lane_env)
        count_before = backend.run_count(count_env)
        set_lane = backend.run_set_lane(set_lane_env)
        lane_after = backend.run_get_lane(lane_env)
        count_after = backend.run_count(count_env)
    # THEN
    assert lane_before == (0, "Feature\n")
    assert count_before == (
        0,
        "count = 1\n" 'lanes = {"Bug" = 0, ' '"Feature" = 1}\n',
    )
    assert set_lane == (0, "1\n")
    assert lane_after == (0, "Bug\n")
    assert count_after == (
        0,
        "count = 1\n" 'lanes = {"Bug" = 1, ' '"Feature" = 0}\n',
    )


def test_run_set_lane_with_missing_context_fails() -> None:
    # GIVEN
    env = {"WORKPULL_GITHUB_STATE_FILE": "github_state.json"}
    # WHEN
    actual = backend.run_set_lane(env)
    # THEN
    assert actual == (1, "")


def test_run_get_lane_with_missing_context_fails() -> None:
    # GIVEN
    env = {"WORKPULL_GITHUB_STATE_FILE": "github_state.json"}
    # WHEN
    actual = backend.run_get_lane(env)
    # THEN
    assert actual == (1, "")


def test_hook_scripts_get_lane_and_set_lane_via_subprocess(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        write_lane_file_store(["1"])
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("WORKPULL_")
        }
        env["WORKPULL_GITHUB_STATE_FILE"] = "github_state.json"
        env["WORKPULL_TICKET"] = "1"
        env["WORKPULL_LANE"] = "Feature"
        env["WORKPULL_TIMESTAMP"] = AT
        subprocess.run(
            [sys.executable, str(ADAPTER_DIR / "adopt.py")],
            env=env,
            capture_output=True,
            text=True,
        )
        _claim_code, claim_output = backend.run_claim_ticket(
            {
                "WORKPULL_GITHUB_STATE_FILE": "github_state.json",
                "WORKPULL_STATE": "Backlog",
                "WORKPULL_TIMESTAMP": AT,
            }
        )
        token = tomllib.loads(claim_output)["token"]
        # WHEN
        lane_before = subprocess.run(
            [sys.executable, str(ADAPTER_DIR / "get_lane.py")],
            env=env,
            capture_output=True,
            text=True,
        )
        set_lane_env = dict(env)
        set_lane_env["WORKPULL_LANE"] = "Bug"
        set_lane_env["WORKPULL_TOKEN"] = token
        set_lane = subprocess.run(
            [sys.executable, str(ADAPTER_DIR / "set_lane.py")],
            env=set_lane_env,
            capture_output=True,
            text=True,
        )
        lane_after = subprocess.run(
            [sys.executable, str(ADAPTER_DIR / "get_lane.py")],
            env=env,
            capture_output=True,
            text=True,
        )
    # THEN
    assert lane_before.returncode == 0
    assert lane_before.stdout == "Feature\n"
    assert set_lane.returncode == 0
    assert set_lane.stdout == "1\n"
    assert lane_after.returncode == 0
    assert lane_after.stdout == "Bug\n"


CONFIG_ROUTES = (
    'states = ["Options", "Backlog", "Bottleneck", "Review", "Done"]\n'
    'default_route = "needs-bottleneck"\n'
    "\n"
    "[wip_limits]\n"
    "Options = inf\n"
    "Backlog = 3\n"
    "Bottleneck = 1\n"
    "Review = 3\n"
    "Done = inf\n"
    "\n"
    "[routes]\n"
    'needs-bottleneck = ["Options", "Backlog", "Bottleneck", "Review", "Done"]\n'
    'bypass = ["Options", "Backlog", "Review", "Done"]\n'
)


def test_describe_omits_route_keys() -> None:
    # GIVEN
    store = FakeGithubStore(CONFIG_ROUTES, [])
    # WHEN
    actual = backend.describe_output(store)
    # THEN
    assert actual == (
        'states = ["Options", "Backlog", "Bottleneck", "Review", "Done"]\n'
        "\n"
        "[wip_limits]\n"
        '"Options" = inf\n'
        '"Backlog" = 3\n'
        '"Bottleneck" = 1\n'
        '"Review" = 3\n'
        '"Done" = inf\n'
    )


class RouteMalformedCase(NamedTuple):
    case_name: str
    config: str


def _route_malformed_case_id(case: RouteMalformedCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        RouteMalformedCase(
            case_name="routes_not_a_table",
            config=CONFIG_ROUTES.replace(
                'default_route = "needs-bottleneck"\n',
                'default_route = "needs-bottleneck"\nroutes = "needs-bottleneck"\n',
            ).replace(
                "[routes]\n"
                'needs-bottleneck = ["Options", "Backlog", "Bottleneck", "Review", "Done"]\n'
                'bypass = ["Options", "Backlog", "Review", "Done"]\n',
                "",
            ),
        ),
        RouteMalformedCase(
            case_name="route_not_a_list",
            config=CONFIG_ROUTES.replace(
                'bypass = ["Options", "Backlog", "Review", "Done"]',
                'bypass = "Options"',
            ),
        ),
        RouteMalformedCase(
            case_name="route_names_undeclared_state",
            config=CONFIG_ROUTES.replace(
                'bypass = ["Options", "Backlog", "Review", "Done"]',
                'bypass = ["Options", "Backlog", "Elsewhere", "Done"]',
            ),
        ),
        RouteMalformedCase(
            case_name="route_repeats_a_state",
            config=CONFIG_ROUTES.replace(
                'bypass = ["Options", "Backlog", "Review", "Done"]',
                'bypass = ["Options", "Backlog", "Backlog", "Review", "Done"]',
            ),
        ),
        RouteMalformedCase(
            case_name="route_does_not_start_at_first_state",
            config=CONFIG_ROUTES.replace(
                'bypass = ["Options", "Backlog", "Review", "Done"]',
                'bypass = ["Backlog", "Review", "Done"]',
            ),
        ),
        RouteMalformedCase(
            case_name="route_does_not_end_at_last_state",
            config=CONFIG_ROUTES.replace(
                'bypass = ["Options", "Backlog", "Review", "Done"]',
                'bypass = ["Options", "Backlog", "Review"]',
            ),
        ),
        RouteMalformedCase(
            case_name="empty_route",
            config=CONFIG_ROUTES.replace(
                'bypass = ["Options", "Backlog", "Review", "Done"]',
                "bypass = []",
            ),
        ),
        RouteMalformedCase(
            case_name="routes_without_default_route",
            config=CONFIG_ROUTES.replace('default_route = "needs-bottleneck"\n', ""),
        ),
        RouteMalformedCase(
            case_name="default_route_names_no_route",
            config=CONFIG_ROUTES.replace(
                'default_route = "needs-bottleneck"', 'default_route = "nope"'
            ),
        ),
        RouteMalformedCase(
            case_name="default_route_not_a_string",
            config=CONFIG_ROUTES.replace(
                'default_route = "needs-bottleneck"', "default_route = 1"
            ),
        ),
    ],
    ids=_route_malformed_case_id,
)
def test_malformed_routes_config_fails(case: RouteMalformedCase) -> None:
    # GIVEN
    store = FakeGithubStore(
        case.config,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=(),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match="malformed workpull.toml"):
        backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)


def test_adopt_applies_default_route_label() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_ROUTES,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=(),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN
    adopted = backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    issue = store.get_issue("1")
    # THEN
    assert adopted == "1"
    assert issue is not None
    assert issue.labels == ("workpull:Options", "workpull-route:needs-bottleneck")


def test_adopt_keeps_declared_route_label() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_ROUTES,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=("workpull-route:bypass",),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN
    adopted = backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    issue = store.get_issue("1")
    # THEN
    assert adopted == "1"
    assert issue is not None
    assert issue.labels == ("workpull-route:bypass", "workpull:Options")


def test_adopt_refuses_undeclared_route_label() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_ROUTES,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=("workpull-route:nope",),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match="route is not declared: nope"):
        backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    issue = store.get_issue("1")
    assert issue is not None
    assert issue.body == "Body of 1"
    assert issue.labels == ("workpull-route:nope",)


def test_adopt_refuses_route_label_on_routeless_board() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=("workpull-route:bypass",),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN / THEN
    with pytest.raises(
        backend.AdapterFailure, match="ticket already carries a route: 1"
    ):
        backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)


def test_adopt_in_progress_off_route_refused() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_ROUTES,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=("workpull:Bottleneck", "workpull-route:bypass"),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN / THEN
    with pytest.raises(
        backend.AdapterFailure, match="route does not pass through: Bottleneck"
    ):
        backend.adopt_ticket(store, "1", "Bottleneck", "WORKPULL_NO_LANE", None, AT)


def test_list_done_offers_candidates_by_route() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_ROUTES,
        [
            adopted_issue(
                "1",
                ("workpull:Backlog", "workpull-route:needs-bottleneck"),
                "5",
                True,
            ),
            adopted_issue(
                "2",
                ("workpull:Backlog", "workpull-route:bypass"),
                "6",
                True,
            ),
        ],
    )
    # WHEN / THEN
    assert backend.list_done(store, "Bottleneck") == ("1",)
    assert backend.list_done(store, "Review") == ("2",)
    assert backend.list_done(store, "Backlog") == ()
    assert backend.list_done(store, "Options") == ()
    assert backend.list_done(store, "Done") == ()


def test_list_done_never_offers_ticket_off_its_route() -> None:
    # GIVEN a hand-edited state label: the ticket sits in
    # Bottleneck, which its route does not pass through
    store = FakeGithubStore(
        CONFIG_ROUTES,
        [
            adopted_issue(
                "1",
                ("workpull:Bottleneck", "workpull-route:bypass"),
                "5",
                True,
            ),
        ],
    )
    # WHEN / THEN
    for state in ("Options", "Backlog", "Bottleneck", "Review", "Done"):
        assert backend.list_done(store, state) == ()


def test_system_move_follows_route() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_ROUTES,
        [
            adopted_issue(
                "2",
                ("workpull:Backlog", "workpull-route:bypass"),
                "6",
                True,
            ),
        ],
    )
    # WHEN
    moved = backend.system_move(store, "2", "Review", AT)
    issue = store.get_issue("2")
    # THEN
    assert moved == "2"
    assert issue is not None
    assert issue.labels == ("workpull:Review", "workpull-route:bypass")
    assert record_of(store, "2").finished is False


def test_system_move_refuses_off_route_move() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_ROUTES,
        [
            adopted_issue(
                "2",
                ("workpull:Backlog", "workpull-route:bypass"),
                "6",
                True,
            ),
        ],
    )
    # WHEN / THEN
    with pytest.raises(
        backend.AdapterFailure, match="ticket cannot move to: Bottleneck"
    ):
        backend.system_move(store, "2", "Bottleneck", AT)


def test_system_move_refuses_ticket_off_its_route() -> None:
    # GIVEN a hand-edited state label: the ticket sits in
    # Bottleneck, which its route does not pass through
    store = FakeGithubStore(
        CONFIG_ROUTES,
        [
            adopted_issue(
                "1",
                ("workpull:Bottleneck", "workpull-route:bypass"),
                "5",
                True,
            ),
        ],
    )
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match="ticket cannot move to: Review"):
        backend.system_move(store, "1", "Review", AT)


def test_system_move_into_last_state_closes_issue() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_ROUTES,
        [
            adopted_issue(
                "2",
                ("workpull:Review", "workpull-route:bypass"),
                "6",
                True,
            ),
        ],
    )
    # WHEN
    moved = backend.system_move(store, "2", "Done", AT)
    issue = store.get_issue("2")
    # THEN
    assert moved == "2"
    assert issue is not None
    assert issue.labels == ("workpull:Done", "workpull-route:bypass")
    assert issue.state == "closed"
    assert issue.state_reason == "completed"


def test_discard_strips_route_label() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG_ROUTES,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=("workpull-route:bypass",),
                state="open",
                state_reason=None,
            )
        ],
    )
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT)
    claim = backend.claim_ticket(store, "Options", AT)
    # WHEN
    discarded = backend.discard_ticket(store, "1", claim.token, AT)
    issue = store.get_issue("1")
    # THEN
    assert discarded == "1"
    assert issue is not None
    assert issue.labels == ()
    assert issue.state == "closed"
    assert issue.state_reason == "not_planned"


def test_file_store_bottleneck_board_end_to_end(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN a bottleneck board on the file-backed store:
    # ticket 1 takes the default route through the
    # bottleneck, ticket 2 is labeled for the bypass
    with isolated_filesystem():
        Path("github_state.json").write_text(
            json.dumps(
                {
                    "config": CONFIG_ROUTES,
                    "issues": [
                        {"number": "1", "body": "Body of 1", "labels": []},
                        {
                            "number": "2",
                            "body": "Body of 2",
                            "labels": ["workpull-route:bypass"],
                        },
                    ],
                }
            )
        )
        base_env = {"WORKPULL_GITHUB_STATE_FILE": "github_state.json"}

        def _env(**extra: str) -> dict[str, str]:
            env = dict(base_env)
            env.update(extra)
            return env

        def _claim_and_finish(state: str, ticket: str) -> None:
            code, output = backend.run_claim_ticket(
                _env(WORKPULL_STATE=state, WORKPULL_TIMESTAMP=AT)
            )
            assert code == 0
            claim = tomllib.loads(output)
            assert claim["ticket"] == ticket
            code, output = backend.run_finish(
                _env(
                    WORKPULL_TICKET=ticket,
                    WORKPULL_TOKEN=claim["token"],
                    WORKPULL_TIMESTAMP=AT,
                )
            )
            assert (code, output) == (0, f"{ticket}\n")

        def _candidates(state: str) -> tuple[str, ...]:
            code, output = backend.run_list_done(_env(WORKPULL_STATE=state))
            assert code == 0
            return tuple(tomllib.loads(output)["tickets"])

        def _move(ticket: str, to_state: str) -> None:
            code, output = backend.run_system_move(
                _env(
                    WORKPULL_TICKET=ticket,
                    WORKPULL_TO_STATE=to_state,
                    WORKPULL_TIMESTAMP=AT,
                )
            )
            assert (code, output) == (0, f"{ticket}\n")

        def _count(state: str) -> str:
            code, output = backend.run_count(_env(WORKPULL_STATE=state))
            assert code == 0
            return output

        # WHEN both tickets are adopted and worked through Options
        for ticket in ("1", "2"):
            code, output = backend.run_adopt(
                _env(
                    WORKPULL_TICKET=ticket,
                    WORKPULL_LANE="WORKPULL_NO_LANE",
                    WORKPULL_TIMESTAMP=AT,
                )
            )
            assert (code, output) == (0, f"{ticket}\n")
        _claim_and_finish("Options", "1")
        assert _candidates("Backlog") == ("1",)
        _move("1", "Backlog")
        _claim_and_finish("Options", "2")
        assert _candidates("Backlog") == ("2",)
        _move("2", "Backlog")

        # WHEN ticket 1 is worked in Backlog
        _claim_and_finish("Backlog", "1")

        # THEN it is offered to the bottleneck, not to Review
        assert _candidates("Bottleneck") == ("1",)
        assert _candidates("Review") == ()
        _move("1", "Bottleneck")

        # WHEN ticket 2 is worked in Backlog
        _claim_and_finish("Backlog", "2")

        # THEN it is offered to Review, bypassing the bottleneck
        assert _candidates("Review") == ("2",)
        assert _candidates("Bottleneck") == ()
        _move("2", "Review")

        # AND the bottleneck counts only the ticket that needs it
        assert _count("Bottleneck") == "count = 1\n"
        assert _count("Review") == "count = 1\n"

        # WHEN both tickets are worked to the end of their routes
        _claim_and_finish("Bottleneck", "1")
        assert _candidates("Review") == ("1",)
        _move("1", "Review")
        _claim_and_finish("Review", "1")
        assert _candidates("Done") == ("1",)
        _move("1", "Done")
        _claim_and_finish("Review", "2")
        assert _candidates("Done") == ("2",)
        _move("2", "Done")

        stored = json.loads(Path("github_state.json").read_text())

    # THEN both issues are closed as completed in Done,
    # each keeping its route label
    by_number = {issue["number"]: issue for issue in stored["issues"]}
    assert by_number["1"]["state"] == "closed"
    assert by_number["1"]["state_reason"] == "completed"
    assert by_number["1"]["labels"] == [
        "workpull:Done",
        "workpull-route:needs-bottleneck",
    ]
    assert by_number["2"]["state"] == "closed"
    assert by_number["2"]["state_reason"] == "completed"
    assert by_number["2"]["labels"] == ["workpull-route:bypass", "workpull:Done"]


# Enter and exit times (design 029): core stamps each
# mutating hook call with WORKPULL_TIMESTAMP, the adapter
# records the history in the ticket's record, and
# get-times answers the intervals derived from it.

AT_ADOPT = "2026-12-09T18:00:00.000000Z"
AT_CLAIM = "2026-12-09T18:05:00.000000Z"
AT_FINISH = "2026-12-09T18:20:00.000000Z"
AT_MOVE = "2026-12-09T18:21:00.000000Z"
AT_STOP = "2026-12-09T18:10:00.000000Z"
AT_CONTINUE = "2026-12-09T18:25:00.000000Z"


def test_get_times_records_the_whole_lifecycle() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT_ADOPT)
    claim = backend.claim_ticket(store, "Backlog", AT_CLAIM)
    backend.finish_ticket(store, "1", claim.token, AT_FINISH)
    backend.system_move(store, "1", "In Progress", AT_MOVE)
    # WHEN
    actual = backend.get_times(store, "1")
    # THEN
    assert actual == (
        backend.Interval("Backlog", "wait", AT_ADOPT, AT_CLAIM),
        backend.Interval("Backlog", "in_work", AT_CLAIM, AT_FINISH),
        backend.Interval("Backlog", "done", AT_FINISH, AT_MOVE),
        backend.Interval("In Progress", "wait", AT_MOVE, None),
    )


def test_get_times_stop_and_reclaim_split_touch_time() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT_ADOPT)
    claim = backend.claim_ticket(store, "Backlog", AT_CLAIM)
    backend.stop_ticket(store, "1", claim.token, AT_STOP)
    backend.claim_ticket(store, "Backlog", AT_FINISH)
    # WHEN
    actual = backend.get_times(store, "1")
    # THEN
    assert actual == (
        backend.Interval("Backlog", "wait", AT_ADOPT, AT_CLAIM),
        backend.Interval("Backlog", "in_work", AT_CLAIM, AT_STOP),
        backend.Interval("Backlog", "wait", AT_STOP, AT_FINISH),
        backend.Interval("Backlog", "in_work", AT_FINISH, None),
    )


def test_get_times_claim_on_done_adds_no_interval() -> None:
    # GIVEN a finished ticket claimed again, then continued
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT_ADOPT)
    claim = backend.claim_ticket(store, "Backlog", AT_CLAIM)
    backend.finish_ticket(store, "1", claim.token, AT_FINISH)
    reclaim = backend.claim_ticket(store, "Backlog", AT_MOVE)
    backend.continue_ticket(store, "1", reclaim.token, AT_CONTINUE)
    # WHEN
    actual = backend.get_times(store, "1")
    # THEN the claim on the done ticket is a lock, not a
    # sub-state: done runs until the continue
    assert actual == (
        backend.Interval("Backlog", "wait", AT_ADOPT, AT_CLAIM),
        backend.Interval("Backlog", "in_work", AT_CLAIM, AT_FINISH),
        backend.Interval("Backlog", "done", AT_FINISH, AT_CONTINUE),
        backend.Interval("Backlog", "in_work", AT_CONTINUE, None),
    )


def test_get_times_adopt_closed_records_terminal_entry() -> None:
    # GIVEN
    store = FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number="1",
                body="Body of 1",
                labels=(),
                state="closed",
                state_reason="completed",
            )
        ],
    )
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT_ADOPT)
    # WHEN
    actual = backend.get_times(store, "1")
    # THEN
    assert actual == (backend.Interval("Done", "wait", AT_ADOPT, None),)


def test_get_times_discarded_ticket_is_not_provided() -> None:
    # GIVEN
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT_ADOPT)
    claim = backend.claim_ticket(store, "Backlog", AT_CLAIM)
    backend.discard_ticket(store, "1", claim.token, AT_FINISH)
    # WHEN / THEN the record is gone with the ticket, so
    # its times are not provided: the backend's choice
    with pytest.raises(backend.AdapterFailure):
        backend.get_times(store, "1")


def test_get_times_unadopted_ticket_fails() -> None:
    # GIVEN
    store = make_store(["1"])
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.get_times(store, "1")


def test_get_times_record_without_history_answers_empty() -> None:
    # GIVEN a record written before history existed
    body = (
        "Body of 1\n\n<!-- workpull:record:start -->\n"
        '```toml\nkey = "5"\n```\n<!-- workpull:record:end -->\n'
    )
    store = FakeGithubStore(
        CONFIG,
        [
            backend.Issue(
                number="1",
                body=body,
                labels=("workpull:Backlog",),
                state="open",
                state_reason=None,
            )
        ],
    )
    # WHEN
    actual = backend.get_times(store, "1")
    # THEN history cannot be backfilled
    assert actual == ()
    # AND the next transition starts recording
    backend.claim_ticket(store, "Backlog", AT_CLAIM)
    assert backend.get_times(store, "1") == (
        backend.Interval("Backlog", "in_work", AT_CLAIM, None),
    )


def test_prioritize_bottom_ranks_below_the_line() -> None:
    # GIVEN three adopted tickets, the first moved to
    # the top so its key no longer sits last
    store = make_store(["1", "2", "3"])
    for number in ["1", "2", "3"]:
        backend.adopt_ticket(store, number, None, "WORKPULL_NO_LANE", None, AT_ADOPT)
    backend.prioritize_ticket(store, "1", "WORKPULL_TOP")
    # WHEN
    backend.prioritize_ticket(store, "1", "WORKPULL_BOTTOM")
    # THEN it ranks below every other ticket
    keys = {number: record_of(store, number).key for number in ["1", "2", "3"]}
    assert keys["1"] > keys["2"]
    assert keys["1"] > keys["3"]
    assert len(set(keys.values())) == 3


def test_prioritize_preserves_history() -> None:
    # GIVEN
    store = make_store(["1", "2"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT_ADOPT)
    backend.adopt_ticket(store, "2", None, "WORKPULL_NO_LANE", None, AT_ADOPT)
    # WHEN
    backend.prioritize_ticket(store, "2", "WORKPULL_TOP")
    # THEN
    assert backend.get_times(store, "1") == (
        backend.Interval("Backlog", "wait", AT_ADOPT, None),
    )
    assert backend.get_times(store, "2") == (
        backend.Interval("Backlog", "wait", AT_ADOPT, None),
    )


class MalformedHistoryCase(NamedTuple):
    case_name: str
    history_toml: str


@pytest.mark.parametrize(
    "case",
    [
        MalformedHistoryCase("not_a_list", "history = 1\n"),
        MalformedHistoryCase(
            "missing_entered",
            '[[history]]\nstate = "Backlog"\nsubstate = "wait"\n',
        ),
        MalformedHistoryCase(
            "unknown_substate",
            "[[history]]\n"
            'state = "Backlog"\n'
            'substate = "blocked"\n'
            f'entered = "{AT_ADOPT}"\n',
        ),
        MalformedHistoryCase(
            "entered_not_a_timestamp",
            "[[history]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "yesterday"\n',
        ),
        MalformedHistoryCase(
            "entered_missing_fraction",
            "[[history]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:00:00Z"\n',
        ),
        MalformedHistoryCase(
            "entered_one_digit_fraction",
            "[[history]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:00:00.1Z"\n',
        ),
        MalformedHistoryCase(
            "entered_seven_digit_fraction",
            "[[history]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:00:00.0000000Z"\n',
        ),
        MalformedHistoryCase(
            "entered_runs_backwards",
            "[[history]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            'entered = "2026-12-09T18:05:00.000000Z"\n'
            "[[history]]\n"
            'state = "Backlog"\n'
            'substate = "in_work"\n'
            'entered = "2026-12-09T18:00:00.000000Z"\n',
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_parse_record_rejects_malformed_history(
    case: MalformedHistoryCase,
) -> None:
    # GIVEN
    body = (
        "Body of 1\n\n<!-- workpull:record:start -->\n"
        f'```toml\nkey = "5"\n{case.history_toml}```\n'
        "<!-- workpull:record:end -->\n"
    )
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure):
        backend.parse_record(body)


def test_finish_without_state_label_fails() -> None:
    # GIVEN a claimed ticket whose state label was removed
    store = make_store(["1"])
    backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT_ADOPT)
    claim = backend.claim_ticket(store, "Backlog", AT_CLAIM)
    issue = store.get_issue("1")
    assert issue is not None
    store.update_issue(
        backend.Issue(
            number="1",
            body=issue.body,
            labels=(),
            state=issue.state,
            state_reason=issue.state_reason,
        )
    )
    # WHEN / THEN the entry cannot be recorded without a state
    with pytest.raises(backend.AdapterFailure):
        backend.finish_ticket(store, "1", claim.token, AT_FINISH)


def test_run_get_times_prints_toml(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        Path("github_state.json").write_text(
            json.dumps(
                {
                    "config": CONFIG,
                    "issues": [
                        {
                            "number": "1",
                            "body": backend.render_body(
                                "Body of 1",
                                backend.Record(
                                    key="5",
                                    finished=False,
                                    token_hash=None,
                                    history=(
                                        backend.HistoryEntry(
                                            "Backlog", "wait", AT_ADOPT
                                        ),
                                        backend.HistoryEntry(
                                            "Backlog", "in_work", AT_CLAIM
                                        ),
                                    ),
                                ),
                            ),
                            "labels": ["workpull:Backlog"],
                        }
                    ],
                }
            )
        )
        env = {
            "WORKPULL_GITHUB_STATE_FILE": "github_state.json",
            "WORKPULL_TICKET": "1",
        }
        # WHEN
        code, output = backend.run_get_times(env)
        # THEN
        assert code == 0
        assert output == (
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "wait"\n'
            f'entered = "{AT_ADOPT}"\n'
            f'exited = "{AT_CLAIM}"\n'
            "[[intervals]]\n"
            'state = "Backlog"\n'
            'substate = "in_work"\n'
            f'entered = "{AT_CLAIM}"\n'
        )


def test_run_get_times_missing_ticket_returns_failure() -> None:
    # GIVEN
    env = {"WORKPULL_GITHUB_STATE_FILE": "github_state.json"}
    # WHEN
    code, output = backend.run_get_times(env)
    # THEN
    assert (code, output) == (1, "")


def test_run_finish_without_timestamp_fails_and_writes_nothing(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        store = make_store(["1"])
        backend.adopt_ticket(store, "1", None, "WORKPULL_NO_LANE", None, AT_ADOPT)
        claim = backend.claim_ticket(store, "Backlog", AT_CLAIM)
        issue = store.get_issue("1")
        assert issue is not None
        Path("github_state.json").write_text(
            json.dumps(
                {
                    "config": CONFIG,
                    "issues": [
                        {
                            "number": "1",
                            "body": issue.body,
                            "labels": list(issue.labels),
                        }
                    ],
                }
            )
        )
        env = {
            "WORKPULL_GITHUB_STATE_FILE": "github_state.json",
            "WORKPULL_TICKET": "1",
            "WORKPULL_TOKEN": claim.token,
        }
        # WHEN the stamp core always sends is missing
        code, output = backend.run_finish(env)
        # THEN
        assert (code, output) == (1, "")
        stored = json.loads(Path("github_state.json").read_text())
        record = backend.parse_record(stored["issues"][0]["body"])
        assert record is not None
        assert record.finished is False


def test_run_finish_with_malformed_timestamp_fails(
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    with isolated_filesystem():
        Path("github_state.json").write_text(
            json.dumps({"config": CONFIG, "issues": []})
        )
        env = {
            "WORKPULL_GITHUB_STATE_FILE": "github_state.json",
            "WORKPULL_TICKET": "1",
            "WORKPULL_TOKEN": "token-1",
            "WORKPULL_TIMESTAMP": "yesterday",
        }
        # WHEN
        code, output = backend.run_finish(env)
        # THEN
        assert (code, output) == (1, "")


class PartialDeclarationCase(NamedTuple):
    case_name: str
    config: str


def _partial_declaration_case_id(case: PartialDeclarationCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        PartialDeclarationCase(
            case_name="default_route_without_routes",
            config='default_route = "bypass"\n' + CONFIG,
        ),
        PartialDeclarationCase(
            case_name="empty_routes_table",
            config=CONFIG + "\n[routes]\n",
        ),
        PartialDeclarationCase(
            case_name="github_project_not_an_integer",
            config='github_project = "3"\n' + CONFIG,
        ),
        PartialDeclarationCase(
            case_name="default_lane_without_swimlanes",
            config='default_lane = "Feature"\n' + CONFIG,
        ),
        PartialDeclarationCase(
            case_name="expedite_lane_without_swimlanes",
            config='expedite_lane = "Expedite"\n' + CONFIG,
        ),
        PartialDeclarationCase(
            case_name="default_lane_not_a_swimlane",
            config=CONFIG_LANES_PROJECT.replace(
                'default_lane = "Feature"', 'default_lane = "Elsewhere"'
            ),
        ),
        PartialDeclarationCase(
            case_name="expedite_lane_is_default_lane",
            config=CONFIG_LANES_PROJECT.replace(
                "github_project = 3", 'expedite_lane = "Feature"'
            ),
        ),
        PartialDeclarationCase(
            case_name="feature_value_not_boolean",
            config=CONFIG + "\n[features]\nalpha = 1\n",
        ),
        PartialDeclarationCase(
            case_name="empty_features_table",
            config=CONFIG + "\n[features]\n",
        ),
        PartialDeclarationCase(
            case_name="feature_name_with_quote",
            config=CONFIG + '\n[features]\n"a\\"b" = true\n',
        ),
        PartialDeclarationCase(
            case_name="feature_name_with_newline",
            config=CONFIG + '\n[features]\n"a\\nb" = true\n',
        ),
        PartialDeclarationCase(
            case_name="feature_name_with_dot",
            config=CONFIG + '\n[features]\n"alpha.beta" = true\n',
        ),
        PartialDeclarationCase(
            case_name="feature_name_with_leading_space",
            config=CONFIG + '\n[features]\n" alpha" = true\n',
        ),
        PartialDeclarationCase(
            case_name="feature_name_with_trailing_space",
            config=CONFIG + '\n[features]\n"alpha " = true\n',
        ),
        PartialDeclarationCase(
            case_name="feature_name_empty",
            config=CONFIG + '\n[features]\n"" = true\n',
        ),
        PartialDeclarationCase(
            case_name="github_project_zero",
            config="github_project = 0\n" + CONFIG,
        ),
        PartialDeclarationCase(
            case_name="github_project_negative",
            config="github_project = -1\n" + CONFIG,
        ),
        PartialDeclarationCase(
            case_name="routes_without_default_route",
            config=CONFIG_ROUTES.replace('default_route = "needs-bottleneck"\n', ""),
        ),
        PartialDeclarationCase(
            case_name="route_not_a_list",
            config=CONFIG_ROUTES.replace(
                'bypass = ["Options", "Backlog", "Review", "Done"]',
                'bypass = "Options"',
            ),
        ),
        PartialDeclarationCase(
            case_name="route_names_undeclared_state",
            config=CONFIG_ROUTES.replace(
                'bypass = ["Options", "Backlog", "Review", "Done"]',
                'bypass = ["Options", "Backlog", "Elsewhere", "Done"]',
            ),
        ),
        PartialDeclarationCase(
            case_name="route_entry_not_a_string",
            config=CONFIG_ROUTES.replace(
                'bypass = ["Options", "Backlog", "Review", "Done"]',
                'bypass = ["Options", 1, "Review", "Done"]',
            ),
        ),
        PartialDeclarationCase(
            case_name="route_repeats_a_state",
            config=CONFIG_ROUTES.replace(
                'bypass = ["Options", "Backlog", "Review", "Done"]',
                'bypass = ["Options", "Backlog", "Backlog", "Review", "Done"]',
            ),
        ),
        PartialDeclarationCase(
            case_name="route_does_not_start_at_first_state",
            config=CONFIG_ROUTES.replace(
                'bypass = ["Options", "Backlog", "Review", "Done"]',
                'bypass = ["Backlog", "Review", "Done"]',
            ),
        ),
        PartialDeclarationCase(
            case_name="route_does_not_end_at_last_state",
            config=CONFIG_ROUTES.replace(
                'bypass = ["Options", "Backlog", "Review", "Done"]',
                'bypass = ["Options", "Backlog", "Review"]',
            ),
        ),
        PartialDeclarationCase(
            case_name="empty_route",
            config=CONFIG_ROUTES.replace(
                'bypass = ["Options", "Backlog", "Review", "Done"]',
                "bypass = []",
            ),
        ),
        PartialDeclarationCase(
            case_name="default_route_names_no_route",
            config=CONFIG_ROUTES.replace(
                'default_route = "needs-bottleneck"', 'default_route = "nope"'
            ),
        ),
        PartialDeclarationCase(
            case_name="default_route_not_a_string",
            config=CONFIG_ROUTES.replace(
                'default_route = "needs-bottleneck"', "default_route = 1"
            ),
        ),
    ],
    ids=_partial_declaration_case_id,
)
def test_partial_declaration_config_fails(case: PartialDeclarationCase) -> None:
    # GIVEN
    store = FakeGithubStore(case.config, [])
    # WHEN / THEN
    with pytest.raises(backend.AdapterFailure, match="malformed workpull.toml"):
        backend.describe_output(store)


def test_describe_passes_features_through() -> None:
    # GIVEN
    store = FakeGithubStore(CONFIG + "\n[features]\nzeta = false\nalpha = true\n", [])
    # WHEN
    actual = backend.describe_output(store)
    # THEN
    assert actual == (
        'states = ["Backlog", "In Progress", "Done"]\n'
        "\n"
        "[wip_limits]\n"
        '"Backlog" = inf\n'
        '"In Progress" = 1\n'
        '"Done" = inf\n'
        "\n"
        "[features]\n"
        '"alpha" = true\n'
        '"zeta" = false\n'
    )
