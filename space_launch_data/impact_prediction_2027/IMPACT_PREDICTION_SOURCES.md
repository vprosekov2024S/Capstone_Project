# Impact Prediction sources

## 2027 counts

| Input | What the source says and how we used it |
|---|---|
| Falcon launches | Department of the Air Force, *Final Environmental Impact Statement for Authorizing Changes to the Falcon Launch Program at Vandenberg Space Force Base, California*, October 2025. Table 2.1-1 gives 82 and 100 as 2026 and 2027 planning examples, respectively. The 2027 total covers Falcon 9 and Falcon Heavy across SLC-4 and SLC-6. We used 91 as their arithmetic midpoint. [Table 2.1-1, printed p. 2-5, PDF p. 33](https://www.vsfbfalconlauncheis.com/Portals/falconprogrameis/PublicDocuments/FEIS%20Documents/VSFBFalcon100LaunchFinalEIS20251014.pdf#page=33) |
| Traffic adjustment | FAA, *FAA Aerospace Forecast Fiscal Years 2026–2046*, 2026. The FAA projects 1.8% annual growth in operations at large hubs between 2026 and 2046. We apply that rate for one year as a broad traffic assumption. [Printed p. 41, PDF p. 44](https://www.faa.gov/data_research/aviation/aerospace_forecasts/FY_2026-2046_Full_Forecast_Document_Tables.pdf#page=44) |
| Per-launch impact | GAO, *Commercial Space Transportation: Improvements to FAA’s Workforce Planning Needed to Prepare for the Industry’s Anticipated Growth*, May 23, 2019. FAA used typical historical traffic through the affected area at the time of a closure to estimate the number of aircraft directly affected. Outside Florida it estimated fewer than 10 per launch on average. The report includes rerouted and delayed flights. This is historical, pooled evidence. We chose 1, 5, and 10 for sensitivity analysis and added 20 as a hypothetical stress test. [GAO-19-437, printed pp. 36–37, PDF pp. 41–42](https://www.gao.gov/assets/gao-19-437.pdf#page=42) |
| Victor’s original counts | Victor used 4 and 14 as examples and took 36 from a Florida operations example. FAA reported up to 36 reroutes for the former Northeast-to-central-Florida route under the older procedure. We keep the comparison to explain the input change. [FAA, *FAA Safely Keeps More Airspace Open During Most Florida Space Launches*, June 15, 2023, “Before”](https://www.faa.gov/newsroom/faa-safely-keeps-more-airspace-open-during-most-florida-space-launches) |

## Extra distance per rerouted flight

Jessica Young, Marie Kee, and Christina Young, *Effects of Future Space Vehicle Operations on a Single Day in the National Airspace System: A Fast-Time Computer Simulation*, April 2015. The FAA technical note was issued with updated pages on June 8, 2015. We multiplied the original nautical-mile (NM) values by **1.852 km per NM**, then rounded the plotted values to two decimal places. [DOT/FAA/TC-TN15/14, §3.2.2 and Figure 8, printed p. 18, PDF p. 32](https://rosap.ntl.bts.gov/view/dot/29059/dot_29059_DS1.pdf#page=32)

| Simulation day | Mean extra distance | Conversion | Figure label |
|---|---:|---:|---:|
| Day 1, modeled 2018 traffic | 3.49 NM | 3.49 × 1.852 = 6.46348 km | 6.46 km |
| Day 2, modeled 2018 traffic | 9.39 NM | 9.39 × 1.852 = 17.39028 km | 17.39 km |
| Day 6, modeled 2025 traffic | 18.66 NM | 18.66 × 1.852 = 34.55832 km | 34.56 km |

Day 2 gives us the most relevant example because several flights from Hawaii, Australia, and New Zealand were rerouted around two operations off the Pacific coast. The 9.39 NM value is the average for rerouted flights across the modeled day. The three days illustrate different detour lengths. They are averages from selected simulations that each include several space operations. Victor’s earlier distance comparison drew on a separate Florida simulation. [Sakurako Kuba, *Impacts of Space Launch Operations on Florida East Coast Airspace Users*, 2024](https://commons.erau.edu/edt/792/)

## Launch growth and airspace operations

- **Historical launch counts.** FAA’s *Aerospace Forecast FY 2025–2045* (2025) and *Aerospace Forecast FY 2026–2046* (2026), Commercial Space chapters, report 41 and 61 FAA-licensed launches at Vandenberg in FY2024 and FY2025. Cape Canaveral and Kennedy together went from 78 (61 + 17) to 102 (76 + 26). The figures cover U.S. federal fiscal years, all licensed operators, and launches excluding reentries. These historical totals have a different coverage period and include more operators than the calendar-year Falcon planning cases. [FY2024 results, printed p. 44, section PDF p. 4](https://www.faa.gov/data_research/aviation/aerospace_forecasts/2025-commercial-space.pdf#page=4) · [FY2025 results and site chart, printed pp. 48–49, section PDF pp. 4–5](https://www.faa.gov/data_research/aviation/aerospace_forecasts/2026_Commercial_Space_2.pdf#page=5)
- **Dynamic windows.** The FAA chapter of the *Aeronautics and Space Report of the President: Fiscal Year 2025 Activities* (released 2026) describes using SpaceX operational data for dynamic launch and reentry windows at Vandenberg, Kennedy, and Cape Canaveral. Shorter closures can leave fewer flights in the affected time window. The report describes the operational change. A local estimate of how much it reduces affected flights would require measured Vandenberg data. [Printed p. 83, PDF p. 88](https://www.nasa.gov/wp-content/uploads/2026/06/fy-2025-presidents-report-tagged.pdf#page=88)
- **Local evidence.** The Vandenberg Final EIS describes reroutes in the air and rare reported departure delays. The team’s notice archive records scheduled restriction areas and time windows. To measure effects on LAX–Hawaii, we would need actual activation and reopening times for each restricted area, comparable flight tracks, and checks for differences in weather, traffic, and other restrictions. Those are the gaps behind the use of scenarios. [October 2025 Vandenberg Falcon Final EIS, §3.3.2.1.4, printed p. 3-13, PDF p. 64](https://www.vsfbfalconlauncheis.com/Portals/falconprogrameis/PublicDocuments/FEIS%20Documents/VSFBFalcon100LaunchFinalEIS20251014.pdf#page=64)

### Figure 08 launch counts

| Period | Launches plotted | Source and definition |
|---|---:|---|
| 2021–2025 | 6, 16, 30, 47, 66 | Flight Atlas, *Vandenberg Launch Schedule and History*, annual orbital launch table. Counts cover Vandenberg orbital launches across operators. Victor’s draft used 64 for 2025. The orbital site series gives 66, including two non-Falcon launches. |
| 2026 through December 5 | 77 | Same Flight Atlas site series, 2026 snapshot, with 75 Falcon launches from SLC-4E and two launches from other pads. Victor’s draft also counted 77 before annualizing it to 84. We show the observed cutoff tally. |
| 2027 low, middle, high | 82, 91, 100 | October 2025 Falcon Final EIS, Table 2.1-1, printed p. 2-5, PDF p. 33. We carry forward the 82-launch 2026 planning example, use the official 100-launch 2027 example, and take their midpoint, 91. These cases cover Falcon launches. |

The calendar-year orbital series has a different scope from the FAA-licensed fiscal-year comparison above. Solid bars show the recorded history. Outlined bars identify the 2027 planning cases on the same scale. The figure gives CNA the local growth story and puts the year-to-date Falcon tally of 75 alongside the low planning case of 82.

[Flight Atlas annual and 2026 site records](https://www.flightatlas.org/trackers/vandenberg) · [Falcon Final EIS, Table 2.1-1](https://www.vsfbfalconlauncheis.com/Portals/falconprogrameis/PublicDocuments/FEIS%20Documents/VSFBFalcon100LaunchFinalEIS20251014.pdf#page=33)

### Figure 08b longer-term illustration

The 2027 starting points are 82, 91, and 100 Falcon launches. After 2027, the first two paths hold at 82 and 91. The dashed path adds five launches each year, reaching 120 in 2031. We chose these paths to illustrate steady activity and potential expansion. We found no published, year-by-year Vandenberg Falcon forecast supporting those paths.

The Space Force’s April 2026 *Objective Force Design* discusses capacity for hundreds of launches at Cape Canaveral and Vandenberg in its 2030–2035 planning horizon. That is a shared range-capacity goal across operators. The Department of the Air Force’s October 2025 Falcon Record of Decision authorizes up to 100 Falcon launches annually across SLC-4 and SLC-6. The dashed Falcon expansion would require additional authorization. [Space Force Objective Force Design, PDF p. 61](https://www.spaceforce.mil/Portals/2/Documents/SAF_2026/OFD_2040_Baseline_Final_v2.3A.pdf#page=61) · [Falcon Record of Decision, Decision Synopsis, p. 1](https://vsfbfalconlauncheis.com/Portals/falconprogrameis/PublicDocuments/FEIS%20Documents/VSFB100LaunchEISRODSIGNED20251010.pdf#page=1)

[Assumptions](IMPACT_PREDICTION_ASSUMPTIONS.md) · [Results and figure guide](IMPACT_PREDICTION_RESULTS_2027.md)
