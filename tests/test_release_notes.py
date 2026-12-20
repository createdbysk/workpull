"""Tests for the release-notes command, scripts/dev.py.

Cutting a release needs one version's CHANGELOG block as
the GitHub release notes, exactly as written, and a
refusal — not a partial paste — when the changelog does
not have the shape a release depends on: one Unreleased
section first, then one section per version, none empty
except Unreleased.
"""

import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

ROOT = Path(__file__).resolve().parents[1]

CHANGELOG = """# Changelog

Intro prose.

## Unreleased

### Added

- A new thing (#64, tagged releases). Action: none.

## [0.2.0]

### Added

- The first released thing. Action: none.

## [0.1.0]

### Fixed

- An older thing. Action: none.
"""


class Outcome(NamedTuple):
    exit_code: int
    stdout: str
    stderr: str


class RefusalCase(NamedTuple):
    case_name: str
    changelog: str
    version: str
    message: str


def run_release_notes(version: str, changelog: Path | None) -> Outcome:
    command = [
        sys.executable,
        str(ROOT / "scripts" / "dev.py"),
        "release-notes",
        version,
    ]
    if changelog is not None:
        command += ["--changelog", str(changelog)]
    result = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return Outcome(
        exit_code=result.returncode,
        stdout=result.stdout,
        stderr=result.stderr,
    )


@pytest.fixture
def changelog_file(tmp_path: Path) -> Path:
    path = tmp_path / "CHANGELOG.md"
    path.write_text(CHANGELOG, encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "version",
    ["0.2.0", "v0.2.0"],
    ids=["bare-version", "tagged-version"],
)
def test_release_notes_prints_the_version_block(
    changelog_file: Path, version: str
) -> None:
    # GIVEN
    expected = Outcome(
        exit_code=0,
        stdout=("### Added\n" "\n" "- The first released thing. Action: none.\n"),
        stderr="",
    )
    # WHEN
    actual = run_release_notes(version, changelog_file)
    # THEN
    assert actual == expected


def test_release_notes_prints_unreleased_for_preview(
    changelog_file: Path,
) -> None:
    # GIVEN
    expected = Outcome(
        exit_code=0,
        stdout=(
            "### Added\n"
            "\n"
            "- A new thing (#64, tagged releases). "
            "Action: none.\n"
        ),
        stderr="",
    )
    # WHEN
    actual = run_release_notes("unreleased", changelog_file)
    # THEN
    assert actual == expected


def test_release_notes_reads_the_repo_changelog_by_default() -> None:
    # GIVEN / WHEN
    actual = run_release_notes("0.2.0", None)
    # THEN
    assert actual.exit_code == 0
    assert actual.stderr == ""
    assert "Claim tokens travel by file" in actual.stdout
    assert "The board state is a data model" in actual.stdout
    assert "Workpull ships as tagged releases" in actual.stdout
    assert "## Unreleased" not in actual.stdout


@pytest.mark.parametrize(
    "case",
    [
        RefusalCase(
            case_name="unknown-version",
            changelog=CHANGELOG,
            version="0.3.0",
            message="error: no [0.3.0] section in CHANGELOG\n",
        ),
        RefusalCase(
            case_name="malformed-version",
            changelog=CHANGELOG,
            version="latest",
            message=(
                "error: version must look like 0.2.0 or " "v0.2.0, or be 'unreleased'\n"
            ),
        ),
        RefusalCase(
            case_name="empty-version-section",
            changelog=("# Changelog\n\n## Unreleased\n\n" "## [0.2.0]\n"),
            version="0.2.0",
            message="error: [0.2.0] section is empty\n",
        ),
        RefusalCase(
            case_name="duplicate-version-section",
            changelog=(
                "# Changelog\n\n## Unreleased\n\n"
                "## [0.2.0]\n\n- One.\n\n"
                "## [0.2.0]\n\n- Two.\n"
            ),
            version="0.2.0",
            message="error: duplicate [0.2.0] section\n",
        ),
        RefusalCase(
            case_name="missing-unreleased",
            changelog="# Changelog\n\n## [0.2.0]\n\n- One.\n",
            version="0.2.0",
            message="error: no Unreleased section\n",
        ),
        RefusalCase(
            case_name="unreleased-not-first",
            changelog=("# Changelog\n\n## [0.2.0]\n\n- One.\n\n" "## Unreleased\n"),
            version="0.2.0",
            message="error: Unreleased section must be first\n",
        ),
        RefusalCase(
            case_name="duplicate-unreleased",
            changelog=(
                "# Changelog\n\n## Unreleased\n\n"
                "## Unreleased\n\n"
                "## [0.2.0]\n\n- One.\n"
            ),
            version="0.2.0",
            message="error: duplicate Unreleased section\n",
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_release_notes_refuses(tmp_path: Path, case: RefusalCase) -> None:
    # GIVEN
    path = tmp_path / "CHANGELOG.md"
    path.write_text(case.changelog, encoding="utf-8")
    expected = Outcome(exit_code=1, stdout="", stderr=case.message)
    # WHEN
    actual = run_release_notes(case.version, path)
    # THEN
    assert actual == expected


class EmptyUnreleasedCase(NamedTuple):
    case_name: str
    version: str
    stdout: str


@pytest.mark.parametrize(
    "case",
    [
        EmptyUnreleasedCase(
            case_name="version-block-served",
            version="0.2.0",
            stdout="- The first released thing. Action: none.\n",
        ),
        EmptyUnreleasedCase(
            case_name="unreleased-preview-empty",
            version="unreleased",
            stdout="\n",
        ),
    ],
    ids=lambda case: case.case_name,
)
def test_release_notes_allows_empty_unreleased(
    tmp_path: Path, case: EmptyUnreleasedCase
) -> None:
    # GIVEN a changelog right after a cut: Unreleased
    # opened fresh and still empty.
    path = tmp_path / "CHANGELOG.md"
    path.write_text(
        "# Changelog\n\n## Unreleased\n\n"
        "## [0.2.0]\n\n- The first released thing. Action: none.\n",
        encoding="utf-8",
    )
    expected = Outcome(exit_code=0, stdout=case.stdout, stderr="")
    # WHEN
    actual = run_release_notes(case.version, path)
    # THEN
    assert actual == expected


def test_release_notes_refuses_a_missing_changelog_file(
    tmp_path: Path,
) -> None:
    # GIVEN
    missing = tmp_path / "no-such-CHANGELOG.md"
    expected = Outcome(
        exit_code=1,
        stdout="",
        stderr=f"error: no such changelog file: {missing}\n",
    )
    # WHEN
    actual = run_release_notes("0.2.0", missing)
    # THEN
    assert actual == expected
