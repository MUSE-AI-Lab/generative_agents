#!/usr/bin/env python3
"""Prepare standardized inputs or run the existing four scoring protocols."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from humanlike_validation.baseline_inputs import prepare_inputs
from humanlike_validation.baseline_inputs.runner import evaluate_inputs


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--experiment", required=True)
    prep.add_argument("--output")
    prep.add_argument("--allow-test-data", action="store_true")
    prep.add_argument("--include-real-quality-issues", action="store_true", help="Keep completed full live runs with explicit quality strata; does not permit scripted/pilot substitution")
    evaluate = sub.add_parser("evaluate")
    evaluate.add_argument("--inputs", required=True)
    evaluate.add_argument("--output", required=True)
    evaluate.add_argument("--base-url", default="http://127.0.0.1:18000/v1")
    evaluate.add_argument("--model", default="qwen3-8b-vllm")
    evaluate.add_argument("--max-tokens", type=int, default=8192)
    evaluate.add_argument("--workers", type=int, default=1, help="Independent samples/runs only; longitudinal prior stays serial within each run")
    evaluate.add_argument("--evaluators", nargs="+", choices=["patienthub", "static", "ptc", "longitudinal", "state"], default=["patienthub", "static", "ptc", "longitudinal"])
    evaluate.add_argument("--resume", action="store_true")
    evaluate.add_argument("--ptc-reference-rows", help="Frozen labelled reference JSONL; never patient generation input")
    evaluate.add_argument("--ptc-external-baseline", action="append", default=[], help="name=labelled.jsonl, aligned to reference source IDs")
    args = parser.parse_args(argv)
    if args.command == "evaluate" and args.workers < 1:
        parser.error("workers must be positive")
    if args.command == "prepare":
        result = prepare_inputs(args.experiment, args.output, allow_test_data=args.allow_test_data,
            include_real_quality_issues=args.include_real_quality_issues)
        print(json.dumps(result, ensure_ascii=False))
    else:
        from humanlike_validation.baseline_inputs.judge import APIEvaluationJudge
        from humanlike_validation.baseline_inputs.runner import read_jsonl
        judge = APIEvaluationJudge(args.base_url, args.model, max_tokens=args.max_tokens,
            ledger=Path(args.output)/'judge_calls.jsonl')
        external = {}
        for value in args.ptc_external_baseline:
            name, source = value.split("=", 1)
            if name in external:
                parser.error("duplicate external reference identity")
            external[name] = read_jsonl(source)
        evaluate_inputs(args.inputs, args.output, judge=judge,
            judge_metadata={"model": args.model, "base_url": args.base_url, "temperature": 0, "thinking": False, "max_tokens": args.max_tokens, "seed": 42, "workers":args.workers,
                "state_transport":{"max_tokens":600,"response_format":"json_object","historical_system_prompt":True}},
            evaluators=tuple(args.evaluators), resume=args.resume,
            ptc_reference_rows=read_jsonl(args.ptc_reference_rows) if args.ptc_reference_rows else None,
            ptc_external_baselines=external or None, workers=args.workers)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
