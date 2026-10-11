"""Local models behind small interfaces, so they stay replaceable (ADR-006, ADR-018).

The api and workers run the pinned BGE models as int8 ONNX files built into their
images, with ONNX Runtime and the tokenizers library, offline and on CPU. Tests use
``HashingEmbedder`` and ``HashingReranker``, which are deterministic and need no files.
"""

import hashlib
import importlib
import math
import re
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol

from app.intelligence.model import (
    BASELINE_MODEL,
    ENTAILMENT_LABEL,
    ENTAILMENT_MODEL,
    FP32_WEIGHTS_FILE,
    MAX_TOKENS,
    RERANKER_MODEL,
    TOKENIZER_FILE,
    WEIGHTS_FILE,
    ModelSpec,
    file_sha256,
)

# Pieces are short; batching texts of similar length keeps padding, and time, low.
EMBED_BATCH = 16
RERANK_BATCH = 8


class ModelUnavailableError(Exception):
    """The model cannot be loaded or used. The message is safe to store and show."""


class Embedder(Protocol):
    @property
    def spec(self) -> ModelSpec: ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Unit-length vectors, one per text, in order."""
        ...


class Reranker(Protocol):
    @property
    def spec(self) -> ModelSpec: ...

    def score(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        """How strongly each pair says the same thing, from 0 to 1, in order."""
        ...


class Entailment(Protocol):
    @property
    def spec(self) -> ModelSpec: ...

    def entails(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        """The probability that the first text of each pair entails the second, in order."""
        ...


class _OnnxModel:
    """A verified int8 ONNX file and its tokenizer, loaded offline."""

    def __init__(
        self,
        model_dir: Path,
        spec: ModelSpec,
        *,
        threads: int | None,
        weights_file: str = WEIGHTS_FILE,
    ) -> None:
        weights = model_dir / weights_file
        if not weights.is_file() or not (model_dir / TOKENIZER_FILE).is_file():
            raise ModelUnavailableError("The model files are missing.")
        if file_sha256(weights) != spec.weights_sha256:
            raise ModelUnavailableError("The model weights do not match the pinned checksum.")
        try:
            runtime: Any = importlib.import_module("onnxruntime")
            tokenizers: Any = importlib.import_module("tokenizers")
            self._numpy: Any = importlib.import_module("numpy")
        except ImportError as error:
            raise ModelUnavailableError("The model runtime is not installed.") from error
        # No usage telemetry leaves the deployment (and none is written to its read-only
        # file system).
        disable = getattr(runtime, "disable_telemetry_events", None)
        if disable is not None:
            disable()
        options = runtime.SessionOptions()
        if threads is not None:
            options.intra_op_num_threads = threads
            options.inter_op_num_threads = 1
        self._session: Any = runtime.InferenceSession(
            str(weights), options, providers=["CPUExecutionProvider"]
        )
        self._tokenizer: Any = tokenizers.Tokenizer.from_file(str(model_dir / TOKENIZER_FILE))
        self._tokenizer.enable_truncation(MAX_TOKENS)
        # XLM-R models pad with "<pad>" (1), mDeBERTa with "[PAD]" (0).
        pad = self._tokenizer.token_to_id("<pad>")
        self._pad_id: int = pad if pad is not None else self._tokenizer.token_to_id("[PAD]") or 0
        self._spec = spec

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    def _run(self, encoded: list[Any]) -> list[Any]:
        width = max(len(item.ids) for item in encoded)
        ids = self._numpy.full((len(encoded), width), self._pad_id, dtype=self._numpy.int64)
        mask = self._numpy.zeros((len(encoded), width), dtype=self._numpy.int64)
        for row, item in enumerate(encoded):
            ids[row, : len(item.ids)] = item.ids
            mask[row, : len(item.ids)] = 1
        return list(self._session.run(None, {"input_ids": ids, "attention_mask": mask}))


class OnnxEmbedder(_OnnxModel):
    """BGE-M3 dense vectors: the export's pooled, normalized sentence embedding."""

    def __init__(
        self, model_dir: Path, spec: ModelSpec = BASELINE_MODEL, *, threads: int | None = None
    ) -> None:
        super().__init__(model_dir, spec, threads=threads)
        outputs = [output.name for output in self._session.get_outputs()]
        if "sentence_embedding" not in outputs:
            raise ModelUnavailableError("The model has an unexpected interface.")
        self._output = outputs.index("sentence_embedding")

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        encoded = self._tokenizer.encode_batch(list(texts))
        order = sorted(range(len(texts)), key=lambda index: len(encoded[index].ids))
        vectors: list[list[float]] = [[] for _ in texts]
        for start in range(0, len(order), EMBED_BATCH):
            batch = order[start : start + EMBED_BATCH]
            dense = self._run([encoded[index] for index in batch])[self._output]
            if dense.shape[1] != self._spec.dimensions:
                raise ModelUnavailableError("The model has unexpected dimensions.")
            norms = self._numpy.linalg.norm(dense, axis=1, keepdims=True)
            dense = dense / self._numpy.maximum(norms, 1e-12)
            for index, row in zip(batch, dense, strict=True):
                vectors[index] = [float(value) for value in row]
        return vectors


class OnnxReranker(_OnnxModel):
    """The BGE reranker: one logit per pair, as a probability."""

    def __init__(
        self, model_dir: Path, spec: ModelSpec = RERANKER_MODEL, *, threads: int | None = None
    ) -> None:
        super().__init__(model_dir, spec, threads=threads)

    def score(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        if not pairs:
            return []
        encoded = self._tokenizer.encode_batch([(left, right) for left, right in pairs])
        order = sorted(range(len(pairs)), key=lambda index: len(encoded[index].ids))
        scores: list[float] = [0.0] * len(pairs)
        for start in range(0, len(order), RERANK_BATCH):
            batch = order[start : start + RERANK_BATCH]
            logits = self._run([encoded[index] for index in batch])[0].reshape(-1)
            for index, logit in zip(batch, logits, strict=True):
                scores[index] = 1.0 / (1.0 + math.exp(-float(logit)))
        return scores


class OnnxEntailment(_OnnxModel):
    """The multilingual NLI model: the entailment probability of each (premise, hypothesis).

    It runs as the fp32 export: int8 quantization changes its answers (measured on #111).
    """

    def __init__(
        self, model_dir: Path, spec: ModelSpec = ENTAILMENT_MODEL, *, threads: int | None = None
    ) -> None:
        super().__init__(model_dir, spec, threads=threads, weights_file=FP32_WEIGHTS_FILE)

    def entails(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        if not pairs:
            return []
        encoded = self._tokenizer.encode_batch([(left, right) for left, right in pairs])
        order = sorted(range(len(pairs)), key=lambda index: len(encoded[index].ids))
        found: list[float] = [0.0] * len(pairs)
        for start in range(0, len(order), RERANK_BATCH):
            batch = order[start : start + RERANK_BATCH]
            logits = self._run([encoded[index] for index in batch])[0]
            shifted = logits - logits.max(axis=1, keepdims=True)
            probabilities = self._numpy.exp(shifted)
            probabilities = probabilities / probabilities.sum(axis=1, keepdims=True)
            for index, row in zip(batch, probabilities, strict=True):
                found[index] = float(row[ENTAILMENT_LABEL])
        return found


_WORD = re.compile(r"[^\W\d_]+")


def _hashing_spec(name: str, dimensions: int) -> ModelSpec:
    return ModelSpec(
        name=name, revision="1", weights_sha256="0" * 64, dimensions=dimensions, license="MIT"
    )


class HashingEmbedder:
    """A deterministic stand-in for tests: texts sharing words get similar vectors."""

    def __init__(self, dimensions: int = BASELINE_MODEL.dimensions) -> None:
        self._spec = _hashing_spec("researchmap/hashing-embedder", dimensions)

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


class HashingReranker:
    """A deterministic stand-in for tests: the share of longer words two texts share."""

    def __init__(self) -> None:
        self._spec = _hashing_spec("researchmap/hashing-reranker", 1)

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    def score(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        scores: list[float] = []
        for left, right in pairs:
            first = {word for word in _WORD.findall(left.casefold()) if len(word) >= 4}
            second = {word for word in _WORD.findall(right.casefold()) if len(word) >= 4}
            union = first | second
            scores.append(len(first & second) / len(union) if union else 0.0)
        return scores


class HashingEntailment:
    """A deterministic stand-in for tests: the share of the premise's longer words that the
    hypothesis repeats, so reordered or extended copies entail and other texts don't."""

    def __init__(self) -> None:
        self._spec = _hashing_spec("researchmap/hashing-entailment", 3)

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    def entails(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        found: list[float] = []
        for premise, hypothesis in pairs:
            first = {word for word in _WORD.findall(premise.casefold()) if len(word) >= 4}
            second = {word for word in _WORD.findall(hypothesis.casefold()) if len(word) >= 4}
            found.append(len(first & second) / len(first) if first else 0.0)
        return found


class _ModelProvider[M: Embedder | Reranker | Entailment]:
    """Loads a model on first use and keeps it, or keeps the reason it failed.

    A failed load is not retried: the model is built into the image, so a failure
    means the deployment is wrong, and every use reports it until the process restarts.
    """

    def __init__(self, load: Callable[[], M], *, spec: ModelSpec | None = None) -> None:
        self._load = load
        self._spec = spec
        self._lock = threading.Lock()
        self._model: M | None = None
        self._error: ModelUnavailableError | None = None

    def get(self) -> M:
        with self._lock:
            if self._model is None and self._error is None:
                try:
                    self._model = self._load()
                except ModelUnavailableError as error:
                    self._error = error
                except Exception as error:
                    self._error = ModelUnavailableError("The model could not be loaded.")
                    self._error.__cause__ = error
            if self._error is not None:
                raise self._error
            assert self._model is not None
            return self._model

    @property
    def spec(self) -> ModelSpec | None:
        """The pinned model, known even when it can't be loaded; else the loaded one's."""
        if self._spec is not None:
            return self._spec
        with self._lock:
            return None if self._model is None else self._model.spec


class EmbedderProvider(_ModelProvider[Embedder]):
    pass


class RerankerProvider(_ModelProvider[Reranker]):
    pass


class EntailmentProvider(_ModelProvider[Entailment]):
    pass


__all__ = [
    "Embedder",
    "EmbedderProvider",
    "Entailment",
    "EntailmentProvider",
    "HashingEmbedder",
    "HashingEntailment",
    "HashingReranker",
    "ModelUnavailableError",
    "OnnxEmbedder",
    "OnnxEntailment",
    "OnnxReranker",
    "Reranker",
    "RerankerProvider",
]
