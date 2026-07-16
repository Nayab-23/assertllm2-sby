"""Decouple guarantees: the formal verifier consumes a generation *folder* and
never depends on any assertion generator.

These tests exercise the generator/verifier seam introduced by the decouple:
- an external tool can produce a generation_result.json folder by hand and have
  it formally scored, with no generator code involved;
- importing the verification path does not import any generator module.
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

from assertllm2_sby.gen_output import load_generation_output
from assertllm2_sby.manifest import write_json
from assertllm2_sby.real_design import verify_from_output_dir

from test_run_design import make_design


def _write_external_generation(gen_dir: Path, design_key: str) -> str:
    """Simulate an external generator (e.g. fv-agent): only a folder on disk."""
    gen_dir.mkdir(parents=True, exist_ok=True)
    sva = "req_ack_same_cycle: assert property (@(posedge clk) req |-> ack);"
    (gen_dir / "assertions.sv").write_text(sva, encoding="utf-8")
    write_json(gen_dir / "generation_result.json", {
        "design_key": design_key,
        "workspace": str(gen_dir),
        "output_dir": str(gen_dir),
        "succeeded": True,
        "blocked_reason": None,
        "raw_response_path": None,
        "assertions_path": str(gen_dir / "assertions.sv"),
        "candidates": [{
            "assertion_id": "ext_0001",
            "text": sva,
            "classification": "SUPPORTED_CANDIDATE",
            "reasons": [],
            "label": "req_ack_same_cycle",
        }],
        "metadata": {"generator": "external-test-tool", "official_jaspergold_result": False},
    })
    return sva


def test_load_generation_output_reads_the_contract(tmp_path: Path):
    design = make_design(tmp_path)
    gen_dir = tmp_path / "external_generation"
    _write_external_generation(gen_dir, design.key)

    gen = load_generation_output(gen_dir)

    assert gen.succeeded is True
    assert gen.design_key == design.key
    assert len(gen.candidates) == 1
    assert gen.candidates[0].assertion_id == "ext_0001"
    assert gen.metadata["generator"] == "external-test-tool"
    # Loader records provenance of where the folder came from.
    assert gen.metadata["reused_from_generation_artifacts"] == str(gen_dir.resolve())


def test_verify_from_output_dir_scores_external_folder(tmp_path: Path):
    """The pure-verifier entrypoint formally scores a hand-written folder."""
    design = make_design(tmp_path)
    gen_dir = tmp_path / "external_generation"
    _write_external_generation(gen_dir, design.key)

    result = verify_from_output_dir(design, gen_dir, output_root=tmp_path / "results")

    summary = result["summary"]
    # Same formal outcome as generating in-process: the golden assertion holds
    # on the clean design and kills the cached mutant.
    assert summary["generation"]["succeeded"] is True
    assert summary["golden_outcomes"]["GOLDEN_BOUNDED_CLEAN"] == 1
    assert summary["mutant_outcomes"]["BOUNDED_ONLY_KILLED"] == 1
    assert summary["stages"][0] == "dataset_lookup"
    assert "load_generation_output" in summary["stages"]
    # Provenance and honesty caveat preserved end to end.
    baseline = json.loads((Path(result["result_path"]) / "baseline_eval.json").read_text())
    assert baseline["official_jaspergold_result"] is False


def test_verification_path_imports_no_generator_module():
    """Importing the verifier must not pull in any assertion generator."""
    generator_modules = (
        "assertllm2_sby.generator",
        "assertllm2_sby.contract_adapter",
        "assertllm2_sby.contract_internal_adapter",
        "assertllm2_sby.isolation",
    )
    # Drop any generator modules a prior test imported, plus the verifier itself.
    for name in (*generator_modules, "assertllm2_sby.real_design", "assertllm2_sby.gen_output"):
        sys.modules.pop(name, None)

    importlib.import_module("assertllm2_sby.real_design")

    leaked = [name for name in generator_modules if name in sys.modules]
    assert leaked == [], f"verifier import pulled in generator modules: {leaked}"
