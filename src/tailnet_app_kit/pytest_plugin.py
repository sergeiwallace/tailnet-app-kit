from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from . import contract

MARK = "tailnet_app_kit_clause"
REPORT_ENV = "TAILNET_APP_KIT_REPORT"

_results: dict[str, dict[str, str]] = {}


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", f"{MARK}(*clauses): the WA clauses this test proves"
    )


def _record(clauses: tuple[str, ...], nodeid: str, passed: bool) -> None:
    for clause in clauses:
        if clause not in contract.CLAUSE_KINDS:
            continue
        current = _results.get(clause)
        if current is not None and current["result"] == "fail":
            continue
        _results[clause] = {"result": "pass" if passed else "fail", "detail": nodeid}


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]):
    report = yield
    clauses = tuple(clause for mark in item.iter_markers(MARK) for clause in mark.args)
    if clauses and (report.when == "call" or report.failed):
        _record(clauses, item.nodeid, report.passed and not report.skipped)
    return report


def pytest_sessionfinish(session: pytest.Session) -> None:
    target = os.environ.get(REPORT_ENV)
    if not target:
        return
    path = Path(target)
    try:
        merged = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        merged = {}
    for clause, result in _results.items():
        if merged.get(clause, {}).get("result") != "fail":
            merged[clause] = result
    path.write_text(
        json.dumps(merged, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
