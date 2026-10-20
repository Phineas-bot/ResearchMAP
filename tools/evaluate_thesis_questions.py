#!/usr/bin/env python3
"""Evaluate "Ask this thesis" on ``thesis-questions-v1`` (RM-119, ADR-020).

    python tools/evaluate_thesis_questions.py            # recorded ranking and answers
    python tools/evaluate_thesis_questions.py --record \\
        --model-dir <bge-m3> --reranker-dir <bge-reranker-v2-m3> [--answer [--resume]]

Recording needs the built int8 models and the model runtime. ``--answer`` also asks the
AI provider configured in the environment (``build_ai_gateway``); evaluating needs none
of these.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "backend"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from evaluations.intelligence import thesis_questions  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--reranker-dir", type=Path)
    parser.add_argument("--answer", action="store_true")
    parser.add_argument("--resume", action="store_true", help="keep answers already recorded")
    parser.add_argument("--pause-seconds", type=float, default=4.0)
    parser.add_argument("--threads", type=int, default=None)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    data = thesis_questions.load()

    if args.record:
        if args.model_dir is None or args.reranker_dir is None:
            parser.error("--record needs --model-dir and --reranker-dir")
        from app.intelligence.embeddings import OnnxEmbedder, OnnxReranker

        gateway = None
        if args.answer:
            from app.integrations.ai_settings import AIGatewaySettings, build_ai_gateway

            gateway = build_ai_gateway(AIGatewaySettings.from_environment())
        recording = thesis_questions.record(
            data,
            OnnxEmbedder(args.model_dir, threads=args.threads),
            OnnxReranker(args.reranker_dir, threads=args.threads),
            gateway,
            pause_seconds=args.pause_seconds,
            previous=(
                json.loads(thesis_questions.RECORDING.read_text(encoding="utf-8"))
                if args.resume and thesis_questions.RECORDING.is_file()
                else None
            ),
        )
        thesis_questions.RECORDING.parent.mkdir(parents=True, exist_ok=True)
        thesis_questions.RECORDING.write_text(
            json.dumps(recording, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"recorded {len(recording['questions'])} questions in {thesis_questions.RECORDING}")

    recording = json.loads(thesis_questions.RECORDING.read_text(encoding="utf-8"))
    result = thesis_questions.report(data, recording)
    result["passed"] = thesis_questions.passed(result)
    encoded = json.dumps(result, indent=1, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(encoded, encoding="utf-8")
    else:
        print(encoded, end="")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
