"""Real-script end-to-end flows for mutation hooks and
the single backend config.

The unit suites fake run_hook; these flows run the real
CLI against real hook scripts as subprocesses. A
mutation-hook script records the exact environment core
presents it, in order around the backend hook, and a
workpull-hooks.toml pointing at real scripts carries a
full adopt flow with no hook environment variables set.
"""

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from click.testing import CliRunner

from workpull.cli import cli

from conftest import IsolatedFilesystem

VIEW = """states = ["Backlog", "Done"]

[wip_limits]
Backlog = inf
Done = inf
"""

DESCRIBE_SCRIPT = f"""import sys

sys.stdout.write({VIEW!r})
"""

ADOPT_SCRIPT = """import json
import os
import sys

with open(os.environ["FLOW_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({"hook": "adopt"}) + "\\n")
sys.stdout.write(os.environ["WORKPULL_TICKET"] + "\\n")
"""

PRIORITIZE_SCRIPT = """import json
import os
import sys

with open(os.environ["FLOW_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({"hook": "prioritize"}) + "\\n")
sys.stdout.write(os.environ["WORKPULL_TICKET"] + "\\n")
"""

MUTATION_SCRIPT = """import json
import os
import sys

record = {
    "hook": sys.argv[1],
    "env": {
        name: value
        for name, value in sorted(os.environ.items())
        if name.startswith("WORKPULL_")
    },
}
with open(os.environ["FLOW_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(record) + "\\n")
"""

TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")


def _write_script(name: str, source: str) -> str:
    Path(name).write_text(source, encoding="utf-8")
    return f"{Path(sys.executable).as_posix()} {Path(name).resolve().as_posix()}"


def _clean_env(log: Path) -> dict[str, str]:
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.endswith("_HOOK") and name != "WORKPULL_HOOKS_CONFIG"
    }
    env["FLOW_LOG"] = str(log)
    return env


def _records(log: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def test_mutation_hooks_fire_around_real_backend_hook(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN real describe, adopt, and mutation-hook scripts
    with isolated_filesystem():
        log = Path("flow.log").resolve()
        env = _clean_env(log)
        env["DESCRIBE_HOOK"] = _write_script("describe_hook.py", DESCRIBE_SCRIPT)
        env["ADOPT_HOOK"] = _write_script("adopt_hook.py", ADOPT_SCRIPT)
        env["PRIORITIZE_HOOK"] = _write_script("prioritize_hook.py", PRIORITIZE_SCRIPT)
        mutation = _write_script("mutation_hook.py", MUTATION_SCRIPT)
        env["PRE_MUTATION_HOOK"] = f"{mutation} pre"
        env["POST_MUTATION_HOOK"] = f"{mutation} post"
        # WHEN
        result = runner.invoke(cli, ["adopt", "ticket-1", "WORKPULL_NO_LANE"], env=env)
        # THEN the command succeeds and the hooks fire in order
        assert result.exception is None
        assert result.exit_code == 0
        assert result.stdout == "ticket-1\n"
        records = _records(log)
        assert [record["hook"] for record in records] == [
            "pre",
            "adopt",
            "prioritize",
            "post",
        ]
        for record in (records[0], records[3]):
            presented = record["env"]
            assert presented["WORKPULL_COMMAND"] == "adopt"
            assert presented["WORKPULL_TICKET"] == "ticket-1"
            assert TIMESTAMP.match(presented.pop("WORKPULL_TIMESTAMP"))
            assert presented == {
                "WORKPULL_COMMAND": "adopt",
                "WORKPULL_TICKET": "ticket-1",
            }


def test_hooks_config_points_at_real_scripts_through_a_full_flow(
    runner: CliRunner, isolated_filesystem: IsolatedFilesystem
) -> None:
    # GIVEN workpull-hooks.toml naming real scripts, no hook env vars
    with isolated_filesystem():
        log = Path("flow.log").resolve()
        describe = _write_script("describe_hook.py", DESCRIBE_SCRIPT)
        adopt = _write_script("adopt_hook.py", ADOPT_SCRIPT)
        prioritize = _write_script("prioritize_hook.py", PRIORITIZE_SCRIPT)
        mutation = _write_script("mutation_hook.py", MUTATION_SCRIPT)
        Path("workpull-hooks.toml").write_text(
            "[hooks]\n"
            f"describe = {json.dumps(describe)}\n"
            f"adopt = {json.dumps(adopt)}\n"
            f"prioritize = {json.dumps(prioritize)}\n"
            f"pre-mutation = {json.dumps(mutation + ' pre')}\n"
            f"post-mutation = {json.dumps(mutation + ' post')}\n",
            encoding="utf-8",
        )
        # WHEN
        result = runner.invoke(
            cli,
            ["adopt", "ticket-1", "WORKPULL_NO_LANE"],
            env=_clean_env(log),
        )
        # THEN
        assert result.exception is None
        assert result.exit_code == 0
        assert result.stdout == "ticket-1\n"
        records = _records(log)
        assert [record["hook"] for record in records] == [
            "pre",
            "adopt",
            "prioritize",
            "post",
        ]
        for record in (records[0], records[3]):
            presented = record["env"]
            assert TIMESTAMP.match(presented.pop("WORKPULL_TIMESTAMP"))
            assert presented == {
                "WORKPULL_COMMAND": "adopt",
                "WORKPULL_TICKET": "ticket-1",
            }
