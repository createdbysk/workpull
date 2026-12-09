#!/usr/bin/env python3
"""Live GitHub adapter hook: list-state.

Lists the adopted tickets in a state, grouped by
sub-state in wait, in work, done order, with each
ticket's lane.
"""

import os
import sys

sys.path.insert(
    0,
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
)

from plugins.github_adapter.github_backend import run_list_state

if __name__ == "__main__":
    exit_code, output = run_list_state(os.environ)
    sys.stdout.write(output)
    sys.exit(exit_code)
