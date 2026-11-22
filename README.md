# Space Launch Impacts (West Coast)

For a GitHub clone, start with [setup and local-data requirements](GITHUB.md).
The repository contains code, tests, documentation and input templates; datasets,
cached downloads and dated report/figure outputs remain in the original workspace.

The active project code and data are in `space_launch_data/`.

The [complete pipeline](space_launch_data/PIPELINE.md) collects public data,
cleans tables, prepares tracks/cohorts, reviews comparisons, and runs historical
modeling, sensitivity and prediction when reviewed inputs qualify. Start it with:

```bash
.venv/bin/python space_launch_data/pipeline.py run \
  --config space_launch_data/pipeline_configs/july_collect.json \
  --out impact_modeling/pipeline_next_run
```

The [latest unified report](impact_modeling/pipeline_july_2026_complete_2026-11-05/index.html)
contains the completed collection-enabled run, stage logs, data coverage and
research-readiness checks. Add `--resume` to continue an existing unchanged run.

The [July restriction catalog](space_launch_data/restrictions/july_2026/README.md)
and [boundary maps with time blocks](output/figures/july_2026_restrictions_updated/index.html)
show recovered published CARF polygons for all eight July launch days; actual
activation and complete restriction history remain unverified.

The November 5 [flight and comparison preparation report](impact_modeling/cohort_preparation_2026-11-05/review.html)
contains 4,935 candidate airborne scopes, populated draft cohorts and comparison
support checks. [Reproduction and remaining evidence](space_launch_data/COHORT_PREPARATION.md)
explain the timing, weather, identity and partial-source limitations.

The subsequent [comparison evidence audit](impact_modeling/comparison_review_2026-11-05/review.html)
checks weather, traffic retention, common controls and captured FAA disruption
evidence. [Methods and next evidence requests](space_launch_data/COMPARISON_REVIEW.md)
explain why none of the current groups yet has three fully supported comparisons.

[AGENTS.md](AGENTS.md) gives other agents the current state, commands and next tasks.

The completed [track-quality diagnosis](impact_modeling/track_diagnosis_2026-11-03/FINDINGS.md)
explains the failures, shows example trajectories and provides candidate scopes
and routes for review.

- Start with [the technical memo implementation guide](space_launch_data/MEMO_IMPLEMENTATION.md)
  for TM2/TM3 requirements, available commands, input schemas and remaining research work.
- Run `.venv/bin/python space_launch_data/memo_pipeline.py --help` from this folder.
- Open [the real-data readiness report](impact_modeling/memo_readiness_2026-11-03/readiness.html)
  for the November 3 inventory. This is an inventory, not an impact estimate.
- The `impact_modeling/` starter contains an earlier individual-flight comparison
  approach. The active `memo_pipeline.py` implements TM3's selected launch-period
  analysis and scenario simulation.

The historical review templates in `space_launch_data/memo_inputs/` are empty.
The same folder contains documented conditional 2027 Falcon scenarios.
Research estimates still require verified FAA timing and reviewed flight,
comparison, and historical event inputs.
