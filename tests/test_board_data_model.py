"""Tests for the board data model (design 042), through Click's runner.

`workpull board --format json` publishes everything core
tracks or derives about the board as one JSON document a
client renders its own view from. HTML stays the default
and is deprecated.
"""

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


class BoardOutcome(TypedDict, total=False):
    exit_code: int
    output: str


# Every declaration at once: capacities with slack,
# lower limits, policies, types, features, a default
# lane and an expedite lane. The live numbers breach
# in every way core can derive: Options is below its
# lower limit, Backlog is over its hard cap with the
# Standard lane over its slice borrowing past the
# slack, and the expedite lane holds two tickets
# against its limit of one.
FULL_DESCRIBE = """states = ["Options", "Backlog", "In Progress", "Done"]
types = ["Feature", "Bugfix"]
swimlanes = ["Standard", "Bug", "Expedite"]
default_lane = "Standard"
expedite_lane = "Expedite"
[wip_limits]
Options = inf
Backlog = 2
"In Progress" = 2
Done = inf
[lower_limits]
Options = 2
Backlog = 1
[policies]
Backlog = ["Triage complete before entry"]
[lane_capacities.Backlog]
Standard = 1
Bug = 1
[lane_capacities."In Progress"]
Standard = 1
Bug = 1
[slack]
Backlog = 1
"In Progress" = 0
[features]
gamma = false
beta = true

[lane_slack."Backlog"."Standard"]
mode = "column"

[lane_slack."Backlog"."Bug"]
mode = "column"

[lane_slack."In Progress"."Standard"]
mode = "column"

[lane_slack."In Progress"."Bug"]
mode = "column"
"""

FULL_COUNTS = {
    "Options": ('count = 1\nlanes = {"Standard" = 1, "Bug" = 0, "Expedite" = 0}\n'),
    "Backlog": ('count = 4\nlanes = {"Standard" = 3, "Bug" = 1, "Expedite" = 0}\n'),
    "In Progress": ('count = 2\nlanes = {"Standard" = 1, "Bug" = 1, "Expedite" = 2}\n'),
    "Done": 'count = 0\nlanes = {"Standard" = 0, "Bug" = 0, "Expedite" = 0}\n',
}

FULL_LISTS = {
    "Options": (
        '[[tickets]]\nid = "10"\nsubstate = "wait"\nlane = "Standard"\n'
        'type = "Feature"\n'
    ),
    "Backlog": (
        '[[tickets]]\nid = "20"\nsubstate = "wait"\nlane = "Standard"\n'
        '[[tickets]]\nid = "21"\nsubstate = "wait"\nlane = "Standard"\n'
        '[[tickets]]\nid = "22"\nsubstate = "done"\nlane = "Standard"\n'
        '[[tickets]]\nid = "23"\nsubstate = "wait"\nlane = "Bug"\n'
        'type = "Bugfix"\nentered = "2026-12-08T12:00:00.000000Z"\n'
    ),
    "In Progress": (
        '[[tickets]]\nid = "30"\nsubstate = "in_work"\nlane = "Standard"\n'
        'type = "Feature"\nentered = "2026-12-10T09:00:00.000000Z"\n'
        '[[tickets]]\nid = "31"\nsubstate = "wait"\nlane = "Bug"\n'
        '[[tickets]]\nid = "32"\nsubstate = "in_work"\nlane = "Expedite"\n'
        '[[tickets]]\nid = "33"\nsubstate = "wait"\nlane = "Expedite"\n'
    ),
    "Done": "tickets = []\n",
}

FULL_MODEL = """{
  "generated_at": "2026-12-10T12:00:00.000000Z",
  "types": [
    "Feature",
    "Bugfix"
  ],
  "default_lane": "Standard",
  "expedite_lane": "Expedite",
  "features": {
    "beta": true,
    "gamma": false
  },
  "states": [
    {
      "name": "Options",
      "working": false,
      "wip_limit": "inf",
      "hard_cap": "inf",
      "collapsible": true,
      "count": 1,
      "at_limit": false,
      "substate_counts": {
        "wait": 1,
        "in_work": 0,
        "done": 0
      },
      "lower_limit": 2,
      "below_lower_limit": true,
      "lanes": {
        "Standard": 1,
        "Bug": 0,
        "Expedite": 0
      },
      "tickets": [
        {
          "id": "10",
          "substate": "wait",
          "lane": "Standard",
          "type": "Feature"
        }
      ]
    },
    {
      "name": "Backlog",
      "working": true,
      "wip_limit": 2,
      "hard_cap": 3,
      "collapsible": false,
      "count": 4,
      "at_limit": true,
      "substate_counts": {
        "wait": 3,
        "in_work": 0,
        "done": 1
      },
      "lower_limit": 1,
      "below_lower_limit": false,
      "policies": [
        "Triage complete before entry"
      ],
      "lanes": {
        "Standard": 3,
        "Bug": 1,
        "Expedite": 0
      },
      "slack": 1,
      "slack_borrowed": 2,
      "slack_unused": -1,
      "lane_slack_borrowed": 0,
      "tickets": [
        {
          "id": "20",
          "substate": "wait",
          "lane": "Standard"
        },
        {
          "id": "21",
          "substate": "wait",
          "lane": "Standard"
        },
        {
          "id": "22",
          "substate": "done",
          "lane": "Standard"
        },
        {
          "id": "23",
          "substate": "wait",
          "lane": "Bug",
          "type": "Bugfix",
          "entered": "2026-12-08T12:00:00.000000Z",
          "age": "2d"
        }
      ]
    },
    {
      "name": "In Progress",
      "working": true,
      "wip_limit": 2,
      "hard_cap": 2,
      "collapsible": false,
      "count": 2,
      "at_limit": true,
      "substate_counts": {
        "wait": 2,
        "in_work": 2,
        "done": 0
      },
      "lanes": {
        "Standard": 1,
        "Bug": 1,
        "Expedite": 2
      },
      "slack": 0,
      "slack_borrowed": 0,
      "slack_unused": 0,
      "lane_slack_borrowed": 0,
      "tickets": [
        {
          "id": "30",
          "substate": "in_work",
          "lane": "Standard",
          "type": "Feature",
          "entered": "2026-12-10T09:00:00.000000Z",
          "age": "3h"
        },
        {
          "id": "31",
          "substate": "wait",
          "lane": "Bug"
        },
        {
          "id": "32",
          "substate": "in_work",
          "lane": "Expedite"
        },
        {
          "id": "33",
          "substate": "wait",
          "lane": "Expedite"
        }
      ]
    },
    {
      "name": "Done",
      "working": false,
      "wip_limit": "inf",
      "hard_cap": "inf",
      "collapsible": true,
      "count": 0,
      "at_limit": false,
      "substate_counts": {
        "wait": 0,
        "in_work": 0,
        "done": 0
      },
      "lanes": {
        "Standard": 0,
        "Bug": 0,
        "Expedite": 0
      },
      "tickets": []
    }
  ],
  "lanes": [
    {
      "name": "Standard",
      "limit": 2,
      "total": 4,
      "at_limit": true,
      "default": true,
      "expedite": false,
      "capacities": {
        "Backlog": 1,
        "In Progress": 1
      },
      "slack": {
        "Backlog": {
          "mode": "column",
          "borrowed": 2
        },
        "In Progress": {
          "mode": "column",
          "borrowed": 0
        }
      }
    },
    {
      "name": "Bug",
      "limit": 2,
      "total": 2,
      "at_limit": true,
      "default": false,
      "expedite": false,
      "capacities": {
        "Backlog": 1,
        "In Progress": 1
      },
      "slack": {
        "Backlog": {
          "mode": "column",
          "borrowed": 0
        },
        "In Progress": {
          "mode": "column",
          "borrowed": 0
        }
      }
    },
    {
      "name": "Expedite",
      "limit": 1,
      "total": 2,
      "at_limit": true,
      "default": false,
      "expedite": true
    }
  ],
  "breaches": [
    {
      "kind": "below_lower_limit",
      "state": "Options",
      "count": 1,
      "lower_limit": 2
    },
    {
      "kind": "over_hard_cap",
      "state": "Backlog",
      "count": 4,
      "hard_cap": 3
    },
    {
      "kind": "column_slack_overborrowed",
      "state": "Backlog",
      "borrowed": 2,
      "slack": 1
    },
    {
      "kind": "lane_over_limit",
      "lane": "Expedite",
      "total": 2,
      "limit": 1
    }
  ]
}"""

# The smallest board: no swimlanes, no types, no
# features, no policies, no lower limits. Nothing
# undeclared is fabricated: the keys are absent,
# the way describe and count omit them.
MINIMAL_DESCRIBE = """states = ["Backlog", "Done"]
[wip_limits]
Backlog = inf
Done = inf
"""

MINIMAL_COUNTS = {
    "Backlog": "count = 1\n",
    "Done": "count = 0\n",
}

MINIMAL_LISTS = {
    "Backlog": '[[tickets]]\nid = "7"\nsubstate = "wait"\n',
    "Done": "tickets = []\n",
}

MINIMAL_MODEL = """{
  "generated_at": "2026-12-10T12:00:00.000000Z",
  "states": [
    {
      "name": "Backlog",
      "working": false,
      "wip_limit": "inf",
      "hard_cap": "inf",
      "collapsible": true,
      "count": 1,
      "at_limit": false,
      "substate_counts": {
        "wait": 1,
        "in_work": 0,
        "done": 0
      },
      "tickets": [
        {
          "id": "7",
          "substate": "wait"
        }
      ]
    },
    {
      "name": "Done",
      "working": false,
      "wip_limit": "inf",
      "hard_cap": "inf",
      "collapsible": true,
      "count": 0,
      "at_limit": false,
      "substate_counts": {
        "wait": 0,
        "in_work": 0,
        "done": 0
      },
      "tickets": []
    }
  ],
  "breaches": []
}"""

# Lane limits instead of capacities: the lane limit
# is a real cap on the lane's working-state total.
# Both lanes are over it and the state is over its
# hard cap, so the breach order is pinned: the
# state breach first, then the lane breaches in
# lane order.
LANE_LIMIT_DESCRIBE = """states = ["Options", "Backlog", "Done"]
swimlanes = ["Standard", "Intangible"]
default_lane = "Standard"
[wip_limits]
Options = inf
Backlog = 3
Done = inf
[lane_limits]
Standard = 2
Intangible = 1
"""

LANE_LIMIT_COUNTS = {
    "Options": 'count = 0\nlanes = {"Standard" = 0, "Intangible" = 0}\n',
    "Backlog": 'count = 5\nlanes = {"Standard" = 3, "Intangible" = 2}\n',
    "Done": 'count = 0\nlanes = {"Standard" = 0, "Intangible" = 0}\n',
}

LANE_LIMIT_LISTS = {
    "Options": "tickets = []\n",
    "Backlog": (
        '[[tickets]]\nid = "1"\nsubstate = "wait"\nlane = "Standard"\n'
        '[[tickets]]\nid = "2"\nsubstate = "wait"\nlane = "Standard"\n'
        '[[tickets]]\nid = "3"\nsubstate = "done"\nlane = "Standard"\n'
        '[[tickets]]\nid = "4"\nsubstate = "wait"\nlane = "Intangible"\n'
        '[[tickets]]\nid = "5"\nsubstate = "in_work"\nlane = "Intangible"\n'
    ),
    "Done": "tickets = []\n",
}

LANE_LIMIT_MODEL = """{
  "generated_at": "2026-12-10T12:00:00.000000Z",
  "default_lane": "Standard",
  "states": [
    {
      "name": "Options",
      "working": false,
      "wip_limit": "inf",
      "hard_cap": "inf",
      "collapsible": true,
      "count": 0,
      "at_limit": false,
      "substate_counts": {
        "wait": 0,
        "in_work": 0,
        "done": 0
      },
      "lanes": {
        "Standard": 0,
        "Intangible": 0
      },
      "tickets": []
    },
    {
      "name": "Backlog",
      "working": true,
      "wip_limit": 3,
      "hard_cap": 3,
      "collapsible": false,
      "count": 5,
      "at_limit": true,
      "substate_counts": {
        "wait": 3,
        "in_work": 1,
        "done": 1
      },
      "lanes": {
        "Standard": 3,
        "Intangible": 2
      },
      "tickets": [
        {
          "id": "1",
          "substate": "wait",
          "lane": "Standard"
        },
        {
          "id": "2",
          "substate": "wait",
          "lane": "Standard"
        },
        {
          "id": "3",
          "substate": "done",
          "lane": "Standard"
        },
        {
          "id": "4",
          "substate": "wait",
          "lane": "Intangible"
        },
        {
          "id": "5",
          "substate": "in_work",
          "lane": "Intangible"
        }
      ]
    },
    {
      "name": "Done",
      "working": false,
      "wip_limit": "inf",
      "hard_cap": "inf",
      "collapsible": true,
      "count": 0,
      "at_limit": false,
      "substate_counts": {
        "wait": 0,
        "in_work": 0,
        "done": 0
      },
      "lanes": {
        "Standard": 0,
        "Intangible": 0
      },
      "tickets": []
    }
  ],
  "lanes": [
    {
      "name": "Standard",
      "limit": 2,
      "total": 3,
      "at_limit": true,
      "default": true,
      "expedite": false
    },
    {
      "name": "Intangible",
      "limit": 1,
      "total": 2,
      "at_limit": true,
      "default": false,
      "expedite": false
    }
  ],
  "breaches": [
    {
      "kind": "over_hard_cap",
      "state": "Backlog",
      "count": 5,
      "hard_cap": 3
    },
    {
      "kind": "lane_over_limit",
      "lane": "Standard",
      "total": 3,
      "limit": 2
    },
    {
      "kind": "lane_over_limit",
      "lane": "Intangible",
      "total": 2,
      "limit": 1
    }
  ]
}"""

# Borrowing inside the declared slack is not a
# breach at any grain: Standard is over its slice
# and over its dedicated capacity, the state is
# inside its hard cap, and the breaches list is
# empty — slack_borrowed names the borrowing. The
# explicit lower limit of zero renders
# below_lower_limit false.
BORROW_DESCRIBE = """states = ["Options", "Backlog", "Done"]
swimlanes = ["Standard", "Bug"]
default_lane = "Standard"
[wip_limits]
Options = inf
Backlog = 2
Done = inf
[lower_limits]
Backlog = 0
[lane_capacities.Backlog]
Standard = 1
Bug = 1
[slack]
Backlog = 2

[lane_slack."Backlog"."Standard"]
mode = "column"

[lane_slack."Backlog"."Bug"]
mode = "column"
"""

BORROW_COUNTS = {
    "Options": 'count = 0\nlanes = {"Standard" = 0, "Bug" = 0}\n',
    "Backlog": 'count = 3\nlanes = {"Standard" = 3, "Bug" = 0}\n',
    "Done": 'count = 0\nlanes = {"Standard" = 0, "Bug" = 0}\n',
}

BORROW_LISTS = {
    "Options": "tickets = []\n",
    "Backlog": (
        '[[tickets]]\nid = "1"\nsubstate = "wait"\nlane = "Standard"\n'
        '[[tickets]]\nid = "2"\nsubstate = "in_work"\nlane = "Standard"\n'
        '[[tickets]]\nid = "3"\nsubstate = "done"\nlane = "Standard"\n'
    ),
    "Done": "tickets = []\n",
}

BORROW_MODEL = """{
  "generated_at": "2026-12-10T12:00:00.000000Z",
  "default_lane": "Standard",
  "states": [
    {
      "name": "Options",
      "working": false,
      "wip_limit": "inf",
      "hard_cap": "inf",
      "collapsible": true,
      "count": 0,
      "at_limit": false,
      "substate_counts": {
        "wait": 0,
        "in_work": 0,
        "done": 0
      },
      "lanes": {
        "Standard": 0,
        "Bug": 0
      },
      "tickets": []
    },
    {
      "name": "Backlog",
      "working": true,
      "wip_limit": 2,
      "hard_cap": 4,
      "collapsible": false,
      "count": 3,
      "at_limit": false,
      "substate_counts": {
        "wait": 1,
        "in_work": 1,
        "done": 1
      },
      "lower_limit": 0,
      "below_lower_limit": false,
      "lanes": {
        "Standard": 3,
        "Bug": 0
      },
      "slack": 2,
      "slack_borrowed": 2,
      "slack_unused": 0,
      "lane_slack_borrowed": 0,
      "tickets": [
        {
          "id": "1",
          "substate": "wait",
          "lane": "Standard"
        },
        {
          "id": "2",
          "substate": "in_work",
          "lane": "Standard"
        },
        {
          "id": "3",
          "substate": "done",
          "lane": "Standard"
        }
      ]
    },
    {
      "name": "Done",
      "working": false,
      "wip_limit": "inf",
      "hard_cap": "inf",
      "collapsible": true,
      "count": 0,
      "at_limit": false,
      "substate_counts": {
        "wait": 0,
        "in_work": 0,
        "done": 0
      },
      "lanes": {
        "Standard": 0,
        "Bug": 0
      },
      "tickets": []
    }
  ],
  "lanes": [
    {
      "name": "Standard",
      "limit": 1,
      "total": 3,
      "at_limit": true,
      "default": true,
      "expedite": false,
      "capacities": {
        "Backlog": 1
      },
      "slack": {
        "Backlog": {
          "mode": "column",
          "borrowed": 2
        }
      }
    },
    {
      "name": "Bug",
      "limit": 1,
      "total": 0,
      "at_limit": false,
      "default": false,
      "expedite": false,
      "capacities": {
        "Backlog": 1
      },
      "slack": {
        "Backlog": {
          "mode": "column",
          "borrowed": 0
        }
      }
    }
  ],
  "breaches": []
}"""

# Breach ordering with several breaches of one
# kind: state breaches in state order, then
# lane-over-slice in state order, then
# lane-over-limit. Both working states borrow past
# their slack, so each lane over its slice
# breaches.
ORDER_DESCRIBE = """states = ["Options", "Backlog", "In Progress", "Done"]
swimlanes = ["Standard", "Bug", "Expedite"]
default_lane = "Standard"
expedite_lane = "Expedite"
[wip_limits]
Options = inf
Backlog = 2
"In Progress" = 2
Done = inf
[lower_limits]
Options = 2
[lane_capacities.Backlog]
Standard = 1
Bug = 1
[lane_capacities."In Progress"]
Standard = 1
Bug = 1
[slack]
Backlog = 1
"In Progress" = 0

[lane_slack."Backlog"."Standard"]
mode = "column"

[lane_slack."Backlog"."Bug"]
mode = "column"

[lane_slack."In Progress"."Standard"]
mode = "column"

[lane_slack."In Progress"."Bug"]
mode = "column"
"""

ORDER_COUNTS = {
    "Options": 'count = 1\nlanes = {"Standard" = 1, "Bug" = 0, "Expedite" = 0}\n',
    "Backlog": 'count = 4\nlanes = {"Standard" = 3, "Bug" = 1, "Expedite" = 0}\n',
    "In Progress": 'count = 3\nlanes = {"Standard" = 1, "Bug" = 2, "Expedite" = 2}\n',
    "Done": 'count = 0\nlanes = {"Standard" = 0, "Bug" = 0, "Expedite" = 0}\n',
}

ORDER_LISTS = {
    "Options": '[[tickets]]\nid = "10"\nsubstate = "wait"\nlane = "Standard"\n',
    "Backlog": (
        '[[tickets]]\nid = "20"\nsubstate = "wait"\nlane = "Standard"\n'
        '[[tickets]]\nid = "21"\nsubstate = "wait"\nlane = "Standard"\n'
        '[[tickets]]\nid = "22"\nsubstate = "wait"\nlane = "Standard"\n'
        '[[tickets]]\nid = "23"\nsubstate = "done"\nlane = "Bug"\n'
    ),
    "In Progress": (
        '[[tickets]]\nid = "30"\nsubstate = "in_work"\nlane = "Standard"\n'
        '[[tickets]]\nid = "31"\nsubstate = "wait"\nlane = "Bug"\n'
        '[[tickets]]\nid = "32"\nsubstate = "wait"\nlane = "Bug"\n'
        '[[tickets]]\nid = "33"\nsubstate = "in_work"\nlane = "Expedite"\n'
        '[[tickets]]\nid = "34"\nsubstate = "wait"\nlane = "Expedite"\n'
    ),
    "Done": "tickets = []\n",
}

ORDER_MODEL = """{
  "generated_at": "2026-12-10T12:00:00.000000Z",
  "default_lane": "Standard",
  "expedite_lane": "Expedite",
  "states": [
    {
      "name": "Options",
      "working": false,
      "wip_limit": "inf",
      "hard_cap": "inf",
      "collapsible": true,
      "count": 1,
      "at_limit": false,
      "substate_counts": {
        "wait": 1,
        "in_work": 0,
        "done": 0
      },
      "lower_limit": 2,
      "below_lower_limit": true,
      "lanes": {
        "Standard": 1,
        "Bug": 0,
        "Expedite": 0
      },
      "tickets": [
        {
          "id": "10",
          "substate": "wait",
          "lane": "Standard"
        }
      ]
    },
    {
      "name": "Backlog",
      "working": true,
      "wip_limit": 2,
      "hard_cap": 3,
      "collapsible": false,
      "count": 4,
      "at_limit": true,
      "substate_counts": {
        "wait": 3,
        "in_work": 0,
        "done": 1
      },
      "lanes": {
        "Standard": 3,
        "Bug": 1,
        "Expedite": 0
      },
      "slack": 1,
      "slack_borrowed": 2,
      "slack_unused": -1,
      "lane_slack_borrowed": 0,
      "tickets": [
        {
          "id": "20",
          "substate": "wait",
          "lane": "Standard"
        },
        {
          "id": "21",
          "substate": "wait",
          "lane": "Standard"
        },
        {
          "id": "22",
          "substate": "wait",
          "lane": "Standard"
        },
        {
          "id": "23",
          "substate": "done",
          "lane": "Bug"
        }
      ]
    },
    {
      "name": "In Progress",
      "working": true,
      "wip_limit": 2,
      "hard_cap": 2,
      "collapsible": false,
      "count": 3,
      "at_limit": true,
      "substate_counts": {
        "wait": 3,
        "in_work": 2,
        "done": 0
      },
      "lanes": {
        "Standard": 1,
        "Bug": 2,
        "Expedite": 2
      },
      "slack": 0,
      "slack_borrowed": 1,
      "slack_unused": -1,
      "lane_slack_borrowed": 0,
      "tickets": [
        {
          "id": "30",
          "substate": "in_work",
          "lane": "Standard"
        },
        {
          "id": "31",
          "substate": "wait",
          "lane": "Bug"
        },
        {
          "id": "32",
          "substate": "wait",
          "lane": "Bug"
        },
        {
          "id": "33",
          "substate": "in_work",
          "lane": "Expedite"
        },
        {
          "id": "34",
          "substate": "wait",
          "lane": "Expedite"
        }
      ]
    },
    {
      "name": "Done",
      "working": false,
      "wip_limit": "inf",
      "hard_cap": "inf",
      "collapsible": true,
      "count": 0,
      "at_limit": false,
      "substate_counts": {
        "wait": 0,
        "in_work": 0,
        "done": 0
      },
      "lanes": {
        "Standard": 0,
        "Bug": 0,
        "Expedite": 0
      },
      "tickets": []
    }
  ],
  "lanes": [
    {
      "name": "Standard",
      "limit": 2,
      "total": 4,
      "at_limit": true,
      "default": true,
      "expedite": false,
      "capacities": {
        "Backlog": 1,
        "In Progress": 1
      },
      "slack": {
        "Backlog": {
          "mode": "column",
          "borrowed": 2
        },
        "In Progress": {
          "mode": "column",
          "borrowed": 0
        }
      }
    },
    {
      "name": "Bug",
      "limit": 2,
      "total": 3,
      "at_limit": true,
      "default": false,
      "expedite": false,
      "capacities": {
        "Backlog": 1,
        "In Progress": 1
      },
      "slack": {
        "Backlog": {
          "mode": "column",
          "borrowed": 0
        },
        "In Progress": {
          "mode": "column",
          "borrowed": 1
        }
      }
    },
    {
      "name": "Expedite",
      "limit": 1,
      "total": 2,
      "at_limit": true,
      "default": false,
      "expedite": true
    }
  ],
  "breaches": [
    {
      "kind": "below_lower_limit",
      "state": "Options",
      "count": 1,
      "lower_limit": 2
    },
    {
      "kind": "over_hard_cap",
      "state": "Backlog",
      "count": 4,
      "hard_cap": 3
    },
    {
      "kind": "over_hard_cap",
      "state": "In Progress",
      "count": 3,
      "hard_cap": 2
    },
    {
      "kind": "column_slack_overborrowed",
      "state": "Backlog",
      "borrowed": 2,
      "slack": 1
    },
    {
      "kind": "column_slack_overborrowed",
      "state": "In Progress",
      "borrowed": 1,
      "slack": 0
    },
    {
      "kind": "lane_over_limit",
      "lane": "Expedite",
      "total": 2,
      "limit": 1
    }
  ]
}"""

MINIMAL_PAGE = """<!DOCTYPE html>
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
<tr><th class="state collapsible" data-state="Backlog"><button type="button" class="collapse-toggle" aria-expanded="true" aria-label="Collapse or expand the Backlog column">-</button>Backlog <span class="wip">1/inf</span></th><th class="state collapsible" data-state="Done"><button type="button" class="collapse-toggle" aria-expanded="true" aria-label="Collapse or expand the Done column">-</button>Done <span class="wip">0/inf</span></th></tr>
</thead>
<tbody>
<tr><td class="collapsible" data-state="Backlog"><div class="substate wait"><span class="substate-name">wait</span><ul><li>7</li></ul></div></td><td class="collapsible" data-state="Done"></td></tr>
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


class ModelCase(NamedTuple):
    describe: str
    counts: dict[str, str]
    lists: dict[str, str]
    model: str


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            ModelCase(FULL_DESCRIBE, FULL_COUNTS, FULL_LISTS, FULL_MODEL),
            id="every-declaration-and-breach",
        ),
        pytest.param(
            ModelCase(MINIMAL_DESCRIBE, MINIMAL_COUNTS, MINIMAL_LISTS, MINIMAL_MODEL),
            id="nothing-undeclared-fabricated",
        ),
        pytest.param(
            ModelCase(
                LANE_LIMIT_DESCRIBE,
                LANE_LIMIT_COUNTS,
                LANE_LIMIT_LISTS,
                LANE_LIMIT_MODEL,
            ),
            id="lane-limits",
        ),
        pytest.param(
            ModelCase(BORROW_DESCRIBE, BORROW_COUNTS, BORROW_LISTS, BORROW_MODEL),
            id="borrowing-inside-slack-is-not-a-breach",
        ),
        pytest.param(
            ModelCase(ORDER_DESCRIBE, ORDER_COUNTS, ORDER_LISTS, ORDER_MODEL),
            id="breach-ordering",
        ),
    ],
)
def test_board_json_model(run_board: RunBoard, case: ModelCase) -> None:
    # GIVEN
    expected: BoardOutcome = {"exit_code": 0, "output": case.model}
    # WHEN
    result = run_board(
        board_env(),
        board_hook_results(case.describe, case.counts, case.lists),
        ["board", "--format", "json"],
    )
    # THEN
    assert result.exception is None
    actual: BoardOutcome = board_outcome(result)
    assert expected == actual


@pytest.mark.parametrize(
    "args",
    [
        pytest.param(["board"], id="html-is-the-default"),
        pytest.param(["board", "--format", "html"], id="html-named"),
    ],
)
def test_board_html_unchanged(run_board: RunBoard, args: list[str]) -> None:
    # GIVEN
    expected: BoardOutcome = {"exit_code": 0, "output": MINIMAL_PAGE}
    # WHEN
    result = run_board(
        board_env(),
        board_hook_results(MINIMAL_DESCRIBE, MINIMAL_COUNTS, MINIMAL_LISTS),
        args,
    )
    # THEN
    assert result.exception is None
    actual: BoardOutcome = board_outcome(result)
    assert expected == actual


def test_board_json_refuses_css(
    run_board: RunBoard, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN a stylesheet, which styles the HTML page
    # and nothing else
    expected: BoardOutcome = {
        "exit_code": 2,
        "output": "--css applies to the html format only",
    }
    # WHEN
    with isolated_filesystem():
        Path("custom.css").write_text("body { background: black; }")
        result = run_board(
            board_env(),
            board_hook_results(MINIMAL_DESCRIBE, MINIMAL_COUNTS, MINIMAL_LISTS),
            ["board", "--format", "json", "--css", "custom.css"],
        )
    # THEN
    actual: BoardOutcome = {
        "exit_code": result.exit_code,
        "output": result.stderr.strip(),
    }
    assert expected == actual


def test_board_unknown_format(runner: CliRunner, normalize_help: NormalizeHelp) -> None:
    # GIVEN
    expected: BoardOutcome = {
        "exit_code": 2,
        "output": normalize_help("""Usage: cli board [OPTIONS]
            Try 'cli board --help' for help.

            Error: Invalid value for '--format': 'yaml' is not one of
            'html', 'json'.
            """),
    }
    # WHEN
    result = runner.invoke(cli, ["board", "--format", "yaml"])
    # THEN
    actual: BoardOutcome = {
        "exit_code": result.exit_code,
        "output": normalize_help(result.output),
    }
    assert expected == actual
