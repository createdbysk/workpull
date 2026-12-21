"""Component tests for the live GitHub adapter.

The real CLI runs with the adapter hooks wired in
through the environment, against the file-backed fake
GitHub layer. No live GitHub call is made.
"""

import itertools
import hashlib
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import pytest
from click.testing import CliRunner

from workpull.cli import cli

from conftest import IsolatedFilesystem

ROOT = Path(__file__).resolve().parents[1]
ADAPTER_DIR = ROOT / "plugins" / "github_adapter"

HookCommand = Callable[[str], str]


_claim_file_counter = itertools.count(1)


def next_claim_file() -> str:
    return f"claim-{next(_claim_file_counter)}.toml"


CONFIG = (
    'states = ["Backlog", "In Progress", "Done"]\n'
    "\n"
    "[wip_limits]\n"
    "Backlog = inf\n"
    '"In Progress" = 1\n'
    "Done = inf\n"
)


class FakeIssue(NamedTuple):
    number: str
    body: str
    labels: tuple[str, ...]


CONFIG_LANES = (
    'states = ["Backlog", "In Progress", "Done"]\n'
    'swimlanes = ["Bug", "Feature", "Unsorted"]\n'
    'default_lane = "Unsorted"\n'
    "\n"
    "[wip_limits]\n"
    "Backlog = inf\n"
    '"In Progress" = 3\n'
    "Done = inf\n"
    "\n"
    "[lane_limits]\n"
    "Bug = 1\n"
    "Feature = 1\n"
    "Unsorted = 1\n"
)


class AdapterHooks(NamedTuple):
    describe: str
    adopt: str
    prioritize: str
    claim_ticket: str
    stop: str
    finish: str
    continue_ticket: str
    discard: str
    count: str
    get_state: str
    list_done: str
    system_move: str
    get_lane: str
    set_lane: str
    get_times: str


def write_github_state(issues: list[FakeIssue]) -> None:
    Path("github_state.json").write_text(
        json.dumps(
            {
                "config": CONFIG,
                "issues": [
                    {
                        "number": issue.number,
                        "body": issue.body,
                        "labels": list(issue.labels),
                    }
                    for issue in issues
                ],
            }
        )
    )


def write_lane_github_state(issues: list[FakeIssue]) -> None:
    Path("github_state.json").write_text(
        json.dumps(
            {
                "config": CONFIG_LANES,
                "issues": [
                    {
                        "number": issue.number,
                        "body": issue.body,
                        "labels": list(issue.labels),
                    }
                    for issue in issues
                ],
            }
        )
    )


CONFIG_PROJECT = "github_project = 3\n" + CONFIG


def write_config_github_state(issues: list[FakeIssue], config: str) -> None:
    Path("github_state.json").write_text(
        json.dumps(
            {
                "config": config,
                "issues": [
                    {
                        "number": issue.number,
                        "body": issue.body,
                        "labels": list(issue.labels),
                    }
                    for issue in issues
                ],
            }
        )
    )


def write_project_github_state(issues: list[FakeIssue]) -> None:
    Path("github_state.json").write_text(
        json.dumps(
            {
                "config": CONFIG_PROJECT,
                "issues": [
                    {
                        "number": issue.number,
                        "body": issue.body,
                        "labels": list(issue.labels),
                    }
                    for issue in issues
                ],
            }
        )
    )


def adapter_hooks(hook_command: HookCommand) -> AdapterHooks:
    def hook(script: str) -> str:
        return hook_command((ADAPTER_DIR / script).as_posix())

    return AdapterHooks(
        describe=hook("describe.py"),
        adopt=hook("adopt.py"),
        prioritize=hook("prioritize.py"),
        claim_ticket=hook("claim_ticket.py"),
        stop=hook("stop.py"),
        finish=hook("finish.py"),
        continue_ticket=hook("continue.py"),
        discard=hook("discard.py"),
        count=hook("count.py"),
        get_state=hook("get_state.py"),
        list_done=hook("list_done.py"),
        system_move=hook("system_move.py"),
        get_lane=hook("get_lane.py"),
        set_lane=hook("set_lane.py"),
        get_times=hook("get_times.py"),
    )


def adapter_env(hooks: AdapterHooks) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("WORKPULL_")
    }
    env["WORKPULL_GITHUB_STATE_FILE"] = "github_state.json"
    env["DESCRIBE_HOOK"] = hooks.describe
    env["ADOPT_HOOK"] = hooks.adopt
    env["PRIORITIZE_HOOK"] = hooks.prioritize
    env["CLAIM_TICKET_HOOK"] = hooks.claim_ticket
    env["STOP_HOOK"] = hooks.stop
    env["FINISH_HOOK"] = hooks.finish
    env["CONTINUE_HOOK"] = hooks.continue_ticket
    env["DISCARD_HOOK"] = hooks.discard
    env["COUNT_HOOK"] = hooks.count
    env["GET_STATE_HOOK"] = hooks.get_state
    env["LIST_DONE_HOOK"] = hooks.list_done
    env["SYSTEM_MOVE_HOOK"] = hooks.system_move
    env["GET_LANE_HOOK"] = hooks.get_lane
    env["SET_LANE_HOOK"] = hooks.set_lane
    env["GET_TIMES_HOOK"] = hooks.get_times
    return env


def test_component_end_to_end_flow(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    issues = [
        FakeIssue(number="1", body="First issue", labels=()),
        FakeIssue(number="2", body="Second issue", labels=()),
    ]
    # WHEN
    with isolated_filesystem():
        write_github_state(issues)
        env = adapter_env(adapter_hooks(hook_command))
        describe = runner.invoke(cli, ["describe"], env=env, obj={})
        adopt_one = runner.invoke(
            cli, ["adopt", "1", "WORKPULL_NO_LANE"], env=env, obj={}
        )
        adopt_two = runner.invoke(
            cli, ["adopt", "2", "WORKPULL_NO_LANE"], env=env, obj={}
        )
        adopt_again = runner.invoke(
            cli, ["adopt", "1", "WORKPULL_NO_LANE"], env=env, obj={}
        )
        first_claim_file = next_claim_file()
        first_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", first_claim_file], env=env, obj={}
        )
        first_move = runner.invoke(
            cli,
            ["finish", "1", first_claim_file],
            env=env,
            obj={},
        )
        first_state = runner.invoke(cli, ["get-state", "1"], env=env, obj={})
        second_claim_file = next_claim_file()
        second_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", second_claim_file], env=env, obj={}
        )
        second_move = runner.invoke(
            cli,
            ["finish", "2", second_claim_file],
            env=env,
            obj={},
        )
        done_state = runner.invoke(cli, ["get-state", "2"], env=env, obj={})
        full_count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        done_claim_file = next_claim_file()
        done_claim = runner.invoke(
            cli, ["claim-ticket", "In Progress", done_claim_file], env=env, obj={}
        )
        done_move = runner.invoke(
            cli, ["finish", "1", done_claim_file], env=env, obj={}
        )
        pulled_state = runner.invoke(cli, ["get-state", "2"], env=env, obj={})
        pulled_count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        discard_claim_file = next_claim_file()
        discard_claim = runner.invoke(
            cli, ["claim-ticket", "In Progress", discard_claim_file], env=env, obj={}
        )
        discard = runner.invoke(
            cli, ["discard", "2", discard_claim_file], env=env, obj={}
        )
        empty_count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        discarded_state = runner.invoke(cli, ["get-state", "2"], env=env, obj={})
    # THEN
    assert describe.exception is None
    assert describe.output.strip() == (
        'states = ["Backlog", "In Progress", "Done"]\n'
        "\n"
        "[wip_limits]\n"
        '"Backlog" = inf\n'
        '"In Progress" = 1\n'
        '"Done" = inf'
    )
    assert adopt_one.exception is None
    assert adopt_one.output.strip() == "1"
    assert adopt_two.exception is None
    assert adopt_two.output.strip() == "2"
    assert adopt_again.exit_code == 1
    assert adopt_again.output.strip() == (
        "ADOPT_HOOK failed with exit code 1: hook wrote nothing to stderr"
    )
    assert first_claim.exception is None
    assert first_claim.output.strip() == "1"
    assert first_move.exception is None
    assert first_move.output.strip() == "1"
    assert first_state.exception is None
    assert first_state.output.strip() == "In Progress"
    assert second_claim.exception is None
    assert second_claim.output.strip() == "2"
    assert second_move.exception is None
    assert second_move.output.strip() == "2"
    # Ticket 2 finished in Backlog while In Progress was
    # full, so it stays done in Backlog until pulled.
    assert done_state.exception is None
    assert done_state.output.strip() == "Backlog"
    assert full_count.exception is None
    assert full_count.output.strip() == "count = 1"
    assert done_claim.exception is None
    assert done_claim.output.strip() == "1"
    assert done_move.exception is None
    assert done_move.output.strip() == "1"
    assert pulled_state.exception is None
    assert pulled_state.output.strip() == "In Progress"
    assert pulled_count.exception is None
    assert pulled_count.output.strip() == "count = 1"
    assert discard_claim.exception is None
    assert discard_claim.output.strip() == "2"
    assert discard.exception is None
    assert discard.output.strip() == "2"
    assert empty_count.exception is None
    assert empty_count.output.strip() == "count = 0"
    assert discarded_state.exception is None
    assert discarded_state.output.strip() == "Done"


def test_component_prioritize_changes_claim_order(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    issues = [
        FakeIssue(number="1", body="First issue", labels=()),
        FakeIssue(number="2", body="Second issue", labels=()),
    ]
    # WHEN
    with isolated_filesystem():
        write_github_state(issues)
        env = adapter_env(adapter_hooks(hook_command))
        runner.invoke(cli, ["adopt", "1", "WORKPULL_NO_LANE"], env=env, obj={})
        runner.invoke(cli, ["adopt", "2", "WORKPULL_NO_LANE"], env=env, obj={})
        prioritize = runner.invoke(
            cli, ["prioritize", "2", "WORKPULL_TOP"], env=env, obj={}
        )
        claim_file = next_claim_file()
        claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", claim_file], env=env, obj={}
        )
        stop = runner.invoke(cli, ["stop", "2", claim_file], env=env, obj={})
        wrong_stop = runner.invoke(cli, ["stop", "2", claim_file], env=env, obj={})
    # THEN
    assert prioritize.exception is None
    assert prioritize.output.strip() == "2"
    assert claim.exception is None
    assert claim.output.strip() == "2"
    assert stop.exception is None
    assert stop.output.strip() == "2"
    assert wrong_stop.exit_code == 1
    assert wrong_stop.output.strip() == (
        "STOP_HOOK failed with exit code 1: hook wrote nothing to stderr"
    )


def test_component_adopt_in_progress_issue_enters_matching_state(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    issues = [
        FakeIssue(number="1", body="First issue", labels=()),
        FakeIssue(
            number="2",
            body="Second issue",
            labels=("workpull:In Progress",),
        ),
    ]
    # WHEN
    with isolated_filesystem():
        write_github_state(issues)
        env = adapter_env(adapter_hooks(hook_command))
        adopt_one = runner.invoke(
            cli, ["adopt", "1", "WORKPULL_NO_LANE"], env=env, obj={}
        )
        adopt_two = runner.invoke(
            cli, ["adopt", "2", "WORKPULL_NO_LANE"], env=env, obj={}
        )
        state_two = runner.invoke(cli, ["get-state", "2"], env=env, obj={})
        count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        claim = runner.invoke(
            cli, ["claim-ticket", "In Progress", next_claim_file()], env=env, obj={}
        )
        backlog_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", next_claim_file()], env=env, obj={}
        )
    # THEN
    assert adopt_one.exception is None
    assert adopt_one.output.strip() == "1"
    assert adopt_two.exception is None
    assert adopt_two.output.strip() == "2"
    assert state_two.exception is None
    assert state_two.output.strip() == "In Progress"
    assert count.exception is None
    assert count.output.strip() == "count = 1"
    assert claim.exception is None
    assert claim.output.strip() == "2"
    assert backlog_claim.exception is None
    assert backlog_claim.output.strip() == "1"


def test_component_adopt_in_progress_refused_when_state_full(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    adopted_body = (
        "First issue\n"
        "\n"
        "<!-- workpull:record:start -->\n"
        "```toml\n"
        'key = "5"\n'
        "```\n"
        "<!-- workpull:record:end -->\n"
    )
    issues = [
        FakeIssue(
            number="1",
            body=adopted_body,
            labels=("workpull:In Progress",),
        ),
        FakeIssue(
            number="2",
            body="Second issue",
            labels=("workpull:In Progress",),
        ),
    ]
    # WHEN
    with isolated_filesystem():
        write_github_state(issues)
        env = adapter_env(adapter_hooks(hook_command))
        adopt_two = runner.invoke(
            cli, ["adopt", "2", "WORKPULL_NO_LANE"], env=env, obj={}
        )
        count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        claim = runner.invoke(
            cli, ["claim-ticket", "In Progress", next_claim_file()], env=env, obj={}
        )
    # THEN
    assert adopt_two.exit_code == 2
    assert adopt_two.output.strip() == ("adopt refused: 'In Progress' is at its limit")
    assert count.exception is None
    assert count.output.strip() == "count = 1"
    assert claim.exception is None
    assert claim.output.strip() == "1"


def test_component_pull_moves_done_ticket_into_open_slot(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    done_body = (
        "Done issue\n"
        "\n"
        "<!-- workpull:record:start -->\n"
        "```toml\n"
        'key = "5"\n'
        "finished = true\n"
        "```\n"
        "<!-- workpull:record:end -->\n"
    )
    issues = [FakeIssue(number="3", body=done_body, labels=("workpull:Backlog",))]
    # WHEN
    with isolated_filesystem():
        write_github_state(issues)
        env = adapter_env(adapter_hooks(hook_command))
        pull = runner.invoke(cli, ["pull"], env=env, obj={})
        state = runner.invoke(cli, ["get-state", "3"], env=env, obj={})
        count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
    # THEN
    assert pull.exception is None
    assert pull.output.strip() == "3"
    assert state.exception is None
    assert state.output.strip() == "In Progress"
    assert count.exception is None
    assert count.output.strip() == "count = 1"


def test_component_swimlane_flow(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    issues = [
        FakeIssue(number="1", body="First issue", labels=()),
        FakeIssue(number="2", body="Second issue", labels=()),
        FakeIssue(number="3", body="Third issue", labels=()),
        FakeIssue(number="4", body="Fourth issue", labels=()),
    ]
    # WHEN
    with isolated_filesystem():
        write_lane_github_state(issues)
        env = adapter_env(adapter_hooks(hook_command))
        describe = runner.invoke(cli, ["describe"], env=env, obj={})
        for number in ("1", "2", "3", "4"):
            runner.invoke(cli, ["adopt", number, "Unsorted"], env=env, obj={})
        first_claim_file = next_claim_file()
        first_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", first_claim_file], env=env, obj={}
        )
        first_blocked = runner.invoke(
            cli, ["finish", "1", first_claim_file], env=env, obj={}
        )
        first_reclaim_claim_file = next_claim_file()
        first_reclaim = runner.invoke(
            cli, ["claim-ticket", "Backlog", first_reclaim_claim_file], env=env, obj={}
        )
        first_lane = runner.invoke(
            cli, ["set-lane", "1", "Bug", first_reclaim_claim_file], env=env, obj={}
        )
        first_continue = runner.invoke(
            cli, ["continue", "1", first_reclaim_claim_file], env=env, obj={}
        )
        first_move = runner.invoke(
            cli, ["finish", "1", first_reclaim_claim_file], env=env, obj={}
        )
        second_claim_file = next_claim_file()
        second_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", second_claim_file], env=env, obj={}
        )
        second_lane = runner.invoke(
            cli, ["set-lane", "2", "Feature", second_claim_file], env=env, obj={}
        )
        second_move = runner.invoke(
            cli, ["finish", "2", second_claim_file], env=env, obj={}
        )
        third_claim_file = next_claim_file()
        third_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", third_claim_file], env=env, obj={}
        )
        third_lane = runner.invoke(
            cli, ["set-lane", "3", "Bug", third_claim_file], env=env, obj={}
        )
        fourth_claim_file = next_claim_file()
        fourth_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", fourth_claim_file], env=env, obj={}
        )
        fourth_lane = runner.invoke(
            cli, ["set-lane", "4", "Bug", fourth_claim_file], env=env, obj={}
        )
        third_move = runner.invoke(
            cli, ["finish", "3", third_claim_file], env=env, obj={}
        )
        fourth_move = runner.invoke(
            cli, ["finish", "4", fourth_claim_file], env=env, obj={}
        )
        count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        started_claim_file = next_claim_file()
        started_claim = runner.invoke(
            cli, ["claim-ticket", "In Progress", started_claim_file], env=env, obj={}
        )
        started_lane = runner.invoke(
            cli, ["set-lane", "1", "Unsorted", started_claim_file], env=env, obj={}
        )
        stored = json.loads(Path("github_state.json").read_text())
    # THEN
    assert describe.exception is None
    assert describe.output.strip() == (
        'states = ["Backlog", "In Progress", "Done"]\n'
        'swimlanes = ["Bug", "Feature", "Unsorted"]\n'
        'default_lane = "Unsorted"\n'
        "\n"
        "[wip_limits]\n"
        '"Backlog" = inf\n'
        '"In Progress" = 3\n'
        '"Done" = inf\n'
        "\n"
        "[lane_limits]\n"
        '"Bug" = 1\n'
        '"Feature" = 1\n'
        '"Unsorted" = 1'
    )
    # Finishing in the default lane succeeds; the ticket
    # stays done in Backlog until it is re-laned and pulled.
    assert first_blocked.exception is None
    assert first_blocked.output.strip() == "1"
    assert first_reclaim.exception is None
    assert first_reclaim.output.strip() == "1"
    assert first_lane.exception is None
    assert first_lane.output.strip() == "1"
    assert first_continue.exception is None
    assert first_continue.output.strip() == "1"
    assert first_move.exception is None
    assert first_move.output.strip() == "1"
    assert second_lane.exception is None
    assert second_lane.output.strip() == "2"
    assert second_move.exception is None
    assert second_move.output.strip() == "2"
    assert third_lane.exception is None
    assert third_lane.output.strip() == "3"
    assert third_move.exception is None
    assert third_move.output.strip() == "3"
    assert fourth_lane.exception is None
    assert fourth_move.exception is None
    assert fourth_move.output.strip() == "4"
    assert count.exception is None
    assert count.output.strip() == (
        "count = 2\n" 'lanes = {"Bug" = 1, ' '"Feature" = 1, ' '"Unsorted" = 0}'
    )
    assert started_lane.exit_code == 2
    assert started_lane.output.strip() == (
        "set-lane refused: started tickets cannot move into the default lane"
    )
    labels_by_number = {issue["number"]: issue["labels"] for issue in stored["issues"]}
    assert labels_by_number["1"] == ["workpull:In Progress", "workpull-lane:Bug"]
    assert labels_by_number["2"] == [
        "workpull:In Progress",
        "workpull-lane:Feature",
    ]
    assert labels_by_number["4"] == ["workpull:Backlog", "workpull-lane:Bug"]


class DoneSetLaneCase(NamedTuple):
    case_name: str
    destination_bug_full: bool
    expected_count_output: str
    expected_done_labels: list[str]


def _done_set_lane_case_id(case: DoneSetLaneCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        DoneSetLaneCase(
            case_name="destination_lane_full_still_allows",
            destination_bug_full=True,
            expected_count_output=(
                "count = 1\n" 'lanes = {"Bug" = 1, ' '"Feature" = 0, ' '"Unsorted" = 0}'
            ),
            expected_done_labels=["workpull:Backlog", "workpull-lane:Bug"],
        ),
        DoneSetLaneCase(
            case_name="destination_lane_room_allows",
            destination_bug_full=False,
            expected_count_output=(
                "count = 0\n" 'lanes = {"Bug" = 0, ' '"Feature" = 0, ' '"Unsorted" = 0}'
            ),
            expected_done_labels=["workpull:Backlog", "workpull-lane:Bug"],
        ),
    ],
    ids=_done_set_lane_case_id,
)
def test_component_done_ticket_set_lane_not_checked_against_lane_total(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
    case: DoneSetLaneCase,
) -> None:
    # GIVEN
    # A done ticket in the first state has not started, so
    # set-lane does not check the destination lane's total
    # even when that lane is full in a working state.
    token_hash = hashlib.sha256(b"token-3").hexdigest()
    done_body = (
        "Done issue\n"
        "\n"
        "<!-- workpull:record:start -->\n"
        "```toml\n"
        'key = "5"\n'
        "finished = true\n"
        f'token_hash = "{token_hash}"\n'
        "```\n"
        "<!-- workpull:record:end -->\n"
    )
    issues = [
        FakeIssue(
            number="3",
            body=done_body,
            labels=("workpull:Backlog", "workpull-lane:Feature"),
        )
    ]
    if case.destination_bug_full:
        working_body = (
            "Working issue\n"
            "\n"
            "<!-- workpull:record:start -->\n"
            "```toml\n"
            'key = "4"\n'
            "```\n"
            "<!-- workpull:record:end -->\n"
        )
        issues.append(
            FakeIssue(
                number="1",
                body=working_body,
                labels=("workpull:In Progress", "workpull-lane:Bug"),
            )
        )
    # WHEN
    with isolated_filesystem():
        write_lane_github_state(issues)
        env = adapter_env(adapter_hooks(hook_command))
        done_state = runner.invoke(cli, ["get-state", "3"], env=env, obj={})
        count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        set_lane = runner.invoke(
            cli, ["set-lane", "3", "Bug", "-"], env=env, obj={}, input="token-3\n"
        )
        stored = json.loads(Path("github_state.json").read_text())
    # THEN
    assert done_state.exception is None
    assert done_state.output.strip() == "Backlog"
    assert count.exception is None
    assert count.output.strip() == case.expected_count_output
    assert set_lane.exception is None
    assert set_lane.exit_code == 0
    assert set_lane.output.strip() == "3"
    labels_by_number = {issue["number"]: issue["labels"] for issue in stored["issues"]}
    assert labels_by_number["3"] == case.expected_done_labels


def test_component_native_state_mapping(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    issues = [
        FakeIssue(number="1", body="First issue", labels=()),
        FakeIssue(number="2", body="Second issue", labels=()),
    ]
    # WHEN
    with isolated_filesystem():
        write_project_github_state(issues)
        env = adapter_env(adapter_hooks(hook_command))
        describe = runner.invoke(cli, ["describe"], env=env, obj={})
        adopt_one = runner.invoke(
            cli, ["adopt", "1", "WORKPULL_NO_LANE"], env=env, obj={}
        )
        adopt_two = runner.invoke(
            cli, ["adopt", "2", "WORKPULL_NO_LANE"], env=env, obj={}
        )
        first_claim_file = next_claim_file()
        first_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", first_claim_file], env=env, obj={}
        )
        first_move = runner.invoke(
            cli, ["finish", "1", first_claim_file], env=env, obj={}
        )
        started = json.loads(Path("github_state.json").read_text())
        second_claim_file = next_claim_file()
        second_claim = runner.invoke(
            cli, ["claim-ticket", "In Progress", second_claim_file], env=env, obj={}
        )
        second_move = runner.invoke(
            cli, ["finish", "1", second_claim_file], env=env, obj={}
        )
        done_state = runner.invoke(cli, ["get-state", "1"], env=env, obj={})
        discard_claim_file = next_claim_file()
        discard_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", discard_claim_file], env=env, obj={}
        )
        discard = runner.invoke(
            cli, ["discard", "2", discard_claim_file], env=env, obj={}
        )
        stored = json.loads(Path("github_state.json").read_text())
    # THEN
    assert describe.exception is None
    assert describe.output.strip() == (
        'states = ["Backlog", "In Progress", "Done"]\n'
        "\n"
        "[wip_limits]\n"
        '"Backlog" = inf\n'
        '"In Progress" = 1\n'
        '"Done" = inf'
    )
    assert adopt_one.exception is None
    assert adopt_one.output.strip() == "1"
    assert adopt_two.exception is None
    assert adopt_two.output.strip() == "2"
    assert first_move.exception is None
    assert first_move.output.strip() == "1"
    started_by_number = {issue["number"]: issue for issue in started["issues"]}
    assert started_by_number["1"]["project_status"] == "In Progress"
    assert started_by_number["1"]["state"] == "open"
    assert second_move.exception is None
    assert second_move.output.strip() == "1"
    assert done_state.exception is None
    assert done_state.output.strip() == "Done"
    assert discard.exception is None
    assert discard.output.strip() == "2"
    stored_by_number = {issue["number"]: issue for issue in stored["issues"]}
    assert stored_by_number["1"]["state"] == "closed"
    assert stored_by_number["1"]["state_reason"] == "completed"
    assert stored_by_number["1"]["labels"] == ["workpull:Done"]
    assert stored_by_number["2"]["state"] == "closed"
    assert stored_by_number["2"]["state_reason"] == "not_planned"
    assert stored_by_number["2"]["labels"] == []


def test_component_adopt_closed_issue_enters_done(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    # WHEN
    with isolated_filesystem():
        Path("github_state.json").write_text(
            json.dumps(
                {
                    "config": CONFIG,
                    "issues": [
                        {
                            "number": "1",
                            "body": "First issue",
                            "labels": [],
                            "state": "closed",
                            "state_reason": "not_planned",
                        }
                    ],
                }
            )
        )
        env = adapter_env(adapter_hooks(hook_command))
        adopt = runner.invoke(
            cli,
            ["adopt", "1", "WORKPULL_NO_LANE"],
            env=env,
            obj={"clock": lambda: "2026-12-09T18:00:00.000000Z"},
        )
        done_state = runner.invoke(cli, ["get-state", "1"], env=env, obj={})
        count = runner.invoke(cli, ["count", "Done"], env=env, obj={})
        stored = json.loads(Path("github_state.json").read_text())
    # THEN
    assert adopt.exception is None
    assert adopt.output.strip() == "1"
    assert done_state.exception is None
    assert done_state.output.strip() == "Done"
    assert count.exception is None
    assert count.output.strip() == "count = 0"
    stored_issue = stored["issues"][0]
    assert stored_issue["labels"] == ["workpull:Done"]
    assert stored_issue["state"] == "closed"
    assert stored_issue["state_reason"] == "not_planned"
    assert stored_issue["body"] == (
        "First issue\n"
        "\n"
        "<!-- workpull:record:start -->\n"
        "```toml\n"
        'key = "5"\n'
        "[[history]]\n"
        'state = "Done"\n'
        'substate = "wait"\n'
        'entered = "2026-12-09T18:00:00.000000Z"\n'
        "```\n"
        "<!-- workpull:record:end -->\n"
    )


def test_component_adopt_closed_issue_into_done_with_default_lane_named(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    # WHEN
    with isolated_filesystem():
        Path("github_state.json").write_text(
            json.dumps(
                {
                    "config": CONFIG_LANES,
                    "issues": [
                        {
                            "number": "1",
                            "body": "First issue",
                            "labels": [],
                            "state": "closed",
                            "state_reason": "completed",
                        }
                    ],
                }
            )
        )
        env = adapter_env(adapter_hooks(hook_command))
        adopt = runner.invoke(
            cli,
            ["adopt", "1", "Unsorted"],
            env=env,
            obj={"clock": lambda: "2026-12-09T18:00:00.000000Z"},
        )
        done_state = runner.invoke(cli, ["get-state", "1"], env=env, obj={})
        stored = json.loads(Path("github_state.json").read_text())
    # THEN
    assert adopt.exception is None
    assert adopt.output.strip() == "1"
    assert done_state.exception is None
    assert done_state.output.strip() == "Done"
    assert stored["issues"][0]["labels"] == ["workpull:Done", "workpull-lane:Unsorted"]
    assert stored["issues"][0]["state"] == "closed"
    assert stored["issues"][0]["state_reason"] == "completed"
    assert stored["issues"][0]["body"] == (
        "First issue\n"
        "\n"
        "<!-- workpull:record:start -->\n"
        "```toml\n"
        'key = "5"\n'
        "[[history]]\n"
        'state = "Done"\n'
        'substate = "wait"\n'
        'entered = "2026-12-09T18:00:00.000000Z"\n'
        "```\n"
        "<!-- workpull:record:end -->\n"
    )


CONFIG_EXPEDITE = (
    'states = ["Backlog", "In Progress", "Done"]\n'
    'swimlanes = ["Bug", "Feature", "Expedite", "Unsorted"]\n'
    'default_lane = "Unsorted"\n'
    'expedite_lane = "Expedite"\n'
    "\n"
    "[wip_limits]\n"
    "Backlog = inf\n"
    '"In Progress" = 2\n'
    "Done = inf\n"
    "\n"
    "[lane_limits]\n"
    "Bug = 1\n"
    "Feature = 1\n"
    "Expedite = 1\n"
    "Unsorted = 0\n"
)


def write_expedite_github_state(issues: list[FakeIssue]) -> None:
    Path("github_state.json").write_text(
        json.dumps(
            {
                "config": CONFIG_EXPEDITE,
                "issues": [
                    {
                        "number": issue.number,
                        "body": issue.body,
                        "labels": list(issue.labels),
                    }
                    for issue in issues
                ],
            }
        )
    )


def test_component_expedite_flow(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN
    issues = [
        FakeIssue(number="1", body="First issue", labels=()),
        FakeIssue(number="2", body="Second issue", labels=()),
        FakeIssue(number="3", body="Third issue", labels=()),
        FakeIssue(number="4", body="Fourth issue", labels=()),
    ]
    # WHEN
    with isolated_filesystem():
        write_expedite_github_state(issues)
        env = adapter_env(adapter_hooks(hook_command))
        describe = runner.invoke(cli, ["describe"], env=env, obj={})
        runner.invoke(cli, ["adopt", "1", "Bug"], env=env, obj={})
        runner.invoke(cli, ["adopt", "2", "Feature"], env=env, obj={})
        runner.invoke(cli, ["adopt", "3", "Expedite"], env=env, obj={})
        runner.invoke(cli, ["adopt", "4", "Expedite"], env=env, obj={})
        first_claim_file = next_claim_file()
        first_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", first_claim_file], env=env, obj={}
        )
        first_move = runner.invoke(
            cli, ["finish", "3", first_claim_file], env=env, obj={}
        )
        second_claim_file = next_claim_file()
        second_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", second_claim_file], env=env, obj={}
        )
        second_move = runner.invoke(
            cli, ["finish", "4", second_claim_file], env=env, obj={}
        )
        second_state = runner.invoke(cli, ["get-state", "4"], env=env, obj={})
        locked_claim_file = next_claim_file()
        locked_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", locked_claim_file], env=env, obj={}
        )
        third_claim_file = next_claim_file()
        third_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", third_claim_file], env=env, obj={}
        )
        third_move = runner.invoke(
            cli, ["finish", "1", third_claim_file], env=env, obj={}
        )
        fourth_claim_file = next_claim_file()
        fourth_claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", fourth_claim_file], env=env, obj={}
        )
        fourth_move = runner.invoke(
            cli, ["finish", "2", fourth_claim_file], env=env, obj={}
        )
        full_count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        backlog_count = runner.invoke(cli, ["count", "Backlog"], env=env, obj={})
        locked_pull = runner.invoke(cli, ["pull"], env=env, obj={})
        locked_continue = runner.invoke(
            cli, ["continue", "4", locked_claim_file], env=env, obj={}
        )
        locked_finish = runner.invoke(
            cli, ["finish", "4", locked_claim_file], env=env, obj={}
        )
        locked_state = runner.invoke(cli, ["get-state", "4"], env=env, obj={})
        started_claim_file = next_claim_file()
        started_claim = runner.invoke(
            cli, ["claim-ticket", "In Progress", started_claim_file], env=env, obj={}
        )
        started_move = runner.invoke(
            cli, ["finish", "3", started_claim_file], env=env, obj={}
        )
        pulled_state = runner.invoke(cli, ["get-state", "4"], env=env, obj={})
        pulled_count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        done_state = runner.invoke(cli, ["get-state", "3"], env=env, obj={})
        stored = json.loads(Path("github_state.json").read_text())
    # THEN
    assert describe.exception is None
    assert describe.output.strip() == (
        'states = ["Backlog", "In Progress", "Done"]\n'
        'swimlanes = ["Bug", "Feature", "Expedite", "Unsorted"]\n'
        'default_lane = "Unsorted"\n'
        'expedite_lane = "Expedite"\n'
        "\n"
        "[wip_limits]\n"
        '"Backlog" = inf\n'
        '"In Progress" = 2\n'
        '"Done" = inf\n'
        "\n"
        "[lane_limits]\n"
        '"Bug" = 1\n'
        '"Feature" = 1\n'
        '"Expedite" = 1\n'
        '"Unsorted" = 0'
    )
    # Claim takes the expedite tickets first, in
    # priority order, ahead of the ordinary tickets
    # adopted before them.
    assert first_claim.exception is None
    assert first_claim.output.strip() == "3"
    assert first_move.exception is None
    assert first_move.output.strip() == "3"
    assert second_claim.exception is None
    assert second_claim.output.strip() == "4"
    assert second_move.exception is None
    assert second_move.output.strip() == "4"
    # Ticket 4 finished in Backlog while the expedite
    # lane was full, so it stays done in Backlog.
    assert second_state.exception is None
    assert second_state.output.strip() == "Backlog"
    assert third_claim.exception is None
    assert third_claim.output.strip() == "1"
    assert third_move.exception is None
    assert third_move.output.strip() == "1"
    assert fourth_claim.exception is None
    assert fourth_claim.output.strip() == "2"
    assert fourth_move.exception is None
    assert fourth_move.output.strip() == "2"
    # In Progress holds three tickets at a limit of 2:
    # the expedite ticket does not count.
    assert full_count.exception is None
    assert full_count.output.strip() == (
        "count = 2\n"
        'lanes = {"Bug" = 1, "Feature" = 1, "Expedite" = 1, "Unsorted" = 0}'
    )
    assert backlog_count.exception is None
    assert backlog_count.output.strip() == (
        "count = 0\n"
        'lanes = {"Bug" = 0, "Feature" = 0, "Expedite" = 1, "Unsorted" = 0}'
    )
    # The claim on the done expedite ticket locks it:
    # the sweep moves nothing while it is claimed.
    assert locked_claim.exception is None
    assert locked_claim.output.strip() == "4"
    assert locked_pull.exception is None
    assert locked_pull.output.strip() == ""
    assert locked_continue.exception is None
    assert locked_continue.output.strip() == "4"
    assert locked_finish.exception is None
    assert locked_finish.output.strip() == "4"
    assert locked_state.exception is None
    assert locked_state.output.strip() == "Backlog"
    # Claim in In Progress takes the expedite ticket;
    # finishing it pulls it into Done and the cascade
    # pulls ticket 4 into the freed expedite slot.
    assert started_claim.exception is None
    assert started_claim.output.strip() == "3"
    assert started_move.exception is None
    assert started_move.output.strip() == "3"
    assert pulled_state.exception is None
    assert pulled_state.output.strip() == "In Progress"
    assert pulled_count.exception is None
    assert pulled_count.output.strip() == (
        "count = 2\n"
        'lanes = {"Bug" = 1, "Feature" = 1, "Expedite" = 1, "Unsorted" = 0}'
    )
    assert done_state.exception is None
    assert done_state.output.strip() == "Done"
    stored_by_number = {issue["number"]: issue for issue in stored["issues"]}
    assert stored_by_number["3"]["state"] == "closed"
    assert stored_by_number["3"]["state_reason"] == "completed"
    assert stored_by_number["4"]["labels"] == [
        "workpull:In Progress",
        "workpull-lane:Expedite",
    ]


CONFIG_CAPACITIES = (
    'states = ["Backlog", "In Progress", "Done"]\n'
    'swimlanes = ["Bug", "Feature", "Unsorted"]\n'
    'default_lane = "Unsorted"\n'
    "\n"
    "[wip_limits]\n"
    "Backlog = inf\n"
    '"In Progress" = 2\n'
    "Done = inf\n"
    "\n"
    '[lane_capacities."In Progress"]\n'
    "Bug = 1\n"
    "Feature = 1\n"
    "Unsorted = 0\n"
    "\n"
    "[slack]\n"
    '"In Progress" = 1\n'
    "\n"
    '[lane_slack."In Progress"]\n'
    'Bug = { mode = "column" }\n'
    'Feature = { mode = "column" }\n'
    'Unsorted = { mode = "column" }\n'
)


def _claim_lane_finish(
    runner: CliRunner, env: dict[str, str], number: str, lane: str
) -> None:
    claim_file = next_claim_file()
    claim = runner.invoke(cli, ["claim-ticket", "Backlog", claim_file], env=env, obj={})
    assert claim.exception is None
    assert claim.output.strip() == number
    laned = runner.invoke(cli, ["set-lane", number, lane, claim_file], env=env, obj={})
    assert laned.exception is None
    assert laned.output.strip() == number
    finished = runner.invoke(cli, ["finish", number, claim_file], env=env, obj={})
    assert finished.exception is None
    assert finished.output.strip() == number


def _claim_continue(runner: CliRunner, env: dict[str, str], number: str) -> str:
    # A done ticket that could not pull stays claimable at
    # the top of Backlog; claim and continue it so the next
    # claim reaches the ticket behind it. Returns its
    # claim file.
    claim_file = next_claim_file()
    claim = runner.invoke(cli, ["claim-ticket", "Backlog", claim_file], env=env, obj={})
    assert claim.exception is None
    assert claim.output.strip() == number
    continued = runner.invoke(cli, ["continue", number, claim_file], env=env, obj={})
    assert continued.exception is None
    assert continued.output.strip() == number
    return claim_file


def _finish(
    runner: CliRunner, env: dict[str, str], number: str, claim_file: str
) -> None:
    finished = runner.invoke(cli, ["finish", number, claim_file], env=env, obj={})
    assert finished.exception is None
    assert finished.output.strip() == number


def test_component_lane_capacities_flow(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN five issues; In Progress holds one Bug seat, one
    # Feature seat, and one column slack seat
    issues = [
        FakeIssue(number=str(number), body=f"Issue {number}", labels=())
        for number in range(1, 6)
    ]
    # WHEN
    with isolated_filesystem():
        write_config_github_state(issues, CONFIG_CAPACITIES)
        env = adapter_env(adapter_hooks(hook_command))
        describe = runner.invoke(cli, ["describe"], env=env, obj={})
        for number in ("1", "2", "3", "4", "5"):
            runner.invoke(cli, ["adopt", number, "Unsorted"], env=env, obj={})
        # Issue 1 takes Feature's dedicated seat.
        _claim_lane_finish(runner, env, "1", "Feature")
        # Issue 2 is past Feature's slice and borrows
        # column slack.
        _claim_lane_finish(runner, env, "2", "Feature")
        # Issue 3 takes Bug's dedicated seat: the tall Feature
        # lane does not starve it.
        _claim_lane_finish(runner, env, "3", "Bug")
        # Issue 4 finds Feature at its slice and the
        # column slack borrowed.
        _claim_lane_finish(runner, env, "4", "Feature")
        fourth_claim_file = _claim_continue(runner, env, "4")
        # Issue 5 finds Bug at its slice and slack borrowed.
        _claim_lane_finish(runner, env, "5", "Bug")
        _finish(runner, env, "4", fourth_claim_file)
        count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        stored = json.loads(Path("github_state.json").read_text())
    # THEN
    assert describe.exception is None
    assert describe.output.strip() == (
        'states = ["Backlog", "In Progress", "Done"]\n'
        'swimlanes = ["Bug", "Feature", "Unsorted"]\n'
        'default_lane = "Unsorted"\n'
        "\n"
        "[wip_limits]\n"
        '"Backlog" = inf\n'
        '"In Progress" = 2\n'
        '"Done" = inf\n'
        "\n"
        '[lane_capacities."In Progress"]\n'
        '"Bug" = 1\n'
        '"Feature" = 1\n'
        '"Unsorted" = 0\n'
        "\n"
        "[slack]\n"
        '"In Progress" = 1\n'
        "\n"
        '[lane_slack."In Progress"."Bug"]\n'
        'mode = "column"\n'
        "\n"
        '[lane_slack."In Progress"."Feature"]\n'
        'mode = "column"\n'
        "\n"
        '[lane_slack."In Progress"."Unsorted"]\n'
        'mode = "column"'
    )
    # Feature shows 2 over its slice of 1: one borrowed seat.
    assert count.exception is None
    assert count.output.strip() == (
        "count = 3\n"
        'lanes = {"Bug" = 1, "Feature" = 2, "Unsorted" = 0}\n'
        "slack_borrowed = 1\n"
        "lane_slack_borrowed = 0"
    )
    labels_by_number = {issue["number"]: issue["labels"] for issue in stored["issues"]}
    assert labels_by_number["1"] == ["workpull:In Progress", "workpull-lane:Feature"]
    assert labels_by_number["2"] == ["workpull:In Progress", "workpull-lane:Feature"]
    assert labels_by_number["3"] == ["workpull:In Progress", "workpull-lane:Bug"]
    assert labels_by_number["4"] == ["workpull:Backlog", "workpull-lane:Feature"]
    assert labels_by_number["5"] == ["workpull:Backlog", "workpull-lane:Bug"]


CONFIG_CAPACITIES_NO_SLACK = CONFIG_CAPACITIES.replace(
    '[slack]\n"In Progress" = 1\n', '[slack]\n"In Progress" = 0\n'
)


def test_component_dedicated_seat_is_never_borrowed(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN a board whose column slack is zero and every
    # lane in column mode: no borrowing
    issues = [
        FakeIssue(number=str(number), body=f"Issue {number}", labels=())
        for number in range(1, 4)
    ]
    # WHEN
    with isolated_filesystem():
        write_config_github_state(issues, CONFIG_CAPACITIES_NO_SLACK)
        env = adapter_env(adapter_hooks(hook_command))
        for number in ("1", "2", "3"):
            runner.invoke(cli, ["adopt", number, "Unsorted"], env=env, obj={})
        # Issue 1 takes Feature's dedicated seat.
        _claim_lane_finish(runner, env, "1", "Feature")
        # Issue 2 cannot take Bug's empty dedicated seat.
        _claim_lane_finish(runner, env, "2", "Feature")
        second_claim_file = _claim_continue(runner, env, "2")
        # Issue 3 takes Bug's dedicated seat.
        _claim_lane_finish(runner, env, "3", "Bug")
        _finish(runner, env, "2", second_claim_file)
        count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        stored = json.loads(Path("github_state.json").read_text())
    # THEN
    assert count.exception is None
    assert count.output.strip() == (
        "count = 2\n"
        'lanes = {"Bug" = 1, "Feature" = 1, "Unsorted" = 0}\n'
        "slack_borrowed = 0\n"
        "lane_slack_borrowed = 0"
    )
    labels_by_number = {issue["number"]: issue["labels"] for issue in stored["issues"]}
    assert labels_by_number["2"] == ["workpull:Backlog", "workpull-lane:Feature"]
    assert labels_by_number["3"] == ["workpull:In Progress", "workpull-lane:Bug"]


CONFIG_TWO_WORKING = (
    'states = ["Backlog", "In Progress", "Review", "Done"]\n'
    'swimlanes = ["Bug", "Feature", "Unsorted"]\n'
    'default_lane = "Unsorted"\n'
    "\n"
    "[wip_limits]\n"
    "Backlog = inf\n"
    '"In Progress" = 2\n'
    "Review = 2\n"
    "Done = inf\n"
    "\n"
    "[lane_limits]\n"
    "Bug = 2\n"
    "Feature = 2\n"
    "Unsorted = 0\n"
)


def test_component_board_without_capacities_keeps_lane_totals(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN a board without slices: lane totals and the
    # shared column limit, exactly as before design 027
    issues = [
        FakeIssue(number=str(number), body=f"Issue {number}", labels=())
        for number in range(1, 4)
    ]
    # WHEN
    with isolated_filesystem():
        write_config_github_state(issues, CONFIG_TWO_WORKING)
        env = adapter_env(adapter_hooks(hook_command))
        for number in ("1", "2", "3"):
            runner.invoke(cli, ["adopt", number, "Unsorted"], env=env, obj={})
        # Two Feature tickets fill In Progress's shared limit.
        _claim_lane_finish(runner, env, "1", "Feature")
        _claim_lane_finish(runner, env, "2", "Feature")
        # The Bug ticket waits: the column is full, though
        # Bug's lane total is empty. This is the starvation
        # slices exist to fix, unchanged without them.
        _claim_lane_finish(runner, env, "3", "Bug")
        count = runner.invoke(cli, ["count", "In Progress"], env=env, obj={})
        stored = json.loads(Path("github_state.json").read_text())
    # THEN
    assert count.exception is None
    assert count.output.strip() == (
        "count = 2\n" 'lanes = {"Bug" = 0, "Feature" = 2, "Unsorted" = 0}'
    )
    labels_by_number = {issue["number"]: issue["labels"] for issue in stored["issues"]}
    assert labels_by_number["3"] == ["workpull:Backlog", "workpull-lane:Bug"]


def test_component_times_end_to_end(
    runner: CliRunner,
    isolated_filesystem: IsolatedFilesystem,
    hook_command: HookCommand,
) -> None:
    # GIVEN one ticket and a clock that advances a
    # minute per mutating hook call
    stamps = iter(
        [
            "2026-12-09T18:00:00.000000Z",
            "2026-12-09T18:01:00.000000Z",
            "2026-12-09T18:02:00.000000Z",
            "2026-12-09T18:03:00.000000Z",
        ]
    )
    obj = {"clock": lambda: next(stamps)}
    with isolated_filesystem():
        write_github_state([FakeIssue(number="1", body="First issue", labels=())])
        env = adapter_env(adapter_hooks(hook_command))
        # WHEN the ticket is adopted, claimed, and
        # finished, which pulls it into In Progress
        adopt = runner.invoke(cli, ["adopt", "1", "WORKPULL_NO_LANE"], env=env, obj=obj)
        claim_file = next_claim_file()
        claim = runner.invoke(
            cli, ["claim-ticket", "Backlog", claim_file], env=env, obj=obj
        )
        finish = runner.invoke(cli, ["finish", "1", claim_file], env=env, obj=obj)
        times = runner.invoke(cli, ["times", "1"], env=env, obj={})
    # THEN queue, touch, and finished-but-not-pulled
    # time are each readable per interval
    assert adopt.exception is None
    assert claim.exception is None
    assert finish.exception is None
    assert times.exception is None
    assert times.exit_code == 0
    assert times.output == (
        "[[intervals]]\n"
        'state = "Backlog"\n'
        'substate = "wait"\n'
        'entered = "2026-12-09T18:00:00.000000Z"\n'
        'exited = "2026-12-09T18:01:00.000000Z"\n'
        "[[intervals]]\n"
        'state = "Backlog"\n'
        'substate = "in_work"\n'
        'entered = "2026-12-09T18:01:00.000000Z"\n'
        'exited = "2026-12-09T18:02:00.000000Z"\n'
        "[[intervals]]\n"
        'state = "Backlog"\n'
        'substate = "done"\n'
        'entered = "2026-12-09T18:02:00.000000Z"\n'
        'exited = "2026-12-09T18:03:00.000000Z"\n'
        "[[intervals]]\n"
        'state = "In Progress"\n'
        'substate = "wait"\n'
        'entered = "2026-12-09T18:03:00.000000Z"\n'
    )
