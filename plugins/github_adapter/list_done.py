#!/usr/bin/env python3
"""Live GitHub adapter hook: list-done.

Lists the unclaimed finished tickets in a state, in
priority order, highest first.
"""

import os
import sys

sys.path.insert(
    0,
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
)

from plugins.github_adapter.github_backend import run_list_done

if __name__ == "__main__":
    exit_code, output = run_list_done(os.environ)
    sys.stdout.write(output)
    sys.exit(exit_code)
