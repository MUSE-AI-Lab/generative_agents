# Classic IMCS v1.1

2011 five-type protocol. Independent source snapshots, narratives, annotations and caches;
shared unchanged v1.0 segmentation/salience. No simulation calls.

```sh
/data/zyli/conda/envs/llm-depression/bin/python -m humanlike_validation.therapy_process.imcs_v1_1 prepare
/data/zyli/conda/envs/llm-depression/bin/python -m humanlike_validation.therapy_process.imcs_v1_1 offline
/data/zyli/conda/envs/llm-depression/bin/python -m humanlike_validation.therapy_process.imcs_v1_1 estimate
/data/zyli/conda/envs/llm-depression/bin/python -m humanlike_validation.therapy_process.imcs_v1_1 run
# Explicitly authorized paid full execution / resume; successful tasks are reused.
/data/zyli/conda/envs/llm-depression/bin/python -m humanlike_validation.therapy_process.imcs_v1_1 run --execute --budget-cny 50
# Zero API after all 360 sessions succeed:
/data/zyli/conda/envs/llm-depression/bin/python -m humanlike_validation.therapy_process.imcs_v1_1 report
/data/zyli/conda/envs/llm-depression/bin/python -m humanlike_validation.therapy_process.imcs_v1_1.comparison
/data/zyli/conda/envs/llm-depression/bin/python -m humanlike_validation.therapy_process.imcs_v1_1.review_materials
# Replay the authored review of this specific completed batch (not a gold evaluator):
/data/zyli/conda/envs/llm-depression/bin/python -m humanlike_validation.therapy_process.imcs_v1_1.semantic_findings
```

Default output: `humanlike_outputs/therapy_process/imcs_classic_v1_1/`.
Never prepare an existing output. `EXPERIMENT_FINISHED.json` must have
`status=completed`, `coding_ok=360`; final audited analysis additionally has
`RESULTS_COMPLETE.json`. Stopped/incomplete markers are not success.

All 30 v1.1 narratives are frozen before any of the 360 v1.1 coding requests.
No paid pilot. Peak all-miss estimates and 25% retry allowance must fit the cap;
byte-input/max-output inflight reservations and unknown usage share the same cap.
Two attempts maximum, transport/identity/truncation stop and structural failure guard.
Requests explicitly disable thinking and verify response identity and reasoning usage.

Local evidence gates retain rather than retype candidates. An absence of formally
eligible future Action is not semantic accuracy: inspect raw proposals and source quotes.
Doctor words must be selected by Judge, never filled into primary coverage locally.
Read the Chinese v1.1 reports for known remaining instruction-following failures.

Completed batch: 393 responses including 3 successful schema retries, CNY 5.97413592,
30 narratives + 360 sessions, 47 source reviews across 38 sessions, 6 canonical figures.
Raw future Action proposals remain despite local salience exclusion. Intervening doctor
words are still mostly omitted. G1 has higher overall observed language coverage, while
its strong v1.0 longitudinal growth advantage is not robust. No APES was implemented.
