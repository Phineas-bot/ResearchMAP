#!/usr/bin/env python3
"""Run the versioned RM-090 intelligence evaluation suite."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluations.intelligence.runner import (  # noqa: E402
    EvaluationDataError,
    evaluate_manifest,
    reject_input_output_aliases,
    replayable_command,
    write_report,
)

DEFAULT_DATASET = ROOT / "evaluations" / "intelligence" / "datasets" / "synthetic-v1.json"
DEFAULT_CONFIGURATION = (
    ROOT / "evaluations" / "intelligence" / "configurations" / "baseline-v1.json"
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate ResearchMAP intelligence on a versioned approved fixture."
    )
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--configuration", type=Path, default=DEFAULT_CONFIGURATION)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    invocation = (
        [sys.executable, *sys.argv]
        if argv is None
        else [sys.executable, str(Path(__file__)), *argv]
    )
    try:
        reject_input_output_aliases(args.output, (args.dataset, args.configuration))
        report = evaluate_manifest(
            args.dataset,
            args.configuration,
            command=replayable_command(invocation),
            command_argv=invocation,
        )
    except EvaluationDataError as error:
        parser.error(str(error))
    encoded = write_report(report, args.output)
    if args.output is None:
        print(encoded, end="")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
