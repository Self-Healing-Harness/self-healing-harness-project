#!/usr/bin/env python3
"""Run one Reasoning task with the mechanically enforced v2 checklist gate."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.baselines.browser_use import run_browser_use_task
from src.harness.config import RESULTS_DIR, ensure_dirs
from src.harness.judge import evaluate
from src.harness.tasks import load_tasks
from src.healing.cause_recovery import recovery_instructions
from src.healing.reasoning_checklist import checklist_prompt, validate_evidence_ledger

PROJECT_ROOT = Path(__file__).parent.parent
VERSION = "reasoning-v2-mechanical-checklist"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--config", type=Path, default=PROJECT_ROOT / "data/reasoning_recovery_v2.json")
    parser.add_argument("--task-file", type=Path, default=PROJECT_ROOT / "data/evaluation_set.json")
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()

    config = json.loads(args.config.read_text())
    checklist = next((item for item in config["tasks"] if item["task_id"] == args.task_id), None)
    if checklist is None:
        parser.error(f"Task {args.task_id} is not configured in {args.config}")
    task = next((item for item in load_tasks(args.task_file) if item["task_id"] == args.task_id), None)
    if task is None:
        parser.error(f"Task {args.task_id} is not in {args.task_file}")

    ensure_dirs()
    output_dir = RESULTS_DIR / "recovery_reasoning_v2" / args.task_id
    output_dir.mkdir(parents=True, exist_ok=True)
    description = task.get("task") or task.get("confirmed_task")
    requirements = checklist["requirements"]
    policy = recovery_instructions("Reasoning") + "\n\n" + checklist_prompt(requirements)
    started_at = datetime.now(timezone.utc).isoformat()
    checklist_artifact = {
        "version": VERSION,
        "task_id": args.task_id,
        "state": "pending",
        "requirements": [{**item, "status": "PENDING", "step": None, "evidence": ""} for item in requirements],
    }
    (output_dir / "requirement_checklist.json").write_text(json.dumps(checklist_artifact, indent=2) + "\n")

    metadata = {
        "human_cause": "Reasoning",
        "version": VERSION,
        "mode": "browser_rerun",
        "policy": policy,
        "mechanical_gate": "complete screenshot-backed evidence ledger plus WebJudge pass",
        "checklist_file": "requirement_checklist.json",
    }
    outcome = asyncio.run(run_browser_use_task(
        args.task_id,
        description,
        task.get("website") or task.get("start_url"),
        reference_length=task.get("reference_length"),
        headless=args.headless,
        task_dir=output_dir,
        recovery_instructions=policy,
        condition="browser_use_reasoning_recovery_v2",
        recovery_metadata=metadata,
        som_overlay=True,
    ))
    result = outcome["result"]
    execution_text = " ".join(str(step.get("execution_result") or "") for step in result.get("action_history", [])).lower()
    provider_blocked = "error code: 402" in execution_text or "requires more credits" in execution_text
    screenshots = list((output_dir / "trajectory").glob("*.png"))
    judgment = evaluate(args.task_id, description, task_dir=output_dir) if screenshots and not provider_blocked else {
        "pass": False,
        "reasoning": "Provider capacity block" if provider_blocked else "No screenshots produced",
        "provider_blocked": provider_blocked,
    }
    (output_dir / "evaluation.json").write_text(json.dumps(judgment, indent=2) + "\n")
    gate = validate_evidence_ledger(requirements, result.get("agent_final_answer"), result.get("action_history", []))
    (output_dir / "checklist_validation.json").write_text(json.dumps(gate, indent=2) + "\n")
    checklist_artifact.update({
        "state": "verified" if gate["gate_passed"] else "rejected",
        "requirements": gate["items"],
        "requirements_verified": gate["requirements_verified"],
        "requirements_total": gate["requirements_total"],
    })
    (output_dir / "requirement_checklist.json").write_text(json.dumps(checklist_artifact, indent=2) + "\n")

    recovered = bool(judgment.get("pass")) and gate["gate_passed"] and not provider_blocked
    record = {
        "task_id": args.task_id,
        "human_cause": "Reasoning",
        "version": VERSION,
        "mode": "browser_rerun",
        "policy": policy,
        "baseline_artifact": f"results/browser_use/{args.task_id}",
        "v1_artifact": f"results/recovery_pilot/{args.task_id}",
        "v2_artifact": f"results/recovery_reasoning_v2/{args.task_id}",
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "agent_status": outcome["status"],
        "webjudge_pass": bool(judgment.get("pass")),
        "checklist_gate_pass": gate["gate_passed"],
        "requirements_verified": gate["requirements_verified"],
        "requirements_total": gate["requirements_total"],
        "recovered": recovered,
        "stop_reason": (
            "provider_capacity_block" if provider_blocked else "success" if recovered
            else "checklist_gate_failed" if not gate["gate_passed"] else "webjudge_failed"
        ),
        "valid_for_effectiveness": not provider_blocked,
        "som_overlay_enabled": True,
    }
    (output_dir / "recovery.json").write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    main()
