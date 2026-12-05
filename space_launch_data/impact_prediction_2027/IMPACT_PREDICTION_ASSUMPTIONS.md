# Impact Prediction assumptions for 2027

Houston, We Have a Delay · Virginia Tech CMDA Capstone · CNA

The analysis asks how annual aviation impact would change across Vandenberg Falcon launch scenarios and hypothetical per-launch impacts. Each figure covers calendar 2027. The team uses conditional arithmetic because no reviewed historical launch-event records qualified for the empirical forecast at the technical freeze.

| Input | Final setting | What to say to CNA |
|---|---:|---|
| Falcon launches | 82 / 91 / 100 | “We carried forward the government's 2026 planning example of 82, used its 2027 example of 100, and put 91 in the middle.” |
| One-year traffic multiplier | 1.018 | “The FAA projects 1.8% annual growth in large-hub operations. We use that as a broad traffic proxy and apply it once.” |
| Affected flight instances per launch | 1 / 5 / 10 | “One is a small nonzero example. Five is an illustrative middle case. Ten is a round sensitivity value informed by an older FAA estimate of fewer than ten directly affected aircraft per launch on average outside Florida.” |
| Stress case | 20 instances per launch | “We doubled the high per-launch setting and kept the high case at 100 launches. That shows how the result responds if the per-launch impact is much larger.” |
| Extra distance per rerouted flight | 6.46 / 17.39 / 34.56 km | “These are means from three older FAA simulation days. The middle day included traffic from Hawaii, Australia and New Zealand around Pacific coastal restrictions.” |

The 91-launch case is an arithmetic midpoint. The launch cases are planning scenarios without probability weights. The traffic factor is a first-order multiplier, applied equally across cadence cases. Neither airport traffic nor closure duration scales automatically with launch cadence.

An affected flight instance is a flight–launch membership under an assumed impact rule. Each flight would count once for an event even if it interacted with several airspace components. The same journey could count under more than one launch. The GAO benchmark mixed delays and reroutes and was historical and non-Florida, so 10 is a sensitivity value, not an observed Vandenberg rate or upper bound. The 20 case is an analytical stress test with no probability assigned.

## Equations

`annual modeled affected flight instances = annual Falcon launches × assumed affected flight instances per launch × 1.018`

The calculation keeps the multiplier fixed and assumes that impact is additive across launches and scales proportionally with relevant traffic. The paired Low/Middle/High bars vary launch cadence and assumed impact together. The heatmap varies each independently. The stress and high paired bars use the same cadence.

At fixed traffic, holding annual impact constant between 82 and 100 launches requires `I₁₀₀ = (82 / 100) × I₈₂`. The required reduction is **18%**. An assumed **5.00** at 82 launches and **4.10** at 100 both give **417.380 annual modeled flight instances**. This follows from the equation. Dynamic launch windows can reduce exposure, but the study does not establish that they deliver this 18% reduction.

For distance, a compatible calculation would require `annual rerouted flight instances × extra km per rerouted flight`. To start from a broader affected count, multiply by an independently supported or explicitly hypothetical rerouted share first. No share is selected for these figures. The distance chart displays benchmarks on their own and the project gives no local annual additional-distance estimate.

See [the source notes](IMPACT_PREDICTION_SOURCES.md), [the results and figure menu](IMPACT_PREDICTION_RESULTS_2027.md), and the [machine-readable assumptions](csv/impact_prediction_assumptions.csv).
