#!/usr/bin/env python3
"""Live GitHub adapter hook: get-times.

Answers a ticket's enter and exit times per state and
sub-state, as intervals derived from the history in its
record.
"""

import os
import sys

sys.path.insert(
    0,
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
)

from plugins.github_adapter.github_backend import run_get_times

if __name__ == "__main__":
    exit_code, output = run_get_times(os.environ)
    sys.stdout.write(output)
    sys.exit(exit_code)
