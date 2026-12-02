# Literature-Based 2027 Impact Estimation Scenarios

Latest output: `../impact_modeling/literature_scenarios_2026-12-01/`
(`report_summary.md`, `scenario_matrix.csv`, `literature_scenarios.png`, `summary.json`).

## Purpose

Because our observed June–August 2026 tracks do not yet have authenticated FAA
activation/release times or enough verified causal events to populate the
empirical resampling model (`scenario_prediction.py`), this stage produces
**clearly labeled external literature-based bounding estimates** for 2027.

All observed-track scientific approval flags remain `false`. Outputs are
explicitly tagged `estimate_basis = "external_literature_estimate"` so the final
report can cleanly state: *"Based on [Source], we estimate..."* without conflating
literature benchmarks with observed Vandenberg causal effects.

## Inputs (Editable CSVs)

- **Per-launch Low / Medium / High impact blocks:**
  `memo_inputs/literature_impact_blocks.csv`
  - **Low:** `4` flights/launch, `21.20 NM` (`39.26 km`), `2.11 min`, `104.4 lbs` fuel
    (lower bound of Kuba 2024; compact oceanic corridor / Colvin & Alonso 2015 / FAA SDI 2025).
  - **Medium:** `14` flights/launch, `33.84 NM` (`62.67 km`), `4.12 min`, `173.5 lbs` fuel
    (Kuba 2024 midpoint; moderate multi-corridor exposure).
  - **High:** `36` flights/launch, `46.48 NM` (`86.08 km`), `6.12 min`, `242.7 lbs` fuel
    (FAA 2023 typical pre-optimization launch benchmark + Kuba 2024 upper bound; Tinoco et al. 2020 notes 4-hr dense static closures can reach ~114 flights).
- **2027 Vandenberg launch cadence & traffic growth:**
  `memo_inputs/vandenberg_2027_scenarios.csv`
  - **Low / Expected / High launches:** `82` / `91` / `100` (Vandenberg Falcon Final EIS, Oct 2025).
  - **Traffic multiplier:** `1.018` (FAA Aerospace Forecast FY 2026–2046, +1.8% annual growth).

## Reproduce or Update

If the team selects a different external source or adjusts a Low/Medium/High
block, edit `memo_inputs/literature_impact_blocks.csv` and run:

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py literature-scenarios \
  --out impact_modeling/literature_scenarios_next
```
