# Classic IMCS (2011) exploratory evaluator

Existing transcripts only. No simulation, patient generation, town or CBT mutations.
The 2026-10-19 pilot failed the semantic gate: **do not run the full cohort**.
See `docs/02_实验分析与评估/类人验证/IMCS_经典版纵向验证/README.md`.

Later on 2026-10-19 the user explicitly authorized full execution despite the
disclosed pilot findings. The separate `authorized_execution` entry point records
that authorization and reuses the frozen scorer; it does not change the No-Go
review or run analysis. Current completion/stop receipt:
`full_execution/EXPERIMENT_FINISHED.json` in the output bundle. See report 05 for
the status definitions; the original pilot artifacts remain historical.

The full batch ended with 359 valid sessions and one structural failure. The
user then authorized diagnosis/recovery and analysis. `recover.py` filled only
missing nullable offsets in the last original response, restoring 360/360 with
zero new API calls; original caches remain untouched. Current analysis is in
`full_report/analysis/`, completion receipt `full_report/RESULTS_COMPLETE.json`,
and recovery provenance `recovery01/recovery_manifest.json`. The CLI `report`
automatically reads this recovery view into the separate full-report directory.
Run `python -m humanlike_validation.therapy_process.imcs.full_analysis` for the
run-level sensitivities and `...imcs.full_review` for the source review; all zero API.

Run from the repository root with `/data/zyli/conda/envs/llm-depression/bin/python`:

```bash
python -m pytest tests/humanlike_validation/test_imcs_classic.py -q
python -m humanlike_validation.therapy_process.imcs prepare  # fresh directory only
python -m humanlike_validation.therapy_process.imcs mock
python -m humanlike_validation.therapy_process.imcs budget
python -m humanlike_validation.therapy_process.imcs run      # dry-run
python -m humanlike_validation.therapy_process.imcs run --execute --phase pilot --budget-cny 50
python -m humanlike_validation.therapy_process.imcs.audit
python -m humanlike_validation.therapy_process.imcs report   # zero API, original result replay
python -m humanlike_validation.therapy_process.imcs.review   # source review annotations only
```

The current bundle already exists; preparation refuses overwrite. Full mode checks a
hashed pilot-review gate and currently refuses `no_go`. Retrying/resuming never
changes frozen narratives or valid cached labels. Two persisted attempts maximum;
transport/identity/truncation failures halt new work. Usage-unknown calls reserve
their worst-case cost. Budget includes both phases, failed attempts and in-flight
requests. Raw requests/responses and local candidates remain available.

Use `--output /new/path` only for a separately reviewed protocol version, not to
bypass the failed gate. The current scoring files are hash-frozen. Reports/audits
are separate from labels. Uncoded sessions and incomplete outer runs remain NA.

Chinese salience uses `jieba==0.42.1`, precise mode, HMM disabled, default dictionary
hash frozen in `segmentation.json`. This session installed it in
`/tmp/imcs_deps_20261019`; after temporary cleanup, install the pinned dependency
in an isolated path/environment and verify the same implementation/dictionary hashes.
The report uses original message offsets and includes a character-denominator
sensitivity. No self-reported model confidence is interpreted as accuracy.
