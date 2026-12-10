from __future__ import annotations

from pathlib import Path

import pytest

from tailnet_app_kit_test_helpers import EXAMPLE_DECLARATION
from tailnet_app_kit.boundary import (
    SYNTHETIC_HOME,
    SYNTHETIC_TAILNET,
    TAILNET_SUFFIX,
    scan_tree,
)

PACKAGE = Path(__file__).resolve().parent.parent
HOME = "/" + "home/alice/src/app"
MAC_HOME = "/" + "Users/alice/app"
TAILNET = "board.corp-tailnet." + "ts.net"


def test_given_the_package_tree_when_scanned_then_it_has_no_finding():
    assert scan_tree(PACKAGE) == []


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (f"repo = '{HOME}'", "absolute home path"),
        (f"repo = '{MAC_HOME}'", "absolute home path"),
        (f"url = 'https://{TAILNET}/board/'", "non-synthetic tailnet name"),
    ],
)
def test_given_a_file_with_a_private_value_when_scanned_then_it_fails_naming_file_and_line(
    tmp_path, line, expected
):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "notes.md").write_text(f"first line\n{line}\n")
    findings = scan_tree(tmp_path)
    assert len(findings) == 1
    assert findings[0].startswith("docs/notes.md:2: ")
    assert expected in findings[0]


def test_given_only_synthetic_values_when_scanned_then_it_passes(tmp_path):
    (tmp_path / "README.md").write_text(
        f"repo_path = '/home/{SYNTHETIC_HOME}/src/app'\n"
        f"url = 'https://example-host.{SYNTHETIC_TAILNET}/app/'\n"
        f"tailnet = '{SYNTHETIC_TAILNET}'\n"
        f"template = 'https://<host>.<tailnet>.{TAILNET_SUFFIX}/<id>/'\n"
    )
    (tmp_path / "webapp.toml").write_text(EXAMPLE_DECLARATION)
    assert scan_tree(tmp_path) == []


def test_given_a_private_value_under_a_virtualenv_when_scanned_then_it_is_skipped(
    tmp_path,
):
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "site.py").write_text(f"x = '{HOME}'\n")
    assert scan_tree(tmp_path) == []
