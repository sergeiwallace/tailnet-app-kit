from __future__ import annotations

import json
import os
import plistlib
import shutil
from pathlib import Path

import pytest

from tailnet_app_kit import contract
from tailnet_app_kit_test_helpers import (
    binding_text,
    managed_run,
    run_cli,
    write_declaration,
)

KIT = "/srv/user/.local/bin/tailnet-app-kit"


def _setup(tmp_path: Path, **binding_kwargs) -> tuple[Path, Path, Path]:
    declaration = write_declaration(tmp_path / "repo")
    binding = tmp_path / "web-apps.toml"
    binding.write_text(
        binding_text(
            state_root=Path("/srv/user/.local/state/tak"),
            repo_path=Path("/srv/user/src/fleet-ops"),
            **binding_kwargs,
        )
    )
    return declaration, binding, tmp_path / "out"


def _generate(declaration: Path, binding: Path, out: Path):
    return run_cli(
        "generate",
        "--declaration",
        str(declaration),
        "--binding",
        str(binding),
        "--machine",
        "example-host",
        "--out",
        str(out),
        "--kit-command",
        KIT,
        "--user",
        "user",
    )


def test_given_declaration_and_binding_when_generated_then_unit_has_wa7_directives(
    tmp_path,
):
    declaration, binding, out = _setup(
        tmp_path,
        extra_keys='exec_wrapper = "/srv/user/bin/secrets-run --quiet"\n'
        'environment = { HOME = "/srv/user", NOTE = "two words" }\n'
        'environment_file = "/srv/user/.config/fleet.env"',
    )
    result = _generate(declaration, binding, out)
    assert result.returncode == 0, result.stderr
    unit = (out / "fleet-ops.service").read_text()
    for directive in (
        "Restart=on-failure",
        "RestartSec=5",
        "StartLimitBurst=5",
        "StartLimitIntervalSec=300",
        "TimeoutStopSec=15",
        "KillSignal=SIGTERM",
        "WantedBy=default.target",
        "WorkingDirectory=/srv/user/src/fleet-ops",
        "Environment=TAILNET_APP_PORT=8520",
        "Environment=TAILNET_APP_STATE_DIR=/srv/user/.local/state/tak/fleet-ops",
        "Environment=HOME=/srv/user",
        'Environment="NOTE=two words"',
        "EnvironmentFile=/srv/user/.config/fleet.env",
        "ExecStart=/srv/user/bin/secrets-run --quiet uv run fleet-ops serve",
    ):
        assert directive in unit.splitlines(), directive


def test_given_a_start_without_wrapper_when_generated_then_execstart_goes_through_env(
    tmp_path,
):
    declaration, binding, out = _setup(tmp_path)
    assert _generate(declaration, binding, out).returncode == 0
    unit = (out / "fleet-ops.service").read_text()
    assert "ExecStart=/usr/bin/env uv run fleet-ops serve" in unit.splitlines()


def test_given_declaration_when_generated_then_health_timer_and_service_run_the_probe(
    tmp_path,
):
    declaration, binding, out = _setup(tmp_path)
    assert _generate(declaration, binding, out).returncode == 0
    assert (out / "fleet-ops-health.service").read_text() == (
        "[Unit]\n"
        "Description=Fleet operations health probe (tailnet-app-kit)\n"
        "\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"ExecStart={KIT} health-probe --app fleet-ops --binding {binding} --machine example-host\n"
    )
    assert (out / "fleet-ops-health.timer").read_text() == (
        "[Unit]\n"
        "Description=Fleet operations health probe timer (tailnet-app-kit)\n"
        "\n"
        "[Timer]\n"
        "OnBootSec=60\n"
        "OnUnitActiveSec=60\n"
        "AccuracySec=5\n"
        "Unit=fleet-ops-health.service\n"
        "\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )


def test_given_a_wrapper_with_specifiers_and_quotes_when_generated_then_execstart_escapes_each_token(
    tmp_path,
):
    declaration, binding, out = _setup(
        tmp_path,
        extra_keys="exec_wrapper = '''/srv/user/bin/secrets-exec 50% $HOME 'say \"hi\"' 'a\\b' '''",
    )
    assert _generate(declaration, binding, out).returncode == 0
    unit = (out / "fleet-ops.service").read_text().splitlines()
    assert (
        'ExecStart=/srv/user/bin/secrets-exec "50%%" "$$HOME" "say \\"hi\\"" "a\\\\b"'
        " uv run fleet-ops serve" in unit
    )


def test_given_declaration_when_generated_then_launch_daemons_set_username_and_keepalive(
    tmp_path,
):
    declaration, binding, out = _setup(tmp_path)
    assert _generate(declaration, binding, out).returncode == 0
    assert plistlib.loads((out / "tailnet-app-kit.fleet-ops.plist").read_bytes()) == {
        "Label": "tailnet-app-kit.fleet-ops",
        "UserName": "user",
        "RunAtLoad": True,
        "KeepAlive": True,
        "ExitTimeOut": 15,
        "ThrottleInterval": 5,
        "WorkingDirectory": "/srv/user/src/fleet-ops",
        "ProgramArguments": ["/usr/bin/env", "uv", "run", "fleet-ops", "serve"],
        "EnvironmentVariables": {
            contract.PORT_ENV: "8520",
            contract.STATE_DIR_ENV: "/srv/user/.local/state/tak/fleet-ops",
        },
    }
    assert plistlib.loads(
        (out / "tailnet-app-kit.fleet-ops-health.plist").read_bytes()
    ) == {
        "Label": "tailnet-app-kit.fleet-ops-health",
        "UserName": "user",
        "RunAtLoad": False,
        "StartInterval": 60,
        "ProgramArguments": [
            KIT,
            "health-probe",
            "--app",
            "fleet-ops",
            "--binding",
            str(binding),
            "--machine",
            "example-host",
        ],
    }


def test_given_declaration_when_generated_then_registry_row_has_the_portal_fields(
    tmp_path,
):
    declaration, binding, out = _setup(tmp_path)
    assert _generate(declaration, binding, out).returncode == 0
    row = json.loads((out / "registry-row.json").read_text())
    assert row == {
        "id": "fleet-ops",
        "title": "Fleet operations",
        "path": "/fleet-ops",
        "upstream": "http://127.0.0.1:8520",
        "kind": "portal",
        "health": "/healthz",
    }
    assert set(row) == set(contract.REGISTRY_FIELDS)
    assert row["kind"] in contract.REGISTRY_KINDS


def test_given_no_out_when_generated_then_the_files_land_in_the_app_state_generated_dir(
    tmp_path,
):
    declaration = write_declaration(tmp_path / "repo")
    binding = tmp_path / "web-apps.toml"
    binding.write_text(
        binding_text(
            state_root=tmp_path / "state",
            repo_path=tmp_path / "src" / "fleet-ops",
        )
    )
    result = run_cli(
        "generate",
        "--declaration",
        str(declaration),
        "--binding",
        str(binding),
        "--machine",
        "example-host",
        "--kit-command",
        KIT,
        "--user",
        "user",
    )
    assert result.returncode == 0, result.stderr
    generated = tmp_path / "state" / "fleet-ops" / "generated"
    assert sorted(path.name for path in generated.iterdir()) == [
        "fleet-ops-health.service",
        "fleet-ops-health.timer",
        "fleet-ops.service",
        "registry-row.json",
        "tailnet-app-kit.fleet-ops-health.plist",
        "tailnet-app-kit.fleet-ops.plist",
    ]
    assert (generated / "registry-row.json").read_text() == (
        "{\n"
        '  "health": "/healthz",\n'
        '  "id": "fleet-ops",\n'
        '  "kind": "portal",\n'
        '  "path": "/fleet-ops",\n'
        '  "title": "Fleet operations",\n'
        '  "upstream": "http://127.0.0.1:8520"\n'
        "}\n"
    )
    for name in (
        "tailnet-app-kit.fleet-ops.plist",
        "tailnet-app-kit.fleet-ops-health.plist",
    ):
        keys = list(plistlib.loads((generated / name).read_bytes()))
        assert keys == sorted(keys), name


def test_given_a_generated_set_when_generated_again_then_no_byte_changes(tmp_path):
    declaration, binding, _ = _setup(tmp_path)
    out = tmp_path / "out"
    assert _generate(declaration, binding, out).returncode == 0
    before = {
        path.name: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in out.iterdir()
    }
    second = _generate(declaration, binding, out)
    assert second.returncode == 0
    assert second.stdout == ""
    after = {
        path.name: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in out.iterdir()
    }
    assert after == before
    assert len(before) == 6


def test_given_a_changed_declaration_when_generated_then_only_the_changed_files_are_rewritten(
    tmp_path,
):
    declaration, binding, out = _setup(tmp_path)
    assert _generate(declaration, binding, out).returncode == 0
    text = declaration.read_text().replace('"Fleet operations"', '"Fleet board"')
    declaration.write_text(text)
    result = _generate(declaration, binding, out)
    assert result.returncode == 0
    assert "fleet-ops.service" in result.stdout
    assert "registry-row.json" in result.stdout
    assert (
        "Description=Fleet board (tailnet-app-kit)"
        in (out / "fleet-ops.service").read_text()
    )


def test_given_a_port_collision_when_generated_then_it_fails_naming_both_apps(tmp_path):
    other = (
        '[[app]]\napp = "other-app"\nport = 8520\nmachines = ["example-host"]\n'
        'repo_path = "/srv/user/src/other"\nalert_command = "/srv/user/bin/alert"\n'
    )
    declaration, binding, out = _setup(tmp_path, extra_rows=other)
    result = _generate(declaration, binding, out)
    assert result.returncode != 0
    assert "'fleet-ops'" in result.stderr and "'other-app'" in result.stderr
    assert not out.exists()


@pytest.mark.parametrize("key", ["port", "repo_path", "alert_command", "machines"])
def test_given_a_missing_binding_key_when_generated_then_it_fails_naming_it_and_writes_nothing(
    tmp_path, key
):
    declaration, binding, out = _setup(tmp_path)
    lines = [
        line
        for line in binding.read_text().splitlines()
        if not line.startswith(f"{key} =")
    ]
    binding.write_text("\n".join(lines))
    result = _generate(declaration, binding, out)
    assert result.returncode != 0
    assert repr(key) in result.stderr
    assert not out.exists()


def test_given_a_missing_host_table_when_generated_then_it_fails_naming_it(tmp_path):
    declaration, binding, out = _setup(tmp_path)
    text = binding.read_text().replace("[host.example-host]", "[host.second-host]")
    binding.write_text(text)
    result = _generate(declaration, binding, out)
    assert result.returncode != 0
    assert "[host.example-host] state_root" in result.stderr
    assert not out.exists()


@pytest.mark.skipif(
    shutil.which("systemd-analyze") is None, reason="no systemd-analyze"
)
def test_given_a_generated_unit_when_verified_by_systemd_then_it_has_no_errors(
    tmp_path,
):
    declaration, binding, out = _setup(tmp_path)
    assert _generate(declaration, binding, out).returncode == 0
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    result = managed_run(
        ["systemd-analyze", "--user", "verify", str(out / "fleet-ops.service")],
        env={**os.environ, "XDG_RUNTIME_DIR": str(runtime)},
        timeout=60,
        check=False,
    )
    unexpected = [
        line
        for line in result.stderr.splitlines()
        if "fleet-ops.service" in line and "WorkingDirectory" not in line
    ]
    assert unexpected == []
