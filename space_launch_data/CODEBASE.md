# Code layout and entry points

The active implementation is this directory. Start from the repository root with:

```bash
.venv/bin/python space_launch_data/pipeline.py --help
.venv/bin/python -m unittest discover -s space_launch_data/tests -v
```

## Command ownership

`pipeline.py` owns the configuration-driven `plan` and `run` commands, locking,
collection/preparation stages, evidence gates and resume checks.
`pipeline_commands.py` is the single registry for analysis subcommands: name,
module, handler and help description. Only the requested analysis loads its
argument builder. Global help lists all commands without importing unrelated
analysis modules.

The subsequent `pacific-weather-traffic`, `literature-scenarios`, and
`pacific-gate-placebo` stages bring the registry to 25 analysis commands.
See `WEATHER_TRAFFIC_REVIEW.md` and `LITERATURE_SCENARIOS.md`. The current full
suite passes 412 tests; the cleanup snapshot counts below describe the earlier
22-command cleanup verification.

An analysis module supplies `add_arguments(parser)` and its registered handler,
usually `run(args)`. Some established handlers are named `prepare`, `finish` or
`recover`; the registry preserves those names. Individual modules retain their
direct CLI entry points. Add a command in the registry instead of duplicating
imports and dispatch branches in the runner.

## Module groups

| Group | Modules / guide |
| --- | --- |
| Acquisition and source cache | `collect.py`, `download_month.py`, `sherlock.py` |
| Canonical cleaning and route filtering | `clean_data.py`, `filter_pacific_routes.py`, `prepare_pacific_months.py` |
| Track QC and method/input contracts | `memo_tracks.py`, `memo_common.py`, `MEMO_IMPLEMENTATION.md` |
| Candidate identity, gates and original comparisons | `pacific_expanded_review.py`, `pacific_lax_clock_review.py` |
| Source evidence and full-cohort audits | `pacific_case_*.py`, `pacific_archived_notices.py`, `pacific_evidence_followup.py`, `pacific_cohort_evidence.py` |
| Endpoint and recorded-plan diagnostics | `pacific_endpoint_review.py`, `ENDPOINT_REVIEW.md` |
| Dated case maps and native-date timelines | `pacific_case_studies.py`, `CASE_STUDIES.md` |
| Native-date modeled weather and captured traffic context | `pacific_weather_traffic.py`, `WEATHER_TRAFFIC_REVIEW.md` |
| Reviewed launch-period and future scenario models | `memo_pipeline.py` |
| Presentation/one-off utilities | `plot_*.py`, `sponsor_*.py`; not the model runner |

`impact_modeling/space_launch_data/` is the earlier implementation and still
supplies the restriction-window helper. It is not a second active memo pipeline.
Local `impact_modeling/` and `output/` directories hold dated reports, provenance,
raw/source snapshots and figures; those are not source-code duplicates to delete.
`memo_inputs/` holds review templates, not automatically approved research inputs.

## December 1 cleanup validation

- Consolidated21 existing analysis handlers into one registry; added the separate
  case-study command for22 analysis commands total. Configuration `plan`/`run`
  remain owned by the unified runner.
- Removed repeated parser-import and per-command dispatch branches from
  `pipeline.py`. The archived-notice CLI now uses the same `add_arguments()`
  implementation for direct and unified use.
- Updated root/active README navigation around the current three-month study
  and evidence reports. Earlier collection examples remain documented examples.
- Kept raw data, prior reports, earlier implementations and unrelated files in
  place. Pre-cleanup source snapshots are saved locally at
  `../impact_modeling/pacific_case_studies_2026-12-01/cleanup_baseline/`.

The cleanup audit verifies all21 original command-to-handler mappings, identical
ASTs for existing runner/orchestration definitions and identical notice parser /
recovery bodies. All22 subcommand help checks pass. The active full suite passes
386 tests. The case-study folder's `cleanup_validation.json` records these checks.

No QC thresholds, scientific flags, source-selection rules, evidence contracts or
research results changed. The runner continues hashing all active Python modules,
including the registry, in its resume signature. Changed code produces a changed
signature; prior provenance records remain historical snapshots rather than being
rewritten to claim the new code was used earlier.
