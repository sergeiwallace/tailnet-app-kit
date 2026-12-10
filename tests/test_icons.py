from __future__ import annotations

import struct
from pathlib import Path

import pytest

from tailnet_app_kit_test_helpers import run_cli

PACKAGE = Path(__file__).resolve().parents[1]
ICONS_CLI = PACKAGE / "js" / "icons-cli.js"
SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    '<rect width="64" height="64" rx="12" fill="#0f172a"/>'
    '<circle cx="32" cy="32" r="16" fill="#38bdf8"/></svg>\n'
)
ICON_FILES = {
    "apple-touch-icon.png",
    "favicon.ico",
    "favicon.svg",
    "maskable-icon-512x512.png",
    "pwa-192x192.png",
    "pwa-512x512.png",
    "pwa-64x64.png",
}

pytestmark = pytest.mark.skipif(
    not (PACKAGE / "node_modules" / "@vite-pwa" / "assets-generator").is_dir(),
    reason="the JavaScript half is not installed: run npm ci in the package",
)


@pytest.fixture
def app_dir(tmp_path: Path) -> Path:
    app = tmp_path / "app"
    (app / "icons").mkdir(parents=True)
    (app / "icons" / "app.svg").write_text(SVG, encoding="utf-8")
    bin_dir = app / "node_modules" / ".bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "tailnet-app-kit-icons").symlink_to(ICONS_CLI)
    return app


def _png_size(path: Path) -> tuple[int, int]:
    return struct.unpack(">II", path.read_bytes()[16:24])


def test_given_an_svg_when_icons_runs_then_it_writes_the_set_at_their_sizes(app_dir):
    result = run_cli("icons", "--dir", str(app_dir))
    assert result.returncode == 0, result.stderr
    icons = app_dir / "icons"
    assert {p.name for p in icons.iterdir()} == ICON_FILES | {"app.svg"}
    assert _png_size(icons / "apple-touch-icon.png") == (180, 180)
    assert _png_size(icons / "pwa-192x192.png") == (192, 192)
    assert _png_size(icons / "maskable-icon-512x512.png") == (512, 512)
    assert (icons / "favicon.ico").read_bytes()[6:8] == bytes([48, 48])
    assert (icons / "favicon.svg").read_text(encoding="utf-8") == SVG


def test_given_a_fresh_generation_when_icons_check_runs_then_it_passes_and_a_rerun_changes_no_byte(
    app_dir,
):
    assert run_cli("icons", "--dir", str(app_dir)).returncode == 0
    before = {p.name: p.read_bytes() for p in (app_dir / "icons").iterdir()}
    checked = run_cli("icons", "--check", "--dir", str(app_dir))
    assert checked.returncode == 0, checked.stderr
    assert "matches a fresh generation" in checked.stdout
    assert run_cli("icons", "--dir", str(app_dir)).returncode == 0
    assert {p.name: p.read_bytes() for p in (app_dir / "icons").iterdir()} == before


def test_given_a_committed_icon_that_differs_when_checked_then_it_exits_1_naming_the_file(
    app_dir,
):
    assert run_cli("icons", "--dir", str(app_dir)).returncode == 0
    changed = app_dir / "icons" / "pwa-192x192.png"
    changed.write_bytes(changed.read_bytes() + b"\0")
    result = run_cli("icons", "--check", "--dir", str(app_dir))
    assert result.returncode == 1
    assert f"{changed} differs from regeneration" in result.stderr
    assert "favicon.ico" not in result.stderr


def test_given_a_missing_committed_icon_when_checked_then_it_exits_1_naming_it(
    app_dir,
):
    assert run_cli("icons", "--dir", str(app_dir)).returncode == 0
    (app_dir / "icons" / "favicon.ico").unlink()
    result = run_cli("icons", "--check", "--dir", str(app_dir))
    assert result.returncode == 1
    assert f"{app_dir / 'icons' / 'favicon.ico'} is missing" in result.stderr


def test_given_a_changed_svg_when_checked_then_every_derived_file_is_named(app_dir):
    assert run_cli("icons", "--dir", str(app_dir)).returncode == 0
    (app_dir / "icons" / "app.svg").write_text(
        SVG.replace("#38bdf8", "#f97316"), encoding="utf-8"
    )
    result = run_cli("icons", "--check", "--dir", str(app_dir))
    assert result.returncode == 1
    for name in ICON_FILES:
        assert f"{app_dir / 'icons' / name} differs" in result.stderr


def test_given_no_svg_when_icons_runs_then_it_exits_2_naming_the_source(app_dir):
    (app_dir / "icons" / "app.svg").unlink()
    result = run_cli("icons", "--dir", str(app_dir))
    assert result.returncode == 2
    assert f"icon source {app_dir / 'icons' / 'app.svg'} is missing" in result.stderr


def test_given_no_installed_generator_when_icons_runs_then_it_exits_2_naming_the_install(
    tmp_path,
):
    bare = tmp_path / "bare"
    bare.mkdir()
    result = run_cli("icons", "--dir", str(bare), env={"PATH": str(tmp_path / "none")})
    assert result.returncode == 2
    assert "tailnet-app-kit-icons is not installed" in result.stderr
    assert "@tailnet-app-kit/core" in result.stderr
