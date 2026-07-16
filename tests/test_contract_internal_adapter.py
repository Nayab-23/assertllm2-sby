from __future__ import annotations

import re
from pathlib import Path

import pytest

from assertllm2_sby.assertion_lowering import classify_and_lower_assertion
import assertllm2_sby.contract_internal_adapter as contract_adapter
from assertllm2_sby.contract_internal_adapter import (
    AdapterFailure,
    _assertion_row,
    _export_assertions,
    _normalize_request,
    infer,
)


def _request(rtl: Path) -> dict:
    return {
        "design_key": "assertllm2/test/tiny",
        "design_name": "tiny",
        "mode": "rtl-contract",
        "top_module": "tiny",
        "rtl_files": [str(rtl)],
        "include_dirs": [],
        "clocks": ["clk"],
        "reset": "reset",
        "defines": [],
        "parameters": {},
        "blackbox_modules": [],
    }


class FakeOracle:
    """Minimal stand-in for the external AssertNeuro oracle_contracts module.

    Provides only the helpers _export_assertions / infer reach for, so the
    adapter is testable without the AssertNeuro checkout.
    """

    _ACC_RE = re.compile(r"assign\s+(\w+)\s*=\s*\w+\s*\+\s*(\w+)\s*;")

    def __init__(self, record: dict) -> None:
        self._record = record

    def analyze_file(self, primary_rtl, top_module, depth, preserve):  # noqa: D401
        return self._record

    def is_active_low_reset(self, reset_name: str) -> bool:
        return str(reset_name).endswith("_n")

    def _module_body(self, source_text: str, top_module: str) -> str:
        return source_text

    def _fsm_encoding_set_expr(self, reg: str, encodings: dict) -> str:
        return " || ".join(f"{reg} == {value}" for value in sorted(encodings))


def test_normalize_request_resolves_primary_and_clock(tmp_path: Path):
    rtl = tmp_path / "tiny.v"
    rtl.write_text("module tiny; endmodule\n", encoding="utf-8")
    normalized = _normalize_request(_request(rtl))
    assert normalized["primary_rtl"] == str(rtl.resolve())
    assert normalized["clock"] == "clk"
    assert normalized["reset"] == "reset"
    assert normalized["top_module"] == "tiny"


def test_normalize_request_requires_rtl_files():
    with pytest.raises(AdapterFailure):
        _normalize_request({"top_module": "tiny", "rtl_files": []})


def test_assertion_row_has_contract_fields():
    row = _assertion_row("legal_transition", "fsm", "state", "assert property (1);")
    assert row["id"] == "legal_transition"
    assert row["label"] == "legal_transition"
    assert row["contract_family"] == "fsm"
    assert row["target"] == "state"
    assert row["sva"] == "assert property (1);"
    assert row["source_locations"] == []


def test_export_assertions_emits_supported_accumulator_sva(tmp_path: Path):
    rtl = tmp_path / "acc.v"
    rtl.write_text(
        "module tiny(input clk, input reset, input [7:0] inc, output reg [7:0] acc);\n"
        "  assign acc = acc + inc;\n"
        "endmodule\n",
        encoding="utf-8",
    )
    normalized = _normalize_request(_request(rtl))
    record = {"arithmetic": {"properties": {"accumulator_integrity": {"confirmed": True}}}}

    assertions, report = _export_assertions(FakeOracle(record), normalized, record)

    assert len(assertions) == 1
    row = assertions[0]
    assert row["contract_family"] == "arithmetic"
    assert "disable iff (reset)" in row["sva"]
    # Preserves the original intent: the emitted SVA is a supported concurrent assert.
    lowered = classify_and_lower_assertion(row["id"], row["sva"])
    assert lowered.supported is True
    assert lowered.kind == "assert"
    assert report["skipped"] == []


def test_export_assertions_active_low_reset_uses_negated_disable(tmp_path: Path):
    rtl = tmp_path / "acc.v"
    rtl.write_text("module tiny(input clk); assign acc = acc + inc; endmodule\n", encoding="utf-8")
    request = _request(rtl)
    request["reset"] = "rst_n"  # FakeOracle treats *_n as active-low
    normalized = _normalize_request(request)
    record = {"arithmetic": {"properties": {"accumulator_integrity": {"confirmed": True}}}}

    assertions, _ = _export_assertions(FakeOracle(record), normalized, record)

    assert assertions
    assert "disable iff (!rst_n)" in assertions[0]["sva"]


def test_export_assertions_skips_fsm_without_clock_or_state_encoding(tmp_path: Path):
    rtl = tmp_path / "tiny.v"
    rtl.write_text("module tiny; endmodule\n", encoding="utf-8")
    normalized = _normalize_request(_request(rtl))
    # fsm properties present, but interface has no reg/encodings to build them from.
    record = {"fsm": {"interface": {}, "properties": {"legal_transition": {"confirmed": True}}}}

    assertions, report = _export_assertions(FakeOracle(record), normalized, record)

    assert assertions == []
    assert report["skipped"] == [{"property_class": "fsm", "reason": "missing_clock_or_state_encoding"}]


def test_infer_end_to_end_with_fake_backend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    rtl = tmp_path / "acc.v"
    rtl.write_text(
        "module tiny(input clk, input reset);\n  assign acc = acc + inc;\nendmodule\n",
        encoding="utf-8",
    )
    record = {"arithmetic": {"properties": {"accumulator_integrity": {"confirmed": True}}}, "status_typed": "OK"}
    monkeypatch.setattr(contract_adapter, "_discover_contract_root", lambda: tmp_path)
    monkeypatch.setattr(contract_adapter, "_load_oracle_contracts", lambda root: FakeOracle(record))

    outdir = tmp_path / "out"
    response = infer(_request(rtl), outdir)

    assert response["generator_version"] == contract_adapter.ADAPTER_VERSION
    assert len(response["assertions"]) == 1
    assert response["stats"]["assertion_count"] == 1
    assert response["assertions"][0]["contract_family"] == "arithmetic"
    # Adapter writes its export report and exported count to disk.
    import json

    report = json.loads((outdir / "contract_export_report.json").read_text())
    assert report["exported_assertion_count"] == 1
    assert report["top_module"] == "tiny"


def test_infer_raises_without_rtl_files(tmp_path: Path):
    with pytest.raises(AdapterFailure):
        infer({"top_module": "tiny", "rtl_files": []}, tmp_path / "out")
