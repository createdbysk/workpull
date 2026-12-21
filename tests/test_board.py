"""Tests for workpull board, through Click's runner."""

import os
from pathlib import Path
from typing import NamedTuple, TypedDict

import pytest
from click.testing import CliRunner, Result
from collections.abc import Callable

from workpull.cli import HookResult, cli

from conftest import IsolatedFilesystem

NOW = "2026-12-10T12:00:00.000000Z"

RunBoard = Callable[[dict[str, str], dict[str, HookResult], list[str]], Result]
NormalizeHelp = Callable[[str], str]


class HelpOutcome(TypedDict):
    exit_code: int
    help_text: str


class BoardOutcome(TypedDict, total=False):
    exit_code: int
    output: str


DESCRIBE_TEXT = """states = ["Options", "Backlog", "In Progress", "Done"]
swimlanes = ["Standard", "Expedite"]
default_lane = "Standard"
expedite_lane = "Expedite"
[wip_limits]
Options = inf
Backlog = 2
"In Progress" = 1
Done = inf
[lane_limits]
Standard = 3
Expedite = 1
"""

COUNTS_TEXT = {
    "Options": 'count = 1\nlanes = {"Standard" = 1, "Expedite" = 0}\n',
    "Backlog": 'count = 2\nlanes = {"Standard" = 2, "Expedite" = 0}\n',
    "In Progress": 'count = 1\nlanes = {"Standard" = 1, "Expedite" = 1}\n',
    "Done": 'count = 0\nlanes = {"Standard" = 0, "Expedite" = 0}\n',
}

LISTS_TEXT = {
    "Options": '[[tickets]]\nid = "10"\nsubstate = "wait"\nlane = "Standard"\n',
    "Backlog": (
        '[[tickets]]\nid = "20"\nsubstate = "wait"\nlane = "Standard"\n'
        '[[tickets]]\nid = "21"\nsubstate = "done"\nlane = "Standard"\n'
    ),
    "In Progress": (
        '[[tickets]]\nid = "30"\nsubstate = "in_work"\nlane = "Standard"\n'
        '[[tickets]]\nid = "31"\nsubstate = "done"\nlane = "Expedite"\n'
    ),
    "Done": '[[tickets]]\nid = "41"\nsubstate = "done"\nlane = "Standard"\n',
}

EXPECTED_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Workpull board</title>
<style>
table.board { border-collapse: collapse; }
table.board th, table.board td { border: 1px solid #888; padding: 4px; vertical-align: top; }
th.at-limit { background: #f8d7da; }
.substate-name { font-weight: bold; }
.substate ul { margin: 0; padding-left: 16px; }
.collapse-toggle { margin-right: 4px; }
th.collapsed, td.collapsed { width: 1%; }
td.collapsed .substate { display: none; }
.age { color: #666; }
</style>
</head>
<body>
<table class="board">
<thead>
<tr><th class="corner"></th><th class="state collapsible" data-state="Options"><button type="button" class="collapse-toggle" aria-expanded="true" aria-label="Collapse or expand the Options column">-</button>Options <span class="wip">1/inf</span></th><th class="state at-limit">Backlog <span class="wip">2/2</span></th><th class="state at-limit">In Progress <span class="wip">1/1</span></th><th class="state collapsible" data-state="Done"><button type="button" class="collapse-toggle" aria-expanded="true" aria-label="Collapse or expand the Done column">-</button>Done <span class="wip">0/inf</span></th></tr>
</thead>
<tbody>
<tr><th class="lane at-limit">Standard <span class="wip">3/3</span></th><td class="collapsible" data-state="Options"><div class="substate wait"><span class="substate-name">wait</span><ul><li>10</li></ul></div></td><td><div class="substate wait"><span class="substate-name">wait</span><ul><li>20</li></ul></div><div class="substate done"><span class="substate-name">done</span><ul><li>21</li></ul></div></td><td><div class="substate in-work"><span class="substate-name">in work</span><ul><li>30</li></ul></div></td><td class="collapsible" data-state="Done"><div class="substate done"><span class="substate-name">done</span><ul><li>41</li></ul></div></td></tr>
<tr><th class="lane at-limit">Expedite <span class="wip">1/1</span></th><td class="collapsible" data-state="Options"></td><td></td><td><div class="substate done"><span class="substate-name">done</span><ul><li>31</li></ul></div></td><td class="collapsible" data-state="Done"></td></tr>
</tbody>
</table>
<script>
(function () {
  var buttons = document.querySelectorAll(".collapse-toggle");
  function setCollapsed(state, collapsed) {
    document.querySelectorAll("[data-state]").forEach(function (cell) {
      if (cell.dataset.state === state) {
        cell.classList.toggle("collapsed", collapsed);
      }
    });
  }
  buttons.forEach(function (button) {
    var state = button.closest("th").dataset.state;
    var key = "workpull-board-collapsed:" + state;
    function apply(collapsed) {
      setCollapsed(state, collapsed);
      button.setAttribute("aria-expanded", String(!collapsed));
      button.textContent = collapsed ? "+" : "-";
    }
    var stored = null;
    try {
      stored = window.localStorage.getItem(key);
    } catch (error) {
      stored = null;
    }
    apply(stored === "collapsed");
    button.addEventListener("click", function () {
      var collapsed = button.getAttribute("aria-expanded") === "true";
      apply(collapsed);
      try {
        window.localStorage.setItem(key, collapsed ? "collapsed" : "expanded");
      } catch (error) {}
    });
  });
})();
</script>
</body>
</html>"""


def board_outcome(result: Result) -> BoardOutcome:
    outcome: BoardOutcome = {"exit_code": result.exit_code}
    outcome["output"] = result.stdout.strip()
    return outcome


@pytest.fixture
def run_board(runner: CliRunner) -> RunBoard:
    def _run(
        env: dict[str, str], hook_results: dict[str, HookResult], args: list[str]
    ) -> Result:
        def _fake_run_hook(hook: str, hook_env: dict[str, str]) -> HookResult:
            if hook == env.get("DESCRIBE_HOOK"):
                return hook_results["describe"]
            if hook == env.get("COUNT_HOOK"):
                return hook_results["count:" + hook_env["WORKPULL_STATE"]]
            if hook == env.get("LIST_STATE_HOOK"):
                # List-state is a read hook: its whole
                # environment is the state, no timestamp
                # (design 029).
                assert hook_env == {"WORKPULL_STATE": hook_env["WORKPULL_STATE"]}
                return hook_results["list:" + hook_env["WORKPULL_STATE"]]
            return HookResult(1, "", "")

        return runner.invoke(
            cli,
            args,
            env=env,
            obj={"run_hook": _fake_run_hook, "clock": lambda: NOW},
        )

    return _run


def board_env() -> dict[str, str]:
    env = dict(os.environ)
    env["DESCRIBE_HOOK"] = "describe-hook"
    env["COUNT_HOOK"] = "count-hook"
    env["LIST_STATE_HOOK"] = "list-state-hook"
    return env


def board_hook_results(
    describe_text: str,
    counts_text: dict[str, str],
    lists_text: dict[str, str],
) -> dict[str, HookResult]:
    results: dict[str, HookResult] = {"describe": HookResult(0, describe_text, "")}
    for state, text in counts_text.items():
        results["count:" + state] = HookResult(0, text, "")
    for state, text in lists_text.items():
        results["list:" + state] = HookResult(0, text, "")
    return results


def test_board_help(runner: CliRunner, normalize_help: NormalizeHelp) -> None:
    # GIVEN
    expected: HelpOutcome = {
        "exit_code": 0,
        "help_text": normalize_help("""Usage: cli board [OPTIONS]

            Render the board as HTML, or as a JSON data model.

            Options:
              --format [html|json]  html renders the static page (deprecated); json prints the board data model a client renders its own view from.
              --css FILE  Use the file's contents as the page's style, instead of the default.
              --help  Show this message and exit.
            """),
    }
    # WHEN
    result = runner.invoke(cli, ["board", "--help"])
    # THEN
    actual: HelpOutcome = {
        "exit_code": result.exit_code,
        "help_text": normalize_help(result.output),
    }
    assert expected == actual


def test_board_happy_path(run_board: RunBoard) -> None:
    # GIVEN
    expected: BoardOutcome = {"exit_code": 0, "output": EXPECTED_PAGE}
    # WHEN
    result = run_board(
        board_env(),
        board_hook_results(DESCRIBE_TEXT, COUNTS_TEXT, LISTS_TEXT),
        ["board"],
    )
    # THEN
    assert result.exception is None
    actual: BoardOutcome = board_outcome(result)
    assert expected == actual


def test_board_without_swimlanes(run_board: RunBoard) -> None:
    # GIVEN
    describe_text = """states = ["Backlog", "Done"]
[wip_limits]
Backlog = 2
Done = inf
"""
    counts_text = {"Backlog": "count = 1\n", "Done": "count = 0\n"}
    lists_text = {
        "Backlog": '[[tickets]]\nid = "7"\nsubstate = "wait"\n',
        "Done": "tickets = []\n",
    }
    expected: BoardOutcome = {
        "exit_code": 0,
        "output": """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Workpull board</title>
<style>
table.board { border-collapse: collapse; }
table.board th, table.board td { border: 1px solid #888; padding: 4px; vertical-align: top; }
th.at-limit { background: #f8d7da; }
.substate-name { font-weight: bold; }
.substate ul { margin: 0; padding-left: 16px; }
.collapse-toggle { margin-right: 4px; }
th.collapsed, td.collapsed { width: 1%; }
td.collapsed .substate { display: none; }
.age { color: #666; }
</style>
</head>
<body>
<table class="board">
<thead>
<tr><th class="state">Backlog <span class="wip">1/2</span></th><th class="state collapsible" data-state="Done"><button type="button" class="collapse-toggle" aria-expanded="true" aria-label="Collapse or expand the Done column">-</button>Done <span class="wip">0/inf</span></th></tr>
</thead>
<tbody>
<tr><td><div class="substate wait"><span class="substate-name">wait</span><ul><li>7</li></ul></div></td><td class="collapsible" data-state="Done"></td></tr>
</tbody>
</table>
<script>
(function () {
  var buttons = document.querySelectorAll(".collapse-toggle");
  function setCollapsed(state, collapsed) {
    document.querySelectorAll("[data-state]").forEach(function (cell) {
      if (cell.dataset.state === state) {
        cell.classList.toggle("collapsed", collapsed);
      }
    });
  }
  buttons.forEach(function (button) {
    var state = button.closest("th").dataset.state;
    var key = "workpull-board-collapsed:" + state;
    function apply(collapsed) {
      setCollapsed(state, collapsed);
      button.setAttribute("aria-expanded", String(!collapsed));
      button.textContent = collapsed ? "+" : "-";
    }
    var stored = null;
    try {
      stored = window.localStorage.getItem(key);
    } catch (error) {
      stored = null;
    }
    apply(stored === "collapsed");
    button.addEventListener("click", function () {
      var collapsed = button.getAttribute("aria-expanded") === "true";
      apply(collapsed);
      try {
        window.localStorage.setItem(key, collapsed ? "collapsed" : "expanded");
      } catch (error) {}
    });
  });
})();
</script>
</body>
</html>""",
    }
    # WHEN
    result = run_board(
        board_env(),
        board_hook_results(describe_text, counts_text, lists_text),
        ["board"],
    )
    # THEN
    assert result.exception is None
    actual: BoardOutcome = board_outcome(result)
    assert expected == actual


def test_board_missing_list_state_hook(run_board: RunBoard) -> None:
    # GIVEN
    expected: BoardOutcome = {"exit_code": 2, "output": ""}
    # WHEN
    env = board_env()
    env.pop("LIST_STATE_HOOK", None)
    result = run_board(
        env,
        board_hook_results(DESCRIBE_TEXT, COUNTS_TEXT, LISTS_TEXT),
        ["board"],
    )
    # THEN
    actual: BoardOutcome = board_outcome(result)
    assert expected == actual


def test_board_failing_list_state_hook(run_board: RunBoard) -> None:
    # GIVEN
    expected: BoardOutcome = {"exit_code": 3, "output": ""}
    # WHEN
    results = board_hook_results(DESCRIBE_TEXT, COUNTS_TEXT, LISTS_TEXT)
    results["list:Backlog"] = HookResult(3, "", "")
    result = run_board(board_env(), results, ["board"])
    # THEN
    actual: BoardOutcome = board_outcome(result)
    assert expected == actual


def test_board_invalid_list_state_toml(run_board: RunBoard) -> None:
    # GIVEN
    expected: BoardOutcome = {"exit_code": 2, "output": ""}
    # WHEN
    results = board_hook_results(DESCRIBE_TEXT, COUNTS_TEXT, LISTS_TEXT)
    results["list:Backlog"] = HookResult(0, "tickets = [\n", "")
    result = run_board(board_env(), results, ["board"])
    # THEN
    actual: BoardOutcome = board_outcome(result)
    assert expected == actual


class ListStateInvalidCase(NamedTuple):
    case_name: str
    hook_stdout: str


def _invalid_case_id(case: ListStateInvalidCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        ListStateInvalidCase(
            case_name="missing_tickets",
            hook_stdout="count = 1\n",
        ),
        ListStateInvalidCase(
            case_name="extra_key",
            hook_stdout="tickets = []\nextra = 1\n",
        ),
        ListStateInvalidCase(
            case_name="tickets_not_a_list",
            hook_stdout="tickets = 1\n",
        ),
        ListStateInvalidCase(
            case_name="entry_missing_substate",
            hook_stdout='[[tickets]]\nid = "1"\nlane = "Standard"\n',
        ),
        ListStateInvalidCase(
            case_name="entry_missing_lane",
            hook_stdout='[[tickets]]\nid = "1"\nsubstate = "wait"\n',
        ),
        ListStateInvalidCase(
            case_name="entry_extra_key",
            hook_stdout=(
                '[[tickets]]\nid = "1"\nsubstate = "wait"\n'
                'lane = "Standard"\nextra = 1\n'
            ),
        ),
        ListStateInvalidCase(
            case_name="bad_substate",
            hook_stdout=(
                '[[tickets]]\nid = "1"\nsubstate = "waiting"\n' 'lane = "Standard"\n'
            ),
        ),
        ListStateInvalidCase(
            case_name="duplicate_id",
            hook_stdout=(
                '[[tickets]]\nid = "1"\nsubstate = "wait"\n'
                'lane = "Standard"\n'
                '[[tickets]]\nid = "1"\nsubstate = "done"\n'
                'lane = "Standard"\n'
            ),
        ),
        ListStateInvalidCase(
            case_name="lane_not_declared",
            hook_stdout=(
                '[[tickets]]\nid = "1"\nsubstate = "wait"\n' 'lane = "Nope"\n'
            ),
        ),
        ListStateInvalidCase(
            case_name="id_empty",
            hook_stdout=(
                '[[tickets]]\nid = ""\nsubstate = "wait"\n' 'lane = "Standard"\n'
            ),
        ),
        ListStateInvalidCase(
            case_name="id_wrong_type",
            hook_stdout=(
                '[[tickets]]\nid = 1\nsubstate = "wait"\n' 'lane = "Standard"\n'
            ),
        ),
        ListStateInvalidCase(
            case_name="substate_wrong_type",
            hook_stdout=('[[tickets]]\nid = "1"\nsubstate = 1\n' 'lane = "Standard"\n'),
        ),
        ListStateInvalidCase(
            case_name="entry_bad_entered",
            hook_stdout=(
                '[[tickets]]\nid = "1"\nsubstate = "wait"\n'
                'lane = "Standard"\nentered = "yesterday"\n'
            ),
        ),
        ListStateInvalidCase(
            case_name="entry_entered_wrong_type",
            hook_stdout=(
                '[[tickets]]\nid = "1"\nsubstate = "wait"\n'
                'lane = "Standard"\nentered = 1\n'
            ),
        ),
        ListStateInvalidCase(
            case_name="entry_not_a_table",
            hook_stdout='tickets = ["1"]\n',
        ),
    ],
    ids=_invalid_case_id,
)
def test_board_invalid_list_state_output(
    run_board: RunBoard, case: ListStateInvalidCase
) -> None:
    # GIVEN
    expected: BoardOutcome = {"exit_code": 2, "output": ""}
    # WHEN
    results = board_hook_results(DESCRIBE_TEXT, COUNTS_TEXT, LISTS_TEXT)
    results["list:Backlog"] = HookResult(0, case.hook_stdout, "")
    result = run_board(board_env(), results, ["board"])
    # THEN
    actual: BoardOutcome = board_outcome(result)
    assert expected == actual


class ListStateUnknownKeyCase(NamedTuple):
    case_name: str
    hook_stdout: str
    expected_output: str


def _unknown_key_case_id(case: ListStateUnknownKeyCase) -> str:
    return case.case_name


@pytest.mark.parametrize(
    "case",
    [
        ListStateUnknownKeyCase(
            case_name="extra_key",
            hook_stdout="tickets = []\nextra = 1\n",
            expected_output=(
                "invalid list-state output: expected tickets; " "unknown key: 'extra'\n"
            ),
        ),
        ListStateUnknownKeyCase(
            case_name="entry_extra_key",
            hook_stdout=(
                '[[tickets]]\nid = "1"\nsubstate = "wait"\n'
                'lane = "Standard"\nextra = 1\n'
            ),
            expected_output=(
                "invalid list-state output: expected id, substate, "
                "lane; unknown key: 'extra'\n"
            ),
        ),
    ],
    ids=_unknown_key_case_id,
)
def test_board_list_state_unknown_keys_are_named(
    run_board: RunBoard, case: ListStateUnknownKeyCase
) -> None:
    # GIVEN
    expected: BoardOutcome = {"exit_code": 2, "output": ""}
    # WHEN
    results = board_hook_results(DESCRIBE_TEXT, COUNTS_TEXT, LISTS_TEXT)
    results["list:Backlog"] = HookResult(0, case.hook_stdout, "")
    result = run_board(board_env(), results, ["board"])
    # THEN
    actual: BoardOutcome = board_outcome(result)
    assert expected == actual
    assert result.output == case.expected_output


def test_board_escapes_ticket_ids(run_board: RunBoard) -> None:
    # GIVEN
    expected: BoardOutcome = {
        "exit_code": 0,
        "output": """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Workpull board</title>
<style>
table.board { border-collapse: collapse; }
table.board th, table.board td { border: 1px solid #888; padding: 4px; vertical-align: top; }
th.at-limit { background: #f8d7da; }
.substate-name { font-weight: bold; }
.substate ul { margin: 0; padding-left: 16px; }
.collapse-toggle { margin-right: 4px; }
th.collapsed, td.collapsed { width: 1%; }
td.collapsed .substate { display: none; }
.age { color: #666; }
</style>
</head>
<body>
<table class="board">
<thead>
<tr><th class="corner"></th><th class="state collapsible" data-state="Options"><button type="button" class="collapse-toggle" aria-expanded="true" aria-label="Collapse or expand the Options column">-</button>Options <span class="wip">1/inf</span></th><th class="state at-limit">Backlog <span class="wip">2/2</span></th><th class="state at-limit">In Progress <span class="wip">1/1</span></th><th class="state collapsible" data-state="Done"><button type="button" class="collapse-toggle" aria-expanded="true" aria-label="Collapse or expand the Done column">-</button>Done <span class="wip">0/inf</span></th></tr>
</thead>
<tbody>
<tr><th class="lane at-limit">Standard <span class="wip">3/3</span></th><td class="collapsible" data-state="Options"><div class="substate wait"><span class="substate-name">wait</span><ul><li>10</li></ul></div></td><td><div class="substate wait"><span class="substate-name">wait</span><ul><li>&lt;script&gt;alert(1)&lt;/script&gt;</li></ul></div><div class="substate done"><span class="substate-name">done</span><ul><li>21</li></ul></div></td><td><div class="substate in-work"><span class="substate-name">in work</span><ul><li>30</li></ul></div></td><td class="collapsible" data-state="Done"><div class="substate done"><span class="substate-name">done</span><ul><li>41</li></ul></div></td></tr>
<tr><th class="lane at-limit">Expedite <span class="wip">1/1</span></th><td class="collapsible" data-state="Options"></td><td></td><td><div class="substate done"><span class="substate-name">done</span><ul><li>31</li></ul></div></td><td class="collapsible" data-state="Done"></td></tr>
</tbody>
</table>
<script>
(function () {
  var buttons = document.querySelectorAll(".collapse-toggle");
  function setCollapsed(state, collapsed) {
    document.querySelectorAll("[data-state]").forEach(function (cell) {
      if (cell.dataset.state === state) {
        cell.classList.toggle("collapsed", collapsed);
      }
    });
  }
  buttons.forEach(function (button) {
    var state = button.closest("th").dataset.state;
    var key = "workpull-board-collapsed:" + state;
    function apply(collapsed) {
      setCollapsed(state, collapsed);
      button.setAttribute("aria-expanded", String(!collapsed));
      button.textContent = collapsed ? "+" : "-";
    }
    var stored = null;
    try {
      stored = window.localStorage.getItem(key);
    } catch (error) {
      stored = null;
    }
    apply(stored === "collapsed");
    button.addEventListener("click", function () {
      var collapsed = button.getAttribute("aria-expanded") === "true";
      apply(collapsed);
      try {
        window.localStorage.setItem(key, collapsed ? "collapsed" : "expanded");
      } catch (error) {}
    });
  });
})();
</script>
</body>
</html>""",
    }
    # WHEN
    lists_text = dict(LISTS_TEXT)
    lists_text["Backlog"] = (
        '[[tickets]]\nid = "<script>alert(1)</script>"\n'
        'substate = "wait"\nlane = "Standard"\n'
        '[[tickets]]\nid = "21"\nsubstate = "done"\nlane = "Standard"\n'
    )
    result = run_board(
        board_env(),
        board_hook_results(DESCRIBE_TEXT, COUNTS_TEXT, lists_text),
        ["board"],
    )
    # THEN
    assert result.exception is None
    actual: BoardOutcome = board_outcome(result)
    assert expected == actual


def test_board_custom_css(
    run_board: RunBoard,
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    custom_style = "body { background: black; }"
    expected: BoardOutcome = {
        "exit_code": 0,
        "output": EXPECTED_PAGE.replace(
            """table.board { border-collapse: collapse; }
table.board th, table.board td { border: 1px solid #888; padding: 4px; vertical-align: top; }
th.at-limit { background: #f8d7da; }
.substate-name { font-weight: bold; }
.substate ul { margin: 0; padding-left: 16px; }
.collapse-toggle { margin-right: 4px; }
th.collapsed, td.collapsed { width: 1%; }
td.collapsed .substate { display: none; }
.age { color: #666; }""",
            custom_style,
        ),
    }
    # WHEN
    with isolated_filesystem():
        Path("custom.css").write_text(custom_style)
        result = run_board(
            board_env(),
            board_hook_results(DESCRIBE_TEXT, COUNTS_TEXT, LISTS_TEXT),
            ["board", "--css", "custom.css"],
        )
    # THEN
    assert result.exception is None
    actual: BoardOutcome = board_outcome(result)
    assert expected == actual


def test_board_invalid_css_encoding(
    run_board: RunBoard,
    isolated_filesystem: IsolatedFilesystem,
) -> None:
    # GIVEN
    expected: BoardOutcome = {"exit_code": 2, "output": ""}
    # WHEN
    with isolated_filesystem():
        Path("custom.css").write_bytes(b"\xff\xfebody { background: black; }")
        result = run_board(
            board_env(),
            board_hook_results(DESCRIBE_TEXT, COUNTS_TEXT, LISTS_TEXT),
            ["board", "--css", "custom.css"],
        )
    # THEN
    actual: BoardOutcome = board_outcome(result)
    assert expected == actual


def test_board_lane_on_laneless_board(run_board: RunBoard) -> None:
    # GIVEN
    describe_text = """states = ["Backlog", "Done"]
[wip_limits]
Backlog = 2
Done = inf
"""
    counts_text = {"Backlog": "count = 1\n", "Done": "count = 0\n"}
    lists_text = {
        "Backlog": ('[[tickets]]\nid = "7"\nsubstate = "wait"\n' 'lane = "Standard"\n'),
        "Done": "tickets = []\n",
    }
    expected: BoardOutcome = {"exit_code": 2, "output": ""}
    # WHEN
    result = run_board(
        board_env(),
        board_hook_results(describe_text, counts_text, lists_text),
        ["board"],
    )
    # THEN
    actual: BoardOutcome = board_outcome(result)
    assert expected == actual


def test_board_with_lane_capacities(run_board: RunBoard) -> None:
    # GIVEN a board declaring dedicated lane capacities
    # and column slack in place of lane limits: the state
    # header counts against the hard cap (limit plus
    # column slack plus lane-mode amounts), and
    # a lane row counts against the sum of its slices
    # (the expedite lane, which has no slice, against 1)
    describe_text = """states = ["Options", "Backlog", "In Progress", "Done"]
swimlanes = ["Bug", "Feature", "Expedite"]
expedite_lane = "Expedite"
[wip_limits]
Options = inf
Backlog = 2
"In Progress" = 2
Done = inf
[lane_capacities.Backlog]
Bug = 1
Feature = 1
[lane_capacities."In Progress"]
Bug = 1
Feature = 1
[slack]
Backlog = 1
"In Progress" = 0

[lane_slack."Backlog"."Bug"]
mode = "column"

[lane_slack."Backlog"."Feature"]
mode = "column"

[lane_slack."In Progress"."Bug"]
mode = "column"

[lane_slack."In Progress"."Feature"]
mode = "column"
"""
    counts_text = {
        "Options": 'count = 0\nlanes = {"Bug" = 0, "Feature" = 0, "Expedite" = 0}\n',
        "Backlog": 'count = 2\nlanes = {"Bug" = 1, "Feature" = 1, "Expedite" = 0}\n',
        "In Progress": 'count = 2\nlanes = {"Bug" = 2, "Feature" = 0, "Expedite" = 1}\n',
        "Done": 'count = 0\nlanes = {"Bug" = 0, "Feature" = 0, "Expedite" = 0}\n',
    }
    lists_text = {
        "Options": "tickets = []\n",
        "Backlog": "tickets = []\n",
        "In Progress": "tickets = []\n",
        "Done": "tickets = []\n",
    }
    expected_page = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Workpull board</title>
<style>
table.board { border-collapse: collapse; }
table.board th, table.board td { border: 1px solid #888; padding: 4px; vertical-align: top; }
th.at-limit { background: #f8d7da; }
.substate-name { font-weight: bold; }
.substate ul { margin: 0; padding-left: 16px; }
.collapse-toggle { margin-right: 4px; }
th.collapsed, td.collapsed { width: 1%; }
td.collapsed .substate { display: none; }
.age { color: #666; }
</style>
</head>
<body>
<table class="board">
<thead>
<tr><th class="corner"></th><th class="state collapsible" data-state="Options"><button type="button" class="collapse-toggle" aria-expanded="true" aria-label="Collapse or expand the Options column">-</button>Options <span class="wip">0/inf</span></th><th class="state">Backlog <span class="wip">2/3</span></th><th class="state at-limit">In Progress <span class="wip">2/2</span></th><th class="state collapsible" data-state="Done"><button type="button" class="collapse-toggle" aria-expanded="true" aria-label="Collapse or expand the Done column">-</button>Done <span class="wip">0/inf</span></th></tr>
</thead>
<tbody>
<tr><th class="lane at-limit">Bug <span class="wip">3/2</span><span class="lane-slack">slack: Backlog column; In Progress column</span></th><td class="collapsible" data-state="Options"></td><td></td><td></td><td class="collapsible" data-state="Done"></td></tr>
<tr><th class="lane">Feature <span class="wip">1/2</span><span class="lane-slack">slack: Backlog column; In Progress column</span></th><td class="collapsible" data-state="Options"></td><td></td><td></td><td class="collapsible" data-state="Done"></td></tr>
<tr><th class="lane at-limit">Expedite <span class="wip">1/1</span></th><td class="collapsible" data-state="Options"></td><td></td><td></td><td class="collapsible" data-state="Done"></td></tr>
</tbody>
</table>
<script>
(function () {
  var buttons = document.querySelectorAll(".collapse-toggle");
  function setCollapsed(state, collapsed) {
    document.querySelectorAll("[data-state]").forEach(function (cell) {
      if (cell.dataset.state === state) {
        cell.classList.toggle("collapsed", collapsed);
      }
    });
  }
  buttons.forEach(function (button) {
    var state = button.closest("th").dataset.state;
    var key = "workpull-board-collapsed:" + state;
    function apply(collapsed) {
      setCollapsed(state, collapsed);
      button.setAttribute("aria-expanded", String(!collapsed));
      button.textContent = collapsed ? "+" : "-";
    }
    var stored = null;
    try {
      stored = window.localStorage.getItem(key);
    } catch (error) {
      stored = null;
    }
    apply(stored === "collapsed");
    button.addEventListener("click", function () {
      var collapsed = button.getAttribute("aria-expanded") === "true";
      apply(collapsed);
      try {
        window.localStorage.setItem(key, collapsed ? "collapsed" : "expanded");
      } catch (error) {}
    });
  });
})();
</script>
</body>
</html>"""
    expected: BoardOutcome = {"exit_code": 0, "output": expected_page}
    # WHEN
    result = run_board(
        board_env(),
        board_hook_results(describe_text, counts_text, lists_text),
        ["board"],
    )
    # THEN
    actual: BoardOutcome = board_outcome(result)
    assert result.exception is None
    assert expected == actual


def test_board_all_finite_limits_have_no_collapse(run_board: RunBoard) -> None:
    # GIVEN every column has a finite WIP limit: no
    # collapse button, no collapsible cells, no script
    describe_text = """states = ["Backlog", "Done"]
[wip_limits]
Backlog = 2
Done = 5
"""
    counts_text = {"Backlog": "count = 1\n", "Done": "count = 0\n"}
    lists_text = {
        "Backlog": '[[tickets]]\nid = "7"\nsubstate = "wait"\n',
        "Done": "tickets = []\n",
    }
    expected: BoardOutcome = {
        "exit_code": 0,
        "output": """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Workpull board</title>
<style>
table.board { border-collapse: collapse; }
table.board th, table.board td { border: 1px solid #888; padding: 4px; vertical-align: top; }
th.at-limit { background: #f8d7da; }
.substate-name { font-weight: bold; }
.substate ul { margin: 0; padding-left: 16px; }
.collapse-toggle { margin-right: 4px; }
th.collapsed, td.collapsed { width: 1%; }
td.collapsed .substate { display: none; }
.age { color: #666; }
</style>
</head>
<body>
<table class="board">
<thead>
<tr><th class="state">Backlog <span class="wip">1/2</span></th><th class="state">Done <span class="wip">0/5</span></th></tr>
</thead>
<tbody>
<tr><td><div class="substate wait"><span class="substate-name">wait</span><ul><li>7</li></ul></div></td><td></td></tr>
</tbody>
</table>
</body>
</html>""",
    }
    # WHEN
    result = run_board(
        board_env(),
        board_hook_results(describe_text, counts_text, lists_text),
        ["board"],
    )
    # THEN
    assert result.exception is None
    actual: BoardOutcome = board_outcome(result)
    assert expected == actual


def test_board_shows_age_in_column(run_board: RunBoard) -> None:
    # GIVEN tickets that entered Backlog at known times
    # (NOW is 2026-12-10T12:00:00Z) and one with no
    # recorded entry: each shows its compact age in the
    # column, the unrecorded one shows none, and a
    # future entry (clock skew) clamps to <1m, and
    # 5m59s floors to 5m
    describe_text = """states = ["Backlog", "Done"]
[wip_limits]
Backlog = 9
Done = inf
"""
    counts_text = {"Backlog": "count = 8\n", "Done": "count = 0\n"}
    lists_text = {
        "Backlog": (
            '[[tickets]]\nid = "1"\nsubstate = "wait"\n'
            'entered = "2026-12-10T11:59:30.000000Z"\n'
            '[[tickets]]\nid = "2"\nsubstate = "wait"\n'
            'entered = "2026-12-10T11:55:00.000000Z"\n'
            '[[tickets]]\nid = "3"\nsubstate = "wait"\n'
            'entered = "2026-12-10T09:00:00.000000Z"\n'
            '[[tickets]]\nid = "4"\nsubstate = "wait"\n'
            'entered = "2026-12-08T12:00:00.000000Z"\n'
            '[[tickets]]\nid = "5"\nsubstate = "wait"\n'
            'entered = "2026-11-19T12:00:00.000000Z"\n'
            '[[tickets]]\nid = "6"\nsubstate = "wait"\n'
            'entered = "2026-12-10T12:05:00.000000Z"\n'
            '[[tickets]]\nid = "7"\nsubstate = "wait"\n'
            '[[tickets]]\nid = "8"\nsubstate = "wait"\n'
            'entered = "2026-12-10T11:54:01.000000Z"\n'
        ),
        "Done": "tickets = []\n",
    }
    expected: BoardOutcome = {
        "exit_code": 0,
        "output": """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Workpull board</title>
<style>
table.board { border-collapse: collapse; }
table.board th, table.board td { border: 1px solid #888; padding: 4px; vertical-align: top; }
th.at-limit { background: #f8d7da; }
.substate-name { font-weight: bold; }
.substate ul { margin: 0; padding-left: 16px; }
.collapse-toggle { margin-right: 4px; }
th.collapsed, td.collapsed { width: 1%; }
td.collapsed .substate { display: none; }
.age { color: #666; }
</style>
</head>
<body>
<table class="board">
<thead>
<tr><th class="state">Backlog <span class="wip">8/9</span></th><th class="state collapsible" data-state="Done"><button type="button" class="collapse-toggle" aria-expanded="true" aria-label="Collapse or expand the Done column">-</button>Done <span class="wip">0/inf</span></th></tr>
</thead>
<tbody>
<tr><td><div class="substate wait"><span class="substate-name">wait</span><ul><li>1 <span class="age" title="entered 2026-12-10T11:59:30.000000Z">&lt;1m</span></li><li>2 <span class="age" title="entered 2026-12-10T11:55:00.000000Z">5m</span></li><li>3 <span class="age" title="entered 2026-12-10T09:00:00.000000Z">3h</span></li><li>4 <span class="age" title="entered 2026-12-08T12:00:00.000000Z">2d</span></li><li>5 <span class="age" title="entered 2026-11-19T12:00:00.000000Z">3w</span></li><li>6 <span class="age" title="entered 2026-12-10T12:05:00.000000Z">&lt;1m</span></li><li>7</li><li>8 <span class="age" title="entered 2026-12-10T11:54:01.000000Z">5m</span></li></ul></div></td><td class="collapsible" data-state="Done"></td></tr>
</tbody>
</table>
<script>
(function () {
  var buttons = document.querySelectorAll(".collapse-toggle");
  function setCollapsed(state, collapsed) {
    document.querySelectorAll("[data-state]").forEach(function (cell) {
      if (cell.dataset.state === state) {
        cell.classList.toggle("collapsed", collapsed);
      }
    });
  }
  buttons.forEach(function (button) {
    var state = button.closest("th").dataset.state;
    var key = "workpull-board-collapsed:" + state;
    function apply(collapsed) {
      setCollapsed(state, collapsed);
      button.setAttribute("aria-expanded", String(!collapsed));
      button.textContent = collapsed ? "+" : "-";
    }
    var stored = null;
    try {
      stored = window.localStorage.getItem(key);
    } catch (error) {
      stored = null;
    }
    apply(stored === "collapsed");
    button.addEventListener("click", function () {
      var collapsed = button.getAttribute("aria-expanded") === "true";
      apply(collapsed);
      try {
        window.localStorage.setItem(key, collapsed ? "collapsed" : "expanded");
      } catch (error) {}
    });
  });
})();
</script>
</body>
</html>""",
    }
    # WHEN
    result = run_board(
        board_env(),
        board_hook_results(describe_text, counts_text, lists_text),
        ["board"],
    )
    # THEN
    assert result.exception is None
    actual: BoardOutcome = board_outcome(result)
    assert expected == actual
