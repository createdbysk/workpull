"""Shared backend for the live GitHub adapter hooks.

One hook script per hook calls one run function here.
The run functions read context only from WORKPULL_*
environment variables, do the operation against a
GitHub layer, and return the exit code and stdout the
hook prints: exit 0 with the output means the
operation happened, exit 1 with no output means it
did not.

The GitHub layer is fakeable: WORKPULL_GITHUB_STATE_FILE
selects the file-backed store the tests use, and
GITHUB_REPOSITORY selects the live REST store, with
the credential in GITHUB_TOKEN. No test uses the live
store and no secret is stored in this repo.
WORKPULL_GITHUB_CONFIG_BRANCH names the branch the
live store reads workpull.toml from; when it is not
set, the file is read from the default branch.

Per-ticket data lives on the issue itself: the state
is the workpull: label, and the priority key, the
finished flag, the claim token's SHA-256 hash, and
the enter/exit history live in the marked TOML block
in the issue body. The plaintext token is returned
once, by the claim hook, and is never stored. Core
stamps every mutating hook call with
WORKPULL_TIMESTAMP (design 029); the history records
the state and sub-state each transition entered at
that time, and get-times answers the intervals.

The adapter also maps Workpull states onto GitHub's
native states (design 024): a ticket reaching a
terminal state is closed as completed, discard
closes as not planned, adopting a closed issue
places it in the terminal state, and entering the
state named In Progress sets the configured
project's Status field to In Progress. Workpull
core knows none of this.
"""

import base64
import datetime
import hashlib
import re
import hmac
import json
import secrets
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from fractions import Fraction
from pathlib import Path
from typing import Any, NamedTuple, override

STATE_LABEL_PREFIX = "workpull:"
LANE_LABEL_PREFIX = "workpull-lane:"
ROUTE_LABEL_PREFIX = "workpull-route:"
TYPE_LABEL_PREFIX = "workpull-type:"
RECORD_START = "<!-- workpull:record:start -->"
RECORD_END = "<!-- workpull:record:end -->"
TOP_SENTINEL = "WORKPULL_TOP"
BOTTOM_SENTINEL = "WORKPULL_BOTTOM"
NO_LANE_SENTINEL = "WORKPULL_NO_LANE"
MAX_KEY_LENGTH = 24
_FEATURE_NAME = re.compile(r"^[A-Za-z0-9 _-]+$")
IN_PROGRESS_STATE = "In Progress"
IN_PROGRESS_STATUS = "In Progress"
PROJECT_QUERY = (
    "query($owner: String!, $name: String!, $issueNumber: Int!) {"
    " repository(owner: $owner, name: $name) {"
    " projectsV2(first: 100) { nodes { id number } }"
    " issue(number: $issueNumber) { id }"
    " } }"
)
STATUS_FIELD_QUERY = (
    "query($projectId: ID!) {"
    " node(id: $projectId) {"
    " ... on ProjectV2 {"
    ' field(name: "Status") {'
    " ... on ProjectV2SingleSelectField { id options { id name } }"
    " } } } }"
)
ADD_ITEM_MUTATION = (
    "mutation($projectId: ID!, $contentId: ID!) {"
    " addProjectV2ItemById(input: {projectId: $projectId, contentId: $contentId})"
    " { item { id } } }"
)
SET_STATUS_MUTATION = (
    "mutation($projectId: ID!, $itemId: ID!, $fieldId: ID!, $optionId: String!) {"
    " updateProjectV2ItemFieldValue(input: {projectId: $projectId, itemId: $itemId,"
    " fieldId: $fieldId, value: {singleSelectOptionId: $optionId}})"
    " { projectV2Item { id } } }"
)


class AdapterFailure(Exception):
    """The operation did not happen; the hook exits non-zero."""


class _HttpNotFound(AdapterFailure):
    """GitHub answered 404: the named resource does not exist."""


class Issue(NamedTuple):
    number: str
    body: str
    labels: tuple[str, ...]
    state: str
    state_reason: str | None


class HistoryEntry(NamedTuple):
    state: str
    substate: str
    entered: str


class Record(NamedTuple):
    key: str
    finished: bool
    token_hash: str | None
    history: tuple[HistoryEntry, ...] = ()


class Interval(NamedTuple):
    state: str
    substate: str
    entered: str
    exited: str | None


class TicketIntervals(NamedTuple):
    ticket: str
    lane: str | None
    work_type: str | None
    intervals: tuple[Interval, ...]


class Claim(NamedTuple):
    ticket: str
    token: str


class LaneCount(NamedTuple):
    lane: str
    count: int


class StateCount(NamedTuple):
    count: int
    lanes: tuple[LaneCount, ...]


class StateTicket(NamedTuple):
    ticket: str
    substate: str
    lane: str | None
    entered: str | None = None
    work_type: str | None = None


class GithubStore:
    """The GitHub layer the adapter operations read and write."""

    def read_config(self) -> str:
        raise NotImplementedError

    def get_issue(self, number: str) -> Issue | None:
        raise NotImplementedError

    def list_issues(self) -> list[Issue]:
        raise NotImplementedError

    def list_closed_issues(self) -> list[Issue]:
        raise NotImplementedError

    def update_issue(self, issue: Issue) -> None:
        raise NotImplementedError

    def set_project_status(self, number: str, project_number: int, status: str) -> None:
        raise NotImplementedError


def _json_str(value: Any) -> str:
    if not isinstance(value, str):
        raise AdapterFailure("unexpected GitHub value")
    return value


def _graphql_dict(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise AdapterFailure("unexpected GitHub response")
    return value


def _graphql_list(value: Any) -> list[Any]:
    if not isinstance(value, list):
        raise AdapterFailure("unexpected GitHub response")
    return value


def _issue_from_json(item: Any) -> Issue:
    if not isinstance(item, dict):
        raise AdapterFailure("unexpected GitHub issue")
    number = item.get("number")
    if isinstance(number, int):
        number_text = str(number)
    else:
        number_text = _json_str(number)
    body_value = item.get("body")
    body = "" if body_value is None else _json_str(body_value)
    labels_value = item.get("labels")
    if not isinstance(labels_value, list):
        raise AdapterFailure("unexpected GitHub labels")
    labels: list[str] = []
    for label in labels_value:
        if isinstance(label, dict):
            labels.append(_json_str(label.get("name")))
        else:
            labels.append(_json_str(label))
    state_value = item.get("state")
    state = "open" if state_value is None else _json_str(state_value)
    reason_value = item.get("state_reason")
    state_reason = None if reason_value is None else _json_str(reason_value)
    return Issue(
        number=number_text,
        body=body,
        labels=tuple(labels),
        state=state,
        state_reason=state_reason,
    )


class FileGithubStore(GithubStore):
    """A GitHub layer backed by one JSON file, for tests.

    The file holds the repository config text and the
    issues, each with a number, a body, and label names.
    """

    def __init__(self, path: Path) -> None:
        self._path = path

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self._path.read_text())
        except (OSError, ValueError) as exc:
            raise AdapterFailure("cannot read GitHub state file") from exc
        if not isinstance(data, dict):
            raise AdapterFailure("unexpected GitHub state file")
        return data

    def _save(self, data: dict[str, Any]) -> None:
        self._path.write_text(json.dumps(data))

    @override
    def read_config(self) -> str:
        return _json_str(self._load().get("config"))

    def _all_issues(self) -> list[Issue]:
        raw = self._load().get("issues")
        if not isinstance(raw, list):
            raise AdapterFailure("unexpected GitHub state file")
        return [_issue_from_json(item) for item in raw]

    @override
    def get_issue(self, number: str) -> Issue | None:
        for issue in self._all_issues():
            if issue.number == number:
                return issue
        return None

    @override
    def list_issues(self) -> list[Issue]:
        return [issue for issue in self._all_issues() if issue.state == "open"]

    @override
    def list_closed_issues(self) -> list[Issue]:
        return [issue for issue in self._all_issues() if issue.state == "closed"]

    @override
    def update_issue(self, issue: Issue) -> None:
        data = self._load()
        raw = data.get("issues")
        if not isinstance(raw, list):
            raise AdapterFailure("unexpected GitHub state file")
        for item in raw:
            if isinstance(item, dict) and str(item.get("number")) == issue.number:
                item["body"] = issue.body
                item["labels"] = list(issue.labels)
                item["state"] = issue.state
                item["state_reason"] = issue.state_reason
        self._save(data)

    @override
    def set_project_status(self, number: str, project_number: int, status: str) -> None:
        data = self._load()
        raw = data.get("issues")
        if not isinstance(raw, list):
            raise AdapterFailure("unexpected GitHub state file")
        for item in raw:
            if isinstance(item, dict) and str(item.get("number")) == number:
                item["project_status"] = status
                self._save(data)
                return
        raise AdapterFailure(f"unknown issue: {number}")


class HttpGithubStore(GithubStore):
    """The live GitHub layer: the REST API over stdlib urllib."""

    def __init__(
        self,
        repo: str,
        token: str,
        api_url: str,
        opener: Callable[[urllib.request.Request], Any],
        config_branch: str | None,
    ) -> None:
        self._repo = repo
        self._token = token
        self._api_url = api_url
        self._opener = opener
        self._config_branch = config_branch

    def _request(self, method: str, path: str, payload: dict[str, Any] | None) -> Any:
        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(
            self._api_url.rstrip("/") + path, data=data, method=method
        )
        request.add_header("Accept", "application/vnd.github+json")
        if self._token:
            request.add_header("Authorization", f"Bearer {self._token}")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with self._opener(request) as response:
                return json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise _HttpNotFound("GitHub resource not found") from exc
            raise AdapterFailure("GitHub request failed") from exc
        except (urllib.error.URLError, ValueError) as exc:
            raise AdapterFailure("GitHub request failed") from exc

    @override
    def read_config(self) -> str:
        path = f"/repos/{self._repo}/contents/workpull.toml"
        if self._config_branch is not None:
            path = f"{path}?ref={self._config_branch}"
        payload = self._request("GET", path, None)
        if not isinstance(payload, dict):
            raise AdapterFailure("unexpected GitHub config")
        encoded = _json_str(payload.get("content"))
        return base64.b64decode(encoded).decode()

    @override
    def get_issue(self, number: str) -> Issue | None:
        try:
            payload = self._request("GET", f"/repos/{self._repo}/issues/{number}", None)
        except _HttpNotFound:
            return None
        return _issue_from_json(payload)

    @override
    def list_issues(self) -> list[Issue]:
        return self._list_issues_in_state("open")

    @override
    def list_closed_issues(self) -> list[Issue]:
        return self._list_issues_in_state("closed")

    def _list_issues_in_state(self, state: str) -> list[Issue]:
        issues: list[Issue] = []
        page = 1
        while True:
            payload = self._request(
                "GET",
                f"/repos/{self._repo}/issues?state={state}&per_page=100&page={page}",
                None,
            )
            if not isinstance(payload, list):
                raise AdapterFailure("unexpected GitHub issues")
            issues.extend(_issue_from_json(item) for item in payload)
            if len(payload) < 100:
                return issues
            page += 1

    @override
    def update_issue(self, issue: Issue) -> None:
        self._request(
            "PATCH",
            f"/repos/{self._repo}/issues/{issue.number}",
            {
                "body": issue.body,
                "labels": list(issue.labels),
                "state": issue.state,
                "state_reason": issue.state_reason,
            },
        )

    def _graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        data = json.dumps({"query": query, "variables": variables}).encode()
        request = urllib.request.Request(
            self._api_url.rstrip("/") + "/graphql", data=data, method="POST"
        )
        request.add_header("Accept", "application/vnd.github+json")
        if self._token:
            request.add_header("Authorization", f"Bearer {self._token}")
        request.add_header("Content-Type", "application/json")
        try:
            with self._opener(request) as response:
                result = json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            raise AdapterFailure("GitHub request failed") from exc
        except (urllib.error.URLError, ValueError) as exc:
            raise AdapterFailure("GitHub request failed") from exc
        if not isinstance(result, dict) or "errors" in result:
            raise AdapterFailure("GitHub request failed")
        return _graphql_dict(result.get("data"))

    @override
    def set_project_status(self, number: str, project_number: int, status: str) -> None:
        owner, separator, repo = self._repo.partition("/")
        if not separator or not owner or not repo:
            raise AdapterFailure("unexpected GitHub repository")
        try:
            issue_number = int(number)
        except ValueError as exc:
            raise AdapterFailure("unexpected GitHub issue number") from exc
        data = self._graphql(
            PROJECT_QUERY,
            {"owner": owner, "name": repo, "issueNumber": issue_number},
        )
        repository = _graphql_dict(data.get("repository"))
        projects = _graphql_dict(repository.get("projectsV2"))
        project_id: str | None = None
        for node in _graphql_list(projects.get("nodes")):
            node_dict = _graphql_dict(node)
            if node_dict.get("number") == project_number:
                project_id = _json_str(node_dict.get("id"))
        if project_id is None:
            raise AdapterFailure("GitHub project not found")
        content_id = _json_str(_graphql_dict(repository.get("issue")).get("id"))
        field_data = self._graphql(STATUS_FIELD_QUERY, {"projectId": project_id})
        field = _graphql_dict(_graphql_dict(field_data.get("node")).get("field"))
        field_id = _json_str(field.get("id"))
        option_id: str | None = None
        for option in _graphql_list(field.get("options")):
            option_dict = _graphql_dict(option)
            if option_dict.get("name") == status:
                option_id = _json_str(option_dict.get("id"))
        if option_id is None:
            raise AdapterFailure("GitHub project status not found")
        item_data = self._graphql(
            ADD_ITEM_MUTATION,
            {"projectId": project_id, "contentId": content_id},
        )
        item = _graphql_dict(
            _graphql_dict(item_data.get("addProjectV2ItemById")).get("item")
        )
        item_id = _json_str(item.get("id"))
        self._graphql(
            SET_STATUS_MUTATION,
            {
                "projectId": project_id,
                "itemId": item_id,
                "fieldId": field_id,
                "optionId": option_id,
            },
        )


def store_from_env(env: Mapping[str, str]) -> GithubStore:
    state_file = env.get("WORKPULL_GITHUB_STATE_FILE")
    if state_file:
        return FileGithubStore(Path(state_file))
    repo = env.get("GITHUB_REPOSITORY")
    if repo:
        return HttpGithubStore(
            repo=repo,
            token=env.get("GITHUB_TOKEN", ""),
            api_url=env.get("GITHUB_API_URL", "https://api.github.com"),
            opener=urllib.request.urlopen,
            config_branch=env.get("WORKPULL_GITHUB_CONFIG_BRANCH"),
        )
    raise AdapterFailure("no GitHub store is configured")


_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")


def _is_timestamp(value: Any) -> bool:
    # The stamp core sends on every mutating hook call
    # (design 029): a string in ISO 8601 UTC. The same
    # shape is stored in the record and answered by
    # get-times, so one format is validated everywhere.
    if not isinstance(value, str) or not _TIMESTAMP.match(value):
        return False
    try:
        datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _parse_history(data: dict[str, Any]) -> tuple[HistoryEntry, ...]:
    # A record written before history existed has no
    # history key; its times cannot be backfilled, and
    # recording starts at its next transition.
    history = data.get("history", [])
    if not isinstance(history, list):
        raise AdapterFailure("malformed workpull record")
    entries: list[HistoryEntry] = []
    for entry in history:
        if (
            not isinstance(entry, dict)
            or set(entry) != {"state", "substate", "entered"}
            or not isinstance(entry["state"], str)
            or not entry["state"]
            or entry["substate"] not in ("wait", "in_work", "done")
            or not _is_timestamp(entry["entered"])
        ):
            raise AdapterFailure("malformed workpull record")
        # The stamp shape is fixed width, so string
        # order is chronological order; history is in
        # the order the ticket lived it.
        if entries and entry["entered"] < entries[-1].entered:
            raise AdapterFailure("malformed workpull record")
        entries.append(
            HistoryEntry(
                state=entry["state"],
                substate=entry["substate"],
                entered=entry["entered"],
            )
        )
    return tuple(entries)


def parse_record(body: str) -> Record | None:
    start = body.find(RECORD_START)
    if start < 0:
        return None
    end = body.find(RECORD_END, start)
    if end < 0:
        return None
    segment = body[start:end]
    fence_start = segment.find("```toml")
    fence_end = segment.find("```", fence_start + 7)
    if fence_start < 0 or fence_end < 0:
        raise AdapterFailure("malformed workpull record")
    try:
        data = tomllib.loads(segment[fence_start + 7 : fence_end])
    except tomllib.TOMLDecodeError as exc:
        raise AdapterFailure("malformed workpull record") from exc
    key = data.get("key")
    if not isinstance(key, str):
        raise AdapterFailure("malformed workpull record")
    finished = data.get("finished", False)
    if not isinstance(finished, bool):
        raise AdapterFailure("malformed workpull record")
    token_hash = data.get("token_hash")
    if token_hash is not None and not isinstance(token_hash, str):
        raise AdapterFailure("malformed workpull record")
    return Record(
        key=key,
        finished=finished,
        token_hash=token_hash,
        history=_parse_history(data),
    )


def _record_block(record: Record) -> str:
    lines = [f'key = "{record.key}"']
    if record.finished:
        lines.append("finished = true")
    if record.token_hash is not None:
        lines.append(f'token_hash = "{record.token_hash}"')
    for entry in record.history:
        lines.append("[[history]]")
        lines.append(f'state = "{entry.state}"')
        lines.append(f'substate = "{entry.substate}"')
        lines.append(f'entered = "{entry.entered}"')
    return RECORD_START + "\n```toml\n" + "\n".join(lines) + "\n```\n" + RECORD_END


def render_body(body: str, record: Record | None) -> str:
    start = body.find(RECORD_START)
    if start >= 0:
        end = body.find(RECORD_END, start) + len(RECORD_END)
        if record is None:
            before = body[:start]
            after = body[end:]
            if after.startswith("\n"):
                after = after[1:]
            if before.endswith("\n\n"):
                before = before[:-2]
            return before + after
        return body[:start] + _record_block(record) + body[end:]
    if record is None:
        return body
    block = _record_block(record) + "\n"
    if body == "":
        return block
    if body.endswith("\n"):
        return body + "\n" + block
    return body + "\n\n" + block


def state_of(issue: Issue) -> str | None:
    for label in issue.labels:
        if label.startswith(STATE_LABEL_PREFIX):
            return label[len(STATE_LABEL_PREFIX) :]
    return None


def lane_of(issue: Issue) -> str | None:
    for label in issue.labels:
        if label.startswith(LANE_LABEL_PREFIX):
            return label[len(LANE_LABEL_PREFIX) :]
    return None


def route_of(issue: Issue) -> str | None:
    for label in issue.labels:
        if label.startswith(ROUTE_LABEL_PREFIX):
            return label[len(ROUTE_LABEL_PREFIX) :]
    return None


def type_of(issue: Issue) -> str | None:
    for label in issue.labels:
        if label.startswith(TYPE_LABEL_PREFIX):
            return label[len(TYPE_LABEL_PREFIX) :]
    return None


# Every key workpull.toml may declare. A feature is
# gated by its declaration (design 035): a key outside
# this set is a typo or a feature this adapter does
# not know, and either way the configuration is
# malformed rather than silently dark.
_CONFIG_KEYS = {
    "states",
    "wip_limits",
    "swimlanes",
    "default_lane",
    "expedite_lane",
    "lane_limits",
    "slack",
    "lane_capacities",
    "lane_slack",
    "features",
    "lower_limits",
    "types",
    "policies",
    "lane_policies",
    "github_project",
    "routes",
    "default_route",
}


def _validated_routes(view: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    """The declared routes, refusing any partial declaration.

    Routes are validated whole at config read time
    (design 035): a route naming an undeclared state,
    repeating a state, or not running from the first
    state to the last, and routes declared without a
    default route naming one of them, are malformed
    on the first operation, not only where routing
    happens to be exercised.
    """
    raw = view.get("routes")
    if raw is None:
        if "default_route" in view:
            raise AdapterFailure("malformed workpull.toml")
        return {}
    if not isinstance(raw, dict) or not raw:
        raise AdapterFailure("malformed workpull.toml")
    states = view.get("states")
    if (
        not isinstance(states, list)
        or not states
        or any(not isinstance(state, str) for state in states)
    ):
        raise AdapterFailure("malformed workpull.toml")
    routes: dict[str, tuple[str, ...]] = {}
    for name, route in raw.items():
        if not isinstance(route, list):
            raise AdapterFailure("malformed workpull.toml")
        if any(not isinstance(state, str) for state in route):
            raise AdapterFailure("malformed workpull.toml")
        if (
            not route
            or len(set(route)) != len(route)
            or any(state not in states for state in route)
            or route[0] != states[0]
            or route[-1] != states[-1]
        ):
            raise AdapterFailure("malformed workpull.toml")
        routes[name] = tuple(route)
    default_route = view.get("default_route")
    if not isinstance(default_route, str) or default_route not in routes:
        raise AdapterFailure("malformed workpull.toml")
    return routes


def _validate_lane_slack(view: dict[str, Any]) -> None:
    """Refuse a partial per-lane slack declaration (design 047).

    lane_slack is present exactly when lane_capacities
    is: every non-expedite lane declares a slack mode
    in every working state, lane mode with a non-zero
    amount, the expedite lane exempt.
    """
    if ("lane_capacities" in view) != ("lane_slack" in view):
        raise AdapterFailure("malformed workpull.toml")
    if "lane_slack" not in view:
        return
    states = view.get("states")
    swimlanes = view.get("swimlanes")
    if (
        not isinstance(states, list)
        or len(states) < 2
        or any(not isinstance(state, str) for state in states)
        or not isinstance(swimlanes, list)
        or not swimlanes
        or any(not isinstance(lane, str) for lane in swimlanes)
    ):
        raise AdapterFailure("malformed workpull.toml")
    working = states[1:-1]
    sliced = [lane for lane in swimlanes if lane != view.get("expedite_lane")]
    lane_slack = view["lane_slack"]
    if not isinstance(lane_slack, dict) or set(lane_slack) != set(working):
        raise AdapterFailure("malformed workpull.toml")
    for state in working:
        modes = lane_slack[state]
        if not isinstance(modes, dict) or set(modes) != set(sliced):
            raise AdapterFailure("malformed workpull.toml")
        for lane in sliced:
            entry = modes[lane]
            if not isinstance(entry, dict) or entry.get("mode") not in (
                "none",
                "column",
                "lane",
            ):
                raise AdapterFailure("malformed workpull.toml")
            if entry["mode"] == "lane":
                amount = entry.get("amount")
                if (
                    set(entry) != {"mode", "amount"}
                    or isinstance(amount, bool)
                    or not isinstance(amount, int)
                    or amount <= 0
                ):
                    raise AdapterFailure("malformed workpull.toml")
            elif set(entry) != {"mode"}:
                raise AdapterFailure("malformed workpull.toml")


def _validate_config(view: dict[str, Any]) -> None:
    """Refuse a partial or inconsistent declaration.

    Declaration is the feature gate (design 035), so a
    declaration that cannot take effect as written --
    a default route with no routes, a lane named
    beside no swimlanes, a project that is not a
    number -- is malformed here, at read time, on
    every operation, not only where the feature
    happens to be exercised.
    """
    if not set(view) <= _CONFIG_KEYS:
        raise AdapterFailure("malformed workpull.toml")
    swimlanes = view.get("swimlanes")
    for key in ("default_lane", "expedite_lane"):
        if key in view:
            if not isinstance(swimlanes, list) or view[key] not in swimlanes:
                raise AdapterFailure("malformed workpull.toml")
    if "expedite_lane" in view and view["expedite_lane"] == view.get("default_lane"):
        raise AdapterFailure("malformed workpull.toml")
    if "github_project" in view:
        project = view["github_project"]
        if isinstance(project, bool) or not isinstance(project, int) or project <= 0:
            raise AdapterFailure("malformed workpull.toml")
    _validated_routes(view)
    _validate_lane_slack(view)
    if "lower_limits" in view:
        lower_limits = view["lower_limits"]
        states = view.get("states")
        wip_limits = view.get("wip_limits")
        if (
            not isinstance(lower_limits, dict)
            or not lower_limits
            or not isinstance(states, list)
            or not isinstance(wip_limits, dict)
            or any(state not in states for state in lower_limits)
            or any(
                isinstance(entry, bool)
                or not isinstance(entry, int)
                or entry < 0
                or (
                    isinstance(wip_limits.get(state), (int, float))
                    and not isinstance(wip_limits.get(state), bool)
                    and entry > wip_limits[state]
                )
                for state, entry in lower_limits.items()
            )
        ):
            raise AdapterFailure("malformed workpull.toml")
    if "types" in view:
        types = view["types"]
        if (
            not isinstance(types, list)
            or not types
            or any(not isinstance(work_type, str) for work_type in types)
            or len(set(types)) != len(types)
            or any(
                not _FEATURE_NAME.match(work_type)
                or work_type != work_type.strip()
                or not work_type.strip()
                for work_type in types
            )
        ):
            raise AdapterFailure("malformed workpull.toml")
    for key, names in (
        ("policies", view.get("states")),
        ("lane_policies", view.get("swimlanes")),
    ):
        if key in view:
            policies = view[key]
            if (
                not isinstance(policies, dict)
                or not policies
                or not isinstance(names, list)
                or any(name not in names for name in policies)
                or any(
                    not isinstance(entries, list)
                    or not entries
                    or any(
                        not isinstance(entry, str) or not entry.strip()
                        for entry in entries
                    )
                    for entries in policies.values()
                )
            ):
                raise AdapterFailure("malformed workpull.toml")
    if "features" in view:
        features = view["features"]
        if (
            not isinstance(features, dict)
            or not features
            or any(
                not _FEATURE_NAME.match(name)
                or name != name.strip()
                or not name.strip()
                for name in features
            )
            or any(not isinstance(value, bool) for value in features.values())
        ):
            raise AdapterFailure("malformed workpull.toml")


def _config_view(store: GithubStore) -> dict[str, Any]:
    try:
        view = tomllib.loads(store.read_config())
    except tomllib.TOMLDecodeError as exc:
        raise AdapterFailure("malformed workpull.toml") from exc
    _validate_config(view)
    return view


def _types(store: GithubStore) -> tuple[str, ...]:
    types = _config_view(store).get("types")
    if types is None:
        return ()
    if not isinstance(types, list) or any(
        not isinstance(work_type, str) for work_type in types
    ):
        raise AdapterFailure(
            "malformed workpull.toml"
        )  # pragma: no cover - validated in _config_view
    return tuple(types)


def _swimlanes(store: GithubStore) -> tuple[str, ...]:
    swimlanes = _config_view(store).get("swimlanes")
    if swimlanes is None:
        return ()
    if not isinstance(swimlanes, list) or any(
        not isinstance(lane, str) for lane in swimlanes
    ):
        raise AdapterFailure("malformed workpull.toml")
    return tuple(swimlanes)


def _default_lane(store: GithubStore) -> str | None:
    default_lane = _config_view(store).get("default_lane")
    if default_lane is None:
        return None
    if not isinstance(default_lane, str):
        raise AdapterFailure("malformed workpull.toml")
    return default_lane


def _expedite_lane(store: GithubStore) -> str | None:
    expedite_lane = _config_view(store).get("expedite_lane")
    if expedite_lane is None:
        return None
    if not isinstance(expedite_lane, str):
        raise AdapterFailure("malformed workpull.toml")
    return expedite_lane


def _expedite_rank(
    expedite_lane: str | None, default_lane: str | None, issue: Issue
) -> int:
    # Expedite tickets sort ahead of ordinary ones;
    # within each class, priority order decides. A
    # ticket with no lane label reads as the default
    # lane, which is never the expedite lane.
    if expedite_lane is None:
        return 1
    lane = lane_of(issue)
    if lane is None:
        lane = default_lane
    return 0 if lane == expedite_lane else 1


def _states(store: GithubStore) -> tuple[str, ...]:
    states = _config_view(store).get("states")
    if not isinstance(states, list) or not states:
        raise AdapterFailure("malformed workpull.toml")
    if any(not isinstance(state, str) for state in states):
        raise AdapterFailure("malformed workpull.toml")
    return tuple(states)


def _routing(
    store: GithubStore,
) -> tuple[dict[str, tuple[str, ...]], str | None]:
    """The declared routes and the default route's name.

    The default route is required when routes are
    declared and must name one of them; a configuration
    breaking that is malformed, loudly, rather than
    stranding tickets silently. Both are validated
    whole at config read time (design 035).
    """
    view = _config_view(store)
    routes = _validated_routes(view)
    default_route = view.get("default_route")
    return routes, default_route if isinstance(default_route, str) else None


def _route_for(store: GithubStore, issue: Issue) -> tuple[str, ...] | None:
    """The ticket's route, or None when its route label is undeclared.

    With no routes declared every ticket's route is the
    states in order. A route label naming no declared
    route is a hand-edit: the ticket has no route until
    the operator repairs the label.
    """
    routes, default_route = _routing(store)
    if not routes:
        return _states(store)
    name = route_of(issue)
    if name is None:
        name = default_route
    assert name is not None
    return routes.get(name)


def _next_state(route: tuple[str, ...], current: str) -> str | None:
    if current not in route:
        return None
    index = route.index(current)
    if index + 1 >= len(route):
        return None
    return route[index + 1]


def _is_terminal(store: GithubStore, state: str) -> bool:
    return state == _terminal_state(store)


def _apply_project_status(store: GithubStore, ticket: str, state: str) -> None:
    if state != IN_PROGRESS_STATE:
        return
    project = _github_project(store)
    if project is None:
        return
    store.set_project_status(ticket, project, IN_PROGRESS_STATUS)


def _key_to_fraction(key: str) -> Fraction:
    return Fraction(int(key), 10 ** len(key))


def _fraction_to_key(value: Fraction) -> str:
    scale = 1
    while (value * scale).denominator != 1:
        scale *= 10
    scaled = (value * scale).numerator
    digits = str(scaled).rjust(len(str(scale)) - 1, "0")
    return digits.rstrip("0") or "0"


def key_between(low_key: str | None, high_key: str | None) -> str:
    low = Fraction(0) if low_key is None else _key_to_fraction(low_key)
    high = Fraction(1) if high_key is None else _key_to_fraction(high_key)
    return _fraction_to_key((low + high) / 2)


def _key_between_free(
    low_key: str | None, high_key: str | None, taken: set[str]
) -> str:
    candidate = key_between(low_key, high_key)
    while candidate in taken:
        candidate = key_between(low_key, candidate)
    return candidate


def _require_issue(store: GithubStore, ticket: str) -> Issue:
    issue = store.get_issue(ticket)
    if issue is None:
        raise AdapterFailure(f"unknown issue: {ticket}")
    return issue


def _require_record(issue: Issue) -> Record:
    record = parse_record(issue.body)
    if record is None:
        raise AdapterFailure(f"ticket is not adopted: {issue.number}")
    return record


def _adopted(store: GithubStore) -> list[tuple[Issue, Record]]:
    adopted: list[tuple[Issue, Record]] = []
    for issue in store.list_issues():
        if state_of(issue) is None:
            continue
        record = parse_record(issue.body)
        if record is None:
            continue
        adopted.append((issue, record))
    return adopted


def _closed_adopted(store: GithubStore) -> list[tuple[Issue, Record]]:
    closed: list[tuple[Issue, Record]] = []
    for issue in store.list_closed_issues():
        if state_of(issue) is None:
            continue
        record = parse_record(issue.body)
        if record is None:
            continue
        closed.append((issue, record))
    return closed


def _adopted_including_closed(store: GithubStore) -> list[tuple[Issue, Record]]:
    return _adopted(store) + _closed_adopted(store)


def _first_state(store: GithubStore) -> str:
    return _states(store)[0]


def _terminal_state(store: GithubStore) -> str:
    return _states(store)[-1]


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _validate_token(issue: Issue, token: str) -> Record:
    record = _require_record(issue)
    if record.token_hash is None or not hmac.compare_digest(
        record.token_hash, _token_hash(token)
    ):
        raise AdapterFailure("token does not match the claim")
    return record


def _save_record(store: GithubStore, issue: Issue, record: Record) -> None:
    store.update_issue(
        Issue(
            number=issue.number,
            body=render_body(issue.body, record),
            labels=issue.labels,
            state=issue.state,
            state_reason=issue.state_reason,
        )
    )


def _entered(
    record: Record, state: str, substate: str, at: str
) -> tuple[HistoryEntry, ...]:
    # The history is the entries a ticket lived, in
    # order; each transition appends the state and
    # sub-state it enters at the stamped time, and
    # get-times derives the intervals from the entries
    # (design 029).
    return record.history + (HistoryEntry(state=state, substate=substate, entered=at),)


def _current_state(issue: Issue, ticket: str) -> str:
    state = state_of(issue)
    if state is None:
        raise AdapterFailure(f"ticket reports no state: {ticket}")
    return state


def _github_project(store: GithubStore) -> int | None:
    project = _config_view(store).get("github_project")
    if project is None:
        return None
    if isinstance(project, bool) or not isinstance(project, int) or project <= 0:
        raise AdapterFailure(
            "malformed workpull.toml"
        )  # pragma: no cover - validated in _config_view
    return project


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value:
            return "nan"
        if value in (float("inf"), float("-inf")):
            return "inf" if value > 0 else "-inf"
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    if isinstance(value, dict):
        entries = ", ".join(
            f"{json.dumps(key)} = {_toml_value(item)}" for key, item in value.items()
        )
        return "{" + entries + "}"
    raise AdapterFailure("malformed workpull.toml")


def _render_describe(view: dict[str, Any]) -> str:
    known = {
        "states",
        "wip_limits",
        "swimlanes",
        "default_lane",
        "expedite_lane",
        "lane_limits",
        "slack",
        "lane_capacities",
        "lane_slack",
        "features",
        "lower_limits",
        "types",
        "policies",
        "lane_policies",
    }
    # Adapter-private keys never reach core.
    private = {"github_project", "routes", "default_route"}
    if not set(view) <= known | private:
        raise AdapterFailure(
            "malformed workpull.toml"
        )  # pragma: no cover - validated in _config_view
    states = view.get("states")
    wip_limits = view.get("wip_limits")
    if not isinstance(states, list) or not isinstance(wip_limits, dict):
        raise AdapterFailure("malformed workpull.toml")
    lines = [f"states = {_toml_value(states)}"]
    if "types" in view:
        lines.append(f"types = {_toml_value(view['types'])}")
    if "swimlanes" in view:
        lines.append(f"swimlanes = {_toml_value(view['swimlanes'])}")
    if "default_lane" in view:
        lines.append(f"default_lane = {_toml_value(view['default_lane'])}")
    if "expedite_lane" in view:
        lines.append(f"expedite_lane = {_toml_value(view['expedite_lane'])}")
    lines.append("")
    lines.append("[wip_limits]")
    for state, limit in wip_limits.items():
        lines.append(f"{json.dumps(state)} = {_toml_value(limit)}")
    if "lower_limits" in view:
        lower_limits = view["lower_limits"]
        if not isinstance(lower_limits, dict):
            raise AdapterFailure(
                "malformed workpull.toml"
            )  # pragma: no cover - validated in _config_view
        lines.append("")
        lines.append("[lower_limits]")
        for state in sorted(lower_limits):
            lines.append(f"{json.dumps(state)} = {_toml_value(lower_limits[state])}")
    if "policies" in view:
        policies = view["policies"]
        if not isinstance(policies, dict):
            raise AdapterFailure(
                "malformed workpull.toml"
            )  # pragma: no cover - validated in _config_view
        lines.append("")
        lines.append("[policies]")
        for state in sorted(policies):
            lines.append(f"{json.dumps(state)} = {_toml_value(policies[state])}")
    if "lane_policies" in view:
        lane_policies = view["lane_policies"]
        if not isinstance(lane_policies, dict):
            raise AdapterFailure(
                "malformed workpull.toml"
            )  # pragma: no cover - validated in _config_view
        lines.append("")
        lines.append("[lane_policies]")
        for lane in sorted(lane_policies):
            lines.append(f"{json.dumps(lane)} = {_toml_value(lane_policies[lane])}")
    if "lane_limits" in view:
        lane_limits = view["lane_limits"]
        if not isinstance(lane_limits, dict):
            raise AdapterFailure("malformed workpull.toml")
        lines.append("")
        lines.append("[lane_limits]")
        for lane, limit in lane_limits.items():
            lines.append(f"{json.dumps(lane)} = {_toml_value(limit)}")
    if "lane_capacities" in view:
        capacities = view["lane_capacities"]
        if not isinstance(capacities, dict):
            raise AdapterFailure("malformed workpull.toml")
        for state, slices in capacities.items():
            if not isinstance(slices, dict):
                raise AdapterFailure("malformed workpull.toml")
            lines.append("")
            lines.append(f"[lane_capacities.{json.dumps(state)}]")
            for lane, capacity in slices.items():
                lines.append(f"{json.dumps(lane)} = {_toml_value(capacity)}")
    if "slack" in view:
        slack = view["slack"]
        if not isinstance(slack, dict):
            raise AdapterFailure("malformed workpull.toml")
        lines.append("")
        lines.append("[slack]")
        for state, quantity in slack.items():
            lines.append(f"{json.dumps(state)} = {_toml_value(quantity)}")
    if "lane_slack" in view:
        lane_slack = view["lane_slack"]
        if not isinstance(lane_slack, dict):
            raise AdapterFailure(
                "malformed workpull.toml"
            )  # pragma: no cover - validated in _config_view
        for state, modes in lane_slack.items():
            if not isinstance(modes, dict):
                raise AdapterFailure(
                    "malformed workpull.toml"
                )  # pragma: no cover - validated in _config_view
            lines.append("")
            lines.append(f"[lane_slack.{json.dumps(state)}]")
            for lane, entry in modes.items():
                lines.append(f"{json.dumps(lane)} = {_toml_value(entry)}")
    if "features" in view:
        lines.append("")
        lines.append("[features]")
        for name in sorted(view["features"]):
            lines.append(f"{json.dumps(name)} = {_toml_value(view['features'][name])}")
    return "\n".join(lines) + "\n"


def describe_output(store: GithubStore) -> str:
    # Always rendered: the configuration holds
    # adapter-private keys core must not see.
    return _render_describe(_config_view(store))


def _adopt_lane_label(store: GithubStore, issue: Issue, lane: str) -> str | None:
    """The lane label adopt applies, or None when the board has no lanes.

    The named lane and the issue's lane label must agree:
    a disagreement is refused, never guessed at. Reading
    the default lane validates the lane configuration's
    shape, so malformed configuration fails here too.
    """
    swimlanes = _swimlanes(store)
    _default_lane(store)
    label_lane = lane_of(issue)
    if not swimlanes:
        if lane != NO_LANE_SENTINEL:
            raise AdapterFailure(f"lane is not declared: {lane}")
        if label_lane is not None:
            raise AdapterFailure(f"ticket already carries a lane: {issue.number}")
        return None
    if lane not in swimlanes:
        raise AdapterFailure(f"lane is not declared: {lane}")
    if label_lane is not None and label_lane != lane:
        raise AdapterFailure(f"ticket is in another lane: {issue.number}")
    return LANE_LABEL_PREFIX + lane


def _adopt_routing(
    store: GithubStore, issue: Issue
) -> tuple[str | None, tuple[str, ...]]:
    """The route label adopt applies and the ticket's route.

    A route label already on the issue naming a declared
    route is kept; one naming an undeclared route is
    refused, never guessed at. No label applies the
    default route's label. On a routeless board an issue
    carrying a route label is refused, as a lane label
    is on a laneless board, and every ticket's route is
    the states in order.
    """
    routes, default_route = _routing(store)
    label_route = route_of(issue)
    if not routes:
        if label_route is not None:
            raise AdapterFailure(f"ticket already carries a route: {issue.number}")
        return None, _states(store)
    if label_route is not None:
        if label_route not in routes:
            raise AdapterFailure(f"route is not declared: {label_route}")
        return ROUTE_LABEL_PREFIX + label_route, routes[label_route]
    assert default_route is not None
    return ROUTE_LABEL_PREFIX + default_route, routes[default_route]


def _adopt_type_label(
    store: GithubStore, issue: Issue, work_type: str | None
) -> str | None:
    """The type label adopt applies, or None when no types are declared.

    The named type and the issue's type label must
    agree, as lane and route labels must: a
    disagreement is refused, never guessed at. Types
    declared make the type required and checked
    against the declaration; no types declared refuse
    a named type and an issue already carrying a type
    label (design 038).
    """
    types = _types(store)
    label_type = type_of(issue)
    if not types:
        if work_type is not None:
            raise AdapterFailure(f"type is not declared: {work_type}")
        if label_type is not None:
            raise AdapterFailure(f"ticket already carries a type: {issue.number}")
        return None
    if work_type is None:
        raise AdapterFailure(f"type is required: {issue.number}")
    if work_type not in types:
        raise AdapterFailure(f"type is not declared: {work_type}")
    if label_type is not None and label_type != work_type:
        raise AdapterFailure(f"ticket is another type: {issue.number}")
    return TYPE_LABEL_PREFIX + work_type


def adopt_ticket(
    store: GithubStore,
    ticket: str,
    to_state: str | None,
    lane: str,
    work_type: str | None,
    at: str,
) -> str:
    issue = _require_issue(store, ticket)
    if parse_record(issue.body) is not None:
        raise AdapterFailure(f"ticket is already adopted: {ticket}")
    label_state = state_of(issue)
    if issue.state == "closed":
        target_state = _terminal_state(store)
        if to_state is not None and to_state != target_state:
            raise AdapterFailure(f"ticket is closed: {ticket}")
        if label_state is not None and label_state != target_state:
            raise AdapterFailure(f"ticket is already in progress: {ticket}")
    elif to_state is None:
        target_state = _first_state(store)
        if label_state is not None and label_state != target_state:
            raise AdapterFailure(f"ticket is already in progress: {ticket}")
    else:
        target_state = to_state
        if label_state != target_state:
            raise AdapterFailure(f"ticket is not in progress in: {to_state}")
    lane_label = _adopt_lane_label(store, issue, lane)
    type_label = _adopt_type_label(store, issue, work_type)
    route_label, route = _adopt_routing(store, issue)
    if target_state not in route:
        raise AdapterFailure(f"route does not pass through: {target_state}")
    adopted = _adopted(store)
    keys = [record.key for _, record in _adopted_including_closed(store)]
    key = key_between(max(keys) if keys else None, None)
    record = Record(
        key=key,
        finished=False,
        token_hash=None,
        history=(HistoryEntry(state=target_state, substate="wait", entered=at),),
    )
    target_label = STATE_LABEL_PREFIX + target_state
    labels = (
        issue.labels if target_label in issue.labels else issue.labels + (target_label,)
    )
    if lane_label is not None and lane_label not in labels:
        labels = labels + (lane_label,)
    if route_label is not None and route_label not in labels:
        labels = labels + (route_label,)
    if type_label is not None and type_label not in labels:
        labels = labels + (type_label,)
    terminal = _is_terminal(store, target_state)
    closing = terminal and issue.state != "closed"
    native_state = "closed" if closing else issue.state
    native_reason = "completed" if closing else issue.state_reason
    _apply_project_status(store, ticket, target_state)
    if len(key) > MAX_KEY_LENGTH:
        ordered = sorted(adopted, key=lambda pair: pair[1].key) + [(issue, record)]
        spread = _spread_keys_avoiding(
            len(ordered),
            {record.key for _, record in _closed_adopted(store)},
        )
        for (target, target_record), spread_key in zip(ordered, spread, strict=True):
            spread_record = Record(
                key=spread_key,
                finished=target_record.finished,
                token_hash=target_record.token_hash,
                history=target_record.history,
            )
            if target.number == ticket:
                store.update_issue(
                    Issue(
                        number=target.number,
                        body=render_body(target.body, spread_record),
                        labels=labels,
                        state=native_state,
                        state_reason=native_reason,
                    )
                )
            else:
                _save_record(store, target, spread_record)
        return ticket
    store.update_issue(
        Issue(
            number=issue.number,
            body=render_body(issue.body, record),
            labels=labels,
            state=native_state,
            state_reason=native_reason,
        )
    )
    return ticket


def _spread_keys(count: int) -> list[str]:
    denominator = 10 ** len(str(count))
    step = denominator // (count + 1)
    return [
        _fraction_to_key(Fraction((index + 1) * step, denominator))
        for index in range(count)
    ]


def _spread_keys_avoiding(count: int, taken: set[str]) -> list[str]:
    spread = _spread_keys(count + len(taken))
    free = [key for key in spread if key not in taken]
    return free[:count]


def prioritize_ticket(store: GithubStore, ticket: str, after: str) -> str:
    issue = _require_issue(store, ticket)
    _require_record(issue)
    others = [
        (other, record) for other, record in _adopted(store) if other.number != ticket
    ]
    others.sort(key=lambda pair: pair[1].key)
    taken = {
        record.key
        for other, record in _adopted_including_closed(store)
        if other.number != ticket
    }
    if after == TOP_SENTINEL:
        position = 0
        new_key = _key_between_free(None, others[0][1].key if others else None, taken)
    elif after == BOTTOM_SENTINEL:
        # Below every ticket in line, distinct from
        # closed tickets too (design 048).
        position = len(others)
        new_key = _key_between_free(others[-1][1].key if others else None, None, taken)
    else:
        if after == ticket:
            raise AdapterFailure("a ticket cannot move after itself")
        anchor = _require_issue(store, after)
        _require_record(anchor)
        anchor_index = next(
            index for index, (other, _) in enumerate(others) if other.number == after
        )
        position = anchor_index + 1
        next_key = (
            others[anchor_index + 1][1].key if anchor_index + 1 < len(others) else None
        )
        new_key = _key_between_free(others[anchor_index][1].key, next_key, taken)
    if len(new_key) > MAX_KEY_LENGTH:
        ordered = (
            others[:position] + [(issue, _require_record(issue))] + others[position:]
        )
        spread = _spread_keys_avoiding(
            len(ordered),
            {record.key for _, record in _closed_adopted(store)},
        )
        for (target, record), spread_key in zip(ordered, spread, strict=True):
            _save_record(
                store,
                target,
                Record(
                    key=spread_key,
                    finished=record.finished,
                    token_hash=record.token_hash,
                    history=record.history,
                ),
            )
        return ticket
    record = _require_record(issue)
    _save_record(
        store,
        issue,
        Record(
            key=new_key,
            finished=record.finished,
            token_hash=record.token_hash,
            history=record.history,
        ),
    )
    return ticket


def claim_ticket(store: GithubStore, state: str, at: str) -> Claim:
    candidates = [
        (issue, record)
        for issue, record in _adopted(store)
        if state_of(issue) == state and record.token_hash is None
    ]
    if not candidates:
        raise AdapterFailure(f"no claimable ticket in state: {state}")
    expedite_lane = _expedite_lane(store)
    default_lane = _default_lane(store)
    candidates.sort(key=lambda pair: pair[1].key)
    candidates.sort(
        key=lambda pair: _expedite_rank(expedite_lane, default_lane, pair[0])
    )
    issue, record = candidates[0]
    token = secrets.token_hex(16)
    # Claiming a finished ticket is a lock on it, not a
    # sub-state change: it stays done until continue, so
    # only an unfinished claim enters in work.
    history = (
        record.history if record.finished else _entered(record, state, "in_work", at)
    )
    _save_record(
        store,
        issue,
        Record(
            key=record.key,
            finished=record.finished,
            token_hash=_token_hash(token),
            history=history,
        ),
    )
    return Claim(ticket=issue.number, token=token)


def stop_ticket(store: GithubStore, ticket: str, token: str, at: str) -> str:
    issue = _require_issue(store, ticket)
    record = _validate_token(issue, token)
    if record.finished:
        raise AdapterFailure(f"ticket is not in work: {ticket}")
    _save_record(
        store,
        issue,
        Record(
            key=record.key,
            finished=False,
            token_hash=None,
            history=_entered(record, _current_state(issue, ticket), "wait", at),
        ),
    )
    return ticket


def release_ticket(store: GithubStore, ticket: str, at: str) -> str:
    # No token is presented: the administrator holds
    # backend write access, the same trust as editing
    # a label by hand. The ticket must be claimed;
    # releasing an unclaimed ticket refuses, so a
    # second release is a refusal, not a second
    # write. Clearing the hash invalidates the lost
    # token: any later use of it fails the token
    # check. An unfinished ticket returns to wait,
    # stamped like a stop; a finished ticket stays
    # done — its claim was only a lock — with its
    # history untouched.
    issue = _require_issue(store, ticket)
    record = _require_record(issue)
    if record.token_hash is None:
        raise AdapterFailure(f"ticket is not claimed: {ticket}")
    history = (
        record.history
        if record.finished
        else _entered(record, _current_state(issue, ticket), "wait", at)
    )
    _save_record(
        store,
        issue,
        Record(
            key=record.key,
            finished=record.finished,
            token_hash=None,
            history=history,
        ),
    )
    return ticket


def finish_ticket(store: GithubStore, ticket: str, token: str, at: str) -> str:
    issue = _require_issue(store, ticket)
    record = _validate_token(issue, token)
    if record.finished:
        raise AdapterFailure(f"ticket is not in work: {ticket}")
    _save_record(
        store,
        issue,
        Record(
            key=record.key,
            finished=True,
            token_hash=None,
            history=_entered(record, _current_state(issue, ticket), "done", at),
        ),
    )
    return ticket


def continue_ticket(store: GithubStore, ticket: str, token: str, at: str) -> str:
    issue = _require_issue(store, ticket)
    record = _validate_token(issue, token)
    if not record.finished:
        raise AdapterFailure(f"ticket is not done: {ticket}")
    _save_record(
        store,
        issue,
        Record(
            key=record.key,
            finished=False,
            token_hash=record.token_hash,
            history=_entered(record, _current_state(issue, ticket), "in_work", at),
        ),
    )
    return ticket


def discard_ticket(store: GithubStore, ticket: str, token: str, at: str) -> str:
    # The stamp is not stored: discard strips the whole
    # record, history included, so a discarded ticket's
    # times are not provided. That is this backend's
    # choice (design 029).
    issue = _require_issue(store, ticket)
    _validate_token(issue, token)
    store.update_issue(
        Issue(
            number=issue.number,
            body=render_body(issue.body, None),
            labels=tuple(
                label
                for label in issue.labels
                if not label.startswith(STATE_LABEL_PREFIX)
                and not label.startswith(LANE_LABEL_PREFIX)
                and not label.startswith(ROUTE_LABEL_PREFIX)
            ),
            state="closed",
            state_reason="not_planned",
        )
    )
    return ticket


def count_state(store: GithubStore, state: str) -> StateCount:
    swimlanes = _swimlanes(store)
    default_lane = _default_lane(store)
    expedite_lane = _expedite_lane(store)
    count = 0
    lane_counts = {lane: 0 for lane in swimlanes}
    for issue in store.list_issues():
        record = parse_record(issue.body)
        if record is None:
            continue
        lane = lane_of(issue)
        if lane is None:
            lane = default_lane
        if state_of(issue) == state:
            # Total WIP excludes expedite tickets; the
            # lane breakdown still shows them.
            if expedite_lane is None or lane != expedite_lane:
                count += 1
            if lane is not None and lane in lane_counts:
                lane_counts[lane] += 1
    lanes = tuple(LaneCount(lane=lane, count=lane_counts[lane]) for lane in swimlanes)
    return StateCount(count=count, lanes=lanes)


def get_lane(store: GithubStore, ticket: str) -> str:
    issue = _require_issue(store, ticket)
    lane = lane_of(issue)
    if lane is not None:
        return lane
    default_lane = _default_lane(store)
    if default_lane is not None:
        return default_lane
    raise AdapterFailure(f"ticket reports no lane: {ticket}")


def get_type(store: GithubStore, ticket: str) -> str:
    issue = _require_issue(store, ticket)
    work_type = type_of(issue)
    if work_type is not None:
        return work_type
    raise AdapterFailure(f"ticket reports no type: {ticket}")


def set_lane(store: GithubStore, ticket: str, lane: str, token: str) -> str:
    issue = _require_issue(store, ticket)
    _validate_token(issue, token)
    labels = tuple(
        label for label in issue.labels if not label.startswith(LANE_LABEL_PREFIX)
    ) + (LANE_LABEL_PREFIX + lane,)
    store.update_issue(
        Issue(
            number=issue.number,
            body=issue.body,
            labels=labels,
            state=issue.state,
            state_reason=issue.state_reason,
        )
    )
    return ticket


def get_state(store: GithubStore, ticket: str) -> str:
    issue = _require_issue(store, ticket)
    state = state_of(issue)
    if state is not None:
        return state
    if issue.state == "closed":
        return _terminal_state(store)
    raise AdapterFailure(f"ticket is not adopted: {ticket}")


def _intervals(record: Record) -> tuple[Interval, ...]:
    # The intervals a ticket lived, derived from its
    # recorded history: each entry exits when the next
    # one enters, and the last entry is the open
    # interval the ticket sits in now.
    intervals: list[Interval] = []
    for index, entry in enumerate(record.history):
        exited = (
            record.history[index + 1].entered
            if index + 1 < len(record.history)
            else None
        )
        intervals.append(
            Interval(
                state=entry.state,
                substate=entry.substate,
                entered=entry.entered,
                exited=exited,
            )
        )
    return tuple(intervals)


def get_times(store: GithubStore, ticket: str) -> tuple[Interval, ...]:
    # A discarded or unadopted ticket has no record
    # and no times.
    issue = _require_issue(store, ticket)
    return _intervals(_require_record(issue))


def list_intervals(store: GithubStore) -> tuple[TicketIntervals, ...]:
    # Every adopted ticket's intervals, closed tickets
    # included: metrics read the whole history, and a
    # completed ticket is the lead-time evidence. A
    # ticket with no recorded history is absent: a
    # record written before history existed cannot be
    # backfilled, and recording starts at its next
    # transition, so its earlier life is not provided
    # rather than fabricated. Discarded tickets are
    # absent the same way: discard strips the record.
    # Lane is the current lane label, or the default
    # lane when the issue carries none; lane changes
    # are not stamped, so no earlier lane is known.
    # Type is the type label, when types are declared.
    swimlanes = _swimlanes(store)
    default_lane = _default_lane(store)
    types = _types(store)
    listed: list[TicketIntervals] = []
    for issue, record in _adopted_including_closed(store):
        if not record.history:
            continue
        lane = lane_of(issue) if swimlanes else None
        if swimlanes and lane is None:
            lane = default_lane
        listed.append(
            TicketIntervals(
                ticket=issue.number,
                lane=lane,
                work_type=type_of(issue) if types else None,
                intervals=_intervals(record),
            )
        )
    listed.sort(key=lambda entry: int(entry.ticket))
    return tuple(listed)


def list_done(store: GithubStore, state: str) -> tuple[str, ...]:
    # Candidates to pull into the named state: adopted,
    # finished, unclaimed tickets whose route's next
    # state after their current state is the named
    # state. A ticket off its route is never offered.
    done: list[tuple[Issue, Record]] = []
    for issue, record in _adopted(store):
        if not record.finished or record.token_hash is not None:
            continue
        current = state_of(issue)
        route = _route_for(store, issue)
        if current is None or route is None:
            continue
        if _next_state(route, current) == state:
            done.append((issue, record))
    expedite_lane = _expedite_lane(store)
    default_lane = _default_lane(store)
    done.sort(key=lambda pair: pair[1].key)
    done.sort(key=lambda pair: _expedite_rank(expedite_lane, default_lane, pair[0]))
    return tuple(issue.number for issue, _ in done)


def _entered_state_at(record: Record, state: str) -> str | None:
    # When the ticket entered the state it sits in: the
    # start of its current contiguous run in that state,
    # so sub-state changes inside the column do not
    # restart the age (design 034). No history, or a
    # history ending in another state than the label
    # reports, answers None: the board renders no age
    # rather than a wrong one.
    entered: str | None = None
    for entry in reversed(record.history):
        if entry.state != state:
            break
        entered = entry.entered
    return entered


def list_state(store: GithubStore, state: str) -> tuple[StateTicket, ...]:
    # The adopted tickets in the named state, grouped
    # by sub-state in wait, in work, done order. Within
    # a sub-state, expedite first, then priority key,
    # as list-done orders its answer. Sub-state derives
    # from the record: finished means done, otherwise a
    # stored token hash means in work, otherwise wait.
    # A finished ticket that is also claimed renders as
    # done; the claim is a lock on it, not a sub-state
    # of its own. Lane is the lane label, or the default
    # lane when the issue carries none, as count does;
    # a board with no swimlanes reports no lane. Closed
    # tickets are invisible here, as they are to count
    # and list-done: the open-issues listing never sees
    # them again.
    swimlanes = _swimlanes(store)
    default_lane = _default_lane(store)
    expedite_lane = _expedite_lane(store)
    types = _types(store)
    groups: dict[str, list[tuple[Issue, Record]]] = {
        "wait": [],
        "in_work": [],
        "done": [],
    }
    for issue, record in _adopted(store):
        if state_of(issue) != state:
            continue
        if record.finished:
            groups["done"].append((issue, record))
        elif record.token_hash is not None:
            groups["in_work"].append((issue, record))
        else:
            groups["wait"].append((issue, record))
    listed: list[StateTicket] = []
    for substate in ("wait", "in_work", "done"):
        group = groups[substate]
        group.sort(key=lambda pair: pair[1].key)
        group.sort(
            key=lambda pair: _expedite_rank(expedite_lane, default_lane, pair[0])
        )
        for issue, record in group:
            lane = lane_of(issue)
            if lane is None:
                if swimlanes:
                    lane = default_lane
                    if lane is None:
                        raise AdapterFailure(f"ticket reports no lane: {issue.number}")
            listed.append(
                StateTicket(
                    ticket=issue.number,
                    substate=substate,
                    lane=lane,
                    entered=_entered_state_at(record, state),
                    work_type=type_of(issue) if types else None,
                )
            )
    return tuple(listed)


def system_move(store: GithubStore, ticket: str, to_state: str, at: str) -> str:
    issue = _require_issue(store, ticket)
    record = _require_record(issue)
    if not record.finished or record.token_hash is not None:
        raise AdapterFailure(f"ticket is not done and unclaimed: {ticket}")
    current_state = state_of(issue)
    route = _route_for(store, issue)
    if (
        current_state is None
        or route is None
        or _next_state(route, current_state) != to_state
    ):
        raise AdapterFailure(f"ticket cannot move to: {to_state}")
    terminal = to_state == _terminal_state(store)
    closing = terminal and issue.state != "closed"
    _apply_project_status(store, ticket, to_state)
    labels = tuple(
        STATE_LABEL_PREFIX + to_state if label.startswith(STATE_LABEL_PREFIX) else label
        for label in issue.labels
    )
    store.update_issue(
        Issue(
            number=issue.number,
            body=render_body(
                issue.body,
                Record(
                    key=record.key,
                    finished=False,
                    token_hash=record.token_hash,
                    history=_entered(record, to_state, "wait", at),
                ),
            ),
            labels=labels,
            state="closed" if closing else issue.state,
            state_reason="completed" if closing else issue.state_reason,
        )
    )
    return ticket


def _require_env(env: Mapping[str, str], name: str) -> str:
    value = env.get(name)
    if not value:
        raise AdapterFailure(f"{name} is not set")
    return value


def _require_timestamp(env: Mapping[str, str]) -> str:
    # Core stamps every mutating hook call with
    # WORKPULL_TIMESTAMP, one clock, core's (design
    # 029). A missing or malformed stamp means the
    # operation cannot be recorded, so it does not
    # happen.
    timestamp = _require_env(env, "WORKPULL_TIMESTAMP")
    if not _is_timestamp(timestamp):
        raise AdapterFailure("WORKPULL_TIMESTAMP is not a timestamp")
    return timestamp


def run_describe(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        return (0, describe_output(store_from_env(env)))
    except AdapterFailure:
        return (1, "")


def run_adopt(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        ticket = _require_env(env, "WORKPULL_TICKET")
        lane = _require_env(env, "WORKPULL_LANE")
        to_state = env.get("WORKPULL_TO_STATE")
        work_type = env.get("WORKPULL_TYPE")
        at = _require_timestamp(env)
        return (
            0,
            adopt_ticket(store_from_env(env), ticket, to_state, lane, work_type, at)
            + "\n",
        )
    except AdapterFailure:
        return (1, "")


def run_prioritize(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        ticket = _require_env(env, "WORKPULL_TICKET")
        after = _require_env(env, "WORKPULL_AFTER")
        return (0, prioritize_ticket(store_from_env(env), ticket, after) + "\n")
    except AdapterFailure:
        return (1, "")


def run_claim_ticket(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        state = _require_env(env, "WORKPULL_STATE")
        at = _require_timestamp(env)
        claim = claim_ticket(store_from_env(env), state, at)
        return (0, f'ticket = "{claim.ticket}"\ntoken = "{claim.token}"\n')
    except AdapterFailure:
        return (1, "")


def run_stop(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        ticket = _require_env(env, "WORKPULL_TICKET")
        token = _require_env(env, "WORKPULL_TOKEN")
        at = _require_timestamp(env)
        return (0, stop_ticket(store_from_env(env), ticket, token, at) + "\n")
    except AdapterFailure:
        return (1, "")


def run_release(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        ticket = _require_env(env, "WORKPULL_TICKET")
        at = _require_timestamp(env)
        return (0, release_ticket(store_from_env(env), ticket, at) + "\n")
    except AdapterFailure:
        return (1, "")


def run_finish(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        ticket = _require_env(env, "WORKPULL_TICKET")
        token = _require_env(env, "WORKPULL_TOKEN")
        at = _require_timestamp(env)
        return (0, finish_ticket(store_from_env(env), ticket, token, at) + "\n")
    except AdapterFailure:
        return (1, "")


def run_continue(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        ticket = _require_env(env, "WORKPULL_TICKET")
        token = _require_env(env, "WORKPULL_TOKEN")
        at = _require_timestamp(env)
        return (0, continue_ticket(store_from_env(env), ticket, token, at) + "\n")
    except AdapterFailure:
        return (1, "")


def run_discard(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        ticket = _require_env(env, "WORKPULL_TICKET")
        token = _require_env(env, "WORKPULL_TOKEN")
        at = _require_timestamp(env)
        return (0, discard_ticket(store_from_env(env), ticket, token, at) + "\n")
    except AdapterFailure:
        return (1, "")


def run_count(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        state = _require_env(env, "WORKPULL_STATE")
        counts = count_state(store_from_env(env), state)
        output = f"count = {counts.count}\n"
        if counts.lanes:
            entries = ", ".join(
                f'"{entry.lane}" = {entry.count}' for entry in counts.lanes
            )
            output += f"lanes = {{{entries}}}\n"
        return (0, output)
    except AdapterFailure:
        return (1, "")


def run_get_lane(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        ticket = _require_env(env, "WORKPULL_TICKET")
        return (0, get_lane(store_from_env(env), ticket) + "\n")
    except AdapterFailure:
        return (1, "")


def run_get_type(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        ticket = _require_env(env, "WORKPULL_TICKET")
        return (0, get_type(store_from_env(env), ticket) + "\n")
    except AdapterFailure:
        return (1, "")


def run_set_lane(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        ticket = _require_env(env, "WORKPULL_TICKET")
        lane = _require_env(env, "WORKPULL_LANE")
        token = _require_env(env, "WORKPULL_TOKEN")
        return (0, set_lane(store_from_env(env), ticket, lane, token) + "\n")
    except AdapterFailure:
        return (1, "")


def run_get_state(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        ticket = _require_env(env, "WORKPULL_TICKET")
        return (0, get_state(store_from_env(env), ticket) + "\n")
    except AdapterFailure:
        return (1, "")


def run_list_done(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        state = _require_env(env, "WORKPULL_STATE")
        tickets = list_done(store_from_env(env), state)
        names = ", ".join(f'"{ticket}"' for ticket in tickets)
        return (0, f"tickets = [{names}]\n")
    except AdapterFailure:
        return (1, "")


def run_list_state(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        state = _require_env(env, "WORKPULL_STATE")
        tickets = list_state(store_from_env(env), state)
        if not tickets:
            return (0, "tickets = []\n")
        lines = []
        for ticket in tickets:
            lines.append("[[tickets]]")
            lines.append(f'id = "{ticket.ticket}"')
            lines.append(f'substate = "{ticket.substate}"')
            if ticket.lane is not None:
                lines.append(f'lane = "{ticket.lane}"')
            if ticket.work_type is not None:
                lines.append(f'type = "{ticket.work_type}"')
            if ticket.entered is not None:
                lines.append(f'entered = "{ticket.entered}"')
        output = "".join(line + "\n" for line in lines)
        return (0, output)
    except AdapterFailure:
        return (1, "")


def run_system_move(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        ticket = _require_env(env, "WORKPULL_TICKET")
        to_state = _require_env(env, "WORKPULL_TO_STATE")
        at = _require_timestamp(env)
        return (0, system_move(store_from_env(env), ticket, to_state, at) + "\n")
    except AdapterFailure:
        return (1, "")


def run_get_times(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        ticket = _require_env(env, "WORKPULL_TICKET")
        store = store_from_env(env)
        intervals = get_times(store, ticket)
        # The type rides with the intervals when types
        # are declared and the ticket carries one, so
        # measurement groups by type (design 038); a
        # legacy ticket answers intervals alone.
        work_type = type_of(_require_issue(store, ticket)) if _types(store) else None
        lines = []
        if work_type is not None:
            lines.append(f'type = "{work_type}"')
            lines.append("")
        if not intervals:
            lines.append("intervals = []")
            return (0, "".join(line + "\n" for line in lines))
        for interval in intervals:
            lines.append("[[intervals]]")
            lines.append(f'state = "{interval.state}"')
            lines.append(f'substate = "{interval.substate}"')
            lines.append(f'entered = "{interval.entered}"')
            if interval.exited is not None:
                lines.append(f'exited = "{interval.exited}"')
        output = "".join(line + "\n" for line in lines)
        return (0, output)
    except AdapterFailure:
        return (1, "")


def run_list_intervals(env: Mapping[str, str]) -> tuple[int, str]:
    try:
        tickets = list_intervals(store_from_env(env))
        if not tickets:
            return (0, "tickets = []\n")
        lines = []
        for ticket in tickets:
            lines.append("[[tickets]]")
            lines.append(f'id = "{ticket.ticket}"')
            if ticket.lane is not None:
                lines.append(f'lane = "{ticket.lane}"')
            if ticket.work_type is not None:
                lines.append(f'type = "{ticket.work_type}"')
            for interval in ticket.intervals:
                lines.append("[[tickets.intervals]]")
                lines.append(f'state = "{interval.state}"')
                lines.append(f'substate = "{interval.substate}"')
                lines.append(f'entered = "{interval.entered}"')
                if interval.exited is not None:
                    lines.append(f'exited = "{interval.exited}"')
        output = "".join(line + "\n" for line in lines)
        return (0, output)
    except AdapterFailure:
        return (1, "")
