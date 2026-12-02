# Literature-Based 1-, 3-, and 5-Year Impact Estimation Scenarios

Latest verified output: `../impact_modeling/literature_scenarios_verified_2026-12-01/`
(`report_summary.md`, `horizon_summary_1_3_5yr.csv`, `scenario_matrix.csv`,
`annual_in_1_3_5yr_estimates.png`, `cumulative_1_3_5yr_estimates.png`,
`past_launch_accuracy.png`, `summary.json`).

## Purpose

Because observed June–August 2026 tracks do not yet have authenticated FAA
activation/release times or verified causal impact events for empirical
resampling (`scenario_prediction.py`), this stage produces **clearly labeled
external literature-based + team-assumption bounding estimates** for **1 year
(2027)**, **3 years (2027–2029)**, and **5 years (2027–2031)** — reporting both
single-year annual snapshots (*in* 2027, 2029, 2031) and cumulative totals.

All observed-track scientific approval flags remain `false`. Outputs are tagged
`estimate_basis = "external_literature_estimate"`.

## Inputs (Editable CSVs)

- **Per-launch Low / Medium / High impact blocks:**
  `memo_inputs/literature_impact_blocks.csv`
  - **Low:** `4` flights/launch (`team_assumption`), `21.20 NM` (`39.26 km`), `2.11 min`, `104.4 lbs` fuel.
  - **Medium:** `14` flights/launch (`team_assumption`), `33.84 NM` (`62.67 km`), `4.12 min`, `173.5 lbs` fuel.
  - **High:** `36` flights/launch (`published_upper_bound`, FAA 2023 *"up to 36 flights"*), `46.48 NM` (`86.08 km`), `6.12 min`, `242.7 lbs` fuel.
  - *Note:* Verify exact table/page citations directly inside the Kuba (2024) PDF and FAA (2023) release before final Overleaf submission.
- **2027–2031 Vandenberg launch cadence & traffic growth:**
  `memo_inputs/vandenberg_multiyear_scenarios.csv`
  - **Low:** `82/yr` flat (2026 EIS planning baseline).
  - **Expected:** `91` in 2027 → `100/yr` EIS cap in 2028–2031.
  - **High:** `100` in 2027 → `+10/yr` post-EIS expansion (`team_assumption`) to `140` by 2031.
  - **Traffic multiplier:** `+1.8%/yr` compounded (`1.018^t`, FAA Aerospace Forecast FY 2026–2046).

## Reproduce or Update

```bash
MPLCONFIGDIR=/tmp/capstone_matplotlib .venv/bin/python space_launch_data/pipeline.py literature-scenarios \
  --out impact_modeling/literature_scenarios_next
```
