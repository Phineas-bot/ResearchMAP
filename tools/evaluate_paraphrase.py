#!/usr/bin/env python3
"""Evaluate paraphrase similarity on ``similarity-paraphrase-v1`` (RM-106, ADR-018).

    python tools/evaluate_paraphrase.py                 # recorded scores, current thresholds
    python tools/evaluate_paraphrase.py --tune          # also search thresholds (tune split)
    python tools/evaluate_paraphrase.py --record \\
        --model-dir <bge-m3> --reranker-dir <bge-reranker-v2-m3>   # re-score with the models

Recording needs the built int8 models and the model runtime; evaluating needs neither.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "backend"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from evaluations.intelligence import paraphrase  # noqa: E402

from app.quality_integrity.paraphrase import THRESHOLDS  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--reranker-dir", type=Path)
    parser.add_argument("--entailment-dir", type=Path)
    parser.add_argument("--threads", type=int, default=None)
    parser.add_argument("--tune", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    data = paraphrase.load()

    if args.record:
        if args.model_dir is None or args.reranker_dir is None or args.entailment_dir is None:
            parser.error("--record needs --model-dir, --reranker-dir and --entailment-dir")
        from app.intelligence.embeddings import OnnxEmbedder, OnnxEntailment, OnnxReranker

        recording = paraphrase.record(
            data,
            OnnxEmbedder(args.model_dir, threads=args.threads),
            OnnxReranker(args.reranker_dir, threads=args.threads),
            OnnxEntailment(args.entailment_dir, threads=args.threads),
        )
        paraphrase.RECORDING.parent.mkdir(parents=True, exist_ok=True)
        paraphrase.RECORDING.write_text(
            json.dumps(recording, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"recorded {len(recording['pairs'])} pairs in {paraphrase.RECORDING}")

    recording = json.loads(paraphrase.RECORDING.read_text(encoding="utf-8"))
    result = {"current": paraphrase.report(data, recording, THRESHOLDS)}
    if args.tune:
        tuned = paraphrase.tune(data, recording, THRESHOLDS)
        result["tuned"] = paraphrase.report(data, recording, tuned)
        result["tuned_thresholds"] = asdict(replace(tuned))
    test = result["current"]["pairs"]["test"]
    passed = (
        test["macro_f1"] >= paraphrase.FLOOR_TEST_MACRO_F1
        and test["labels"]["paraphrase"]["recall"] >= paraphrase.FLOOR_TEST_PARAPHRASE_RECALL
    )
    result["passed"] = passed
    encoded = json.dumps(result, indent=1, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(encoded, encoding="utf-8")
    else:
        print(encoded, end="")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
