from __future__ import annotations

import json
import sys
from pathlib import Path

from . import contract, declaration

NAMES = (
    "SECURITY_HEADERS",
    "RESPONSE_KINDS",
    "HEALTH_PATH",
    "HEALTH_TIMEOUT_SECONDS",
    "IDENTITY_HEADER",
    "RECEIPTS_ROUTE",
    "EVENTS_PATH",
    "STATE_PATH",
    "SSE_STATE_EVENT",
    "SSE_ERROR_EVENT",
    "PORT_ENV",
    "HOST_ENV",
    "STATE_DIR_ENV",
    "REVISION_ENV",
    "REPORT_ENV",
    "CLAUSE_KINDS",
)


def contract_data() -> dict[str, object]:
    data: dict[str, object] = {name: getattr(contract, name) for name in NAMES}
    data["DECLARATION"] = {
        "required": list(declaration.REQUIRED_KEYS),
        "defaults": declaration.DEFAULTS,
        "integer_ranges": declaration.INTEGER_RANGES,
        "title_limits": declaration.TITLE_LIMITS,
        "patterns": {
            "slug": declaration.SLUG.pattern,
            "title": declaration.TITLE.pattern,
            "start_entry": declaration.START_ENTRY.pattern,
            "colour": declaration.COLOUR.pattern,
        },
    }
    return data


def render() -> str:
    return json.dumps(contract_data(), indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m tailnet_app_kit.jscontract OUT.json", file=sys.stderr)
        return 2
    Path(args[0]).write_text(render(), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
