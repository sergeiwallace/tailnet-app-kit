from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import contract

KILL_GRACE_SECONDS = 15.0


@dataclass(frozen=True)
class ProbeResult:
    passed: bool
    detail: str


@dataclass(frozen=True)
class Target:
    app_id: str
    port: int
    state_dir: Path
    threshold: int
    alert_command: str
    platform: str


def _log(message: str) -> None:
    print(f"tailnet-app-kit health-probe: {message}", file=sys.stderr)


def probe(
    port: int, app_id: str, timeout: float = contract.HEALTH_TIMEOUT_SECONDS
) -> ProbeResult:
    url = f"http://127.0.0.1:{port}{contract.HEALTH_PATH}"
    started = time.monotonic()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            status, body = response.status, response.read()
    except urllib.error.HTTPError as exc:
        status, body = exc.code, exc.read()
    except (OSError, ValueError) as exc:
        return ProbeResult(False, f"no answer from {url}: {exc}")
    if time.monotonic() - started > timeout:
        return ProbeResult(False, f"{url} took longer than {timeout} s")
    try:
        data = json.loads(body)
    except ValueError:
        return ProbeResult(
            False, f"{url} answered {status} with a body that is not JSON"
        )
    if not isinstance(data, dict) or not {"app", "revision", "status"} <= set(data):
        return ProbeResult(
            False, f"{url} answered {status} without app, revision and status"
        )
    if data["app"] != app_id:
        return ProbeResult(
            False, f"{url} answered for app {data['app']!r}, not {app_id!r}"
        )
    if status == 200 and data["status"] == "ok":
        return ProbeResult(True, "ok")
    if status == 503 and data["status"] == "degraded":
        return ProbeResult(True, "degraded")
    return ProbeResult(False, f"{url} answered {status} with status {data['status']!r}")


def _read_state(path: Path) -> dict[str, object]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"failures": 0, "alerted": False}
    except (OSError, ValueError) as exc:
        _log(f"cannot read {path}, counting from zero: {exc}")
        return {"failures": 0, "alerted": False}
    failures = data.get("failures") if isinstance(data, dict) else None
    if isinstance(failures, bool) or not isinstance(failures, int) or failures < 0:
        _log(f"{path} holds no failure count, counting from zero")
        return {"failures": 0, "alerted": False}
    return {"failures": failures, "alerted": bool(data.get("alerted", False))}


def _write_state(path: Path, failures: int, alerted: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(
        json.dumps({"failures": failures, "alerted": alerted}) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def _alert(target: Target, message: str) -> None:
    command = [*shlex.split(target.alert_command), f"{target.app_id}: {message}"]
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=60, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        _log(f"alert command failed: {exc}")
        return
    if completed.returncode != 0:
        _log(f"alert command exited {completed.returncode}")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _restart_linux(target: Target) -> str:
    try:
        completed = subprocess.run(
            ["systemctl", "--user", "restart", f"{target.app_id}.service"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return f"restart failed: {exc}"
    if completed.returncode != 0:
        return f"restart failed: systemctl exited {completed.returncode}: {completed.stderr.strip()}"
    return f"restarted {target.app_id}.service"


def _restart_macos(target: Target) -> str:
    pid_file = target.state_dir / "app.pid"
    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
    except FileNotFoundError:
        return f"pid file {pid_file} is missing; no process was signalled"
    except (OSError, ValueError) as exc:
        return f"pid file {pid_file} is unreadable ({exc}); no process was signalled"
    if pid <= 1 or not _alive(pid):
        return f"pid {pid} from {pid_file} is not running; no process was signalled"
    os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + KILL_GRACE_SECONDS
    while time.monotonic() < deadline:
        if not _alive(pid):
            return f"stopped pid {pid} with SIGTERM; launchd starts it again"
        time.sleep(0.2)
    os.kill(pid, signal.SIGKILL)
    return f"pid {pid} ignored SIGTERM for {KILL_GRACE_SECONDS:g} s and was killed; launchd starts it again"


def run(target: Target) -> ProbeResult:
    state_path = target.state_dir / "health.json"
    state = _read_state(state_path)
    result = probe(target.port, target.app_id)
    if result.passed:
        _write_state(state_path, 0, False)
        return result
    failures = int(state["failures"]) + 1
    alerted = bool(state["alerted"])
    _log(f"failure {failures} of {target.threshold}: {result.detail}")
    if failures < target.threshold:
        _write_state(state_path, failures, alerted)
        return result
    if target.platform == "macos":
        action = _restart_macos(target)
    else:
        action = _restart_linux(target)
    _log(action)
    if not alerted:
        _alert(
            target,
            f"/healthz failed {failures} consecutive probes ({result.detail}); {action}",
        )
        alerted = True
    _write_state(state_path, 0, alerted)
    return ProbeResult(False, f"{result.detail}; {action}")
