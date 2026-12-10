from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

from . import contract

TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")
RECEIPT_KEYS = {
    "app",
    "kind",
    "revision",
    "check_version",
    "checked_at",
    "clauses",
    "digest",
}
RECORD_KEYS = {"app", "revision", "check_version", "checked_at", "receipts", "clauses"}


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_time(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def digest_of(document: Mapping[str, object]) -> str:
    body = {key: value for key, value in document.items() if key != "digest"}
    return hashlib.sha256(canonical(body)).hexdigest()


def make_receipt(
    *,
    app: str,
    kind: str,
    revision: str,
    clauses: Mapping[str, Mapping[str, str]],
    started_at: str | None = None,
    checked_at: str | None = None,
) -> dict[str, object]:
    receipt: dict[str, object] = {
        "app": app,
        "kind": kind,
        "revision": revision,
        "check_version": contract.CHECK_VERSION,
        "checked_at": checked_at or now(),
        "clauses": {clause: dict(result) for clause, result in clauses.items()},
    }
    if started_at is not None:
        receipt["started_at"] = started_at
    receipt["digest"] = digest_of(receipt)
    return receipt


def write_json(path: Path, document: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def receipt_problems(receipt: object, kind: str) -> list[str]:
    if not isinstance(receipt, dict):
        return [f"{kind} receipt is not an object"]
    problems = []
    expected = RECEIPT_KEYS | ({"started_at"} if kind == "host" else set())
    if set(receipt) != expected:
        problems.append(
            f"{kind} receipt keys {sorted(receipt)} are not {sorted(expected)}"
        )
        return problems
    if receipt["kind"] != kind:
        problems.append(f"{kind} receipt says kind {receipt['kind']!r}")
    for key in ("checked_at", *(("started_at",) if kind == "host" else ())):
        if not isinstance(receipt[key], str) or not TIMESTAMP.match(receipt[key]):
            problems.append(
                f"{kind} receipt {key} is not an RFC 3339 UTC timestamp with microseconds"
            )
    clauses = receipt["clauses"]
    wanted = set(contract.clauses_of_kind(kind))
    if not isinstance(clauses, dict) or set(clauses) != wanted:
        problems.append(
            f"{kind} receipt does not hold exactly one result per {kind} clause"
        )
    elif any(
        not isinstance(value, dict) or value.get("result") not in contract.RESULTS
        for value in clauses.values()
    ):
        problems.append(
            f"{kind} receipt holds a clause result that is not pass or fail"
        )
    return problems


def merge(receipts: Mapping[str, Mapping[str, object]]) -> dict[str, dict[str, str]]:
    merged = {}
    for clause, kinds in contract.CLAUSE_KINDS.items():
        found = {}
        for kind in kinds:
            result = (receipts.get(kind) or {}).get("clauses", {}).get(clause)
            if isinstance(result, dict) and result.get("result") in contract.RESULTS:
                found[kind] = result["result"]
        if len(found) < len(kinds):
            absent = [kind for kind in kinds if kind not in found]
            merged[clause] = {
                "result": "missing",
                "detail": f"no result from {', '.join(absent)}",
            }
        elif all(value == "pass" for value in found.values()):
            merged[clause] = {"result": "pass", "detail": ", ".join(kinds)}
        else:
            named = ", ".join(f"{kind}={found[kind]}" for kind in kinds)
            merged[clause] = {"result": "fail", "detail": named}
    return merged


def make_record(
    *,
    app: str,
    revision: str,
    receipts: Mapping[str, Mapping[str, object]],
    checked_at: str | None = None,
) -> dict[str, object]:
    return {
        "app": app,
        "revision": revision,
        "check_version": contract.CHECK_VERSION,
        "checked_at": checked_at or now(),
        "receipts": {kind: receipts[kind]["digest"] for kind in contract.RECEIPT_KINDS},
        "clauses": merge(receipts),
    }


def wa17_problems(
    record: object, receipts: Mapping[str, object], live_revision: str
) -> list[str]:
    if not isinstance(record, dict) or set(record) != RECORD_KEYS:
        return ["the record does not match the record schema"]
    problems = []
    if not isinstance(record["checked_at"], str) or not TIMESTAMP.match(
        record["checked_at"]
    ):
        return [
            "the record checked_at is not an RFC 3339 UTC timestamp with microseconds"
        ]
    record_time = parse_time(record["checked_at"])
    clauses = record["clauses"]
    if not isinstance(clauses, dict):
        return ["the record clauses are not an object"]
    for clause in contract.RECORDED_CLAUSES:
        value = clauses.get(clause)
        if not isinstance(value, dict) or value.get("result") not in (
            *contract.RESULTS,
            "missing",
        ):
            problems.append(f"the record has no merged result for {clause}")
        elif value["result"] == "missing":
            problems.append(f"{clause} has no merged result: {value.get('detail')}")
    if record.get("revision") != live_revision:
        problems.append(
            f"the record names revision {record.get('revision')!r}, /healthz reports {live_revision!r}"
        )
    digests = record["receipts"] if isinstance(record["receipts"], dict) else {}
    for kind in contract.RECEIPT_KINDS:
        receipt = receipts.get(kind)
        if receipt is None:
            problems.append(f"the {kind} receipt is missing")
            continue
        schema = receipt_problems(receipt, kind)
        if schema:
            problems.extend(schema)
            continue
        if receipt["digest"] != digest_of(receipt):
            problems.append(f"the {kind} receipt digest does not match its content")
        if digests.get(kind) != receipt["digest"]:
            problems.append(
                f"the record's {kind} digest does not match the {kind} receipt"
            )
        if receipt["app"] != record["app"]:
            problems.append(f"the {kind} receipt is for app {receipt['app']!r}")
        if receipt["revision"] != live_revision:
            problems.append(
                f"the {kind} receipt is for revision {receipt['revision']!r}, not {live_revision!r}"
            )
        if receipt["check_version"] != record["check_version"]:
            problems.append(
                f"the {kind} receipt is for check version {receipt['check_version']!r}"
            )
        if parse_time(receipt["checked_at"]) >= record_time:
            problems.append(
                f"the {kind} receipt checked_at is not earlier than the record's"
            )
        if kind == "host" and parse_time(receipt["checked_at"]) <= parse_time(
            receipt["started_at"]
        ):
            problems.append("the host receipt is not later than the app's start")
    return problems
