# 2027 Impact Prediction results

These scenarios describe the annual tally implied by stated assumptions. Launch activity is growing, but aviation disruption doesn’t necessarily have to grow at the same rate. Annual impact depends on both launch frequency and impact per launch.

| Paired case | Falcon launches | Assumed affected instances per launch | Annual modeled affected instances | Victor's reconstructed annual count |
|---|---:|---:|---:|---:|
| Low | 82 | 1 | 83.476 | 333.904 |
| Middle | 91 | 5 | 463.190 | 1,296.932 |
| High | 100 | 10 | 1,018.000 | 3,664.800 |
| Stress | 100 | 20 | 2,036.000 | — |

All use **1.018**. The differences from Victor are changes in conditional assumptions. Holding cadence at 100 in the stress case isolates the effect of doubling the per-launch rate from 10 to 20.

| Independent impact setting | 82 launches | 91 launches | 100 launches |
|---|---:|---:|---:|
| 1 | 83.476 | 92.638 | 101.800 |
| 5 | 417.380 | 463.190 | 509.000 |
| 10 | 834.760 | 926.380 | 1,018.000 |
| 20, stress | 1,669.520 | 1,852.760 | 2,036.000 |

The middle-case presentation number is **about 463**. At 91 launches, one additional assumed affected instance per launch adds **92.638** annual modeled instances. At fixed traffic, the break-even rate for 100 launches is **82%** of the 82-launch rate. For the five-instance reference, the 82, 91 and 100 launch break-even rates are **5.00**, **410/91 ≈ 4.51** and **4.10**. They each yield **417.380** annual modeled instances before display rounding.

## Figure menu

| Figure | Best use |
|---|---|
| [01 Annual affected flight instances](figures/01_annual_affected_flight_instances.svg) | Sponsor-facing headline results in Victor's three-case format. |
| [02 Annual results with stress case](figures/02_annual_with_stress_case.svg) | Backup when asked how large the result could be under a larger stipulated rate. |
| [03 Sensitivity heatmap](figures/03_sensitivity_heatmap.svg) | Main interpretation. Read across for cadence and down for impact per launch. |
| [04 Break-even at 18%](figures/04_break_even_18_percent.svg) | Main sponsor takeaway. More launches can yield the same annual impact if the per-launch effect drops sufficiently. |
| [05 Distance benchmarks](figures/05_distance_benchmarks.svg) | Separate benchmark if discussing detour length. Distances are per rerouted flight in the source simulation. |
| [06 Original versus updated counts](figures/06_original_vs_updated_counts.svg) | Backup for explaining why the draft totals changed. |
| [07 Worked middle case](figures/07_worked_middle_case.svg) | Explain the calculation to a general audience. |
| [08 Launch growth context](figures/08_launch_growth_context.svg) | Optional opening. FAA-licensed fiscal-year activity supplies the reason to ask the planning question. |

Use **01 and 04** if you have time for two figures. Use **03 instead of 01** if the main presentation question is which assumption moves the result. Keep **05** separate if distance is discussed. Include every displayed result in the final report's Results section along with its basis and limits.

## Reproduce the exports

The [generator](generate.cjs) reads the approved [CSV assumptions](csv/impact_prediction_assumptions.csv). It requires Node.js and `sharp`, available in the bundled workspace Node modules. Run it with a fresh destination. The first example assumes `sharp` is installed in Node's module search path. The second uses the bundled Node runtime in PowerShell.

```text
node generate.cjs NEW_OUTPUT_DIRECTORY
```

```powershell
$runtime = '<bundled Node directory>'
$env:NODE_PATH = Join-Path $runtime 'node_modules'
& (Join-Path $runtime 'bin/node.exe') generate.cjs NEW_OUTPUT_DIRECTORY
```

The generator emits the same SVG design as editable vectors and renders each PNG at 1920 × 1080. It checks the four paired results, twelve independent sensitivity cells, three original count totals, distance unit conversions, historical licensed-launch counts and the exact 82-to-100 break-even threshold. The [2027 results CSV](csv/impact_prediction_results_2027.csv) preserves thousandths of flight instances before figure rounding. [Break-even data](csv/break_even_2027.csv) retain exact rational rate inputs, and the [distance data](csv/distance_benchmarks.csv) preserve all five decimal places in kilometers. [Licensed activity data](csv/licensed_launches_context.csv) keep the two Florida sites separate before summing.

The package does not feed either the empirical model or historical eligibility checks. See [assumptions](IMPACT_PREDICTION_ASSUMPTIONS.md) and [primary sources](IMPACT_PREDICTION_SOURCES.md).
