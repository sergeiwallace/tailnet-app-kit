from __future__ import annotations

import fcntl
import os
from pathlib import Path

import pytest
import yaml

from tailnet_app_kit import contract
from tailnet_app_kit_test_helpers import (
    EXAMPLE_DECLARATION,
    binding_text,
    run_cli,
    write_declaration,
)

PORTAL_ROWS = """\
- id: beads
  title: Beads
  path: /beads
  upstream: http://127.0.0.1:4810
  kind: portal
  health: /healthz
- id: grafana
  title: Grafana
  path: /grafana
  upstream: http://127.0.0.1:3000/grafana
  kind: external
  health: /api/health
- id: eve-actions
  title: Eve Actions
  path: /actions
  upstream: http://127.0.0.1:8001/actions
  kind: external
"""
FLEET_OPS_ROW = {
    "id": "fleet-ops",
    "title": "Fleet operations",
    "path": "/fleet-ops",
    "upstream": "http://127.0.0.1:8520",
    "kind": "portal",
    "health": "/healthz",
}


class Host:
    def __init__(
        self, tmp_path: Path, *, registry_key: bool = True, rows: str = PORTAL_ROWS
    ):
        self.registry = tmp_path / "portal" / "apps.yaml"
        if rows is not None:
            self.registry.parent.mkdir(parents=True)
            self.registry.write_text(rows)
        repo = tmp_path / "repo"
        write_declaration(repo, EXAMPLE_DECLARATION)
        self.state_root = tmp_path / "state"
        text = binding_text(state_root=self.state_root, repo_path=repo)
        if registry_key:
            text = text.replace(
                f'state_root = "{self.state_root}"\n',
                f'state_root = "{self.state_root}"\nregistry = "{self.registry}"\n',
            )
        self.binding = tmp_path / "web-apps.toml"
        self.binding.write_text(text)

    def run(self, action: str = "apply", app: str = "fleet-ops", *extra: str):
        return run_cli(
            "registry",
            action,
            "--app",
            app,
            "--binding",
            str(self.binding),
            "--machine",
            "example-host",
            *extra,
        )

    def rows(self) -> list[dict]:
        return yaml.safe_load(self.registry.read_text())


def test_given_a_portal_registry_with_other_apps_when_applied_then_the_app_row_is_added_and_the_rest_kept(
    tmp_path,
):
    host = Host(tmp_path)
    result = host.run()
    assert result.returncode == 0, result.stderr
    assert host.registry.read_text().startswith(PORTAL_ROWS)
    assert host.rows() == [*yaml.safe_load(PORTAL_ROWS), FLEET_OPS_ROW]
    assert set(FLEET_OPS_ROW) == set(contract.REGISTRY_FIELDS)


def test_given_an_applied_row_when_applied_again_then_no_byte_changes(tmp_path):
    host = Host(tmp_path)
    assert host.run().returncode == 0
    before = host.registry.read_bytes()
    stamp = host.registry.stat().st_mtime_ns
    result = host.run()
    assert result.returncode == 0, result.stderr
    assert "nothing was changed" in result.stdout
    assert host.registry.read_bytes() == before
    assert host.registry.stat().st_mtime_ns == stamp


def test_given_a_stale_row_for_the_app_when_applied_then_it_is_replaced_in_place(
    tmp_path,
):
    stale = PORTAL_ROWS.replace(
        "- id: grafana",
        "- id: fleet-ops\n  title: Old\n  path: /fleet-ops\n  upstream: http://127.0.0.1:1\n  kind: external\n- id: grafana",
    )
    host = Host(tmp_path, rows=stale)
    assert host.run().returncode == 0
    ids = [row["id"] for row in host.rows()]
    assert ids == ["beads", "fleet-ops", "grafana", "eve-actions"]
    assert host.rows()[1] == FLEET_OPS_ROW


def test_given_another_app_on_the_path_when_applied_then_exit_3_names_it_and_nothing_changes(
    tmp_path,
):
    taken = (
        PORTAL_ROWS
        + "- id: ops\n  title: Ops\n  path: /fleet-ops\n  upstream: http://127.0.0.1:9\n  kind: external\n"
    )
    host = Host(tmp_path, rows=taken)
    result = host.run()
    assert result.returncode == 3
    assert "'ops'" in result.stderr and "/fleet-ops" in result.stderr
    assert host.registry.read_text() == taken


def test_given_no_registry_file_when_applied_then_it_is_created_with_the_row(tmp_path):
    host = Host(tmp_path, rows=None)
    result = host.run()
    assert result.returncode == 0, result.stderr
    assert host.rows() == [FLEET_OPS_ROW]


@pytest.mark.parametrize("action", ["apply", "remove"])
def test_given_a_host_without_a_registry_key_when_run_then_exit_2_names_the_key_and_nothing_changes(
    tmp_path, action
):
    host = Host(tmp_path, registry_key=False)
    result = host.run(action)
    assert result.returncode == 2
    assert "[host.example-host] registry" in result.stderr
    assert host.registry.read_text() == PORTAL_ROWS


@pytest.mark.parametrize(
    "broken",
    ["id: beads\npath: /beads\n", "- just a string\n", "- id: [unclosed\n"],
)
def test_given_a_registry_that_is_not_a_list_of_rows_when_applied_then_exit_2_names_the_file_and_nothing_changes(
    tmp_path, broken
):
    host = Host(tmp_path, rows=broken)
    result = host.run()
    assert result.returncode == 2
    assert str(host.registry) in result.stderr
    assert host.registry.read_text() == broken


def test_given_the_host_lock_held_when_applied_then_exit_4_and_nothing_changes(
    tmp_path,
):
    host = Host(tmp_path)
    lock = host.state_root / "serve.lock"
    lock.parent.mkdir(parents=True)
    with open(lock, "a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        result = host.run("apply", "fleet-ops", "--lock-timeout", "0.2")
    assert result.returncode == 4
    assert host.registry.read_text() == PORTAL_ROWS


def test_given_an_applied_row_when_removed_then_only_that_row_goes(tmp_path):
    host = Host(tmp_path)
    assert host.run().returncode == 0
    result = host.run("remove")
    assert result.returncode == 0, result.stderr
    assert host.rows() == yaml.safe_load(PORTAL_ROWS)


def test_given_no_row_for_the_app_when_removed_then_exit_0_and_no_byte_changes(
    tmp_path,
):
    host = Host(tmp_path)
    result = host.run("remove")
    assert result.returncode == 0, result.stderr
    assert "nothing was changed" in result.stdout
    assert host.registry.read_text() == PORTAL_ROWS


def test_given_the_shell_root_row_when_applied_then_it_adds_no_row(tmp_path):
    host = Host(tmp_path)
    shell_repo = tmp_path / "shell"
    write_declaration(
        shell_repo,
        EXAMPLE_DECLARATION.replace('id = "fleet-ops"', f'id = "{contract.SHELL_APP}"')
        .replace('dependencies = ["pr-cache"]', "dependencies = []")
        .replace('"fleet-ops", "serve"', '"app-shell", "serve"'),
    )
    host.binding.write_text(
        host.binding.read_text()
        + f'\n[[app]]\napp = "{contract.SHELL_APP}"\nport = 8501\nmachines = ["example-host"]\n'
        f'repo_path = "{shell_repo}"\nalert_command = "/srv/user/bin/alert"\nroot = true\n'
    )
    result = host.run("apply", contract.SHELL_APP)
    assert result.returncode == 0, result.stderr
    assert host.registry.read_text() == PORTAL_ROWS


def test_given_a_checkout_declaring_another_app_when_applied_then_exit_2_names_both_and_nothing_changes(
    tmp_path,
):
    host = Host(tmp_path)
    write_declaration(
        tmp_path / "repo",
        EXAMPLE_DECLARATION.replace('id = "fleet-ops"', 'id = "board"'),
    )
    result = host.run()
    assert result.returncode == 2
    assert "'board'" in result.stderr and "'fleet-ops'" in result.stderr
    assert host.registry.read_text() == PORTAL_ROWS


@pytest.mark.parametrize(
    "duplicate",
    [
        "- id: beads\n  title: Beads again\n  path: /beads-2\n  upstream: http://127.0.0.1:1\n  kind: external\n",
        "- id: beads-2\n  title: Beads again\n  path: /beads\n  upstream: http://127.0.0.1:1\n  kind: external\n",
    ],
)
@pytest.mark.parametrize("action", ["apply", "remove"])
def test_given_a_registry_with_a_duplicate_id_or_path_when_run_then_exit_2_names_it_and_nothing_changes(
    tmp_path, duplicate, action
):
    rows = PORTAL_ROWS + duplicate
    host = Host(tmp_path, rows=rows)
    result = host.run(action)
    assert result.returncode == 2
    assert "duplicate" in result.stderr
    assert host.registry.read_text() == rows


def test_given_a_private_registry_file_when_applied_then_its_mode_is_kept(tmp_path):
    host = Host(tmp_path)
    host.registry.chmod(0o600)
    assert host.run().returncode == 0
    assert host.registry.stat().st_mode & 0o777 == 0o600


def test_given_a_symlink_at_the_old_temporary_name_when_applied_then_its_target_is_untouched(
    tmp_path,
):
    host = Host(tmp_path)
    target = tmp_path / "elsewhere.txt"
    target.write_text("keep\n")
    (host.registry.parent / f".{host.registry.name}.tmp").symlink_to(target)
    assert host.run().returncode == 0
    assert target.read_text() == "keep\n"
    assert host.rows()[-1] == FLEET_OPS_ROW


def test_given_a_stale_row_for_the_shell_when_removed_then_it_goes(tmp_path):
    host = Host(
        tmp_path,
        rows=PORTAL_ROWS
        + f"- id: {contract.SHELL_APP}\n  title: Portal\n  path: /{contract.SHELL_APP}\n"
        "  upstream: http://127.0.0.1:8501\n  kind: portal\n  health: /healthz\n",
    )
    shell_repo = tmp_path / "shell"
    write_declaration(
        shell_repo,
        EXAMPLE_DECLARATION.replace('id = "fleet-ops"', f'id = "{contract.SHELL_APP}"')
        .replace('dependencies = ["pr-cache"]', "dependencies = []")
        .replace('"fleet-ops", "serve"', '"app-shell", "serve"'),
    )
    host.binding.write_text(
        host.binding.read_text()
        + f'\n[[app]]\napp = "{contract.SHELL_APP}"\nport = 8501\nmachines = ["example-host"]\n'
        f'repo_path = "{shell_repo}"\nalert_command = "/srv/user/bin/alert"\nroot = true\n'
    )
    result = host.run("remove", contract.SHELL_APP)
    assert result.returncode == 0, result.stderr
    assert host.registry.read_text() == PORTAL_ROWS


def test_given_a_new_registry_file_when_applied_then_it_follows_the_umask(tmp_path):
    host = Host(tmp_path, rows=None)
    previous = os.umask(0o077)
    try:
        assert host.run().returncode == 0
    finally:
        os.umask(previous)
    assert host.registry.stat().st_mode & 0o777 == 0o600


def test_given_a_title_naming_the_registry_directory_when_generated_then_it_fails_naming_the_field(
    tmp_path,
):
    host = Host(tmp_path)
    host.binding.write_text(
        host.binding.read_text().replace(
            f'registry = "{host.registry}"',
            'registry = "/srv/private-portal/apps.yaml"',
        )
    )
    write_declaration(
        tmp_path / "repo",
        EXAMPLE_DECLARATION.replace(
            'title = "Fleet operations"', 'title = "private-portal board"'
        ),
    )
    result = run_cli(
        "generate",
        "--declaration",
        str(tmp_path / "repo" / "webapp.toml"),
        "--binding",
        str(host.binding),
        "--machine",
        "example-host",
        "--out",
        str(tmp_path / "out"),
        "--kit-command",
        "tailnet-app-kit",
        "--user",
        "user",
    )
    assert result.returncode == 2
    assert "title" in result.stderr and "private-portal" in result.stderr
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    "command",
    [
        ("health-probe", "--app", "fleet-ops"),
        ("check", "--host", "--app", "fleet-ops", "--socket", "/nonexistent.sock"),
    ],
)
def test_given_a_checkout_declaring_another_app_when_probed_or_host_checked_then_exit_2_names_both(
    tmp_path, command
):
    host = Host(tmp_path)
    write_declaration(
        tmp_path / "repo",
        EXAMPLE_DECLARATION.replace('id = "fleet-ops"', 'id = "board"'),
    )
    result = run_cli(
        *command, "--binding", str(host.binding), "--machine", "example-host"
    )
    assert result.returncode == 2
    assert "'board'" in result.stderr and "'fleet-ops'" in result.stderr
    assert not (host.state_root / "fleet-ops" / "health.json").exists()
