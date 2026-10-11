"""The pinned local models behind every semantic feature (ADR-018, RM-106).

- ``BASELINE_MODEL``: BGE-M3 dense embeddings for search, related-work checks, proposal
  overlap and submission similarity.
- ``RERANKER_MODEL``: the BGE reranker that confirms shortlisted similarity pairs.
- ``ENTAILMENT_MODEL``: a multilingual NLI model; a confirmed pair is a paraphrase only
  when the source passage entails the submission's (owner decision 2b, gate 2 of #111).

Both run as int8 ONNX files built into the images from pinned sources. A ``ModelSpec``
identifies the runtime file: changing any field creates a new index version, so vectors
from different models, revisions or builds are never compared with each other.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ModelSpec:
    name: str
    revision: str
    # SHA-256 of the runtime weights (the ONNX file built into the image).
    weights_sha256: str
    dimensions: int
    license: str


@dataclass(frozen=True, slots=True)
class SourceFile:
    """A file fetched at image build: its path in the repository and its SHA-256."""

    path: str
    sha256: str


@dataclass(frozen=True, slots=True)
class ModelBuild:
    """How the image builds a runtime model from pinned sources."""

    spec: ModelSpec
    directory: str
    sources: tuple[SourceFile, ...]
    # "quantize": quantize the repository's ONNX file; "export": export the PyTorch
    # weights to ONNX as a sequence classifier first, then quantize.
    method: str
    tokenizer: str
    # int8 dynamic quantization, or the fp32 export as it is. DeBERTa loses its meaning
    # under int8 (measured on #111), so the entailment model stays fp32.
    quantized: bool = True
    weights_file: str = "model.int8.onnx"


# The runtime files in each model directory.
WEIGHTS_FILE = "model.int8.onnx"
FP32_WEIGHTS_FILE = "model.onnx"
TOKENIZER_FILE = "tokenizer.json"
MAX_TOKENS = 512

BASELINE_MODEL = ModelSpec(
    name="BAAI/bge-m3",
    revision="5617a9f61b028005a4858fdac845db406aefb181",
    weights_sha256="830e6134ead4638c9ead5131e8d857790f535830ff04bcde10266a3023ba6748",
    dimensions=1024,
    license="MIT",
)
RERANKER_MODEL = ModelSpec(
    name="BAAI/bge-reranker-v2-m3",
    revision="953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
    weights_sha256="5bd1737a76f08667ea12c6133d3a6954524d241dc4864916b3b9bfc8dc94da9a",
    dimensions=1,
    license="Apache-2.0",
)

ENTAILMENT_MODEL = ModelSpec(
    name="MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7",
    revision="b5113eb38ab63efdd7f280f8c144ea8b13f978ce",
    weights_sha256="f85ba6831c7741a11e67548bf338f5799c3025000696fd1f0e1c48a77d69c64b",
    dimensions=3,
    license="MIT",
)
# The pinned revision's config: 0 entailment, 1 neutral, 2 contradiction.
ENTAILMENT_LABEL = 0

DEFAULT_MODEL_DIR = "/opt/models/bge-m3"
DEFAULT_RERANKER_DIR = "/opt/models/bge-reranker-v2-m3"
DEFAULT_ENTAILMENT_DIR = "/opt/models/mdeberta-xnli"

EMBEDDING_BUILD = ModelBuild(
    spec=BASELINE_MODEL,
    directory="bge-m3",
    sources=(
        SourceFile(
            "onnx/model.onnx", "f84251230831afb359ab26d9fd37d5936d4d9bb5d1d5410e66442f630f24435b"
        ),
        SourceFile(
            "onnx/model.onnx_data",
            "1eebfb28493f67bba03ce0ef64bfdc7fc5a3bd9d7493f818bb1d78cd798416b4",
        ),
        SourceFile(
            "onnx/Constant_7_attr__value",
            "cdf16f72c5d07b36484056e601ed9687f78477e5d85cee85a34f2406b7fb5906",
        ),
        SourceFile(
            "onnx/tokenizer.json",
            "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790",
        ),
    ),
    method="quantize",
    tokenizer="onnx/tokenizer.json",
)
RERANKER_BUILD = ModelBuild(
    spec=RERANKER_MODEL,
    directory="bge-reranker-v2-m3",
    sources=(
        SourceFile(
            "config.json", "13dcd6c31d9fec9d1d8e158702072f62d7fa7d312a64b9fe057bec9a08cfe41a"
        ),
        SourceFile(
            "model.safetensors", "d9e3e081faff1eefb84019509b2f5558fd74c1a05a2c7db22f74174fcedb5286"
        ),
        SourceFile(
            "tokenizer.json", "69564b696052886ed0ac63fa393e928384e0f8caada38c1f4864a9bfbf379c15"
        ),
        SourceFile(
            "tokenizer_config.json",
            "7e4c1cc848840aeccdd763458c18dd525eb0f795c992e00ebe9c28554e7db2d4",
        ),
        SourceFile(
            "special_tokens_map.json",
            "8c785abebea9ae3257b61681b4e6fd8365ceafde980c21970d001e834cf10835",
        ),
        SourceFile(
            "sentencepiece.bpe.model",
            "cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865",
        ),
    ),
    method="export",
    tokenizer="tokenizer.json",
)
ENTAILMENT_BUILD = ModelBuild(
    spec=ENTAILMENT_MODEL,
    directory="mdeberta-xnli",
    sources=(
        SourceFile(
            "config.json", "bc7b85f164a17c1b007d87fb99d3676f4a4d2e6511d2288dd3f5334dc0f34e6b"
        ),
        SourceFile(
            "model.safetensors", "7c8e29f1115986d032e92b0fbaa0bdef1062a46f658b08705f237c05014a8541"
        ),
        SourceFile(
            "tokenizer.json", "e23095eb61ba944c7be3a5d3e8ec19e37ce7ced0daa03550bde03e83c21b3f8a"
        ),
        SourceFile(
            "tokenizer_config.json",
            "25e9f84c6b43da7bff43a0aee8eeee2c8a39d246823d8464b9275ef704eab42f",
        ),
        SourceFile(
            "special_tokens_map.json",
            "311de3f4eed9d76a43bf0d71f10e62e086ca65ccce9f15d5da0d2098bf519ecc",
        ),
        SourceFile(
            "added_tokens.json",
            "fb697283833d25e2c711f1bc37730ecd8b20f4bd5f015db1d84aefe0adc9155a",
        ),
        SourceFile("spm.model", "13c8d666d62a7bc4ac8f040aab68e942c861f93303156cc28f5c7e885d86d6e3"),
    ),
    method="export",
    tokenizer="tokenizer.json",
    quantized=False,
    weights_file=FP32_WEIGHTS_FILE,
)
MODEL_BUILDS = (EMBEDDING_BUILD, RERANKER_BUILD, ENTAILMENT_BUILD)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
