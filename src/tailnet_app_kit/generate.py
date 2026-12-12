from __future__ import annotations

import json
import plistlib
import re
import shlex
from dataclasses import dataclass
from pathlib import Path, PurePath

from . import contract
from .declaration import AppRow, Binding, Declaration, check_against_binding

PLAIN_TOKEN = re.compile(r"^[A-Za-z0-9._/=:@+,-]+$")
LABEL_PREFIX = "tailnet-app-kit"


@dataclass(frozen=True)
class Context:
    declaration: Declaration
    row: AppRow
    binding: Binding
    machine: str
    kit_command: str
    user: str

    @property
    def state_dir(self) -> Path:
        return self.binding.app_state_dir(self.declaration.id, self.machine)


def _systemd_token(token: str) -> str:
    escaped = token.replace("%", "%%").replace("$", "$$")
    if PLAIN_TOKEN.match(escaped):
        return escaped
    return '"' + escaped.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _exec_line(tokens: list[str]) -> str:
    return " ".join(_systemd_token(token) for token in tokens)


def program_arguments(context: Context) -> list[str]:
    tokens = [*shlex.split(context.row.exec_wrapper), *context.declaration.start]
    if not PurePath(tokens[0]).is_absolute():
        tokens = ["/usr/bin/env", *tokens]
    return tokens


def app_environment(context: Context) -> list[tuple[str, str]]:
    return [
        (contract.PORT_ENV, str(context.row.port)),
        (contract.STATE_DIR_ENV, str(context.state_dir)),
        *context.row.environment,
    ]


def probe_arguments(context: Context) -> list[str]:
    return [
        *shlex.split(context.kit_command),
        "health-probe",
        "--app",
        context.declaration.id,
        "--binding",
        str(context.binding.path),
        "--machine",
        context.machine,
    ]


def app_unit(context: Context) -> str:
    declaration = context.declaration
    lines = [
        "[Unit]",
        f"Description={declaration.title} (tailnet-app-kit)",
        "After=network-online.target",
        "StartLimitBurst=5",
        "StartLimitIntervalSec=300",
        "",
        "[Service]",
        "Type=simple",
        f"WorkingDirectory={_systemd_token(context.row.repo_path)}",
    ]
    lines += [
        f"Environment={_systemd_token(f'{key}={value}')}"
        for key, value in app_environment(context)
    ]
    if context.row.environment_file:
        lines.append(f"EnvironmentFile={context.row.environment_file}")
    lines += [
        f"ExecStart={_exec_line(program_arguments(context))}",
        "Restart=on-failure",
        "RestartSec=5",
        "KillSignal=SIGTERM",
        "TimeoutStopSec=15",
        "",
        "[Install]",
        "WantedBy=default.target",
        "",
    ]
    return "\n".join(lines)


def health_service(context: Context) -> str:
    return "\n".join(
        [
            "[Unit]",
            f"Description={context.declaration.title} health probe (tailnet-app-kit)",
            "",
            "[Service]",
            "Type=oneshot",
            f"ExecStart={_exec_line(probe_arguments(context))}",
            "",
        ]
    )


def health_timer(context: Context) -> str:
    return "\n".join(
        [
            "[Unit]",
            f"Description={context.declaration.title} health probe timer (tailnet-app-kit)",
            "",
            "[Timer]",
            "OnBootSec=60",
            "OnUnitActiveSec=60",
            "AccuracySec=5",
            f"Unit={context.declaration.id}-health.service",
            "",
            "[Install]",
            "WantedBy=timers.target",
            "",
        ]
    )


def app_label(app_id: str) -> str:
    return f"{LABEL_PREFIX}.{app_id}"


def health_label(app_id: str) -> str:
    return f"{LABEL_PREFIX}.{app_id}-health"


def app_daemon(context: Context) -> bytes:
    environment = dict(app_environment(context))
    plist: dict[str, object] = {
        "Label": app_label(context.declaration.id),
        "UserName": context.user,
        "ProgramArguments": program_arguments(context),
        "WorkingDirectory": context.row.repo_path,
        "EnvironmentVariables": environment,
        "RunAtLoad": True,
        "KeepAlive": True,
        "ExitTimeOut": 15,
        "ThrottleInterval": 5,
    }
    return plistlib.dumps(plist, sort_keys=True)


def health_daemon(context: Context) -> bytes:
    plist: dict[str, object] = {
        "Label": health_label(context.declaration.id),
        "UserName": context.user,
        "ProgramArguments": probe_arguments(context),
        "StartInterval": 60,
        "RunAtLoad": False,
    }
    return plistlib.dumps(plist, sort_keys=True)


def registry_entry(declaration: Declaration, row: AppRow) -> dict[str, str]:
    return {
        "id": declaration.id,
        "title": declaration.title,
        "path": row.route,
        "upstream": f"http://127.0.0.1:{row.port}",
        "kind": "portal",
        "health": contract.HEALTH_PATH,
    }


def registry_row(context: Context) -> str:
    entry = registry_entry(context.declaration, context.row)
    return json.dumps(entry, indent=2, sort_keys=True) + "\n"


def render(context: Context) -> dict[str, bytes]:
    check_against_binding(context.declaration, context.row, context.binding)
    app_id = context.declaration.id
    files = {
        f"{app_id}.service": app_unit(context).encode(),
        f"{app_id}-health.service": health_service(context).encode(),
        f"{app_id}-health.timer": health_timer(context).encode(),
        f"{app_label(app_id)}.plist": app_daemon(context),
        f"{health_label(app_id)}.plist": health_daemon(context),
    }
    if not context.row.root:
        files["registry-row.json"] = registry_row(context).encode()
    return files


def write(files: dict[str, bytes], out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    changed = []
    for name, content in files.items():
        path = out / name
        try:
            if path.read_bytes() == content:
                continue
        except FileNotFoundError:
            pass
        temporary = path.with_name(f".{name}.tmp")
        temporary.write_bytes(content)
        temporary.replace(path)
        changed.append(path)
    return changed
