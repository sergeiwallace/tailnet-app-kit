from __future__ import annotations

from pathlib import Path

import pytest

from tailnet_app_kit_test_helpers import write_declaration


@pytest.fixture
def declaration_path(tmp_path: Path) -> Path:
    return write_declaration(tmp_path / "app")
