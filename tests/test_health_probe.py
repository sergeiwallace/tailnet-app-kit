from __future__ import annotations

import http.server
import json
import os
import plistlib
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import pytest

from tailnet_app_kit import contract
from tailnet_app_kit_test_helpers import (
    EXAMPLE_DECLARATION,
    TESTS,
    binding_text,
    free_port,
    managed_run,
    managed_spawn,
    run_cli,
    stop_process,
    wait_healthz,
    write_declaration,
)

ALERT_SCRIPT = "import sys\nopen(sys.argv[1], 'a').write(sys.argv[2] + '\\n')\n"
SYSTEMCTL_STUB = (
    '#!/bin/sh\necho "$@" >> "$SYSTEMCTL_LOG"\n'
    'if [ -n "$SYSTEMCTL_EXIT" ]; then echo "Unit is masked." >&2; exit "$SYSTEMCTL_EXIT"; fi\n'
)


class Host:
    def __init__(
        self, tmp_path: Path, app_id: str = "fleet-ops", port: int | None = None
    ) -> None:
        self.app_id = app_id
        self.port = port or free_port()
        self.repo = tmp_path / "repo"
        self.state_root = tmp_path / "state"
        self.state = self.state_root / app_id
        self.alerts = tmp_path / "alerts.log"
        self.systemctl_log = tmp_path / "systemctl.log"
        declaration = EXAMPLE_DECLARATION.replace('"fleet-ops"', f'"{app_id}"', 1)
        self.declaration = write_declaration(self.repo, declaration)
        alert = tmp_path / "alert.py"
        alert.write_text(ALERT_SCRIPT)
        self.binding = tmp_path / "web-apps.toml"
        self.binding.write_text(
            binding_text(
                state_root=self.state_root,
                repo_path=self.repo,
                port=self.port,
                app=app_id,
                alert_command=f"{sys.executable} {alert} {self.alerts}",
            )
        )
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        stub = bin_dir / "systemctl"
        stub.write_text(SYSTEMCTL_STUB)
        stub.chmod(0o755)
        self.stub_env = {
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "SYSTEMCTL_LOG": str(self.systemctl_log),
        }

    def probe(self, *extra: str, stub: bool = True) -> subprocess.CompletedProcess[str]:
        return run_cli(
            "health-probe",
            "--app",
            self.app_id,
            "--binding",
            str(self.binding),
            "--machine",
            "example-host",
            *extra,
            env=self.stub_env if stub else None,
        )

    def alert_lines(self) -> list[str]:
        return self.alerts.read_text().splitlines() if self.alerts.exists() else []

    def restarts(self) -> list[str]:
        return (
            self.systemctl_log.read_text().splitlines()
            if self.systemctl_log.exists()
            else []
        )

    def state_file(self) -> dict:
        return json.loads((self.state / "health.json").read_text())

    def start_app(
        self,
        *,
        dependency_file: Path | None = None,
        ignore_sigterm: bool = False,
        extra_env: dict[str, str] | None = None,
    ) -> Any:
        env = {
            **os.environ,
            "FIXTURE_DECLARATION": str(self.declaration),
            contract.PORT_ENV: str(self.port),
            contract.STATE_DIR_ENV: str(self.state),
            contract.REVISION_ENV: "rev-1",
            **(extra_env or {}),
        }
        if dependency_file is not None:
            env["FIXTURE_DEPENDENCY_FILE"] = str(dependency_file)
        if ignore_sigterm:
            env["FIXTURE_IGNORE_SIGTERM"] = "1"
        process = managed_spawn(  # fleet-testkit: allow process boundary is the subject: health-probe probes and signals a live fixture_app server
            [sys.executable, str(TESTS / "fixture_app.py")],
            env=env,
            capture_output=False,
        )
        wait_healthz(self.port)
        return process


def _stop(process: Any) -> None:
    stop_process(process)


def test_given_three_failed_probes_when_probed_then_it_restarts_and_alerts_once(
    tmp_path,
):
    host = Host(tmp_path)
    for _ in range(2):
        assert host.probe().returncode == 1
    assert host.restarts() == [] and host.alert_lines() == []
    assert host.state_file()["failures"] == 2
    assert host.probe().returncode == 1
    assert host.restarts() == ["--user restart fleet-ops.service"]
    assert len(host.alert_lines()) == 1
    assert host.alert_lines()[0].startswith(
        "fleet-ops: /healthz failed 3 consecutive probes"
    )
    assert host.alert_lines()[0].endswith("; restarted fleet-ops.service")
    assert (
        f"(no answer from http://127.0.0.1:{host.port}/healthz: "
        in (host.alert_lines()[0])
    )
    assert host.state_file() == {"failures": 0, "alerted": True}


def test_given_a_failing_systemctl_restart_when_the_threshold_is_reached_then_the_alert_names_its_exit_and_stderr(
    tmp_path,
):
    host = Host(tmp_path)
    host.stub_env["SYSTEMCTL_EXIT"] = "1"
    for _ in range(3):
        assert host.probe().returncode == 1
    assert host.restarts() == ["--user restart fleet-ops.service"]
    assert len(host.alert_lines()) == 1
    assert host.alert_lines()[0].endswith(
        "; restart failed: systemctl exited 1: Unit is masked."
    )


@pytest.mark.parametrize(
    ("command", "logged"),
    [
        ("{python} -c 'raise SystemExit(3)'", "alert command exited 3"),
        ("{missing}", "alert command failed: [Errno 2]"),
    ],
)
def test_given_a_failing_alert_command_when_the_threshold_is_reached_then_the_probe_logs_it(
    tmp_path, command, logged
):
    host = Host(tmp_path)
    alert = command.format(python=sys.executable, missing=tmp_path / "no-alert")
    text = host.binding.read_text()
    line = next(row for row in text.splitlines() if row.startswith("alert_command ="))
    host.binding.write_text(text.replace(line, f'alert_command = "{alert}"'))
    results = [host.probe() for _ in range(3)]
    assert host.restarts() == ["--user restart fleet-ops.service"]
    assert f"tailnet-app-kit health-probe: {logged}" in results[-1].stderr


def test_given_a_restarted_streak_when_a_fourth_failure_comes_then_it_does_not_alert_again(
    tmp_path,
):
    host = Host(tmp_path)
    for _ in range(6):
        host.probe()
    assert len(host.restarts()) == 2
    assert len(host.alert_lines()) == 1


def test_given_a_pass_between_failures_when_probed_then_the_count_resets_and_the_alert_rearms(
    tmp_path,
):
    host = Host(tmp_path)
    for _ in range(3):
        host.probe()
    assert len(host.alert_lines()) == 1
    process = host.start_app()
    try:
        assert host.probe().returncode == 0
        assert host.state_file() == {"failures": 0, "alerted": False}
    finally:
        _stop(process)
    host.probe()
    host.probe()
    assert len(host.restarts()) == 1
    host.probe()
    assert len(host.restarts()) == 2
    assert len(host.alert_lines()) == 2


def test_given_two_failures_then_a_pass_when_two_more_fail_then_no_restart(tmp_path):
    host = Host(tmp_path)
    host.probe()
    host.probe()
    process = host.start_app()
    try:
        assert host.probe().returncode == 0
    finally:
        _stop(process)
    host.probe()
    host.probe()
    assert host.restarts() == []
    assert host.state_file()["failures"] == 2


@pytest.mark.parametrize("content", ["not json", '{"failures": "x"}'])
def test_given_an_unreadable_state_file_when_probed_then_the_count_is_zero_and_the_error_logged(
    tmp_path, content
):
    host = Host(tmp_path)
    host.state.mkdir(parents=True)
    (host.state / "health.json").write_text(content)
    result = host.probe()
    assert "health.json" in result.stderr
    assert "counting from zero" in result.stderr
    assert host.state_file()["failures"] == 1


def test_given_a_state_file_without_read_permission_when_probed_then_the_count_is_zero(
    tmp_path,
):
    if os.geteuid() == 0:
        pytest.skip("root reads any file")
    host = Host(tmp_path)
    host.state.mkdir(parents=True)
    state = host.state / "health.json"
    state.write_text('{"failures": 2, "alerted": false}')
    state.chmod(0)
    result = host.probe()
    assert "cannot read" in result.stderr
    assert host.restarts() == []
    assert host.state_file()["failures"] == 1


def test_given_a_stopped_dependency_when_probed_three_times_then_no_restart_and_no_alert(
    tmp_path,
):
    host = Host(tmp_path)
    process = host.start_app(dependency_file=tmp_path / "dependency-up")
    try:
        for _ in range(3):
            result = host.probe()
            assert result.returncode == 0
            assert "degraded" in result.stdout
    finally:
        _stop(process)
    assert host.restarts() == []
    assert host.alert_lines() == []


def test_given_a_body_that_is_not_wa6_json_when_probed_then_it_counts_a_failure(
    tmp_path,
):
    host = Host(tmp_path)
    body = b'{"status": "ok"}'

    class BadBody(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            return

        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", host.port), BadBody)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        result = host.probe()
        assert result.returncode == 1
        assert "without app, revision and status" in result.stderr
    finally:
        server.shutdown()
        server.server_close()


def test_given_a_healthz_that_trickles_past_the_budget_when_probed_then_it_counts_a_failure(
    tmp_path,
):
    host = Host(tmp_path)
    body = json.dumps(
        {"app": "fleet-ops", "revision": "rev-1", "status": "ok"}
    ).encode()
    done = threading.Event()
    chunk_delay = contract.HEALTH_TIMEOUT_SECONDS / 2

    class Slow(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            return

        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            for start in range(0, len(body), len(body) // 3 + 1):
                if done.wait(chunk_delay):
                    return
                self.wfile.write(body[start : start + len(body) // 3 + 1])
                self.wfile.flush()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", host.port), Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        result = host.probe()
        assert result.returncode == 1
        assert (
            f"http://127.0.0.1:{host.port}/healthz took longer than"
            f" {contract.HEALTH_TIMEOUT_SECONDS} s" in result.stderr
        )
        assert host.state_file()["failures"] == 1
    finally:
        done.set()
        server.shutdown()
        server.server_close()


def test_given_a_missing_pid_file_on_macos_when_the_threshold_is_reached_then_it_alerts_once_and_signals_nothing(
    tmp_path,
):
    host = Host(tmp_path)
    for _ in range(6):
        host.probe("--platform", "macos")
    assert len(host.alert_lines()) == 1
    assert "pid file" in host.alert_lines()[0] and "missing" in host.alert_lines()[0]
    assert host.restarts() == []


def test_given_a_pid_file_naming_no_process_when_the_threshold_is_reached_then_it_alerts_once_and_signals_nothing(
    tmp_path,
):
    host = Host(tmp_path)
    finished = managed_spawn(
        [shutil.which("true") or "/bin/true"], env={}, capture_output=False
    )
    try:
        pid = finished.pid
        finished.wait(timeout=30)
    finally:
        _stop(finished)
    host.state.mkdir(parents=True)
    (host.state / "app.pid").write_text(f"{pid}\n")
    for _ in range(3):
        host.probe("--platform", "macos")
    assert len(host.alert_lines()) == 1
    assert "is not running" in host.alert_lines()[0]


def test_given_a_hung_app_ignoring_sigterm_on_the_macos_path_when_restarted_then_sigkill_follows(
    tmp_path,
):
    host = Host(tmp_path)
    process = host.start_app(ignore_sigterm=True)
    try:
        os.kill(process.pid, signal.SIGSTOP)
        for _ in range(3):
            host.probe("--platform", "macos")
        assert process.wait(timeout=5) == -signal.SIGKILL
        assert len(host.alert_lines()) == 1
        assert "was killed" in host.alert_lines()[0]
    finally:
        _stop(process)


def test_given_an_app_that_stops_on_sigterm_on_the_macos_path_when_restarted_then_no_sigkill_is_needed(
    tmp_path,
):
    host = Host(tmp_path)
    process = host.start_app(extra_env={"FIXTURE_HEALTH_APP": "other-app"})
    pid = process.pid
    try:
        for _ in range(2):
            host.probe("--platform", "macos")
        reaper = threading.Thread(
            target=process.wait, kwargs={"timeout": 30}, daemon=True
        )
        reaper.start()
        host.probe("--platform", "macos")
        reaper.join(timeout=30)
        assert process.returncode in (0, -signal.SIGTERM)
        assert host.alert_lines()[0].endswith(
            f"; stopped pid {pid} with SIGTERM; launchd starts it again"
        )
        assert not Path(f"/proc/{pid}").exists()
    finally:
        _stop(process)


def _systemd_user_available() -> bool:
    if shutil.which("systemd-run") is None or shutil.which("systemctl") is None:
        return False
    probe = managed_run(
        ["systemctl", "--user", "is-system-running"],
        timeout=30,
        check=False,
    )
    return probe.stdout.strip() in {"running", "degraded", "starting"}


def _main_pid(unit: str) -> int:
    shown = managed_run(
        ["systemctl", "--user", "show", unit, "-p", "MainPID", "--value"],
        timeout=30,
        check=True,
    )
    return int(shown.stdout.strip() or 0)


@pytest.mark.systemd_user
@pytest.mark.real_service_manager(
    reason="exercises transient systemd user unit restart through health-probe"
)
def test_given_a_real_user_unit_stopped_by_sigstop_when_probed_three_times_then_it_restarts_once_with_one_alert(
    tmp_path,
):
    if not _systemd_user_available():
        pytest.skip("no reachable systemd user manager")
    app_id = f"tak-test-{uuid.uuid4().hex[:10]}"
    host = Host(tmp_path, app_id=app_id)
    unit = f"{app_id}.service"
    managed_run(
        [
            "systemd-run",
            "--user",
            "--quiet",
            f"--unit={unit}",
            f"--setenv=FIXTURE_DECLARATION={host.declaration}",
            f"--setenv={contract.PORT_ENV}={host.port}",
            f"--setenv={contract.STATE_DIR_ENV}={host.state}",
            f"--setenv={contract.REVISION_ENV}=rev-1",
            f"--setenv=PYTHONPATH={TESTS.parent / 'src'}",
            sys.executable,
            str(TESTS / "fixture_app.py"),
        ],
        check=True,
        timeout=60,
    )
    try:
        wait_healthz(host.port)
        first = _main_pid(unit)
        os.kill(first, signal.SIGSTOP)
        for _ in range(3):
            assert host.probe(stub=False).returncode == 1
        wait_healthz(host.port)
        assert _main_pid(unit) not in (0, first)
        assert len(host.alert_lines()) == 1
        assert f"restarted {unit}" in host.alert_lines()[0]
        assert host.probe(stub=False).returncode == 0
    finally:
        managed_run(["systemctl", "--user", "stop", unit], timeout=60, check=False)
        managed_run(
            ["systemctl", "--user", "reset-failed", unit],
            timeout=60,
            check=False,
        )


MACOS = pytest.mark.skipif(
    sys.platform != "darwin", reason="needs a real macOS host with launchd"
)


def _install_daemons(tmp_path: Path, host: Host, *, ignore_sigterm: bool) -> list[Path]:
    if managed_run(["sudo", "-n", "true"], check=False).returncode != 0:
        pytest.skip("installing a LaunchDaemon needs non-interactive sudo")
    out = tmp_path / "out"
    result = run_cli(
        "generate",
        "--declaration",
        str(host.declaration),
        "--binding",
        str(host.binding),
        "--machine",
        "example-host",
        "--out",
        str(out),
        "--kit-command",
        f"{sys.executable} -m tailnet_app_kit",
    )
    assert result.returncode == 0, result.stderr
    plist_path = out / f"tailnet-app-kit.{host.app_id}.plist"
    plist = plistlib.loads(plist_path.read_bytes())
    plist["ProgramArguments"] = [sys.executable, str(TESTS / "fixture_app.py")]
    plist["EnvironmentVariables"].update(
        {
            "FIXTURE_DECLARATION": str(host.declaration),
            "PYTHONPATH": str(TESTS.parent / "src"),
            contract.REVISION_ENV: "rev-1",
        }
    )
    if ignore_sigterm:
        plist["EnvironmentVariables"]["FIXTURE_IGNORE_SIGTERM"] = "1"
    plist_path.write_bytes(plistlib.dumps(plist))
    installed = []
    for path in (plist_path, out / f"tailnet-app-kit.{host.app_id}-health.plist"):
        target = Path("/Library/LaunchDaemons") / path.name
        managed_run(["sudo", "-n", "cp", str(path), str(target)], check=True)
        managed_run(
            ["sudo", "-n", "launchctl", "bootstrap", "system", str(target)], check=True
        )
        installed.append(target)
    return installed


def _bootout(installed: list[Path]) -> None:
    for target in installed:
        managed_run(
            ["sudo", "-n", "launchctl", "bootout", "system", str(target)], check=False
        )
        managed_run(["sudo", "-n", "rm", "-f", str(target)], check=False)


def _pid(host: Host) -> int:
    return int((host.state / "app.pid").read_text().strip())


@pytest.mark.macos
@pytest.mark.real_service_manager(
    reason="exercises macOS LaunchDaemon restart via launchctl"
)
@MACOS
def test_given_a_launch_daemon_when_sigterm_makes_the_app_exit_0_then_launchd_restarts_it_within_30s(
    tmp_path,
):
    host = Host(tmp_path, app_id=f"tak-test-{uuid.uuid4().hex[:10]}")
    installed = _install_daemons(tmp_path, host, ignore_sigterm=False)
    try:
        wait_healthz(host.port, timeout=30)
        first = _pid(host)
        os.kill(first, signal.SIGTERM)
        wait_healthz(host.port, timeout=30)
        assert _pid(host) != first
    finally:
        _bootout(installed)


@pytest.mark.macos
@pytest.mark.real_service_manager(
    reason="exercises macOS LaunchDaemon restart via launchctl"
)
@MACOS
def test_given_a_launch_daemon_ignoring_sigterm_when_probed_to_restart_then_sigkill_and_a_restart_follow(
    tmp_path,
):
    host = Host(tmp_path, app_id=f"tak-test-{uuid.uuid4().hex[:10]}")
    installed = _install_daemons(tmp_path, host, ignore_sigterm=True)
    try:
        wait_healthz(host.port, timeout=30)
        first = _pid(host)
        os.kill(first, signal.SIGSTOP)
        for _ in range(3):
            host.probe("--platform", "macos", stub=False)
        wait_healthz(host.port, timeout=30)
        assert _pid(host) != first
        assert len(host.alert_lines()) == 1
    finally:
        _bootout(installed)


@pytest.mark.macos
@pytest.mark.real_service_manager(
    reason="exercises macOS LaunchDaemon bootout via launchctl"
)
@pytest.mark.slow(reason="waits 20 s to verify booted-out LaunchDaemons do not respawn")
@MACOS
def test_given_both_daemons_booted_out_when_waiting_then_the_app_stays_stopped(
    tmp_path,
):
    host = Host(tmp_path, app_id=f"tak-test-{uuid.uuid4().hex[:10]}")
    installed = _install_daemons(tmp_path, host, ignore_sigterm=False)
    try:
        wait_healthz(host.port, timeout=30)
        _bootout(installed)
        time.sleep(20)
        with pytest.raises(AssertionError):
            wait_healthz(host.port, timeout=5)
    finally:
        _bootout(installed)


@pytest.mark.macos
@MACOS
def test_given_this_macs_launchd_plist_manual_when_read_then_it_has_the_keepalive_paragraph():
    manual = managed_run(
        ["sh", "-c", "man 5 launchd.plist | col -b"],
        timeout=60,
        check=False,
    ).stdout
    start = manual.find("KeepAlive <boolean or dictionary of stuff>")
    assert start != -1
    paragraph = manual[start : manual.find("\n\n", start + 1)]
    print(paragraph)
    assert "KeepAlive" in paragraph
