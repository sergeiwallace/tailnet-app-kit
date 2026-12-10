"""Helpers the tailnet-app-kit tests import by name, kept out of ``conftest.py`` on purpose.

A test module that writes ``from conftest import X`` gets whichever module pytest imported
first under the bare name ``conftest``; when collected alongside other packages or root
``tests/``, that collides with another suite's ``conftest.py``.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

TESTS = Path(__file__).resolve().parent

EXAMPLE_DECLARATION = """\
id = "fleet-ops"
title = "Fleet operations"
short_name = "Fleet ops"
health = "/healthz"
dependencies = ["pr-cache"]
theme_color = "#0f172a"
background_color = "#0f172a"
start = ["uv", "run", "fleet-ops", "serve"]
health_failures_before_restart = 3
poll_interval_seconds = 30
max_backoff_seconds = 300
"""


def _active_testkit_spawn():
    try:
        from fleet_testkit import client, spawn
    except ImportError:
        return None
    if client.current() is None:
        return None
    return spawn


def managed_run(
    argv: list[str],
    *,
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
    check: bool = False,
) -> subprocess.CompletedProcess[str]:
    spawn = _active_testkit_spawn()
    if spawn is not None:
        return spawn.run(
            argv,
            cwd=cwd,
            env=env,
            timeout=timeout,
            check=check,
        )
    return subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=check,
    )


def managed_spawn(
    argv: list[str],
    *,
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
    capture_output: bool = True,
) -> Any:
    spawn = _active_testkit_spawn()
    if spawn is not None:
        return spawn.popen(
            argv,
            cwd=cwd,
            env=env,
            capture_output=capture_output,
        )
    if capture_output:
        return subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    return subprocess.Popen(
        argv,
        cwd=cwd,
        env=env,
    )


def stop_process(process: Any, *, timeout: float = 30.0) -> None:
    if hasattr(process, "reap"):
        process.reap(reason="explicit")
        process.close()
        return
    if process.poll() is None:
        process.kill()
    process.wait(timeout=timeout)
    for stream in (
        getattr(process, "stdin", None),
        getattr(process, "stdout", None),
        getattr(process, "stderr", None),
    ):
        if stream is not None:
            stream.close()


def wait_until(
    predicate: Callable[[], object],
    *,
    timeout: float = 30.0,
    step: float = 0.05,
) -> bool:
    deadline = time.monotonic() + timeout
    waiter = threading.Event()
    while not predicate():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return bool(predicate())
        waiter.wait(min(step, remaining))
    return True


def example_declaration_data() -> dict[str, object]:
    import tomllib

    return tomllib.loads(EXAMPLE_DECLARATION)


def write_declaration(directory: Path, text: str = EXAMPLE_DECLARATION) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "webapp.toml"
    path.write_text(text, encoding="utf-8")
    return path


def binding_text(
    *,
    state_root: Path,
    repo_path: Path,
    port: int = 8520,
    app: str = "fleet-ops",
    machine: str = "example-host",
    alert_command: str = "/srv/user/bin/alert",
    extra_rows: str = "",
    extra_keys: str = "",
) -> str:
    return f"""\
[host.{machine}]
state_root = "{state_root}"

[[app]]
app = "{app}"
port = {port}
machines = ["{machine}"]
repo_path = "{repo_path}"
alert_command = "{alert_command}"
{extra_keys}
{extra_rows}
"""


def write_binding(path: Path, **kwargs: object) -> Path:
    path.write_text(binding_text(**kwargs), encoding="utf-8")
    return path


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def run_cli(
    *args: str,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
    timeout: float = 120,
) -> subprocess.CompletedProcess[str]:
    from tailnet_app_kit.cli import main

    out, err = io.StringIO(), io.StringIO()
    saved_env, saved_cwd = dict(os.environ), os.getcwd()
    os.environ.update(env or {})
    try:
        if cwd is not None:
            os.chdir(cwd)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(list(args))
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 2
    finally:
        os.chdir(saved_cwd)
        os.environ.clear()
        os.environ.update(saved_env)
    return subprocess.CompletedProcess(list(args), code, out.getvalue(), err.getvalue())


def wait_healthz(port: int, timeout: float = 30.0) -> dict[str, object]:
    result: list[dict[str, object]] = []
    last: list[Exception] = []

    def probe_once() -> bool:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/healthz", timeout=5
            ) as response:
                result.append(json.loads(response.read()))
                return True
        except urllib.error.HTTPError as exc:
            if exc.code == 503:
                result.append(json.loads(exc.read()))
                return True
            last[:] = [exc]
            return False
        except Exception as exc:
            last[:] = [exc]
            return False

    if wait_until(probe_once, timeout=timeout, step=0.2):
        return result[0]
    raise AssertionError(
        f"/healthz on {port} never answered: {last[0] if last else None}"
    )


def port_listening(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0
