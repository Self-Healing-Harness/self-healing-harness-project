#!/usr/bin/env python3
"""Classify one completed, failed web-agent run."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.harness.failure_classifier import classify_failure


def main() -> None:
    parser = argparse.ArgumentParser(description="LLM-label a failed run as Environment, Reasoning, Grounding, or Task/Judge")
    parser.add_argument("--task-dir", type=Path, required=True)
    args = parser.parse_args()
    classification = classify_failure(args.task_dir.resolve())
    print(json.dumps(classification, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
