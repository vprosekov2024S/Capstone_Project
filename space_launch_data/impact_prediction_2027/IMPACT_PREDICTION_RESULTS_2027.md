# 2027 Impact Prediction results

**Launch activity is growing, but aviation disruption doesn't necessarily have to grow at the same rate.**

The count figures show what our assumptions imply for 2027 at Vandenberg. The launch-growth figure gives FY2024–FY2025 context, and the distance figure shows selected days from a 2015 FAA simulation.

## Annual count scenarios

| Case | Falcon launches | Assumed affected instances per launch | Modeled instances per year | Victor’s original count |
|---|---:|---:|---:|---:|
| Low | 82 | 1 | 83.476 | 333.904 |
| Middle | 91 | 5 | 463.190 | 1,296.932 |
| High | 100 | 10 | 1,018.000 | 3,664.800 |
| Stress test | 100 | 20 | 2,036.000 | — |

We multiply launches by the assumed number of affected instances per launch, then apply the 1.018 traffic multiplier. The middle example is **91 × 5 × 1.018 = 463.190**, or about **463**. Compared with Victor’s original scenarios, we changed the per-launch assumptions from 4, 14, and 36 to 1, 5, and 10. The stress example doubles the high setting at the same launch count.

| Assumed instances per launch | 82 launches | 91 launches | 100 launches |
|---|---:|---:|---:|
| 1 | **83.476** | 92.638 | 101.800 |
| 5 | 417.380 | **463.190** | 509.000 |
| 10 | 834.760 | 926.380 | **1,018.000** |
| 20, stress | 1,669.520 | 1,852.760 | 2,036.000 |

The bold cells are the low, middle, and high pairs. Read across a row to see what changes with more launches. Read down a column to see what changes when the assumed per-launch impact increases. At 91 launches, each additional affected instance assumed per launch adds **92.638** to the modeled annual tally.

## How the 18% break-even works

We start with an illustrative **five affected instances per launch at 82 launches**. With the same traffic multiplier on both sides of the calculation, matching the annual tally at 100 launches means matching **82 × 5 = 410** before the traffic adjustment. That gives **410 ÷ 100 = 4.10** affected instances per launch, which is **18% below 5.00**. Equivalently, the new rate must be **82 ÷ 100 = 82%** of the original. Both endpoints give **417.380** modeled instances per year after traffic adjustment. The 91-launch point uses **410 ÷ 91**, or about **4.51**.

The threshold gives CNA a way to ask how much impact per launch would have to fall to offset higher launch activity. The FAA already uses dynamic launch windows at Vandenberg. Shorter closures can reduce the number of flights that would need to avoid the area. The **18%** comes from our scenario math, and measuring the effect of those windows would require local operational and flight data. [FAA dynamic-window evidence](IMPACT_PREDICTION_SOURCES.md#launch-growth-and-airspace-operations)

## Presenting the figures to CNA

| Figure | What to say |
|---|---|
| [01 Annual scenarios](figures/01_annual_affected_flight_instances.svg) | “These are three planning examples. The middle pair gives about 463 affected instances if we assume five per launch.” |
| [02 Stress test](figures/02_annual_with_stress_case.svg) | “At the same 100 launches, doubling the assumed impact from 10 to 20 doubles the tally to 2,036.” |
| [03 Sensitivity heatmap](figures/03_sensitivity_heatmap.svg) | “The outlines track the three cases on the bar chart. Each row lets us compare launch counts at the same per-launch impact.” |
| [04 Break-even slope](figures/04_break_even_18_percent.svg) · [04b Two-bar version](figures/04b_break_even_comparison.svg) | “At 82 launches we start at five affected instances each. At 100, we would need about 4.1 to keep the annual number steady.” Use either version. |
| [05 Distance benchmarks](figures/05_distance_benchmarks.svg) | “The Pacific-related simulation day gives about 17 km extra per rerouted flight. The study averages across a modeled day that included flights like the ones we were interested in.” |
| [06 Original versus updated](figures/06_original_vs_updated_counts.svg) | “The launch counts and traffic multiplier stayed the same. The totals changed because we chose different assumptions about impact per launch.” Use as backup. |
| [07 Worked example](figures/07_worked_middle_case.svg) | “Take 91 launches, multiply by five per launch, and apply the 1.8% traffic adjustment once.” |
| [08 Launch growth](figures/08_launch_growth_context.svg) | “Vandenberg went from 41 to 61 FAA-licensed launches in one fiscal year, about a 49% increase. That scale of growth is why we wanted to test how annual disruption could change.” |

For a short presentation, start with **01** and use **04 or 04b** to explain the main takeaway. Use **03** if you want to spend more time on what drives the result. Keep **05** separate so the audience can see that its unit is kilometers per rerouted flight.

## Reproduce or check the figures

Run the [generator](generate.cjs) with Node.js and `sharp` available on Node’s module search path. Use a fresh output directory. The script reads the [inputs CSV](csv/impact_prediction_assumptions.csv), checks the numbers, and exports SVG, 1920 × 1080 PNG, and supporting CSV files.

```text
node generate.cjs NEW_OUTPUT_DIRECTORY
```

See [annual counts and sensitivities](csv/impact_prediction_results_2027.csv), [break-even values](csv/break_even_2027.csv), [distance conversions](csv/distance_benchmarks.csv), and [historical launch counts](csv/licensed_launches_context.csv). The figure labels are rounded for readability. The CSVs keep the calculation values, including the exact numerator and denominator for each break-even rate.

[Assumptions](IMPACT_PREDICTION_ASSUMPTIONS.md) · [Sources](IMPACT_PREDICTION_SOURCES.md)
