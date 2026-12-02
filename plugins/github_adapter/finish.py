#!/usr/bin/env python3
"""Live GitHub adapter hook: finish.

Marks a claimed ticket finished within its state and
ends the claim, when the presented token matches.
"""

import os
import sys

sys.path.insert(
    0,
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
)

from plugins.github_adapter.github_backend import run_finish

if __name__ == "__main__":
    exit_code, output = run_finish(os.environ)
    sys.stdout.write(output)
    sys.exit(exit_code)
