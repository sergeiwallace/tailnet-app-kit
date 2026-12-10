from __future__ import annotations

import json
import os
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tailnet_app_kit import contract, receipts
from tailnet_app_kit_test_helpers import (
    free_port,
    managed_run,
    managed_spawn,
    run_cli,
    stop_process,
    wait_healthz,
)
from test_check import Proxy

PACKAGE = Path(__file__).resolve().parents[1]
FRONTEND = PACKAGE / "tests" / "js" / "frontend.js"
FIXTURE = PACKAGE / "tests" / "js" / "member-fixture.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    NODE is None or not (PACKAGE / "node_modules" / "vite").is_dir(),
    reason="the JavaScript half is not installed: run npm ci in the package",
)


def _passing(kind: str) -> dict[str, dict[str, str]]:
    return {
        clause: {"result": "pass", "detail": f"{kind} fixture"}
        for clause in contract.clauses_of_kind(kind)
    }


@pytest.fixture(scope="module")
def dist(tmp_path_factory) -> Path:
    app = tmp_path_factory.mktemp("node-frontend")
    script = (
        f"import {{ buildFrontend, writeFrontend }} from {json.dumps(str(FRONTEND))};\n"
        f"await buildFrontend(await writeFrontend({json.dumps(str(app))}));\n"
    )
    built = managed_run(
        [NODE, "--input-type=module", "-e", script],
        cwd=PACKAGE,
        timeout=600,
        check=False,
    )
    assert built.returncode == 0, built.stderr
    return app / "dist"


@pytest.fixture
def node_member(tmp_path, dist) -> Iterator[callable]:
    started: list[tuple[Any, Proxy]] = []

    def start(dependency_up: bool = True) -> tuple[Proxy, Path]:
        port = free_port()
        state = tmp_path / "state" / "fleet-ops"
        marker = tmp_path / "pr-cache.up"
        if dependency_up:
            marker.write_text("", encoding="utf-8")
        declaration = tmp_path / "webapp.toml"
        shutil.copy(dist.parent / "webapp.toml", declaration)
        process = managed_spawn(
            [NODE, str(FIXTURE)],
            env={
                **os.environ,
                contract.PORT_ENV: str(port),
                contract.REVISION_ENV: "rev-1",
                contract.STATE_DIR_ENV: str(state),
                "FIXTURE_DECLARATION": str(declaration),
                "FIXTURE_STATIC": str(dist),
                "FIXTURE_DEPENDENCY_FILE": str(marker),
            },
            capture_output=True,
        )
        proxy = Proxy(port)
        started.append((process, proxy))
        wait_healthz(port)
        receipts.write_json(
            state / "repo-receipt.json",
            receipts.make_receipt(
                app="fleet-ops",
                kind="repo",
                revision="rev-1",
                clauses=_passing("repo"),
            ),
        )
        receipts.write_json(
            state / "host-receipt.json",
            receipts.make_receipt(
                app="fleet-ops",
                kind="host",
                revision="rev-1",
                clauses=_passing("host"),
                started_at="2026-01-01T00:00:00.000000Z",
            ),
        )
        return proxy, state

    yield start
    for process, proxy in started:
        proxy.stop()
        stop_process(process)


def _lines(stdout: str) -> dict[str, str]:
    found = {}
    for line in stdout.splitlines():
        clause, _, rest = line.partition(" ")
        if clause.startswith("WA-"):
            found[clause] = rest.split(":", 1)[0]
    return found


def test_given_a_node_member_with_a_vite_built_frontend_when_checked_remotely_then_every_clause_passes(
    node_member, tmp_path
):
    proxy, state = node_member()
    out = tmp_path / "remote" / "conformance.json"
    result = run_cli("check", proxy.url, "--out", str(out))
    assert result.returncode == 0, result.stdout + result.stderr
    assert _lines(result.stdout) == {
        clause: "pass" for clause in (*contract.RECORDED_CLAUSES, "WA-17")
    }
    remote = json.loads((tmp_path / "remote" / "remote-receipt.json").read_text())
    assert set(remote["clauses"]) == set(contract.clauses_of_kind("remote"))
    assert all(value["result"] == "pass" for value in remote["clauses"].values())
    assert (state / "app.pid").read_text(encoding="utf-8").strip().isdigit()


def test_given_a_node_member_whose_dependency_is_down_when_checked_remotely_then_only_wa6_fails(
    node_member, tmp_path
):
    proxy, _ = node_member(dependency_up=False)
    result = run_cli("check", proxy.url, "--out", str(tmp_path / "conformance.json"))
    assert result.returncode == 1
    merged = _lines(result.stdout)
    assert merged.pop("WA-6") == "fail"
    assert set(merged.values()) == {"pass"}
