# Space Launch Impacts — West Coast

The active study examines Vandenberg launches and commercial aviation using
June–August 2026 data, with a focus on Pacific LAX–Hawaii routes. Additional
observed distance and potentially interacting traffic are the primary outcomes.
Published-window comparisons are descriptive; verified activation effects and
future scenarios require reviewed evidence that is still incomplete.

## Start here

Run commands from the repository root using the project environment:

```bash
.venv/bin/python space_launch_data/pipeline.py --help
.venv/bin/python -m unittest discover -s space_launch_data/tests -v
```

For installation and the local datasets required by a GitHub clone, see
[GITHUB.md](GITHUB.md). Code, tests, configuration and review templates are tracked.
Raw data, caches, credentials and dated research outputs stay local.

## Current analysis

| Work | Guide |
| --- | --- |
| 1-, 3-, and 5-year literature-based scenario estimates & past-launch audit | [Literature scenarios](space_launch_data/LITERATURE_SCENARIOS.md) |
| Complete 3-month FAA `ZLA` CARF NOTAM archive audit (23/23 launches) | `impact_modeling/faa_notam_audit_jun_aug_2026-12-01/AUDIT_SUMMARY.md` |
| 64-case 121°W gate-crossing & mission-clustered placebo test | `impact_modeling/pacific_gate_placebo_final_2026-12-01/` (`pipeline.py pacific-gate-placebo`) |
| Verified multi-corridor Vandenberg 100 km presence & placebo check | `impact_modeling/other_routes_impact_verified_2026-12-01/` (`multi_corridor_vandenberg_review.py`) |
| 8 minimal-text 16:9 widescreen slideshow figures | `impact_modeling/slideshow_figures_2026-12-01/` (`generate_slideshow_figures.py`) |
| 9 verified general-audience story figures for report & slides | `impact_modeling/simple_story_figures_verified_2026-12-01/` (`generate_simple_story_figures.py`) |
| Native-date model weather and captured FAA traffic context | [Weather/traffic review](space_launch_data/WEATHER_TRAFFIC_REVIEW.md) |
| Fourteen dated case-study maps and native-date timelines | [Case studies](space_launch_data/CASE_STUDIES.md) |
| Original endpoint failures and recorded route context | [Endpoint review](space_launch_data/ENDPOINT_REVIEW.md) |
| All 223 primary target/window records and original controls | [Cohort evidence audit](space_launch_data/COHORT_EVIDENCE_AUDIT.md) |
| Collection, cleaning, preparation and analysis commands | [Pipeline guide](space_launch_data/PIPELINE.md) |
| Selected memo methods and model-input contracts | [Memo implementation](space_launch_data/MEMO_IMPLEMENTATION.md) |

Older interim review notes and one-off presentation scripts are archived under
`space_launch_data/docs_archive/` and `space_launch_data/archive/`.
Technical Memos 1–4 are stored locally in `docs/technical_memos/`.

The case-study viewer is at
[`impact_modeling/pacific_case_studies_2026-12-01/final/index.html`](impact_modeling/pacific_case_studies_2026-12-01/final/index.html)
in the original workspace. These are 14 candidate journeys crossing recovered
published polygons, not 14 verified affected flights. The full 223-record primary
population and earlier July analysis remain intact.

## Code layout

| Location | Purpose |
| --- | --- |
| `space_launch_data/pipeline.py` | Unified configuration, collection/preparation stages and resume checks |
| `space_launch_data/pipeline_commands.py` | Single registry for analysis subcommands and their entry points |
| `space_launch_data/collect.py`, `download_month.py`, `sherlock.py`, `clean_data.py` | Acquisition, import and cleaning |
| `space_launch_data/memo_tracks.py` and preparation/filter modules | Observed-track QC, source identities and candidate cohorts |
| `space_launch_data/pacific_*.py` | Explicit Pacific matching, evidence reviews and reports |
| `space_launch_data/memo_pipeline.py` | Evidence-gated launch-period models and scenario simulation |
| `space_launch_data/tests/` | Scientific-integrity and software regression tests |
| `impact_modeling/space_launch_data/` | Earlier implementation; still supplies the restriction-window helper |
| `impact_modeling/`, `output/` | Local dated artifacts, source snapshots and figures |

Use `pipeline.py` as the command entry point; individual modules remain runnable
for focused work. Adding an analysis command requires one registry entry and the
module's `add_arguments()` plus its handler. Global help does not load unrelated
analysis modules. The unified runner still includes every active Python file in
its resume signature, including the registry.

## Collection and verified modeling

The collection-enabled integrated runner remains available:

```bash
.venv/bin/python space_launch_data/pipeline.py run \
  --config space_launch_data/pipeline_configs/july_collect.json \
  --out impact_modeling/pipeline_next_run
```

See [PIPELINE.md](space_launch_data/PIPELINE.md) before choosing collection versus
existing-data configurations or resuming a run. Source snapshots and previous
outputs are preserved; a changed code/input identity invalidates reuse.

`memo_inputs/` contains empty review templates. Scientific flags are populated
only from supporting evidence. Missing data is unknown; published notice validity
is separate from actual activation/release. Track QC remains 120 seconds / 750
knots, and absent oceanic observations are not bridged.

[AGENTS.md](AGENTS.md) records the current research state and evidence rules.
[The July catalog](space_launch_data/restrictions/july_2026/README.md) preserves the
original published component/time blocks and their provenance.
