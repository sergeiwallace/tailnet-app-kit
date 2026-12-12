from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tailnet_app_kit import contract
from tailnet_app_kit.boundary import scan_tree
from tailnet_app_kit.declaration import load_declaration
from tailnet_app_kit_test_helpers import managed_run, write_binding

PACKAGE = Path(__file__).resolve().parents[1]
COPIER = Path(sys.executable).with_name("copier")
NPM = shutil.which("npm")
UV = shutil.which("uv")
APP = "example-app"
PORT = 8520
BUILD_OUTPUTS = frozenset(
    {".venv", "node_modules", "dist", "__pycache__", "uv.lock", "package-lock.json"}
)

needs_toolchain = pytest.mark.skipif(
    NPM is None
    or UV is None
    or not (PACKAGE / "node_modules" / "@vite-pwa" / "assets-generator").is_dir(),
    reason="the render test needs npm, uv and the JavaScript half: run npm ci in the package",
)


def render(destination: Path, *answers: str) -> subprocess.CompletedProcess[str]:
    data = [part for answer in answers for part in ("--data", answer)]
    return managed_run(
        [str(COPIER), "copy", "--defaults", *data, str(PACKAGE), str(destination)],
        env=dict(os.environ),
        timeout=300,
        check=False,
    )


def run_in(app: Path, *argv: str, timeout: float = 900) -> str:
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT")
    }
    completed = managed_run(
        list(argv),
        cwd=app,
        env=env,
        timeout=timeout,
        check=False,
    )
    assert completed.returncode == 0, (
        f"{' '.join(argv)} exited {completed.returncode}\n{completed.stdout}\n{completed.stderr}"
    )
    return completed.stdout


def rendered_files(app: Path) -> dict[str, str]:
    found = {}
    for path in sorted(app.rglob("*")):
        relative = path.relative_to(app)
        if path.is_file() and not BUILD_OUTPUTS & set(relative.parts):
            found[str(relative)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


@needs_toolchain
def test_given_an_id_and_a_port_when_rendered_then_the_apps_own_tests_and_the_check_pass_with_no_edit(
    tmp_path,
):
    app = tmp_path / APP
    rendered = render(app, f"app_id={APP}", f"port={PORT}", f"kit_path={PACKAGE}")
    assert rendered.returncode == 0, rendered.stderr
    before = rendered_files(app)

    run_in(
        app,
        NPM,
        "install",
        "--install-links",
        "--no-audit",
        "--no-fund",
        "--prefer-offline",
    )
    run_in(app, NPM, "run", "build")
    run_in(app, UV, "sync")
    python_summary = run_in(app, UV, "run", "pytest", "-q").strip().splitlines()[-1]
    assert re.search(r"^\d+ passed", python_summary), python_summary
    assert not re.search(r"skipped|deselected|xfail", python_summary), python_summary
    js_summary = run_in(app, NPM, "test")
    assert re.search(r"Tests\s+\d+ passed \(\d+\)", js_summary), js_summary

    binding = write_binding(
        tmp_path / "web-apps.toml",
        state_root=tmp_path / "state",
        repo_path=app,
        port=PORT,
        app=APP,
    )
    check = run_in(
        app,
        UV,
        "run",
        "tailnet-app-kit",
        "check",
        "--repo",
        "--binding",
        str(binding),
        "--machine",
        "example-host",
    )
    results = dict(
        line.split(":", 1)[0].split(" ", 1)
        for line in check.splitlines()
        if line.startswith("WA-")
    )
    assert results == {clause: "pass" for clause in contract.clauses_of_kind("repo")}
    assert (tmp_path / "state" / APP / "repo-receipt.json").is_file()
    assert rendered_files(app) == before


@pytest.mark.parametrize(
    ("answers", "question", "value"),
    [
        (("app_id=Example-App", f"port={PORT}"), "app_id", '"Example-App"'),
        (("app_id=example/app", f"port={PORT}"), "app_id", '"example/app"'),
        ((f"app_id={APP}", "port=1023"), "port", "port 1023 "),
        ((f"app_id={APP}", "port=65536"), "port", "port 65536 "),
    ],
)
def test_given_a_bad_id_or_port_when_rendered_then_the_render_fails_naming_the_value(
    tmp_path, answers, question, value
):
    app = tmp_path / APP
    rendered = render(app, *answers)
    assert rendered.returncode != 0
    assert f"Validation error for question '{question}'" in rendered.stderr
    assert value in rendered.stderr
    assert not app.exists()


@pytest.mark.parametrize("port", [1024, 65535])
def test_given_a_port_at_a_bound_when_rendered_then_the_app_is_created_with_it(
    tmp_path, port
):
    app = tmp_path / APP
    rendered = render(app, f"app_id={APP}", f"port={port}")
    assert rendered.returncode == 0, rendered.stderr
    assert load_declaration(app / "webapp.toml").id == APP
    deploy = (app / "docs" / "procedures" / f"{APP}-deploy.md").read_text()
    assert f"port = {port}\n" in deploy
    assert f"apiPort: {port} " in (app / "vite.config.js").read_text()
    answers = (app / ".copier-answers.yml").read_text().splitlines()
    source_line = answers.index(f"_src_path: {PACKAGE}") + 1
    assert [
        finding
        for finding in scan_tree(app)
        if not finding.startswith(f".copier-answers.yml:{source_line}:")
    ] == []
