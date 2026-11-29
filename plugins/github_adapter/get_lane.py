#!/usr/bin/env python3
"""Live GitHub adapter hook: get-lane.

Prints a ticket's lane: the lane on its workpull-lane:
label, or the configured default lane when it carries
no lane label.
"""

import os
import sys

sys.path.insert(
    0,
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
)

from plugins.github_adapter.github_backend import run_get_lane

if __name__ == "__main__":
    exit_code, output = run_get_lane(os.environ)
    sys.stdout.write(output)
    sys.exit(exit_code)
