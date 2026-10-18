#!/usr/bin/env python3
"""Classify one completed, failed web-agent run."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.harness.config import CLASSIFICATION_ENGINE, FAILURE_CLASSIFIER_MODEL, PI_CLASSIFIER_MODEL
from src.harness.failure_classifier import CLASSIFICATION_ENGINES, classify_failure


def main() -> None:
    parser = argparse.ArgumentParser(description="LLM-label a failed run as Environment, Reasoning, Grounding, or Task/Judge")
    parser.add_argument("--task-dir", type=Path, required=True)
    parser.add_argument("--engine", choices=CLASSIFICATION_ENGINES, default=CLASSIFICATION_ENGINE)
    parser.add_argument("--model", help="Coding/chat model; defaults to the configured Codex model for pi")
    args = parser.parse_args()
    model = args.model or (PI_CLASSIFIER_MODEL if args.engine == "pi" else FAILURE_CLASSIFIER_MODEL)
    classification = classify_failure(args.task_dir.resolve(), engine=args.engine, model=model)
    print(json.dumps(classification, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
