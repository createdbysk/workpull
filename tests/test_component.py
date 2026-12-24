"""Component tests for workpull, against a mock backend that holds state."""

import itertools

import pytest
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

from click.testing import CliRunner
from collections.abc import Callable

from workpull.cli import cli

from conftest import IsolatedFilesystem, FOUR_STATE_VIEW

HookCommand = Callable[[str], str]


_claim_file_counter = itertools.count(1)


def next_claim_file() -> str:
    return f"claim-{next(_claim_file_counter)}.toml"


class MockBackendTicket(NamedTuple):
    ticket_id: str
    state: str
    priority: str
    token: str | None
    finished: bool


class MockBackendState(NamedTuple):
    tickets: tuple[MockBackendTicket, ...]
    unadopted: tuple[str, ...]


class MockBackendHooks(NamedTuple):
    describe: str
    count: str
    get_state: str
    claim_ticket: str
    finish: str
    continue_ticket: str
    stop: str
    system_move: str
    list_done: str
    discard: str
    adopt: str
    prioritize: str


class MockRouting(NamedTuple):
    default_route: tuple[str, ...]
    per_ticket: dict[str, tuple[str, ...]]


class ComponentFinishCase(NamedTuple):
    case_name: str
    initial_state: MockBackendState
    expected_ticket_state_output: str
    expected_count_output: str
    expected_final_state: MockBackendState


class ComponentFinishPullCase(NamedTuple):
    case_name: str
    initial_state: MockBackendState
    list_done_hook_set: bool
    expected_ticket_2_state_output: str
    expected_ticket_3_state_output: str
    expected_opened_count_output: str
    expected_done_count_output: str
    expected_final_state: MockBackendState


DESCRIBE_VIEW = FOUR_STATE_VIEW

# Routing is backend-private: describe carries no
# routing. The default mock routing skips In Work;
# the chained routing walks every state in order.
SKIP_IN_WORK_ROUTING = MockRouting(
    default_route=("Backlog", "In Progress", "Done"),
    per_ticket={},
)

CHAINED_ROUTING = MockRouting(
    default_route=("Backlog", "In Progress", "In Work", "Done"),
    per_ticket={},
)

_MOCK_BACKEND_SCRIPT = r"""import json
import os
import sys
import tomllib
from pathlib import Path

STATE_PATH = Path("mock_backend_state.json")
DESCRIBE_VIEW = __DESCRIBE_VIEW__
ROUTES = __ROUTES__
DEFAULT_ROUTE = __DEFAULT_ROUTE__


def load_state():
    return json.loads(STATE_PATH.read_text())


def save_state(state):
    STATE_PATH.write_text(json.dumps(state))


def find_ticket(state, ticket_id):
    for ticket in state["tickets"]:
        if ticket["ticket"] == ticket_id:
            return ticket
    return None


def priority_key(number):
    digits = str(number)
    return chr(ord("a") + len(digits) - 1) + digits


def check_env(expected):
    if {key for key in os.environ if key.startswith("WORKPULL_")} != expected:
        sys.exit(1)


def route_of(ticket):
    return ROUTES.get(ticket["ticket"], DEFAULT_ROUTE)


def next_state(ticket):
    route = route_of(ticket)
    if ticket["state"] not in route:
        return None
    index = route.index(ticket["state"])
    if index + 1 >= len(route):
        return None
    return route[index + 1]


def main():
    hook = sys.argv[1]
    state = load_state()
    if hook == "describe":
        check_env(set())
        sys.stdout.write(DESCRIBE_VIEW)
    elif hook == "count":
        check_env({"WORKPULL_STATE"})
        state_name = os.environ["WORKPULL_STATE"]
        count = sum(
            1
            for ticket in state["tickets"]
            if ticket["state"] == state_name
        )
        sys.stdout.write(f"count = {count}\n")
    elif hook == "get-state":
        check_env({"WORKPULL_TICKET"})
        ticket = find_ticket(state, os.environ["WORKPULL_TICKET"])
        if ticket is None:
            sys.exit(1)
        sys.stdout.write(ticket["state"] + "\n")
    elif hook == "claim-ticket":
        check_env({"WORKPULL_STATE", "WORKPULL_TIMESTAMP"})
        state_name = os.environ["WORKPULL_STATE"]
        candidates = [
            ticket
            for ticket in state["tickets"]
            if ticket["state"] == state_name
            and ticket["token"] is None
        ]
        candidates.sort(key=lambda ticket: ticket["priority"])
        if not candidates:
            sys.exit(1)
        ticket = candidates[0]
        ticket["token"] = "token-" + ticket["ticket"]
        save_state(state)
        ticket_id = ticket["ticket"]
        sys.stdout.write('ticket = "' + ticket_id + '"\ntoken = "token-' + ticket_id + '"\n')
    elif hook == "finish":
        check_env({"WORKPULL_TICKET", "WORKPULL_TOKEN", "WORKPULL_TIMESTAMP"})
        ticket = find_ticket(state, os.environ["WORKPULL_TICKET"])
        if (
            ticket is None
            or ticket["token"] != os.environ["WORKPULL_TOKEN"]
            or ticket["finished"]
        ):
            sys.exit(1)
        ticket["finished"] = True
        ticket["token"] = None
        save_state(state)
        sys.stdout.write(ticket["ticket"] + "\n")
    elif hook == "continue":
        check_env({"WORKPULL_TICKET", "WORKPULL_TOKEN", "WORKPULL_TIMESTAMP"})
        ticket = find_ticket(state, os.environ["WORKPULL_TICKET"])
        if (
            ticket is None
            or ticket["token"] != os.environ["WORKPULL_TOKEN"]
            or not ticket["finished"]
        ):
            sys.exit(1)
        ticket["finished"] = False
        save_state(state)
        sys.stdout.write(ticket["ticket"] + "\n")
    elif hook == "stop":
        check_env({"WORKPULL_TICKET", "WORKPULL_TOKEN", "WORKPULL_TIMESTAMP"})
        ticket = find_ticket(state, os.environ["WORKPULL_TICKET"])
        if (
            ticket is None
            or ticket["token"] != os.environ["WORKPULL_TOKEN"]
            or ticket["finished"]
        ):
            sys.exit(1)
        ticket["token"] = None
        save_state(state)
        sys.stdout.write(ticket["ticket"] + "\n")
    elif hook == "list-done":
        check_env({"WORKPULL_STATE"})
        state_name = os.environ["WORKPULL_STATE"]
        done = [
            ticket
            for ticket in state["tickets"]
            if next_state(ticket) == state_name
            and ticket["finished"]
            and ticket["token"] is None
        ]
        done.sort(key=lambda ticket: ticket["priority"])
        names = ", ".join('"' + ticket["ticket"] + '"' for ticket in done)
        sys.stdout.write("tickets = [" + names + "]\n")
    elif hook == "system-move":
        check_env({"WORKPULL_TICKET", "WORKPULL_TO_STATE", "WORKPULL_TIMESTAMP"})
        ticket = find_ticket(state, os.environ["WORKPULL_TICKET"])
        to_state = os.environ["WORKPULL_TO_STATE"]
        if (
            ticket is None
            or not ticket["finished"]
            or ticket["token"] is not None
            or next_state(ticket) != to_state
        ):
            sys.exit(1)
        ticket["state"] = to_state
        ticket["finished"] = False
        save_state(state)
        sys.stdout.write(ticket["ticket"] + "\n")
    elif hook == "discard":
        check_env({"WORKPULL_TICKET", "WORKPULL_TOKEN", "WORKPULL_TIMESTAMP"})
        ticket = find_ticket(state, os.environ["WORKPULL_TICKET"])
        if ticket is None or ticket["token"] != os.environ["WORKPULL_TOKEN"]:
            sys.exit(1)
        state["tickets"].remove(ticket)
        save_state(state)
        sys.stdout.write(ticket["ticket"] + "\n")
    elif hook == "adopt":
        check_env({"WORKPULL_TICKET", "WORKPULL_LANE", "WORKPULL_TIMESTAMP"})
        ticket_id = os.environ["WORKPULL_TICKET"]
        if ticket_id not in state["unadopted"]:
            sys.exit(1)
        state["unadopted"].remove(ticket_id)
        first_state = tomllib.loads(DESCRIBE_VIEW)["states"][0]
        priority = priority_key(state["next_adopt_key"])
        state["next_adopt_key"] += 1
        state["tickets"].append(
            {
                "ticket": ticket_id,
                "state": first_state,
                "priority": priority,
                "token": None,
                "finished": False,
            }
        )
        save_state(state)
        sys.stdout.write(ticket_id + "\n")
    elif hook == "prioritize":
        check_env({"WORKPULL_TICKET", "WORKPULL_AFTER"})
        ticket = find_ticket(state, os.environ["WORKPULL_TICKET"])
        if ticket is None:
            sys.exit(1)
        after = os.environ["WORKPULL_AFTER"]
        ordered = sorted(
            (item for item in state["tickets"] if item is not ticket),
            key=lambda item: item["priority"],
        )
        if after == "WORKPULL_TOP":
            ordered.insert(0, ticket)
        elif after == "WORKPULL_BOTTOM":
            if ordered and ticket["priority"] <= ordered[-1]["priority"]:
                ticket["priority"] = priority_key(state["next_adopt_key"])
                state["next_adopt_key"] += 1
            save_state(state)
            sys.stdout.write(ticket["ticket"] + "\n")
            return
        else:
            anchor = find_ticket(state, after)
            if anchor is None or anchor is ticket:
                sys.exit(1)
            position = next(
                index for index, item in enumerate(ordered) if item is anchor
            )
            ordered.insert(position + 1, ticket)
        for index, item in enumerate(ordered):
            item["priority"] = priority_key(index)
        save_state(state)
        sys.stdout.write(ticket["ticket"] + "\n")
    else:
        sys.exit(1)


main()
"""


def write_mock_backend_with_describe(
    hook_command: HookCommand,
    initial_state: MockBackendState,
    describe_view: str,
    routing: MockRouting,
) -> MockBackendHooks:
    """Write the mock backend script and its initial state file.

    The script and state live in the isolated filesystem, so
    the mock backend is test support, not a real backend.
    The describe view and the routing are passed explicitly:
    routing is backend-private, so the walk tests choose
    the chained routing and the other tests the default
    routing that skips In Work.
    """
    Path("mock_backend.py").write_text(
        _MOCK_BACKEND_SCRIPT.replace("__DESCRIBE_VIEW__", repr(describe_view))
        .replace(
            "__ROUTES__",
            repr(
                {
                    ticket_id: list(route)
                    for ticket_id, route in routing.per_ticket.items()
                }
            ),
        )
        .replace("__DEFAULT_ROUTE__", repr(list(routing.default_route)))
    )
    Path("mock_backend_state.json").write_text(
        json.dumps(
            {
                "tickets": [
                    {
                        "ticket": ticket.ticket_id,
                        "state": ticket.state,
                        "priority": ticket.priority,
                        "token": ticket.token,
                        "finished": ticket.finished,
                    }
                    for ticket in initial_state.tickets
                ],
                "unadopted": list(initial_state.unadopted),
                "next_adopt_key": _initial_next_adopt_key(initial_state),
            }
        )
    )
    return MockBackendHooks(
        describe=hook_command("mock_backend.py describe"),
        count=hook_command("mock_backend.py count"),
        get_state=hook_command("mock_backend.py get-state"),
        claim_ticket=hook_command("mock_backend.py claim-ticket"),
        finish=hook_command("mock_backend.py finish"),
        continue_ticket=hook_command("mock_backend.py continue"),
        stop=hook_command("mock_backend.py stop"),
        system_move=hook_command("mock_backend.py system-move"),
        list_done=hook_command("mock_backend.py list-done"),
        discard=hook_command("mock_backend.py discard"),
        adopt=hook_command("mock_backend.py adopt"),
        prioritize=hook_command("mock_backend.py prioritize"),
    )


def _initial_next_adopt_key(initial_state: MockBackendState) -> int:
    """The adopt key counter starts after every key already issued.

    The counter lives in the state file, not in the named
    state, because it is backend bookkeeping: an adopted
    ticket's key must come after every key ever issued,
    even a key whose ticket was later discarded.
    """
    suffixes = [
        int(ticket.priority[1:])
        for ticket in initial_state.tickets
        if ticket.priority[1:].isdigit()
    ]
    return max(suffixes, default=-1) + 1


def write_mock_backend(
    hook_command: HookCommand, initial_state: MockBackendState
) -> MockBackendHooks:
    """Write the mock backend script with the default describe view."""
    return write_mock_backend_with_describe(
        hook_command, initial_state, DESCRIBE_VIEW, SKIP_IN_WORK_ROUTING
    )


def read_mock_backend_state() -> MockBackendState:
    """Read the mock backend state file back into named types."""
    raw = json.loads(Path("mock_backend_state.json").read_text())
    return MockBackendState(
        tickets=tuple(
            MockBackendTicket(
                ticket_id=ticket["ticket"],
                state=ticket["state"],
                priority=ticket["priority"],
                token=ticket["token"],
                finished=ticket["finished"],
            )
            for ticket in raw["tickets"]
        ),
        unadopted=tuple(raw["unadopted"]),
    )


class MockBackendEnvCase(NamedTuple):
    case_name: str
    hook: str
    env: dict[str, str]
    initial_state: MockBackendState


class MockBackendErrorCase(NamedTuple):
    case_name: str
    hook: str
    env: dict[str, str]
    initial_state: MockBackendState


def _claimed_ticket_1_state() -> MockBackendState:
    return MockBackendState(
        tickets=(
            MockBackendTicket(
                ticket_id="ticket-1",
                state="Backlog",
                priority="a0",
                token="token-ticket-1",
                finished=False,
            ),
        ),
        unadopted=(),
    )


def _done_ticket_1_state() -> MockBackendState:
    return MockBackendState(
        tickets=(
            MockBackendTicket(
                ticket_id="ticket-1",
                state="Backlog",
                priority="a0",
                token="token-ticket-1",
                finished=True,
            ),
        ),
        unadopted=(),
    )


def _empty_state() -> MockBackendState:
    return MockBackendState(tickets=(), unadopted=())


def _unclaimed_ticket_1_state() -> MockBackendState:
    return MockBackendState(
        tickets=(
            MockBackendTicket(
                ticket_id="ticket-1",
                state="Backlog",
                priority="a0",
                token=None,
                finished=False,
            ),
        ),
        unadopted=(),
    )


def _done_unclaimed_ticket_1_state() -> MockBackendState:
    return MockBackendState(
        tickets=(
            MockBackendTicket(
                ticket_id="ticket-1",
                state="Backlog",
                priority="a0",
                token=None,
                finished=True,
            ),
        ),
        unadopted=(),
    )


def _unadopted_ticket_9_state() -> MockBackendState:
    return MockBackendState(tickets=(), unadopted=("ticket-9",))


def _two_backlog_tickets_state() -> MockBackendState:
    return MockBackendState(
        tickets=(
            MockBackendTicket(
                ticket_id="ticket-1",
                state="Backlog",
                priority="a0",
                token=None,
                finished=False,
            ),
            MockBackendTicket(
                ticket_id="ticket-2",
                state="Backlog",
                priority="a1",
                token=None,
                finished=False,
            ),
        ),
        unadopted=(),
    )


@pytest.mark.parametrize(
    "case",
    [
        MockBackendEnvCase(
            case_name="describe",
            hook="describe",
            env={},
            initial_state=_empty_state(),
        ),
        MockBackendEnvCase(
            case_name="count",
            hook="count",
            env={"WORKPULL_STATE": "Backlog"},
            initial_state=_empty_state(),
        ),
        MockBackendEnvCase(
            case_name="get_state",
            hook="get-state",
            env={"WORKPULL_TICKET": "ticket-1"},
            initial_state=_unclaimed_ticket_1_state(),
        ),
        MockBackendEnvCase(
            case_name="claim_ticket",
            hook="claim-ticket",
            env={
                "WORKPULL_STATE": "Backlog",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_unclaimed_ticket_1_state(),
        ),
        MockBackendEnvCase(
            case_name="finish",
            hook="finish",
            env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-ticket-1",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendEnvCase(
            case_name="continue",
            hook="continue",
            env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-ticket-1",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_done_ticket_1_state(),
        ),
        MockBackendEnvCase(
            case_name="stop",
            hook="stop",
            env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-ticket-1",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendEnvCase(
            case_name="system_move",
            hook="system-move",
            env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TO_STATE": "In Progress",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_done_unclaimed_ticket_1_state(),
        ),
        MockBackendEnvCase(
            case_name="list_done",
            hook="list-done",
            env={"WORKPULL_STATE": "Backlog"},
            initial_state=_done_unclaimed_ticket_1_state(),
        ),
        MockBackendEnvCase(
            case_name="discard",
            hook="discard",
            env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-ticket-1",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendEnvCase(
            case_name="adopt",
            hook="adopt",
            env={
                "WORKPULL_TICKET": "ticket-9",
                "WORKPULL_LANE": "WORKPULL_NO_LANE",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_unadopted_ticket_9_state(),
        ),
        MockBackendEnvCase(
            case_name="prioritize",
            hook="prioritize",
            env={"WORKPULL_TICKET": "ticket-1", "WORKPULL_AFTER": "WORKPULL_TOP"},
            initial_state=_two_backlog_tickets_state(),
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_mock_backend_rejects_extra_workpull_env(
    hook_command: HookCommand,
    isolated_filesystem: IsolatedFilesystem,
    case: MockBackendEnvCase,
) -> None:
    # GIVEN the mock backend holding the case's initial state
    with isolated_filesystem():
        write_mock_backend(hook_command, case.initial_state)
        script = "mock_backend.py"

        # WHEN the mock backend is called with its documented
        # env and no extra WORKPULL_ variables
        allowed_env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("WORKPULL_")
        }
        allowed_result = subprocess.run(
            [sys.executable, script, case.hook],
            env={**allowed_env, **case.env},
            capture_output=True,
            text=True,
            check=False,
        )

        # THEN the mock backend accepts its documented env
        assert allowed_result.returncode == 0

        # WHEN the same call carries one extra WORKPULL_ variable
        rejected_result = subprocess.run(
            [sys.executable, script, case.hook],
            env={**allowed_env, **case.env, "WORKPULL_EXTRA": "x"},
            capture_output=True,
            text=True,
            check=False,
        )

        # THEN the mock backend rejects it with exit code 1
        assert rejected_result.returncode == 1
        assert rejected_result.stdout == ""


@pytest.mark.parametrize(
    "case",
    [
        MockBackendErrorCase(
            case_name="finish_rejects_unknown_ticket",
            hook="finish",
            env={
                "WORKPULL_TICKET": "ticket-9",
                "WORKPULL_TOKEN": "token-ticket-9",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="finish_rejects_wrong_token",
            hook="finish",
            env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-ticket-2",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="finish_rejects_done_ticket",
            hook="finish",
            env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-ticket-1",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_done_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="continue_rejects_unknown_ticket",
            hook="continue",
            env={
                "WORKPULL_TICKET": "ticket-9",
                "WORKPULL_TOKEN": "token-ticket-9",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="continue_rejects_wrong_token",
            hook="continue",
            env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-ticket-2",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="continue_rejects_in_work_ticket",
            hook="continue",
            env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-ticket-1",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="stop_rejects_unknown_ticket",
            hook="stop",
            env={
                "WORKPULL_TICKET": "ticket-9",
                "WORKPULL_TOKEN": "token-ticket-9",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="stop_rejects_wrong_token",
            hook="stop",
            env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-ticket-2",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="stop_rejects_done_ticket",
            hook="stop",
            env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-ticket-1",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_done_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="system_move_rejects_unknown_ticket",
            hook="system-move",
            env={
                "WORKPULL_TICKET": "ticket-9",
                "WORKPULL_TO_STATE": "Done",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_done_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="system_move_rejects_in_work_ticket",
            hook="system-move",
            env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TO_STATE": "Done",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="system_move_rejects_claimed_done_ticket",
            hook="system-move",
            env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TO_STATE": "In Progress",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_done_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="system_move_rejects_wrong_to_state",
            hook="system-move",
            env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TO_STATE": "Done",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_done_unclaimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="get_state_rejects_unknown_ticket",
            hook="get-state",
            env={"WORKPULL_TICKET": "ticket-9"},
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="claim_ticket_rejects_empty_state",
            hook="claim-ticket",
            env={"WORKPULL_STATE": "Done"},
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="discard_rejects_unknown_ticket",
            hook="discard",
            env={
                "WORKPULL_TICKET": "ticket-9",
                "WORKPULL_TOKEN": "token-ticket-9",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="discard_rejects_wrong_token",
            hook="discard",
            env={
                "WORKPULL_TICKET": "ticket-1",
                "WORKPULL_TOKEN": "token-ticket-2",
                "WORKPULL_TIMESTAMP": "2026-12-09T19:00:00.000000Z",
            },
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="adopt_rejects_ticket_not_in_unadopted",
            hook="adopt",
            env={"WORKPULL_TICKET": "ticket-9"},
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="prioritize_rejects_unknown_ticket",
            hook="prioritize",
            env={"WORKPULL_TICKET": "ticket-9", "WORKPULL_AFTER": "WORKPULL_TOP"},
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="prioritize_rejects_unknown_after",
            hook="prioritize",
            env={"WORKPULL_TICKET": "ticket-1", "WORKPULL_AFTER": "ticket-9"},
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="prioritize_rejects_after_self",
            hook="prioritize",
            env={"WORKPULL_TICKET": "ticket-1", "WORKPULL_AFTER": "ticket-1"},
            initial_state=_claimed_ticket_1_state(),
        ),
        MockBackendErrorCase(
            case_name="unknown_hook",
            hook="bogus",
            env={},
            initial_state=_claimed_ticket_1_state(),
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_mock_backend_error_branches_exit_1(
    hook_command: HookCommand,
    isolated_filesystem: IsolatedFilesystem,
    case: MockBackendErrorCase,
) -> None:
    # GIVEN the mock backend holding the initial state
    with isolated_filesystem():
        write_mock_backend(hook_command, case.initial_state)
        script = "mock_backend.py"

        # WHEN the mock backend hook is called with invalid input
        allowed_env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("WORKPULL_")
        }
        result = subprocess.run(
            [sys.executable, script, case.hook],
            env={**allowed_env, **case.env},
            capture_output=True,
            text=True,
            check=False,
        )

        # THEN the mock backend exits 1
        assert result.returncode == 1

        # AND its state file is unchanged
        assert read_mock_backend_state() == case.initial_state


@pytest.mark.parametrize(
    "case",
    [
        ComponentFinishCase(
            case_name="capacity_available",
            initial_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Progress",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
            expected_ticket_state_output="In Progress",
            expected_count_output="count = 3",
            expected_final_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Progress",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        ),
        ComponentFinishCase(
            case_name="no_capacity_at_limit",
            initial_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Progress",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-4",
                        state="In Progress",
                        priority="a2",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
            expected_ticket_state_output="Backlog",
            expected_count_output="count = 3",
            expected_final_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Progress",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-4",
                        state="In Progress",
                        priority="a2",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_component_finish_capacity(
    hook_command: HookCommand,
    isolated_filesystem: IsolatedFilesystem,
    case: ComponentFinishCase,
) -> None:
    # GIVEN the mock backend holding the initial tickets
    with isolated_filesystem():
        hooks = write_mock_backend(hook_command, case.initial_state)

        # WHEN the worker claims the top ticket from Backlog
        claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claim prints ticket-1, token in the claim file
        assert claim_result.exception is None
        assert claim_result.output == "ticket-1\n"

        # WHEN the worker finishes ticket-1
        finish_result = CliRunner().invoke(
            cli,
            ["finish", "ticket-1", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "DESCRIBE_HOOK": hooks.describe,
                "COUNT_HOOK": hooks.count,
                "GET_STATE_HOOK": hooks.get_state,
                "FINISH_HOOK": hooks.finish,
                "SYSTEM_MOVE_HOOK": hooks.system_move,
                "LIST_DONE_HOOK": hooks.list_done,
            },
        )

        # THEN the finish succeeds and prints ticket-1
        assert finish_result.exception is None
        assert finish_result.output == "ticket-1\n"

        # WHEN the operator reads the state of ticket-1
        state_result = CliRunner().invoke(
            cli,
            ["get-state", "ticket-1"],
            env={
                **os.environ,
                "GET_STATE_HOOK": hooks.get_state,
            },
        )

        # THEN the ticket is in the expected state
        assert state_result.exception is None
        assert state_result.output == f"{case.expected_ticket_state_output}\n"

        # WHEN the operator counts In Progress
        count_result = CliRunner().invoke(
            cli,
            ["count", "In Progress"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )

        # THEN the count shows the tickets in In Progress
        assert count_result.exception is None
        assert count_result.output == f"{case.expected_count_output}\n"

        # AND the mock backend holds the expected final state
        assert read_mock_backend_state() == case.expected_final_state


def test_component_finish_with_another_ticket_token_does_not_move(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding two Backlog tickets and one In Progress ticket
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="Backlog",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the worker claims the top ticket from Backlog twice
        first_claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )
        second_claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claims print ticket-1 and ticket-2, tokens in claim files
        assert first_claim_result.exception is None
        assert first_claim_result.output == "ticket-1\n"
        assert second_claim_result.exception is None
        assert second_claim_result.output == "ticket-2\n"

        # WHEN the worker finishes ticket-2 with ticket-1's token
        finish_result = CliRunner().invoke(
            cli,
            ["finish", "ticket-2", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "DESCRIBE_HOOK": hooks.describe,
                "COUNT_HOOK": hooks.count,
                "GET_STATE_HOOK": hooks.get_state,
                "FINISH_HOOK": hooks.finish,
                "SYSTEM_MOVE_HOOK": hooks.system_move,
            },
        )

        # THEN the finish exits 1 with no output
        assert isinstance(finish_result.exception, SystemExit)
        assert finish_result.exit_code == 1
        assert finish_result.output == (
            "FINISH_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )

        # AND the mock backend still holds both tickets with their own tokens
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="Backlog",
                    priority="a0",
                    token="token-ticket-1",
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-2",
                    state="Backlog",
                    priority="a1",
                    token="token-ticket-2",
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-3",
                    state="In Progress",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
            ),
            unadopted=(),
        )


def test_component_get_state_of_done_ticket_returns_its_state(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding a finished ticket in Backlog
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the operator reads the state of ticket-1
        state_result = CliRunner().invoke(
            cli,
            ["get-state", "ticket-1"],
            env={
                **os.environ,
                "GET_STATE_HOOK": hooks.get_state,
            },
        )

        # THEN the state is Backlog, with no sub-state in the output
        assert state_result.exception is None
        assert state_result.output == "Backlog\n"


@pytest.mark.parametrize(
    "case",
    [
        ComponentFinishPullCase(
            case_name="walk_pulls_every_ready_ticket",
            initial_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-4",
                        state="Backlog",
                        priority="a1",
                        token=None,
                        finished=True,
                    ),
                ),
                unadopted=(),
            ),
            list_done_hook_set=True,
            expected_ticket_2_state_output="Done",
            expected_ticket_3_state_output="In Progress",
            expected_opened_count_output="count = 2",
            expected_done_count_output="count = 1",
            expected_final_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="Done",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-4",
                        state="In Progress",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        ),
        ComponentFinishPullCase(
            case_name="without_list_done_hook_nothing_moves",
            initial_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-4",
                        state="Backlog",
                        priority="a1",
                        token=None,
                        finished=True,
                    ),
                ),
                unadopted=(),
            ),
            list_done_hook_set=False,
            expected_ticket_2_state_output="In Progress",
            expected_ticket_3_state_output="Backlog",
            expected_opened_count_output="count = 1",
            expected_done_count_output="count = 0",
            expected_final_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-4",
                        state="Backlog",
                        priority="a1",
                        token=None,
                        finished=True,
                    ),
                ),
                unadopted=(),
            ),
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_component_finish_pull(
    hook_command: HookCommand,
    isolated_filesystem: IsolatedFilesystem,
    case: ComponentFinishPullCase,
) -> None:
    # GIVEN the mock backend holding the initial tickets
    with isolated_filesystem():
        hooks = write_mock_backend(hook_command, case.initial_state)

        # WHEN the worker claims the top ticket from In Progress
        claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "In Progress", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claim returns ticket-2 and its token
        assert claim_result.exception is None
        assert claim_result.output == "ticket-2\n"

        # WHEN the worker finishes ticket-2
        finish_env = {
            **os.environ,
            "DESCRIBE_HOOK": hooks.describe,
            "COUNT_HOOK": hooks.count,
            "GET_STATE_HOOK": hooks.get_state,
            "FINISH_HOOK": hooks.finish,
            "SYSTEM_MOVE_HOOK": hooks.system_move,
        }
        finish_env.pop("LIST_DONE_HOOK", None)
        if case.list_done_hook_set:
            finish_env["LIST_DONE_HOOK"] = hooks.list_done
        finish_result = CliRunner().invoke(
            cli,
            ["finish", "ticket-2", "-"],
            input="token-ticket-2\n",
            env=finish_env,
        )

        # THEN the finish succeeds and prints ticket-2
        assert finish_result.exception is None
        assert finish_result.output == "ticket-2\n"

        # WHEN the operator reads the state of ticket-3 and ticket-2
        ticket_3_state_result = CliRunner().invoke(
            cli,
            ["get-state", "ticket-3"],
            env={
                **os.environ,
                "GET_STATE_HOOK": hooks.get_state,
            },
        )
        ticket_2_state_result = CliRunner().invoke(
            cli,
            ["get-state", "ticket-2"],
            env={
                **os.environ,
                "GET_STATE_HOOK": hooks.get_state,
            },
        )

        # THEN ticket-3 and ticket-2 are in the expected states
        assert ticket_3_state_result.exception is None
        assert (
            ticket_3_state_result.output == f"{case.expected_ticket_3_state_output}\n"
        )
        assert ticket_2_state_result.exception is None
        assert (
            ticket_2_state_result.output == f"{case.expected_ticket_2_state_output}\n"
        )

        # WHEN the operator counts In Progress and Done
        opened_count_result = CliRunner().invoke(
            cli,
            ["count", "In Progress"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )
        done_count_result = CliRunner().invoke(
            cli,
            ["count", "Done"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )

        # THEN both states hold the expected tickets
        assert opened_count_result.exception is None
        assert opened_count_result.output == f"{case.expected_opened_count_output}\n"
        assert done_count_result.exception is None
        assert done_count_result.output == f"{case.expected_done_count_output}\n"

        # AND the mock backend holds the expected final state
        assert read_mock_backend_state() == case.expected_final_state


def test_component_count_includes_every_sub_state(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding tickets in every sub-state
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="Backlog",
                        priority="a1",
                        token="token-ticket-2",
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="Backlog",
                        priority="a2",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-4",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the operator counts Backlog and In Progress
        backlog_count_result = CliRunner().invoke(
            cli,
            ["count", "Backlog"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )
        in_progress_count_result = CliRunner().invoke(
            cli,
            ["count", "In Progress"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )

        # THEN Backlog counts done, in work, and wait tickets together
        assert backlog_count_result.exception is None
        assert backlog_count_result.output == "count = 3\n"
        assert in_progress_count_result.exception is None
        assert in_progress_count_result.output == "count = 1\n"


def test_component_finish_walk_pulls_backwards(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding the chained board
    with isolated_filesystem():
        hooks = write_mock_backend_with_describe(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Work",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-4",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                ),
                unadopted=(),
            ),
            DESCRIBE_VIEW,
            CHAINED_ROUTING,
        )

        # WHEN the worker claims the top ticket from In Work
        claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "In Work", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claim returns ticket-2 and its token
        assert claim_result.exception is None
        assert claim_result.output == "ticket-2\n"

        # WHEN the worker finishes ticket-2
        finish_result = CliRunner().invoke(
            cli,
            ["finish", "ticket-2", "-"],
            input="token-ticket-2\n",
            env={
                **os.environ,
                "DESCRIBE_HOOK": hooks.describe,
                "COUNT_HOOK": hooks.count,
                "GET_STATE_HOOK": hooks.get_state,
                "FINISH_HOOK": hooks.finish,
                "SYSTEM_MOVE_HOOK": hooks.system_move,
                "LIST_DONE_HOOK": hooks.list_done,
            },
        )

        # THEN the finish succeeds and prints ticket-2
        assert finish_result.exception is None
        assert finish_result.output == "ticket-2\n"

        # WHEN the operator reads the states of ticket-3, ticket-4, and ticket-2
        ticket_3_state_result = CliRunner().invoke(
            cli,
            ["get-state", "ticket-3"],
            env={
                **os.environ,
                "GET_STATE_HOOK": hooks.get_state,
            },
        )
        ticket_4_state_result = CliRunner().invoke(
            cli,
            ["get-state", "ticket-4"],
            env={
                **os.environ,
                "GET_STATE_HOOK": hooks.get_state,
            },
        )
        ticket_2_state_result = CliRunner().invoke(
            cli,
            ["get-state", "ticket-2"],
            env={
                **os.environ,
                "GET_STATE_HOOK": hooks.get_state,
            },
        )

        # THEN the walk pulled each ticket one state forward
        assert ticket_3_state_result.exception is None
        assert ticket_3_state_result.output == "In Work\n"
        assert ticket_4_state_result.exception is None
        assert ticket_4_state_result.output == "In Progress\n"
        assert ticket_2_state_result.exception is None
        assert ticket_2_state_result.output == "Done\n"

        # WHEN the operator counts every state
        in_work_count_result = CliRunner().invoke(
            cli,
            ["count", "In Work"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )
        in_progress_count_result = CliRunner().invoke(
            cli,
            ["count", "In Progress"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )
        done_count_result = CliRunner().invoke(
            cli,
            ["count", "Done"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )
        backlog_count_result = CliRunner().invoke(
            cli,
            ["count", "Backlog"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )

        # THEN each state holds one ticket
        assert in_work_count_result.exception is None
        assert in_work_count_result.output == "count = 1\n"
        assert in_progress_count_result.exception is None
        assert in_progress_count_result.output == "count = 1\n"
        assert done_count_result.exception is None
        assert done_count_result.output == "count = 1\n"
        assert backlog_count_result.exception is None
        assert backlog_count_result.output == "count = 1\n"

        # AND the mock backend holds the walked state
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="Backlog",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-2",
                    state="Done",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-3",
                    state="In Work",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-4",
                    state="In Progress",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
            ),
            unadopted=(),
        )


def test_component_finish_walk_at_limit_leaves_earlier_moves_applied(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding the chained board with In Progress full
    with isolated_filesystem():
        hooks = write_mock_backend_with_describe(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Work",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-4",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-6",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-7",
                        state="In Progress",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-8",
                        state="In Progress",
                        priority="a2",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
            DESCRIBE_VIEW,
            CHAINED_ROUTING,
        )

        # WHEN the worker claims the top ticket from In Work
        claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "In Work", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claim returns ticket-2 and its token
        assert claim_result.exception is None
        assert claim_result.output == "ticket-2\n"

        # WHEN the worker finishes ticket-2
        finish_result = CliRunner().invoke(
            cli,
            ["finish", "ticket-2", "-"],
            input="token-ticket-2\n",
            env={
                **os.environ,
                "DESCRIBE_HOOK": hooks.describe,
                "COUNT_HOOK": hooks.count,
                "GET_STATE_HOOK": hooks.get_state,
                "FINISH_HOOK": hooks.finish,
                "SYSTEM_MOVE_HOOK": hooks.system_move,
                "LIST_DONE_HOOK": hooks.list_done,
            },
        )

        # THEN the finish succeeds and prints ticket-2
        assert finish_result.exception is None
        assert finish_result.output == "ticket-2\n"

        # WHEN the operator reads the states of ticket-3, ticket-4, and ticket-2
        ticket_3_state_result = CliRunner().invoke(
            cli,
            ["get-state", "ticket-3"],
            env={
                **os.environ,
                "GET_STATE_HOOK": hooks.get_state,
            },
        )
        ticket_4_state_result = CliRunner().invoke(
            cli,
            ["get-state", "ticket-4"],
            env={
                **os.environ,
                "GET_STATE_HOOK": hooks.get_state,
            },
        )
        ticket_2_state_result = CliRunner().invoke(
            cli,
            ["get-state", "ticket-2"],
            env={
                **os.environ,
                "GET_STATE_HOOK": hooks.get_state,
            },
        )

        # THEN the earlier moves stand and the blocked move did not happen
        assert ticket_3_state_result.exception is None
        assert ticket_3_state_result.output == "In Work\n"
        assert ticket_4_state_result.exception is None
        assert ticket_4_state_result.output == "Backlog\n"
        assert ticket_2_state_result.exception is None
        assert ticket_2_state_result.output == "Done\n"

        # WHEN the operator counts In Work, In Progress, and Done
        in_work_count_result = CliRunner().invoke(
            cli,
            ["count", "In Work"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )
        in_progress_count_result = CliRunner().invoke(
            cli,
            ["count", "In Progress"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )
        done_count_result = CliRunner().invoke(
            cli,
            ["count", "Done"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )

        # THEN In Progress is at its limit and the other states hold one each
        assert in_work_count_result.exception is None
        assert in_work_count_result.output == "count = 1\n"
        assert in_progress_count_result.exception is None
        assert in_progress_count_result.output == "count = 3\n"
        assert done_count_result.exception is None
        assert done_count_result.output == "count = 1\n"

        # AND the mock backend holds the partly walked state
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="Backlog",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-2",
                    state="Done",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-3",
                    state="In Work",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-4",
                    state="Backlog",
                    priority="a0",
                    token=None,
                    finished=True,
                ),
                MockBackendTicket(
                    ticket_id="ticket-6",
                    state="In Progress",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-7",
                    state="In Progress",
                    priority="a1",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-8",
                    state="In Progress",
                    priority="a2",
                    token=None,
                    finished=False,
                ),
            ),
            unadopted=(),
        )


def test_component_discard_removes_claimed_ticket_and_its_wip(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding one Backlog ticket and two In Progress tickets
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Progress",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the worker claims the top ticket from Backlog
        claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claim prints ticket-1, token in the claim file
        assert claim_result.exception is None
        assert claim_result.output == "ticket-1\n"

        # WHEN the worker discards ticket-1
        discard_result = CliRunner().invoke(
            cli,
            ["discard", "ticket-1", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "DISCARD_HOOK": hooks.discard,
            },
        )

        # THEN the discard succeeds and prints ticket-1
        assert discard_result.exception is None
        assert discard_result.output == "ticket-1\n"

        # WHEN the operator reads the state of ticket-1
        state_result = CliRunner().invoke(
            cli,
            ["get-state", "ticket-1"],
            env={
                **os.environ,
                "GET_STATE_HOOK": hooks.get_state,
            },
        )

        # THEN the read exits 1 because the ticket is gone
        assert state_result.exit_code == 1
        assert state_result.output == (
            "GET_STATE_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )

        # WHEN the operator counts Backlog and In Progress
        backlog_count_result = CliRunner().invoke(
            cli,
            ["count", "Backlog"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )
        in_progress_count_result = CliRunner().invoke(
            cli,
            ["count", "In Progress"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )

        # THEN the discarded ticket counts against no state
        assert backlog_count_result.exception is None
        assert backlog_count_result.output == "count = 0\n"
        assert in_progress_count_result.exception is None
        assert in_progress_count_result.output == "count = 2\n"

        # AND the mock backend holds only ticket-2 and ticket-3
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-2",
                    state="In Progress",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-3",
                    state="In Progress",
                    priority="a1",
                    token=None,
                    finished=False,
                ),
            ),
            unadopted=(),
        )


def test_component_discard_makes_token_invalid(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding one Backlog ticket and one In Progress ticket
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the worker claims and discards ticket-1
        claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )
        discard_result = CliRunner().invoke(
            cli,
            ["discard", "ticket-1", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "DISCARD_HOOK": hooks.discard,
            },
        )

        # THEN the claim and the discard succeed
        assert claim_result.exception is None
        assert claim_result.output == "ticket-1\n"
        assert discard_result.exception is None
        assert discard_result.output == "ticket-1\n"

        # WHEN the worker stops, finishes, and discards again with the same token
        stop_result = CliRunner().invoke(
            cli,
            ["stop", "ticket-1", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "STOP_HOOK": hooks.stop,
            },
        )
        finish_result = CliRunner().invoke(
            cli,
            ["finish", "ticket-1", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "DESCRIBE_HOOK": hooks.describe,
                "COUNT_HOOK": hooks.count,
                "GET_STATE_HOOK": hooks.get_state,
                "FINISH_HOOK": hooks.finish,
                "SYSTEM_MOVE_HOOK": hooks.system_move,
            },
        )
        second_discard_result = CliRunner().invoke(
            cli,
            ["discard", "ticket-1", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "DISCARD_HOOK": hooks.discard,
            },
        )

        # THEN each later command exits 1 with no output
        assert isinstance(stop_result.exception, SystemExit)
        assert stop_result.exit_code == 1
        assert stop_result.output == (
            "STOP_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )
        assert isinstance(finish_result.exception, SystemExit)
        assert finish_result.exit_code == 1
        assert finish_result.output == (
            "FINISH_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )
        assert second_discard_result.exit_code == 1
        assert second_discard_result.output == (
            "DISCARD_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )

        # AND the mock backend holds only ticket-2
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-2",
                    state="In Progress",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
            ),
            unadopted=(),
        )


def test_component_discard_with_another_tickets_token_keeps_claim(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding two Backlog tickets and one In Progress ticket
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="Backlog",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the worker claims the top ticket from Backlog twice
        first_claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )
        second_claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claims print ticket-1 and ticket-2, tokens in claim files
        assert first_claim_result.exception is None
        assert first_claim_result.output == "ticket-1\n"
        assert second_claim_result.exception is None
        assert second_claim_result.output == "ticket-2\n"

        # WHEN the worker discards ticket-1 with ticket-2's token
        discard_result = CliRunner().invoke(
            cli,
            ["discard", "ticket-1", "-"],
            input="token-ticket-2\n",
            env={
                **os.environ,
                "DISCARD_HOOK": hooks.discard,
            },
        )

        # THEN the discard exits 1 with no output
        assert discard_result.exit_code == 1
        assert discard_result.output == (
            "DISCARD_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )

        # AND the mock backend still holds both tickets with their own tokens
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="Backlog",
                    priority="a0",
                    token="token-ticket-1",
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-2",
                    state="Backlog",
                    priority="a1",
                    token="token-ticket-2",
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-3",
                    state="In Progress",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
            ),
            unadopted=(),
        )


def test_component_discard_without_claim_fails(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding one unclaimed ticket
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the worker discards ticket-1 with a token
        discard_result = CliRunner().invoke(
            cli,
            ["discard", "ticket-1", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "DISCARD_HOOK": hooks.discard,
            },
        )

        # THEN the discard exits 1 with no output
        assert discard_result.exit_code == 1
        assert discard_result.output == (
            "DISCARD_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )

        # AND the mock backend is unchanged
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="Backlog",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
            ),
            unadopted=(),
        )


def test_component_discard_opens_slot_without_triggering_pull(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding a full In Progress and a done ticket
    # in its predecessor
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="In Progress",
                        priority="a0",
                        token="token-ticket-1",
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Progress",
                        priority="a2",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-4",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the worker discards ticket-1, with every hook a
        # pull would need configured
        discard_result = CliRunner().invoke(
            cli,
            ["discard", "ticket-1", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "DESCRIBE_HOOK": hooks.describe,
                "COUNT_HOOK": hooks.count,
                "LIST_DONE_HOOK": hooks.list_done,
                "SYSTEM_MOVE_HOOK": hooks.system_move,
                "DISCARD_HOOK": hooks.discard,
            },
        )

        # THEN the discard succeeds and prints ticket-1
        assert discard_result.exception is None
        assert discard_result.output == "ticket-1\n"

        # WHEN the operator reads the state of ticket-4
        state_result = CliRunner().invoke(
            cli,
            ["get-state", "ticket-4"],
            env={
                **os.environ,
                "GET_STATE_HOOK": hooks.get_state,
            },
        )

        # THEN the done ticket was not pulled into the opened slot
        assert state_result.exception is None
        assert state_result.output == "Backlog\n"

        # WHEN the operator counts In Progress
        count_result = CliRunner().invoke(
            cli,
            ["count", "In Progress"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )

        # THEN the opened slot stands empty
        assert count_result.exception is None
        assert count_result.output == "count = 2\n"

        # AND the mock backend holds ticket-4 still done in Backlog
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-2",
                    state="In Progress",
                    priority="a1",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-3",
                    state="In Progress",
                    priority="a2",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-4",
                    state="Backlog",
                    priority="a0",
                    token=None,
                    finished=True,
                ),
            ),
            unadopted=(),
        )


def test_component_stop_ends_claim_and_ticket_can_be_claimed_again(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding one Backlog ticket and one In Progress ticket
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the worker claims the top ticket from Backlog
        claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claim prints ticket-1, token in the claim file
        assert claim_result.exception is None
        assert claim_result.output == "ticket-1\n"

        # WHEN the worker stops ticket-1
        stop_result = CliRunner().invoke(
            cli,
            ["stop", "ticket-1", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "STOP_HOOK": hooks.stop,
            },
        )

        # THEN the stop succeeds and prints ticket-1
        assert stop_result.exception is None
        assert stop_result.output == "ticket-1\n"

        # WHEN the worker finishes ticket-1 with the stopped claim's token
        finish_result = CliRunner().invoke(
            cli,
            ["finish", "ticket-1", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "DESCRIBE_HOOK": hooks.describe,
                "COUNT_HOOK": hooks.count,
                "GET_STATE_HOOK": hooks.get_state,
                "FINISH_HOOK": hooks.finish,
                "SYSTEM_MOVE_HOOK": hooks.system_move,
            },
        )

        # THEN the finish exits 1 because the claim is gone
        assert isinstance(finish_result.exception, SystemExit)
        assert finish_result.exit_code == 1
        assert finish_result.output == (
            "FINISH_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )

        # WHEN the worker claims the top ticket from Backlog again
        second_claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claim prints ticket-1, token in the claim file
        assert second_claim_result.exception is None
        assert second_claim_result.output == "ticket-1\n"

        # WHEN the operator reads the state of ticket-1
        state_result = CliRunner().invoke(
            cli,
            ["get-state", "ticket-1"],
            env={
                **os.environ,
                "GET_STATE_HOOK": hooks.get_state,
            },
        )

        # THEN the state is Backlog
        assert state_result.exception is None
        assert state_result.output == "Backlog\n"

        # AND the mock backend holds ticket-1 under the second claim
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="Backlog",
                    priority="a0",
                    token="token-ticket-1",
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-2",
                    state="In Progress",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
            ),
            unadopted=(),
        )


def test_component_stop_with_another_tickets_token_keeps_claim(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding two Backlog tickets and one In Progress ticket
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="Backlog",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the worker claims the top ticket from Backlog twice
        first_claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )
        second_claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claims print ticket-1 and ticket-2, tokens in claim files
        assert first_claim_result.exception is None
        assert first_claim_result.output == "ticket-1\n"
        assert second_claim_result.exception is None
        assert second_claim_result.output == "ticket-2\n"

        # WHEN the worker stops ticket-1 with ticket-2's token
        stop_result = CliRunner().invoke(
            cli,
            ["stop", "ticket-1", "-"],
            input="token-ticket-2\n",
            env={
                **os.environ,
                "STOP_HOOK": hooks.stop,
            },
        )

        # THEN the stop exits 1 with no output
        assert isinstance(stop_result.exception, SystemExit)
        assert stop_result.exit_code == 1
        assert stop_result.output == (
            "STOP_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )

        # AND the mock backend still holds both tickets with their own tokens
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="Backlog",
                    priority="a0",
                    token="token-ticket-1",
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-2",
                    state="Backlog",
                    priority="a1",
                    token="token-ticket-2",
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-3",
                    state="In Progress",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
            ),
            unadopted=(),
        )


def test_component_stop_without_claim_fails(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding one unclaimed ticket
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the worker stops ticket-1 with a token
        stop_result = CliRunner().invoke(
            cli,
            ["stop", "ticket-1", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "STOP_HOOK": hooks.stop,
            },
        )

        # THEN the stop exits 1 with no output
        assert isinstance(stop_result.exception, SystemExit)
        assert stop_result.exit_code == 1
        assert stop_result.output == (
            "STOP_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )

        # AND the mock backend is unchanged
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="Backlog",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
            ),
            unadopted=(),
        )


def test_component_adopt_assigns_first_state_and_lowest_priority(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding two Backlog tickets and one unadopted ticket
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="Backlog",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=("ticket-3",),
            ),
        )

        # WHEN the operator adopts ticket-3
        adopt_result = CliRunner().invoke(
            cli,
            ["adopt", "ticket-3", "WORKPULL_NO_LANE"],
            env={
                **os.environ,
                "ADOPT_HOOK": hooks.adopt,
                "PRIORITIZE_HOOK": hooks.prioritize,
                "DESCRIBE_HOOK": hooks.describe,
            },
        )

        # THEN the adopt succeeds and prints ticket-3
        assert adopt_result.exception is None
        assert adopt_result.output == "ticket-3\n"

        # WHEN the worker claims the top ticket from Backlog three times
        first_claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )
        second_claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )
        third_claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claims return ticket-1, ticket-2, and ticket-3 in order
        assert first_claim_result.exception is None
        assert first_claim_result.output == "ticket-1\n"
        assert second_claim_result.exception is None
        assert second_claim_result.output == "ticket-2\n"
        assert third_claim_result.exception is None
        assert third_claim_result.output == "ticket-3\n"

        # AND the mock backend holds ticket-3 last in Backlog
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="Backlog",
                    priority="a0",
                    token="token-ticket-1",
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-2",
                    state="Backlog",
                    priority="a1",
                    token="token-ticket-2",
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-3",
                    state="Backlog",
                    priority="a2",
                    token="token-ticket-3",
                    finished=False,
                ),
            ),
            unadopted=(),
        )


class ComponentAdoptRejectCase(NamedTuple):
    case_name: str
    initial_state: MockBackendState


@pytest.mark.parametrize(
    "case",
    [
        ComponentAdoptRejectCase(
            case_name="ticket_in_backlog",
            initial_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        ),
        ComponentAdoptRejectCase(
            case_name="ticket_in_progress",
            initial_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_component_adopt_rejects_ticket_already_in_system(
    hook_command: HookCommand,
    isolated_filesystem: IsolatedFilesystem,
    case: ComponentAdoptRejectCase,
) -> None:
    # GIVEN the mock backend already holding ticket-1
    with isolated_filesystem():
        hooks = write_mock_backend(hook_command, case.initial_state)

        # WHEN the operator adopts ticket-1
        adopt_result = CliRunner().invoke(
            cli,
            ["adopt", "ticket-1", "WORKPULL_NO_LANE"],
            env={
                **os.environ,
                "ADOPT_HOOK": hooks.adopt,
                "PRIORITIZE_HOOK": hooks.prioritize,
                "DESCRIBE_HOOK": hooks.describe,
            },
        )

        # THEN the adopt exits 1 with no output
        assert adopt_result.exit_code == 1
        assert adopt_result.output == (
            "ADOPT_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )

        # AND the mock backend is unchanged
        assert read_mock_backend_state() == case.initial_state


class ComponentPrioritizeCase(NamedTuple):
    case_name: str
    ticket: str
    after: str
    expected_claim_output: str
    expected_final_state: MockBackendState


@pytest.mark.parametrize(
    "case",
    [
        ComponentPrioritizeCase(
            case_name="move_first_after_last",
            ticket="ticket-1",
            after="ticket-3",
            expected_claim_output="ticket-2\n",
            expected_final_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a2",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="Backlog",
                        priority="a0",
                        token="token-ticket-2",
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="Backlog",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        ),
        ComponentPrioritizeCase(
            case_name="move_last_to_top",
            ticket="ticket-3",
            after="WORKPULL_TOP",
            expected_claim_output="ticket-3\n",
            expected_final_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="Backlog",
                        priority="a2",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="Backlog",
                        priority="a0",
                        token="token-ticket-3",
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_component_prioritize_reorders_tickets(
    hook_command: HookCommand,
    isolated_filesystem: IsolatedFilesystem,
    case: ComponentPrioritizeCase,
) -> None:
    # GIVEN the mock backend holding three Backlog tickets
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="Backlog",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="Backlog",
                        priority="a2",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the operator prioritizes the ticket
        prioritize_result = CliRunner().invoke(
            cli,
            ["prioritize", case.ticket, case.after],
            env={
                **os.environ,
                "PRIORITIZE_HOOK": hooks.prioritize,
            },
        )

        # THEN the prioritize succeeds and prints the ticket
        assert prioritize_result.exception is None
        assert prioritize_result.output == f"{case.ticket}\n"

        # WHEN the worker claims the top ticket from Backlog
        claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claim returns the new top ticket
        assert claim_result.exception is None
        assert claim_result.output == case.expected_claim_output

        # AND the mock backend shows the new order in the priority keys
        assert read_mock_backend_state() == case.expected_final_state


def test_component_prioritize_with_unknown_after_ticket_fails(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding two Backlog tickets
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="Backlog",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the operator prioritizes ticket-1 after an unknown ticket
        prioritize_result = CliRunner().invoke(
            cli,
            ["prioritize", "ticket-1", "ticket-9"],
            env={
                **os.environ,
                "PRIORITIZE_HOOK": hooks.prioritize,
            },
        )

        # THEN the prioritize exits 1 with no output
        assert prioritize_result.exit_code == 1
        assert prioritize_result.output == (
            "PRIORITIZE_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )

        # AND the mock backend is unchanged
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="Backlog",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-2",
                    state="Backlog",
                    priority="a1",
                    token=None,
                    finished=False,
                ),
            ),
            unadopted=(),
        )


def test_component_describe_prints_mock_backend_view(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding no tickets
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(tickets=(), unadopted=()),
        )

        # WHEN the operator describes the backend
        describe_result = CliRunner().invoke(
            cli,
            ["describe"],
            env={
                **os.environ,
                "DESCRIBE_HOOK": hooks.describe,
            },
        )

        # THEN the describe prints the mock's view, normalized
        assert describe_result.exception is None
        assert describe_result.output == (
            'states = ["Backlog", "In Progress", "In Work", "Done"]\n'
            "\n"
            "[wip_limits]\n"
            '"Backlog" = inf\n'
            '"In Progress" = 3\n'
            '"In Work" = 3\n'
            '"Done" = inf\n'
        )


def test_component_adopt_with_many_tickets_claims_adopted_ticket_last(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding eleven Backlog tickets and one unadopted ticket
    priorities = ("a0", "a1", "a2", "a3", "a4", "a5", "a6", "a7", "a8", "a9", "b10")
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=tuple(
                    MockBackendTicket(
                        ticket_id=f"ticket-{number}",
                        state="Backlog",
                        priority=priority,
                        token=None,
                        finished=False,
                    )
                    for number, priority in enumerate(priorities, start=1)
                ),
                unadopted=("ticket-12",),
            ),
        )

        # WHEN the operator adopts ticket-12
        adopt_result = CliRunner().invoke(
            cli,
            ["adopt", "ticket-12", "WORKPULL_NO_LANE"],
            env={
                **os.environ,
                "ADOPT_HOOK": hooks.adopt,
                "PRIORITIZE_HOOK": hooks.prioritize,
                "DESCRIBE_HOOK": hooks.describe,
            },
        )

        # THEN the adopt succeeds and prints ticket-12
        assert adopt_result.exception is None
        assert adopt_result.output == "ticket-12\n"

        # WHEN the worker claims the top ticket from Backlog twelve times
        for number in range(1, 13):
            claim_result = CliRunner().invoke(
                cli,
                ["claim-ticket", "Backlog", next_claim_file()],
                env={
                    **os.environ,
                    "CLAIM_TICKET_HOOK": hooks.claim_ticket,
                },
            )

            # THEN each claim returns the next ticket in priority order
            assert claim_result.exception is None
            assert claim_result.output == (f"ticket-{number}\n")

        # AND the mock backend holds ticket-12 last at priority b11
        assert read_mock_backend_state() == MockBackendState(
            tickets=tuple(
                MockBackendTicket(
                    ticket_id=f"ticket-{number}",
                    state="Backlog",
                    priority=priority,
                    token=f"token-ticket-{number}",
                    finished=False,
                )
                for number, priority in enumerate(priorities + ("b11",), start=1)
            ),
            unadopted=(),
        )


def test_component_adopt_two_tickets_keys_increase_in_adoption_order(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding one Backlog ticket and two unadopted tickets
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=("ticket-2", "ticket-3"),
            ),
        )

        # WHEN the operator adopts ticket-2 and ticket-3
        first_adopt_result = CliRunner().invoke(
            cli,
            ["adopt", "ticket-2", "WORKPULL_NO_LANE"],
            env={
                **os.environ,
                "ADOPT_HOOK": hooks.adopt,
                "PRIORITIZE_HOOK": hooks.prioritize,
                "DESCRIBE_HOOK": hooks.describe,
            },
        )
        second_adopt_result = CliRunner().invoke(
            cli,
            ["adopt", "ticket-3", "WORKPULL_NO_LANE"],
            env={
                **os.environ,
                "ADOPT_HOOK": hooks.adopt,
                "PRIORITIZE_HOOK": hooks.prioritize,
                "DESCRIBE_HOOK": hooks.describe,
            },
        )

        # THEN both adopts succeed and print their tickets
        assert first_adopt_result.exception is None
        assert first_adopt_result.output == "ticket-2\n"
        assert second_adopt_result.exception is None
        assert second_adopt_result.output == "ticket-3\n"

        # WHEN the worker claims the top ticket from Backlog three times
        first_claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )
        second_claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )
        third_claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claims return ticket-1, ticket-2, and ticket-3 in order
        assert first_claim_result.exception is None
        assert first_claim_result.output == "ticket-1\n"
        assert second_claim_result.exception is None
        assert second_claim_result.output == "ticket-2\n"
        assert third_claim_result.exception is None
        assert third_claim_result.output == "ticket-3\n"

        # AND the mock backend holds the adopted keys in adoption order
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="Backlog",
                    priority="a0",
                    token="token-ticket-1",
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-2",
                    state="Backlog",
                    priority="a1",
                    token="token-ticket-2",
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-3",
                    state="Backlog",
                    priority="a2",
                    token="token-ticket-3",
                    finished=False,
                ),
            ),
            unadopted=(),
        )


def test_component_adopt_after_discard_of_highest_key_comes_after_every_issued_key(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding two Backlog tickets and one unadopted ticket
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="Backlog",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=("ticket-3",),
            ),
        )

        # WHEN the worker claims the top ticket from Backlog twice
        first_claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )
        second_claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claims print ticket-1 and ticket-2, tokens in claim files
        assert first_claim_result.exception is None
        assert first_claim_result.output == "ticket-1\n"
        assert second_claim_result.exception is None
        assert second_claim_result.output == "ticket-2\n"

        # WHEN the worker discards ticket-2 and the operator adopts ticket-3
        discard_result = CliRunner().invoke(
            cli,
            ["discard", "ticket-2", "-"],
            input="token-ticket-2\n",
            env={
                **os.environ,
                "DISCARD_HOOK": hooks.discard,
            },
        )
        adopt_result = CliRunner().invoke(
            cli,
            ["adopt", "ticket-3", "WORKPULL_NO_LANE"],
            env={
                **os.environ,
                "ADOPT_HOOK": hooks.adopt,
                "PRIORITIZE_HOOK": hooks.prioritize,
                "DESCRIBE_HOOK": hooks.describe,
            },
        )

        # THEN the discard and the adopt succeed
        assert discard_result.exception is None
        assert discard_result.output == "ticket-2\n"
        assert adopt_result.exception is None
        assert adopt_result.output == "ticket-3\n"

        # WHEN the worker claims the top ticket from Backlog
        claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Backlog", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claim returns ticket-3
        assert claim_result.exception is None
        assert claim_result.output == "ticket-3\n"

        # AND the mock backend holds ticket-3 after the discarded key a1
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="Backlog",
                    priority="a0",
                    token="token-ticket-1",
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-3",
                    state="Backlog",
                    priority="a2",
                    token="token-ticket-3",
                    finished=False,
                ),
            ),
            unadopted=(),
        )


class ComponentFabricatedTokenCase(NamedTuple):
    case_name: str
    claim_first: bool
    closing_args: tuple[str, ...]
    closing_input: str
    closing_env_var: str
    expected_closing_output: str
    expected_final_state: MockBackendState


@pytest.mark.parametrize(
    "case",
    [
        ComponentFabricatedTokenCase(
            case_name="ticket_claimed",
            claim_first=True,
            closing_args=("stop", "ticket-1", "-"),
            closing_input="token-ticket-1\n",
            closing_env_var="STOP_HOOK",
            expected_closing_output="ticket-1\n",
            expected_final_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        ),
        ComponentFabricatedTokenCase(
            case_name="ticket_unclaimed",
            claim_first=False,
            closing_args=("claim-ticket", "Backlog", "closing-claim.toml"),
            closing_input="",
            closing_env_var="CLAIM_TICKET_HOOK",
            expected_closing_output="ticket-1\n",
            expected_final_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token="token-ticket-1",
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_component_fabricated_token_cannot_act_on_ticket(
    hook_command: HookCommand,
    isolated_filesystem: IsolatedFilesystem,
    case: ComponentFabricatedTokenCase,
) -> None:
    # GIVEN the mock backend holding one Backlog ticket and one In Progress ticket
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN a holder claims the ticket first, in the claimed case
        if case.claim_first:
            claim_result = CliRunner().invoke(
                cli,
                ["claim-ticket", "Backlog", next_claim_file()],
                env={
                    **os.environ,
                    "CLAIM_TICKET_HOOK": hooks.claim_ticket,
                },
            )

            # THEN the claim prints ticket-1, token in the claim file
            assert claim_result.exception is None
            assert claim_result.output == "ticket-1\n"

        # WHEN the worker finishes, stops, and discards with a fabricated token
        finish_result = CliRunner().invoke(
            cli,
            ["finish", "ticket-1", "-"],
            input="forged-token\n",
            env={
                **os.environ,
                "DESCRIBE_HOOK": hooks.describe,
                "COUNT_HOOK": hooks.count,
                "GET_STATE_HOOK": hooks.get_state,
                "FINISH_HOOK": hooks.finish,
                "SYSTEM_MOVE_HOOK": hooks.system_move,
            },
        )
        stop_result = CliRunner().invoke(
            cli,
            ["stop", "ticket-1", "-"],
            input="forged-token\n",
            env={
                **os.environ,
                "STOP_HOOK": hooks.stop,
            },
        )
        discard_result = CliRunner().invoke(
            cli,
            ["discard", "ticket-1", "-"],
            input="forged-token\n",
            env={
                **os.environ,
                "DISCARD_HOOK": hooks.discard,
            },
        )

        # THEN each command exits 1 with no output
        assert isinstance(finish_result.exception, SystemExit)
        assert finish_result.exit_code == 1
        assert finish_result.output == (
            "FINISH_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )
        assert isinstance(stop_result.exception, SystemExit)
        assert stop_result.exit_code == 1
        assert stop_result.output == (
            "STOP_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )
        assert discard_result.exit_code == 1
        assert discard_result.output == (
            "DISCARD_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )

        # WHEN the closing command runs
        closing_hook = (
            hooks.stop if case.closing_env_var == "STOP_HOOK" else hooks.claim_ticket
        )
        closing_result = CliRunner().invoke(
            cli,
            list(case.closing_args),
            input=case.closing_input,
            env={
                **os.environ,
                case.closing_env_var: closing_hook,
            },
        )

        # THEN the closing command succeeds with the expected output
        assert closing_result.exception is None
        assert closing_result.output == case.expected_closing_output

        # AND the mock backend holds the expected final state
        assert read_mock_backend_state() == case.expected_final_state


class ComponentPullWalkCase(NamedTuple):
    case_name: str
    routing: MockRouting
    initial_state: MockBackendState
    expected_output: str
    expected_final_state: MockBackendState


@pytest.mark.parametrize(
    "case",
    [
        ComponentPullWalkCase(
            case_name="walk_drains_chained_board",
            routing=CHAINED_ROUTING,
            initial_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="Backlog",
                        priority="a1",
                        token=None,
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-4",
                        state="In Progress",
                        priority="a1",
                        token=None,
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-5",
                        state="In Work",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-6",
                        state="In Progress",
                        priority="a2",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
            expected_output="ticket-5\nticket-2\nticket-4\nticket-3\n",
            expected_final_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Work",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Progress",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-4",
                        state="In Work",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-5",
                        state="Done",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-6",
                        state="In Progress",
                        priority="a2",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        ),
        ComponentPullWalkCase(
            case_name="walk_at_limit_moves_nothing",
            routing=SKIP_IN_WORK_ROUTING,
            initial_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Progress",
                        priority="a2",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-4",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                ),
                unadopted=(),
            ),
            expected_output="",
            expected_final_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Progress",
                        priority="a2",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-4",
                        state="Backlog",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                ),
                unadopted=(),
            ),
        ),
        ComponentPullWalkCase(
            case_name="walk_skips_claimed_done_ticket",
            routing=SKIP_IN_WORK_ROUTING,
            initial_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token="token-ticket-1",
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="Backlog",
                        priority="a1",
                        token=None,
                        finished=True,
                    ),
                ),
                unadopted=(),
            ),
            expected_output="ticket-2\n",
            expected_final_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token="token-ticket-1",
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        ),
        ComponentPullWalkCase(
            case_name="walk_moves_nothing_when_only_candidate_is_claimed",
            routing=SKIP_IN_WORK_ROUTING,
            initial_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token="token-ticket-1",
                        finished=True,
                    ),
                ),
                unadopted=(),
            ),
            expected_output="",
            expected_final_state=MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Backlog",
                        priority="a0",
                        token="token-ticket-1",
                        finished=True,
                    ),
                ),
                unadopted=(),
            ),
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_component_pull_walk(
    hook_command: HookCommand,
    isolated_filesystem: IsolatedFilesystem,
    case: ComponentPullWalkCase,
) -> None:
    # GIVEN the mock backend holding the case's board
    with isolated_filesystem():
        hooks = write_mock_backend_with_describe(
            hook_command, case.initial_state, DESCRIBE_VIEW, case.routing
        )

        # WHEN the operator pulls
        pull_result = CliRunner().invoke(
            cli,
            ["pull"],
            env={
                **os.environ,
                "DESCRIBE_HOOK": hooks.describe,
                "COUNT_HOOK": hooks.count,
                "LIST_DONE_HOOK": hooks.list_done,
                "SYSTEM_MOVE_HOOK": hooks.system_move,
            },
        )

        # THEN the pull succeeds and prints the moved tickets in order
        assert pull_result.exception is None
        assert pull_result.output == case.expected_output

        # AND the mock backend holds the expected final state
        assert read_mock_backend_state() == case.expected_final_state


def test_component_continue_returns_done_ticket_to_work(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding a done ticket and a full In Work
    with isolated_filesystem():
        hooks = write_mock_backend_with_describe(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-3",
                        state="In Work",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-4",
                        state="In Work",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-5",
                        state="In Work",
                        priority="a2",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
            DESCRIBE_VIEW,
            CHAINED_ROUTING,
        )

        # WHEN the worker claims the top ticket from In Progress
        claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "In Progress", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claim returns the done ticket-1 and its token
        assert claim_result.exception is None
        assert claim_result.output == "ticket-1\n"

        # WHEN the worker continues ticket-1
        continue_result = CliRunner().invoke(
            cli,
            ["continue", "ticket-1", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "CONTINUE_HOOK": hooks.continue_ticket,
            },
        )

        # THEN the continue succeeds and prints ticket-1
        assert continue_result.exception is None
        assert continue_result.output == "ticket-1\n"

        # WHEN the worker finishes ticket-1 with the same token
        finish_result = CliRunner().invoke(
            cli,
            ["finish", "ticket-1", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "DESCRIBE_HOOK": hooks.describe,
                "COUNT_HOOK": hooks.count,
                "GET_STATE_HOOK": hooks.get_state,
                "FINISH_HOOK": hooks.finish,
                "SYSTEM_MOVE_HOOK": hooks.system_move,
                "LIST_DONE_HOOK": hooks.list_done,
            },
        )

        # THEN the finish succeeds and prints ticket-1
        assert finish_result.exception is None
        assert finish_result.output == "ticket-1\n"

        # AND the mock backend holds ticket-1 done in In Progress
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="In Progress",
                    priority="a0",
                    token=None,
                    finished=True,
                ),
                MockBackendTicket(
                    ticket_id="ticket-2",
                    state="In Progress",
                    priority="a1",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-3",
                    state="In Work",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-4",
                    state="In Work",
                    priority="a1",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-5",
                    state="In Work",
                    priority="a2",
                    token=None,
                    finished=False,
                ),
            ),
            unadopted=(),
        )


def test_component_claim_picks_higher_priority_wait_ticket_over_done_ticket(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding a wait ticket ahead of a done ticket
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-2",
                        state="In Progress",
                        priority="a1",
                        token=None,
                        finished=True,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the worker claims the top ticket from In Progress
        claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "In Progress", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claim returns the higher-priority wait ticket
        assert claim_result.exception is None
        assert claim_result.output == "ticket-1\n"

        # AND the mock backend holds the done ticket still unclaimed
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="In Progress",
                    priority="a0",
                    token="token-ticket-1",
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-2",
                    state="In Progress",
                    priority="a1",
                    token=None,
                    finished=True,
                ),
            ),
            unadopted=(),
        )


def test_component_continue_without_claim_fails(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding one done unclaimed ticket
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="In Progress",
                        priority="a0",
                        token=None,
                        finished=True,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the worker continues ticket-1 with a token
        continue_result = CliRunner().invoke(
            cli,
            ["continue", "ticket-1", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "CONTINUE_HOOK": hooks.continue_ticket,
            },
        )

        # THEN the continue exits 1 with no output
        assert isinstance(continue_result.exception, SystemExit)
        assert continue_result.exit_code == 1
        assert continue_result.output == (
            "CONTINUE_HOOK failed with exit code 1: hook wrote nothing to stderr\n"
        )

        # AND the mock backend is unchanged
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="In Progress",
                    priority="a0",
                    token=None,
                    finished=True,
                ),
            ),
            unadopted=(),
        )


def test_component_finish_in_terminal_state_stays_done(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN the mock backend holding one ticket in Done
    with isolated_filesystem():
        hooks = write_mock_backend(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-1",
                        state="Done",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
        )

        # WHEN the worker claims the top ticket from Done
        claim_result = CliRunner().invoke(
            cli,
            ["claim-ticket", "Done", next_claim_file()],
            env={
                **os.environ,
                "CLAIM_TICKET_HOOK": hooks.claim_ticket,
            },
        )

        # THEN the claim prints ticket-1, token in the claim file
        assert claim_result.exception is None
        assert claim_result.output == "ticket-1\n"

        # WHEN the worker finishes ticket-1
        finish_result = CliRunner().invoke(
            cli,
            ["finish", "ticket-1", "-"],
            input="token-ticket-1\n",
            env={
                **os.environ,
                "DESCRIBE_HOOK": hooks.describe,
                "COUNT_HOOK": hooks.count,
                "GET_STATE_HOOK": hooks.get_state,
                "FINISH_HOOK": hooks.finish,
                "SYSTEM_MOVE_HOOK": hooks.system_move,
                "LIST_DONE_HOOK": hooks.list_done,
            },
        )

        # THEN the finish succeeds and prints ticket-1
        assert finish_result.exception is None
        assert finish_result.output == "ticket-1\n"

        # WHEN the operator reads the state of ticket-1 and counts Done
        state_result = CliRunner().invoke(
            cli,
            ["get-state", "ticket-1"],
            env={
                **os.environ,
                "GET_STATE_HOOK": hooks.get_state,
            },
        )
        count_result = CliRunner().invoke(
            cli,
            ["count", "Done"],
            env={
                **os.environ,
                "COUNT_HOOK": hooks.count,
            },
        )

        # THEN the ticket is still in Done and Done holds one ticket
        assert state_result.exception is None
        assert state_result.output == "Done\n"
        assert count_result.exception is None
        assert count_result.output == "count = 1\n"

        # AND the mock backend holds ticket-1 done in Done
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-1",
                    state="Done",
                    priority="a0",
                    token=None,
                    finished=True,
                ),
            ),
            unadopted=(),
        )


BOTTLENECK_DESCRIBE_VIEW = """states = ["Options", "Backlog", "Bottleneck", "Review", "Done"]

[wip_limits]
Options = inf
Backlog = 3
Bottleneck = 1
Review = 3
Done = inf
"""

# One ticket needs the bottleneck state; the other
# bypasses it entirely on its route.
BOTTLENECK_ROUTING = MockRouting(
    default_route=("Options", "Backlog", "Bottleneck", "Review", "Done"),
    per_ticket={
        "ticket-bypass": ("Options", "Backlog", "Review", "Done"),
    },
)

# Two tickets pass through the same states in
# genuinely different orders.
DIFFERENT_SEQUENCES_ROUTING = MockRouting(
    default_route=("Options", "Backlog", "Review", "Done"),
    per_ticket={
        "ticket-early": ("Options", "Review", "Backlog", "Done"),
    },
)


def _claim_and_finish(hooks: MockBackendHooks, state: str, ticket_id: str) -> None:
    claim_result = CliRunner().invoke(
        cli,
        ["claim-ticket", state, next_claim_file()],
        env={
            **os.environ,
            "CLAIM_TICKET_HOOK": hooks.claim_ticket,
        },
    )
    assert claim_result.exception is None
    assert claim_result.output == (f"{ticket_id}\n")
    finish_result = CliRunner().invoke(
        cli,
        ["finish", ticket_id, "-"],
        input=f"token-{ticket_id}\n",
        env={
            **os.environ,
            "DESCRIBE_HOOK": hooks.describe,
            "COUNT_HOOK": hooks.count,
            "GET_STATE_HOOK": hooks.get_state,
            "FINISH_HOOK": hooks.finish,
            "SYSTEM_MOVE_HOOK": hooks.system_move,
            "LIST_DONE_HOOK": hooks.list_done,
        },
    )
    assert finish_result.exception is None
    assert finish_result.output == f"{ticket_id}\n"


def _assert_count(hooks: MockBackendHooks, state: str, expected: int) -> None:
    count_result = CliRunner().invoke(
        cli,
        ["count", state],
        env={
            **os.environ,
            "COUNT_HOOK": hooks.count,
        },
    )
    assert count_result.exception is None
    assert count_result.output == f"count = {expected}\n"


def _assert_state(hooks: MockBackendHooks, ticket_id: str, expected: str) -> None:
    state_result = CliRunner().invoke(
        cli,
        ["get-state", ticket_id],
        env={
            **os.environ,
            "GET_STATE_HOOK": hooks.get_state,
        },
    )
    assert state_result.exception is None
    assert state_result.output == f"{expected}\n"


def test_component_bottleneck_bypass(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN a board with a bottleneck state only one ticket needs
    with isolated_filesystem():
        hooks = write_mock_backend_with_describe(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-needs",
                        state="Options",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-bypass",
                        state="Options",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
            BOTTLENECK_DESCRIBE_VIEW,
            BOTTLENECK_ROUTING,
        )

        # WHEN both tickets are worked through Options
        _claim_and_finish(hooks, "Options", "ticket-needs")
        _claim_and_finish(hooks, "Options", "ticket-bypass")

        # THEN both wait in Backlog
        _assert_count(hooks, "Backlog", 2)

        # WHEN the ticket that needs the bottleneck is worked in Backlog
        _claim_and_finish(hooks, "Backlog", "ticket-needs")

        # THEN it stops at the bottleneck
        _assert_state(hooks, "ticket-needs", "Bottleneck")
        _assert_count(hooks, "Bottleneck", 1)

        # WHEN the bypass ticket is worked in Backlog
        _claim_and_finish(hooks, "Backlog", "ticket-bypass")

        # THEN it passes the bottleneck by: it is in Review and
        # the bottleneck still counts only the ticket that needs it
        _assert_state(hooks, "ticket-bypass", "Review")
        _assert_count(hooks, "Bottleneck", 1)
        _assert_count(hooks, "Review", 1)

        # WHEN the bottleneck ticket is worked
        _claim_and_finish(hooks, "Bottleneck", "ticket-needs")

        # THEN it joins the bypass ticket in Review
        _assert_count(hooks, "Bottleneck", 0)
        _assert_count(hooks, "Review", 2)

        # WHEN both tickets are worked in Review
        _claim_and_finish(hooks, "Review", "ticket-needs")
        _claim_and_finish(hooks, "Review", "ticket-bypass")

        # THEN both are in Done
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-needs",
                    state="Done",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-bypass",
                    state="Done",
                    priority="a1",
                    token=None,
                    finished=False,
                ),
            ),
            unadopted=(),
        )


def test_component_different_sequences(
    hook_command: HookCommand, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN two tickets whose routes order the same states differently
    with isolated_filesystem():
        hooks = write_mock_backend_with_describe(
            hook_command,
            MockBackendState(
                tickets=(
                    MockBackendTicket(
                        ticket_id="ticket-normal",
                        state="Options",
                        priority="a0",
                        token=None,
                        finished=False,
                    ),
                    MockBackendTicket(
                        ticket_id="ticket-early",
                        state="Options",
                        priority="a1",
                        token=None,
                        finished=False,
                    ),
                ),
                unadopted=(),
            ),
            BOTTLENECK_DESCRIBE_VIEW,
            DIFFERENT_SEQUENCES_ROUTING,
        )

        # WHEN both tickets are worked through Options
        _claim_and_finish(hooks, "Options", "ticket-normal")
        _claim_and_finish(hooks, "Options", "ticket-early")

        # THEN the normal ticket waits in Backlog and the early
        # ticket goes to Review first
        _assert_state(hooks, "ticket-normal", "Backlog")
        _assert_state(hooks, "ticket-early", "Review")

        # WHEN the early ticket is worked in Review
        _claim_and_finish(hooks, "Review", "ticket-early")

        # THEN it continues to Backlog, its next state
        _assert_state(hooks, "ticket-early", "Backlog")

        # WHEN the normal ticket is worked in Backlog
        _claim_and_finish(hooks, "Backlog", "ticket-normal")

        # THEN it continues to Review
        _assert_state(hooks, "ticket-normal", "Review")

        # WHEN both tickets are worked to the end of their routes
        _claim_and_finish(hooks, "Backlog", "ticket-early")
        _claim_and_finish(hooks, "Review", "ticket-normal")

        # THEN both are in Done
        assert read_mock_backend_state() == MockBackendState(
            tickets=(
                MockBackendTicket(
                    ticket_id="ticket-normal",
                    state="Done",
                    priority="a0",
                    token=None,
                    finished=False,
                ),
                MockBackendTicket(
                    ticket_id="ticket-early",
                    state="Done",
                    priority="a1",
                    token=None,
                    finished=False,
                ),
            ),
            unadopted=(),
        )
