from __future__ import annotations

import os
import tempfile
from pathlib import Path

import yaml

from . import contract
from .serve import CONFLICT, LOCKED, OK, Outcome, host_lock

INVALID = 2


class RegistryError(ValueError):
    pass


def load(path: Path) -> list[dict]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise RegistryError(f"cannot read registry {path}: {exc}") from exc
    try:
        rows = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RegistryError(f"registry {path} is not valid YAML: {exc}") from exc
    if rows is None:
        return []
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise RegistryError(f"registry {path} must be a list of app rows")
    for key in ("id", "path"):
        values = [row.get(key) for row in rows]
        for value in values:
            if values.count(value) > 1:
                raise RegistryError(f"registry {path} has duplicate {key} {value!r}")
    return rows


def find(rows: list[dict], app_id: str) -> dict | None:
    return next((row for row in rows if row.get("id") == app_id), None)


def _write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = path.stat().st_mode & 0o777
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    handle, temporary = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(
                yaml.safe_dump(rows, sort_keys=False, default_flow_style=False)
            )
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _locked(lock_path: Path, lock_timeout: float, action) -> Outcome:
    with host_lock(lock_path, lock_timeout) as acquired:
        if not acquired:
            return Outcome(
                LOCKED, f"another command holds {lock_path}; nothing was changed"
            )
        try:
            return action()
        except RegistryError as exc:
            return Outcome(INVALID, f"{exc}; nothing was changed")


def apply(path: Path, entry: dict, *, lock_path: Path, lock_timeout: float) -> Outcome:
    def action() -> Outcome:
        rows = load(path)
        for row in rows:
            if row.get("path") == entry["path"] and row.get("id") != entry["id"]:
                return Outcome(
                    CONFLICT,
                    f"{path}: row {row.get('id')!r} owns {entry['path']}; nothing was changed",
                )
        current = find(rows, entry["id"])
        if current == entry:
            return Outcome(
                OK, f"{path} already holds the {entry['id']} row; nothing was changed"
            )
        if current is None:
            rows.append(entry)
        else:
            rows[rows.index(current)] = entry
        _write(path, rows)
        return Outcome(OK, f"{path} holds the {entry['id']} row")

    return _locked(lock_path, lock_timeout, action)


def remove(path: Path, app_id: str, *, lock_path: Path, lock_timeout: float) -> Outcome:
    def action() -> Outcome:
        rows = load(path)
        current = find(rows, app_id)
        if current is None:
            return Outcome(OK, f"{path} has no {app_id} row; nothing was changed")
        rows.remove(current)
        _write(path, rows)
        return Outcome(OK, f"{path} no longer holds the {app_id} row")

    return _locked(lock_path, lock_timeout, action)


def validate_row(row: dict) -> str | None:
    if any(
        not isinstance(row.get(name), str) or not row[name]
        for name in contract.REGISTRY_REQUIRED_FIELDS
    ):
        return "lacks a required registry field"
    if row["kind"] not in contract.REGISTRY_KINDS or (
        row["kind"] == "portal" and not row.get("health")
    ):
        return f"has kind {row['kind']!r} without a valid health"
    return None
