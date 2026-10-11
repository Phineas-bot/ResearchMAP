"""Build the runtime int8 ONNX models from verified sources (ADR-018).

    python -m app.intelligence.build_models /downloads /opt/models

Runs only in the image's model-build stage, which installs the ``model-build`` group.

- BGE-M3: its official ONNX export is quantized to int8.
- The reranker: its weights are exported to ONNX as a sequence classifier, then
  quantized to int8.
- The entailment model: exported the same way and kept fp32, because int8 changes its
  answers (measured on #111).

Each output must match the SHA-256 pinned in ``ModelSpec.weights_sha256``, so an image
only ever carries the exact files the evaluation measured. A different toolchain that
changes the bytes stops the build instead of silently changing results.
"""

import importlib
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from app.intelligence.model import (
    MODEL_BUILDS,
    TOKENIZER_FILE,
    ModelBuild,
    file_sha256,
)


# Build-only tools, installed only in the model-build stage.
def quantize(source: Path, target: Path) -> None:
    quantization: Any = importlib.import_module("onnxruntime.quantization")
    quantization.quantize_dynamic(
        str(source), str(target), weight_type=quantization.QuantType.QInt8
    )


def export_classifier(source: Path, output: Path) -> Path:
    exporters: Any = importlib.import_module("optimum.exporters.onnx")
    exporters.main_export(
        str(source),
        output=str(output),
        task="text-classification",
        opset=17,
        device="cpu",
        do_validation=False,
    )
    return output / "model.onnx"


def build(model: ModelBuild, sources: Path, models: Path, *, verify: bool = True) -> str:
    source_dir = sources / model.directory
    target = models / model.directory
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as scratch:
        if model.method == "quantize":
            onnx_source = source_dir / model.sources[0].path
        else:
            onnx_source = export_classifier(source_dir, Path(scratch) / "export")
        if model.quantized:
            quantize(onnx_source, target / model.weights_file)
        else:
            shutil.copyfile(onnx_source, target / model.weights_file)
    shutil.copyfile(source_dir / model.tokenizer, target / TOKENIZER_FILE)
    observed = file_sha256(target / model.weights_file)
    if verify and observed != model.spec.weights_sha256:
        raise SystemExit(f"{model.spec.name}: built weights {observed} are not the pinned build")
    print(f"{model.spec.name} built in {target}: {observed}")
    return observed


def main(argv: list[str]) -> int:
    sources = Path(argv[1] if len(argv) > 1 else "/downloads")
    models = Path(argv[2] if len(argv) > 2 else "/opt/models")
    # --record prints the checksums of a first build, to pin them; images always verify.
    verify = "--record" not in argv
    for model in MODEL_BUILDS:
        build(model, sources, models, verify=verify)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
