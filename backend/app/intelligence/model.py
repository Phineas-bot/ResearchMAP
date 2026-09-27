"""The pinned local embedding model behind related-work checks.

Changing any field of the specification creates a new index version, so vectors
from different models or revisions are never compared with each other.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ModelSpec:
    name: str
    revision: str
    weights_sha256: str
    dimensions: int
    license: str


BASELINE_MODEL = ModelSpec(
    name="sentence-transformers/all-MiniLM-L6-v2",
    revision="1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
    weights_sha256="53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db",
    dimensions=384,
    license="Apache-2.0",
)

WEIGHTS_FILE = "model.safetensors"
# Everything SentenceTransformers needs to load the model offline, and nothing else.
MODEL_FILES = (
    "1_Pooling/config.json",
    "config.json",
    "config_sentence_transformers.json",
    "model.safetensors",
    "modules.json",
    "sentence_bert_config.json",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.txt",
)
DEFAULT_MODEL_DIR = "/opt/models/all-MiniLM-L6-v2"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
