# Impact Prediction assumptions

Houston, We Have a Delay · Virginia Tech CMDA Senior Capstone · CNA

We asked how the annual number of affected flight instances could change as Falcon launches at Vandenberg become more frequent. At the technical freeze, zero reviewed historical launch events met the requirements for our empirical forecast. We use hypothetical 2027 scenarios to show what different assumptions would imply. The FAA simulation and historical launch figures give separate context.

## What we took from published sources

- **Launches.** The Department of the Air Force used 82 Falcon launches in its 2026 planning example and 100 in its 2027 example. We carried 82 forward as a lower 2027 case and used 100 as the higher case. The middle case is 91, halfway between them. All three are planning scenarios. [October 2025 Vandenberg Falcon Final EIS, Table 2.1-1, printed p. 2-5, PDF p. 33](https://www.vsfbfalconlauncheis.com/Portals/falconprogrameis/PublicDocuments/FEIS%20Documents/VSFBFalcon100LaunchFinalEIS20251014.pdf#page=33)
- **Traffic.** The FAA projects 1.8% annual growth in operations at large-hub airports over its forecast period. We use it as a broad stand-in for growth in relevant commercial traffic. Multiplying by **1.018** applies one year of 1.8% growth to every 2027 case. For example, a pre-growth tally of 100 becomes 101.8. The FAA figure covers large-hub operations as a group. [FAA Aerospace Forecast FY 2026–2046, printed p. 41, PDF p. 44](https://www.faa.gov/data_research/aviation/aerospace_forecasts/FY_2026-2046_Full_Forecast_Document_Tables.pdf#page=44)
- **Scale of per-launch impact.** GAO reports an FAA estimate of fewer than 10 directly affected aircraft per launch on average outside Florida. FAA based the estimate on historical traffic that typically flew through the affected area at the time of a closure. Directly affected aircraft include reroutes and delays. The non-Florida estimate gives us a useful sense of scale. It pools launch sites and predates our study, which limits what it can tell us about individual Vandenberg launches. [GAO-19-437, May 23, 2019, printed pp. 36–37, PDF pp. 41–42](https://www.gao.gov/assets/gao-19-437.pdf#page=42)

## What we chose and calculated

| Assumed instances per launch | Why we chose it |
|---|---|
| **1** | A small, nonzero impact to test. |
| **5** | An illustrative middle case between the smaller and larger settings. |
| **10** | A round higher setting informed by the scale of the historical FAA average outside Florida. |
| **20** | A hypothetical stress test that doubles the 10-instance setting. We keep the paired case at 100 launches to isolate the change in impact per launch. |

The labels describe our inputs. We assign no probabilities to them, and impacts can fall outside these settings in either direction. An **affected flight instance** counts a flight once for each launch that affects it, even if it interacts with several restricted areas for that launch. The same flight could count again for a different launch.

`Annual modeled affected flight instances = Falcon launches × assumed affected flight instances per launch × 1.018`

The annual bars pair the launch and impact settings. The sensitivity heatmap varies them independently so we can see what changes when we hold one fixed. Our totals answer “what if” questions about Vandenberg. A measured LAX–Hawaii estimate would require verified restriction timing and comparable flight observations.

## Why distance has its own figure

The FAA distance benchmarks are older simulation averages for flights that rerouted, with **6.46, 17.39 and 34.56 km of extra distance per rerouted flight** on selected days. Day 2 is especially useful for our project because the simulation rerouted flights from Hawaii, Australia, and New Zealand around Pacific coastal restrictions. [FAA technical note DOT/FAA/TC-TN15/14, 2015, Figure 8, printed p. 18, PDF p. 32](https://rosap.ntl.bts.gov/view/dot/29059/dot_29059_DS1.pdf#page=32)

Our count includes flights that might only be delayed. An annual distance calculation would need a count of rerouted instances, or a justified share of affected flights that rerouted, before multiplying by extra distance per reroute. We show the simulation benchmarks separately.

[Detailed sources and conversions](IMPACT_PREDICTION_SOURCES.md) · [Results and figure guide](IMPACT_PREDICTION_RESULTS_2027.md) · [Inputs CSV](csv/impact_prediction_assumptions.csv)
