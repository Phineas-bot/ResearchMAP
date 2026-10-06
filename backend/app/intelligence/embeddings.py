"""Text embedders behind one small interface, so the model stays replaceable.

The worker embeds with the pinned SentenceTransformers model, loaded offline from
files built into its image. Tests use ``HashingEmbedder``, which is deterministic
and needs no model files.
"""

import hashlib
import importlib
import math
import re
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol

from app.intelligence.model import BASELINE_MODEL, WEIGHTS_FILE, ModelSpec, file_sha256


class ModelUnavailableError(Exception):
    """The model cannot be loaded or used. The message is safe to store and show."""


class Embedder(Protocol):
    @property
    def spec(self) -> ModelSpec: ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Unit-length vectors, one per text, in order."""
        ...


class SentenceTransformerEmbedder:
    def __init__(self, model_dir: Path, spec: ModelSpec = BASELINE_MODEL) -> None:
        weights = model_dir / WEIGHTS_FILE
        if not weights.is_file():
            raise ModelUnavailableError("The model files are missing.")
        if file_sha256(weights) != spec.weights_sha256:
            raise ModelUnavailableError("The model weights do not match the pinned checksum.")
        try:
            library = importlib.import_module("sentence_transformers")
        except ImportError as error:
            raise ModelUnavailableError("The model library is not installed.") from error
        model: Any = library.SentenceTransformer(
            str(model_dir), device="cpu", local_files_only=True
        )
        if model.get_embedding_dimension() != spec.dimensions:
            raise ModelUnavailableError("The model has unexpected dimensions.")
        self._model = model
        self._spec = spec

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors: Any = self._model.encode(
            list(texts),
            batch_size=32,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return [[float(value) for value in row] for row in vectors]


_WORD = re.compile(r"[^\W\d_]+")


class HashingEmbedder:
    """A deterministic stand-in for tests: texts sharing words get similar vectors."""

    def __init__(self, dimensions: int = BASELINE_MODEL.dimensions) -> None:
        self._spec = ModelSpec(
            name="researchmap/hashing-embedder",
            revision="1",
            weights_sha256="0" * 64,
            dimensions=dimensions,
            license="Apache-2.0",
        )

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> list[float]:
        values = [0.0] * self._spec.dimensions
        for word in _WORD.findall(text.casefold()):
            if len(word) < 4:
                continue
            digest = hashlib.blake2b(word.encode(), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self._spec.dimensions
            values[index] += 1.0 if digest[4] % 2 == 0 else -1.0
        norm = math.sqrt(sum(value * value for value in values))
        return [value / norm for value in values] if norm else values


class EmbedderProvider:
    """Loads the embedder on first use and keeps it, or keeps the reason it failed.

    A failed load is not retried: the model is built into the image, so a failure
    means the deployment is wrong, and every check reports it until the worker restarts.
    """

    def __init__(self, load: Callable[[], Embedder], *, spec: ModelSpec | None = None) -> None:
        self._load = load
        self._spec = spec
        self._lock = threading.Lock()
        self._embedder: Embedder | None = None
        self._error: ModelUnavailableError | None = None

    def get(self) -> Embedder:
        with self._lock:
            if self._embedder is None and self._error is None:
                try:
                    self._embedder = self._load()
                except ModelUnavailableError as error:
                    self._error = error
                except Exception as error:
                    self._error = ModelUnavailableError("The model could not be loaded.")
                    self._error.__cause__ = error
            if self._error is not None:
                raise self._error
            assert self._embedder is not None
            return self._embedder

    @property
    def spec(self) -> ModelSpec | None:
        """The pinned model, known even when it can't be loaded; else the loaded one's."""
        if self._spec is not None:
            return self._spec
        with self._lock:
            return None if self._embedder is None else self._embedder.spec
