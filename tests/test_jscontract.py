from __future__ import annotations

import json
from pathlib import Path

from tailnet_app_kit import contract, jscontract

COMMITTED = Path(__file__).resolve().parents[1] / "js" / "contract.json"


def test_given_committed_js_contract_when_rendered_from_python_then_bytes_match():
    assert COMMITTED.read_text(encoding="utf-8") == jscontract.render(), (
        "js/contract.json is stale: run python -m tailnet_app_kit.jscontract js/contract.json"
    )


def test_given_a_python_header_change_when_rendered_then_it_differs_from_the_committed_file(
    monkeypatch,
):
    monkeypatch.setitem(contract.SECURITY_HEADERS, "Referrer-Policy", "no-referrer")
    rendered = json.loads(jscontract.render())
    assert rendered["SECURITY_HEADERS"]["Referrer-Policy"] == "no-referrer"
    assert COMMITTED.read_text(encoding="utf-8") != jscontract.render()


def test_given_an_out_path_when_main_runs_then_it_writes_the_render(tmp_path):
    out = tmp_path / "contract.json"
    assert jscontract.main([str(out)]) == 0
    assert out.read_text(encoding="utf-8") == jscontract.render()


def test_given_no_out_path_when_main_runs_then_it_exits_2_writing_nothing(
    tmp_path, capsys
):
    assert jscontract.main([]) == 2
    assert "usage" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []
