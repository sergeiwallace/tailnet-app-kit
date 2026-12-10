from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

SYNTHETIC_HOME = "user"
TAILNET_SUFFIX = "ts.net"
SYNTHETIC_TAILNET = f"example.{TAILNET_SUFFIX}"
SKIPPED_DIRS = frozenset(
    {".venv", "__pycache__", "mutants", ".git", "node_modules", ".ruff_cache"}
)

HOME_PATH = re.compile(r"(?<![\w.~])/(?:home|Users)/([A-Za-z0-9._-]+)")
TAILNET_NAME = re.compile(
    r"(?<![A-Za-z0-9.-])((?:[A-Za-z0-9-]+\.)+ts\.net)\b", re.IGNORECASE
)


def scan_text(text: str, label: str) -> list[str]:
    findings = []
    for number, line in enumerate(text.splitlines(), start=1):
        for match in HOME_PATH.finditer(line):
            if match.group(1) != SYNTHETIC_HOME:
                findings.append(
                    f"{label}:{number}: absolute home path {match.group(0)!r}"
                )
        for match in TAILNET_NAME.finditer(line):
            name = match.group(1).lower()
            if name != SYNTHETIC_TAILNET and not name.endswith(f".{SYNTHETIC_TAILNET}"):
                findings.append(
                    f"{label}:{number}: non-synthetic tailnet name {match.group(1)!r}"
                )
    return findings


def _files(root: Path) -> Iterable[Path]:
    for path in sorted(root.rglob("*")):
        if any(part in SKIPPED_DIRS for part in path.relative_to(root).parts):
            continue
        if path.is_file():
            yield path


def scan_tree(root: Path) -> list[str]:
    findings = []
    for path in _files(root):
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        findings.extend(scan_text(text, str(path.relative_to(root))))
    return findings
