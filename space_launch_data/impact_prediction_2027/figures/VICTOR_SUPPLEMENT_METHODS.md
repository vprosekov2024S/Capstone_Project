# Victor-style impact scenarios

These supplementary charts use Victor’s two-panel layout. Annual bars show individual calendar years 2027, 2029, and 2031. Cumulative bars sum every year from 2027 through the endpoint, including 2028 and 2030. The 2027 count results match the approved figure package.

## Verify Victor’s original arithmetic

The generator first recalculates Victor’s original 4/14/36 affected instances per launch and 21.20/33.84/46.48 nautical miles per instance, converted at 1.852 km per nautical mile. It uses the launch paths from the December 3 reconstruction, including its inferred values for 2028 and 2030. It checks all 36 displayed numbers against Victor’s annual and cumulative PNGs, rounding counts to whole instances and distance to whole thousands of kilometers. The two verification CSVs retain the original calculation results.

## Updated assumptions

- Our 1/5/10 affected-flight values are hypothetical. GAO reports that the FAA estimated fewer than 10 directly affected aircraft per launch on average outside Florida, based on typical historical traffic at closure time. The estimate includes reroutes and delays. We use it to ground the scale of our sensitivity cases. Victor’s 4 and 14 were illustrative, and 36 came from a Florida rerouting example. [GAO-19-437, May 2019, printed p. 37, PDF p. 42](https://www.gao.gov/assets/gao-19-437.pdf#page=42)
- We use 6.46, 17.39, and 34.56 km per rerouted flight as requested, from 3.49, 9.39, and 18.66 nautical miles on simulation Days 1, 2, and 6, each multiplied by 1.852 and rounded to two decimals for the inputs. Day 2 included traffic routed around Pacific coastal restrictions, giving us a closer geographic example than the Florida distance study used in Victor’s draft. These are simulated averages. [Young, Kee, and Young, FAA technical note DOT/FAA/TC-TN15/14, 2015, Figure 8, printed p. 18, PDF p. 32](https://rosap.ntl.bts.gov/view/dot/29059/dot_29059_DS1.pdf#page=32)
- We compound the FAA large-hub traffic proxy at 1.8% annually. Annual affected instances = launches × paired per-launch rate × 1.018 raised to the power (year − 2026). Hypothetical extra km = affected instances × paired km per rerouted flight. This distance calculation assumes **every affected flight reroutes**. It provides an illustration with an explicit assumption and no validated local distance prediction. Cumulative totals sum annual values before display rounding. [FAA Aerospace Forecast FY 2026–2046, printed p. 41, PDF p. 44](https://www.faa.gov/data_research/aviation/aerospace_forecasts/FY_2026-2046_Full_Forecast_Document_Tables.pdf#page=44)

## Annual launch inputs

| Year | Low | Middle | High |
|---|---:|---:|---:|
| 2027 | 82 | 91 | 100 |
| 2028 | 82 | 93 | 105 |
| 2029 | 82 | 96 | 110 |
| 2030 | 82 | 98 | 115 |
| 2031 | 82 | 100 | 120 |

In 2027, 82 carries forward the published 2026 planning example, 100 is the published 2027 example, and 91 is the team’s midpoint. The later values are illustrations taken from the trajectory drawn in Figure 08c. We interpolate between the 2027 and 2031 endpoints and round to whole launches, with 95.5 rounded to 96. Falcon activity above 100 per year across SLC-4 and SLC-6 would require additional authorization. [October 2025 Falcon Final EIS, Table 2.1-1, printed p. 2-5, PDF p. 33](https://www.vsfbfalconlauncheis.com/Portals/falconprogrameis/PublicDocuments/FEIS%20Documents/VSFBFalcon100LaunchFinalEIS20251014.pdf#page=33) · [DAF Record of Decision, p. 1](https://vsfbfalconlauncheis.com/Portals/falconprogrameis/PublicDocuments/FEIS%20Documents/VSFB100LaunchEISRODSIGNED20251010.pdf#page=1)

## Reproduce

Run `node generate_victor_supplement.cjs NEW_OUTPUT_DIRECTORY` with `sharp` available on Node’s module search path. The script checks the original labels before writing outputs. In the CSVs, `flights` means modeled affected flight instances and `distance` is hypothetical extra kilometers. The updated annual CSV covers all five modeled years.
