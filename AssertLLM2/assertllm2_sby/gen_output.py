"""Generator -> verifier handoff contract.

This module defines the *only* thing the formal verifier needs from an
assertion generator: a folder on disk. Any generator (the bundled spec-only
LLM baseline, the contract-inference adapter, or an entirely external tool such
as fv-agent) produces a generation output directory; the verifier consumes it
through :func:`load_generation_output` and never imports generator code.

Output-folder contract
----------------------
A generation output directory contains:

- ``generation_result.json`` -- the manifest (schema below). Required.
- ``assertions.sv`` / ``extracted_assertions.sv`` -- the raw SVA text emitted
  by the generator. Referenced by ``assertions_path`` in the manifest.
- ``raw_model_response.json`` / adapter debug artifacts -- optional provenance.

``generation_result.json`` is the serialized form of
:class:`assertllm2_sby.models.GenerationResult` (see ``GenerationResult.to_json``):

    {
      "design_key": str,
      "workspace": str,
      "output_dir": str,
      "succeeded": bool,
      "blocked_reason": str | null,
      "raw_response_path": str | null,
      "assertions_path": str | null,
      "candidates": [
        {"assertion_id": str, "text": str,
         "classification": str, "reasons": [str], "label": str | null}
      ],
      "metadata": {...}
    }

The verifier only reads ``candidates`` (the SVA to check) plus ``succeeded`` and
``metadata`` (for provenance in the formal report). It is deliberately agnostic
about *how* the assertions were produced -- honoring the project rule that
SymbiYosys results are backend-specific and are never presented as JasperGold
results (``official_jaspergold_result: false`` stays in every report).
"""

from __future__ import annotations

import json
from pathlib import Path

from .models import (
    AssertionCandidate,
    AssertionClassification,
    GenerationBlocked,
    GenerationResult,
)

#: Canonical manifest filename a generator writes and the verifier reads.
GENERATION_MANIFEST = "generation_result.json"

#: Preferred assertion filenames, in the order the verifier looks for them.
ASSERTION_FILENAMES = ("assertions.sv", "extracted_assertions.sv")


def load_generation_output(
    artifact_dir: Path,
    *,
    output_dir: Path | None = None,
) -> GenerationResult:
    """Load a generation output folder into a :class:`GenerationResult`.

    This is the verifier-side of the generator/verifier contract. It reads
    ``generation_result.json`` from ``artifact_dir`` and, when ``output_dir``
    differs from the source, copies the produced files alongside so the run
    has a self-contained record. It imports no generator module.
    """
    source = artifact_dir.resolve()
    result_path = source / GENERATION_MANIFEST
    if not result_path.is_file():
        raise GenerationBlocked(f"{GENERATION_MANIFEST} not found: {result_path}")
    payload = json.loads(result_path.read_text(encoding="utf-8"))
    target = (output_dir or source).resolve()
    target.mkdir(parents=True, exist_ok=True)
    if target != source:
        for item in source.iterdir():
            if item.is_file():
                (target / item.name).write_bytes(item.read_bytes())
    candidates = tuple(
        AssertionCandidate(
            assertion_id=row["assertion_id"],
            text=row.get("text") or "",
            classification=AssertionClassification(
                row.get("classification") or AssertionClassification.INVALID_OUTPUT.value
            ),
            reasons=tuple(row.get("reasons") or ()),
            label=row.get("label"),
        )
        for row in payload.get("candidates", [])
    )
    metadata = dict(payload.get("metadata") or {})
    metadata["reused_from_generation_artifacts"] = str(source)
    raw_response_path = (
        target / Path(payload["raw_response_path"]).name
        if payload.get("raw_response_path")
        else None
    )
    assertions_path = (
        target / Path(payload["assertions_path"]).name
        if payload.get("assertions_path")
        else None
    )
    return GenerationResult(
        design_key=payload["design_key"],
        workspace=Path(payload.get("workspace") or "."),
        output_dir=target,
        succeeded=bool(payload.get("succeeded")),
        blocked_reason=payload.get("blocked_reason"),
        raw_response_path=raw_response_path if raw_response_path and raw_response_path.exists() else None,
        assertions_path=assertions_path if assertions_path and assertions_path.exists() else None,
        candidates=candidates,
        metadata=metadata,
    )
