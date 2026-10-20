#!/usr/bin/env python3
"""Export blind external-Judge batches and private identities without model calls."""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from humanlike_validation.gpt_judge_bundle import build_bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=ROOT / 'humanlike_outputs/gpt_judge/gpt_humanlike_judge_bundle')
    parser.add_argument('--private', type=Path, default=ROOT / 'humanlike_outputs/gpt_judge/gpt_humanlike_judge_private/20261014_r01')
    args = parser.parse_args()
    result = build_bundle(args.experiment, args.output, args.private)
    sys.path.insert(0, str(args.output.resolve()))
    spec = importlib.util.spec_from_file_location('bundle_advance', args.output / 'advance.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    progress = module.advance(args.output)
    print(json.dumps({'exported': result, 'pending_tasks': progress['pending_tasks'], 'batches': len(progress['pending_batch_paths'])}, ensure_ascii=False))


if __name__ == '__main__':
    main()
