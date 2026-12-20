#!/usr/bin/env python3
"""Live GitHub adapter hook: list-intervals.

Answers every adopted ticket's enter and exit times
per state and sub-state, as intervals derived from
the history in each record, closed tickets included.
"""

import os
import sys

sys.path.insert(
    0,
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
)

from plugins.github_adapter.github_backend import run_list_intervals

if __name__ == "__main__":
    exit_code, output = run_list_intervals(os.environ)
    sys.stdout.write(output)
    sys.exit(exit_code)
