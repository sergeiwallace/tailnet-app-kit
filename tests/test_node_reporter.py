from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from tailnet_app_kit import contract
from tailnet_app_kit_test_helpers import run_cli, write_binding, write_declaration

PACKAGE = Path(__file__).resolve().parents[1]
VITEST = PACKAGE / "node_modules" / "vitest" / "vitest.mjs"
NODE = shutil.which("node")
REPO_CLAUSES = contract.clauses_of_kind("repo")
REPORTER = "@tailnet-app-kit/core/vitest-reporter"

pytestmark = pytest.mark.skipif(
    NODE is None or not VITEST.is_file(),
    reason="the JavaScript half is not installed: run npm ci in the package",
)

SUITE = """\
import {{ test }} from "vitest";
import {{ clauses }} from "{reporter}";

const failing = {failing};
const skipped = {skipped};

for (const id of {marked}) {{
  const run = skipped.includes(id) ? test.skip : test;
  run(`proves ${{id}}`, clauses(id), () => {{
    if (failing.includes(id)) throw new Error(`${{id}} is broken`);
  }});
}}
"""

PYTEST_SUITE = """\
import pytest


@pytest.mark.tailnet_app_kit_clause({clause!r})
def test_python_side():
    assert {passes}
"""


def _node_app(
    tmp_path: Path,
    *,
    marked: tuple[str, ...] = REPO_CLAUSES,
    failing: tuple[str, ...] = (),
    skipped: tuple[str, ...] = (),
) -> tuple[Path, Path]:
    app = tmp_path / "app"
    write_declaration(app)
    (app / "package.json").write_text('{"private": true, "type": "module"}\n')
    modules = app / "node_modules"
    (modules / "@tailnet-app-kit").mkdir(parents=True)
    (modules / "@tailnet-app-kit" / "core").symlink_to(PACKAGE)
    (modules / "vitest").symlink_to(PACKAGE / "node_modules" / "vitest")
    (app / "tests").mkdir()
    (app / "tests" / "clauses.test.js").write_text(
        SUITE.format(
            reporter=REPORTER,
            marked=json.dumps(list(marked)),
            failing=json.dumps(list(failing)),
            skipped=json.dumps(list(skipped)),
        )
    )
    binding = write_binding(
        tmp_path / "web-apps.toml", state_root=tmp_path / "state", repo_path=app
    )
    return app, binding


def _vitest_command() -> str:
    return f"{NODE} {VITEST} run --reporter=default --reporter={REPORTER}"


def _check_repo(app: Path, binding: Path, command: str):
    return run_cli(
        "check",
        "--repo",
        "--dir",
        str(app),
        "--binding",
        str(binding),
        "--machine",
        "example-host",
        "--test-command",
        command,
        env={contract.REVISION_ENV: "rev-node"},
        timeout=300,
    )


def _receipt(tmp_path: Path) -> dict:
    path = tmp_path / "state" / "fleet-ops" / "repo-receipt.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_given_a_node_suite_marking_every_repo_clause_when_check_repo_runs_with_the_vitest_reporter_then_every_clause_passes(
    tmp_path,
):
    app, binding = _node_app(tmp_path)
    result = _check_repo(app, binding, _vitest_command())
    assert result.returncode == 0, result.stdout + result.stderr
    receipt = _receipt(tmp_path)
    assert receipt["revision"] == "rev-node"
    assert set(receipt["clauses"]) == set(REPO_CLAUSES)
    for clause in REPO_CLAUSES:
        assert receipt["clauses"][clause]["result"] == "pass", clause
        assert f"proves {clause}" in receipt["clauses"][clause]["detail"]
        assert "clauses.test.js" in receipt["clauses"][clause]["detail"]


def test_given_a_failing_a_skipped_and_an_unmarked_clause_when_check_repo_runs_then_only_those_fail(
    tmp_path,
):
    failing, skipped, unmarked = REPO_CLAUSES[0], REPO_CLAUSES[1], REPO_CLAUSES[2]
    app, binding = _node_app(
        tmp_path,
        marked=tuple(clause for clause in REPO_CLAUSES if clause != unmarked),
        failing=(failing,),
        skipped=(skipped,),
    )
    result = _check_repo(app, binding, _vitest_command())
    assert result.returncode == 1
    clauses = _receipt(tmp_path)["clauses"]
    assert {
        clause for clause, value in clauses.items() if value["result"] == "fail"
    } == {
        failing,
        skipped,
        unmarked,
    }
    assert "no test" in clauses[unmarked]["detail"]


def test_given_an_unknown_clause_id_when_marked_then_the_reporter_ignores_it(tmp_path):
    app, binding = _node_app(tmp_path, marked=(*REPO_CLAUSES, "WA-99"))
    result = _check_repo(app, binding, _vitest_command())
    assert result.returncode == 0, result.stdout + result.stderr
    assert "WA-99" not in _receipt(tmp_path)["clauses"]


@pytest.mark.parametrize(
    ("python_passes", "expected"), [(False, "fail"), (True, "pass")]
)
def test_given_pytest_and_vitest_in_one_command_when_both_mark_a_clause_then_a_failure_on_either_side_wins(
    tmp_path, python_passes, expected
):
    clause = REPO_CLAUSES[0]
    app, binding = _node_app(tmp_path)
    (app / "tests" / "test_python_side.py").write_text(
        PYTEST_SUITE.format(clause=clause, passes=python_passes)
    )
    pytest_command = (
        f"{sys.executable} -m pytest -q -p tailnet_app_kit.pytest_plugin"
        " -p no:cacheprovider tests"
    )
    command = f"sh -c '{pytest_command}; {_vitest_command()}'"
    result = _check_repo(app, binding, command)
    assert result.returncode == (0 if python_passes else 1)
    assert _receipt(tmp_path)["clauses"][clause]["result"] == expected
