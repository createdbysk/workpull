#!/usr/bin/env python3
"""Live GitHub adapter hook: get-type.

Prints a ticket's work item type: the type on its
workpull-type: label. A ticket carrying no type label
fails, as a legacy ticket adopted before types were
declared does.
"""

import os
import sys

sys.path.insert(
    0,
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
)

from plugins.github_adapter.github_backend import run_get_type

if __name__ == "__main__":
    exit_code, output = run_get_type(os.environ)
    sys.stdout.write(output)
    sys.exit(exit_code)
