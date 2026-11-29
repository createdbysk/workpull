#!/usr/bin/env python3
"""Live GitHub adapter hook: set-lane.

Moves a ticket to another lane: swaps its workpull-lane:
label, when the presented token matches the claim.
"""

import os
import sys

sys.path.insert(
    0,
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
)

from plugins.github_adapter.github_backend import run_set_lane

if __name__ == "__main__":
    exit_code, output = run_set_lane(os.environ)
    sys.stdout.write(output)
    sys.exit(exit_code)
