#!/usr/bin/env python3
"""Live GitHub adapter hook: continue.

Returns a claimed finished ticket to work, keeping
the claim, when the presented token matches.
"""

import os
import sys

sys.path.insert(
    0,
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
)

from plugins.github_adapter.github_backend import run_continue

if __name__ == "__main__":
    exit_code, output = run_continue(os.environ)
    sys.stdout.write(output)
    sys.exit(exit_code)
