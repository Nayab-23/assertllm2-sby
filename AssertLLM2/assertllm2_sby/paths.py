from __future__ import annotations

from pathlib import Path

from .models import ValidationError

# assertllm2-sby/ (repository root)
PACKAGE_ROOT = Path(__file__).resolve().parents[2]


def resolve_assertllm2_checkout() -> Path:
    """Return the read-only AssertLLM2 benchmark checkout."""
    candidates = (
        PACKAGE_ROOT / "third_party" / "AssertLLM2",
        PACKAGE_ROOT.parent / "third_party" / "AssertLLM2",
    )
    for path in candidates:
        if path.is_symlink() and not path.exists():
            raise ValidationError(
                f"AssertLLM2 checkout path is a broken symlink: {path} -> {path.readlink()}"
            )
        if not path.exists():
            continue
        if not path.is_dir():
            raise ValidationError(f"AssertLLM2 checkout path is not a directory: {path}")
        resolved = path.resolve()
        direct_config = resolved / "configs" / "assertllm2_design_configs.json"
        nested_config = resolved / "AssertLLM2" / "configs" / "assertllm2_design_configs.json"
        if direct_config.is_file() or nested_config.is_file():
            return resolved
        raise ValidationError(
            "AssertLLM2 checkout is missing configs/assertllm2_design_configs.json "
            f"or AssertLLM2/configs/assertllm2_design_configs.json: {resolved}"
        )
    searched = ", ".join(str(path) for path in candidates)
    raise ValidationError(f"AssertLLM2 checkout not found; searched: {searched}")


def resolve_assertllm2_checkout_optional() -> Path | None:
    """Return the benchmark checkout, or ``None`` when it is not installed.

    The checkout is an optional evaluation fixture, not a runtime dependency:
    a deinitialized submodule leaves an empty directory behind, and a run that
    never reads a benchmark design must not fail on its absence. Callers that
    genuinely need the designs keep using the strict resolver above.
    """
    try:
        return resolve_assertllm2_checkout()
    except ValidationError:
        return None


def config_path() -> Path:
    return PACKAGE_ROOT / "AssertLLM2" / "configs" / "assertllm2_sby.yaml"


def results_root() -> Path:
    return PACKAGE_ROOT / "results"


def runs_root() -> Path:
    return PACKAGE_ROOT / "runs" / "assertllm2-sby"


def dotenv_path() -> Path:
    for path in (PACKAGE_ROOT / ".env", PACKAGE_ROOT.parent / ".env"):
        if path.is_file():
            return path
    return PACKAGE_ROOT / ".env"
