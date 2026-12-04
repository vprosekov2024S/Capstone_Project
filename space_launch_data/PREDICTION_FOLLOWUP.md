# Impact Prediction and historical evidence | November 25, 2026

## Current status

The study uses launch-period comparisons for historical analysis and joint
event resampling for 2027 scenarios. June–August 2026 is the candidate period
for LAX–Hawaii. Only July has been prepared by the team. Additional distance
and potentially affected traffic are the primary outcomes. Time, fuel,
emissions and cost require their own supporting evidence.

The follow-up branch starts from fetched `origin/main` at `09e21be`. Frankie's
PR #3 at `037ee2f` is merged and supplies the 82/91/100 scenarios. Adrika's
PR #2 at `129a710` remains outside main. It provides 27 ZLA archive notices,
parsed polygons, a comparison against booster milestone estimates and a
live-watch checklist. Her `windows-test-fixes` commit `de50982` also remains
outside main. Victor's `2aaed65` and `576f95d` are on main and implement
the coastal cohort, planned-route inventory, context checks and two-flight
source audit. The prepared surveillance and dated output directories in those
reports are external to this code-only clone. The current follow-up uses the
documented run results and directly reads PR #2's archive export. [PR #2](https://github.com/vprosekov2024S/Capstone_Project/pull/2) · [PR #3](https://github.com/vprosekov2024S/Capstone_Project/pull/3)

The reviewed model templates are header-only here. The tracker finds zero
supplied projection-eligible events. The model needs at least two complete,
projection-reviewed historical vectors and eight for its current whole-event
holdout. The holdout's expected resampled impact equals the arithmetic mean of
the retained training events. It can measure error against withheld events and
cannot establish an advantage over that same mean. See [model contract](MEMO_IMPLEMENTATION.md)
and [three-month plan](THREE_MONTH_ROUTE_PLAN.md).

## July 13 Pacific | Starlink 15-14

All times below are July 13 PDT and July 14 UTC. The aircraft times mark the
beginnings of accepted observation links that intersect the published footprint.
Exact crossing times remain unknown. The archive displays cancellation to the minute.

| Evidence | UTC | PDT | Interpretation |
| --- | --- | --- | --- |
| CARF 07/173 ZLA Area A, surface to unlimited | 01:16–02:38 | 18:16–19:38 | Published component validity |
| CARF 07/172 ZLA Area B, surface to unlimited | 01:16–02:39 | 18:16–19:39 | Separately published component validity |
| ATCSCC primary mission envelope | 01:16–02:59 | 18:16–19:59 | Planning envelope |
| Space Force approved launch window | 01:16–02:16 | 18:16–19:16 | Operator scheduling context |
| Launch Library 2 NET / reported liftoff | 01:28:17 | 18:28:17 | LL2 records NET. Spaceflight Now independently reports this time as liftoff. |
| ATCSCC operations plan 006 | 01:32 | 18:32 | Publication reports that the rocket had launched |
| Archive cancellation, 07/173 Area A | 01:33 | 18:33 | 65 minutes before the printed end |
| Archive cancellation, 07/172 Area B | 01:35 | 18:35 | 64 minutes before the printed end |
| First accepted intersecting link for UAL2390 | 02:11:10.021 | 19:11:10.021 | About 38 minutes after the displayed Area A cancellation minute |
| First accepted intersecting link for DAL443 | 02:13:46.244 | 19:13:46.244 | About 41 minutes after that minute |
| Operational activation and handback, by component and altitude | Unknown | Unknown | Request lead ATC and CARF records |

Sources for the chronology are [PR #2's preserved FAA archive table](https://github.com/vprosekov2024S/Capstone_Project/blob/129a710bee9bb783a3129f2646cafda490e07645/space_launch_data/faa_notam_archive/notams_2026-07_ZLA.csv),
[ATCSCC advisory 006](https://www.fly.faa.gov/adv/adv_otherdis?adv_date=07142026&advn=6),
[Space Force scheduling](https://www.vandenberg.spaceforce.mil/Vandenberg-Weekly-Round-Up/mod/75654/player/0/2025/),
[Spaceflight Now's liftoff coverage](https://spaceflightnow.com/2026/07/13/live-coverage-spacex-to-launch-24-starlink-satellites-on-falcon-9-rocket-from-vandenberg-6/)
and the [two-flight case audit](TWO_FLIGHT_CASE_STUDY.md).

The printed end is later than the recorded cancellation minute. The archive records the
original Area A notice as cancelled before both accepted-link passages.
Exact operational release and overlapping or replacement coverage remain open.
Earlier rerouting or dispatcher planning could still matter. Geometry overlap
does not establish a violation, a forced detour or an affected-flight count.
The July 15 UTC backup notices (07/174 and 07/175) were both cancelled on July 14
UTC ahead of their own printed starts. Keep backup blocks separate.

At the broader July level, five events have at least one cancelled primary
notice. Three events have only expired primary notices in the ZLA extract.
Starlink 17-39 has duplicate-geometry notices with differing notice IDs and, for
Area A, differing cancel minutes. Starlink 17-46's primary cancellation lag
from NET is about 82 minutes. Transporter 17's distant North Pacific component
is outside this ZLA extract and must be reconciled with the full team catalog.
Published expiration, sponsor rules of thumb and booster milestones supply
context. None supplies the missing acknowledgement or a universal timing rule.
[PR #2 source and comparison notes](https://github.com/vprosekov2024S/Capstone_Project/blob/129a710bee9bb783a3129f2646cafda490e07645/space_launch_data/faa_notam_archive/README.md)

### Search ledger and next authoritative records

| Source checked | Result | Next evidence |
| --- | --- | --- |
| FAA NOTAM Search | Used Adrika's preserved ZLA export, sourced November 19, and checked the text/geometry/time fields with the existing parser. Earlier origin permission restriction remained in force for this session. | Have an authorized team member retrieve issuance, amendment, replacement and cancellation history tied to each notice ID, date and geometry, including relevant adjacent and oceanic facilities. Resolve 07/173 and 07/172 first. |
| FAA ATCSCC | Rechecked July 14 advisory 006. Adjacent direct advisory lookups 005/007/008 were unreadable in the web check. Victor's existing capture screened 159 records across eight UTC indexes. No explicit Area A handback was obtained. | Request the final mission Airspace Management Plan and revisions, mission hotline timestamps, any traffic-management reroute issuance/withdrawal, and the lead facility acknowledgement. |
| FAA CARF and lead ARTCC | FAA directives describe reservation approvals, communications, amendments and post-operation coordination. CARF/ATC notice dissemination and the operational decision are separate records. No July 13 operational ledger was located in these public pages. | Request CARF approval/amendment/cancellation transactions and associated activation/release or handback messages, plus the controlling facility log or equivalent. Determine whether ZLA was the lead and which adjacent facility accepted the return. |
| FAA Space Data Integrator | ATO Space Operations uses SDI/TFMS to display mission position and hazard areas. FAA's public overview does not provide a historical per-component status export. | Ask whether the mission was covered, which statuses are logged, whether timestamps represent automated hazard updates or controller actions, and whether a redacted status extract persists. |
| Western Range | The Final EIS identifies the April 7, 2020 SLD 30–FAA LOA as the basis for range coordination. Public SLD 30 documents identify 2 ROPS as the Western Range operator. No July 13 range handback record was located. | Seek the LOA revision effective July 13, the range-safe / clear-to-release notification, and the FAA recipient's acknowledgement. Separate range-safe from effective return to routine ATC use. |
| Graphic TFR / SUA / operator | FAA public map/list are useful for published/current displays. No archived component handback was obtained there. The operator page returned no usable text for this case. Space Force's public item confirms the approved launch schedule. | Prefer authoritative mission and ATC timestamps. Public displays, launch footage and maritime cancellations can cross-check context only. |
| FAA records request | FAA publishes a request route for Air Traffic Records. No request was sent and retention is unconfirmed. | Ask for timestamps or a redacted extract first. Ask the facility what record is authoritative and whether it is retained before requesting tactical audio or full telemetry. |

[FAA Order JO 7400.2, Ch. 31 §3](https://www.faa.gov/air_traffic/publications/atpubs/pham_html/chap31_section_3.html)
· [FAA Space LOA template](https://www.faa.gov/air_traffic/publications/atpubs/foa_html/appendix_6.html)
· [FAA CARF request and amendment procedures](https://www.faa.gov/air_traffic/publications/atpubs/so_html/chap4_section_10.html)
· [FAA NOTAM procedures, Ch. 6 §1](https://www.faa.gov/air_traffic/publications/atpubs/notam_html/chap6_section_1.html)
· [FAA SDI overview](https://www.faa.gov/newsroom/space-data-integrator-sdi-0)
· [Western Range](https://www.vandenberg.spaceforce.mil/About-Us/Fact-Sheets/index.html)
· [FAA Air Traffic Records request](https://www.faa.gov/foia/foia_request/index.cfm)

### Questions for the team before the December 4 technical freeze

1. **Matt and Ken** — Can you identify the FAA ATO Space Operations/ATCSCC,
   CARF, ZLA or Western Range custodian who can confirm the effective UTC
   activation and reopening times for primary Areas A/B of Starlink 15-14
   (DCC SX mission 26-42, ZLA CARF 07/173 and 07/172)? Start with July 14
   00:45–03:15 UTC and the status at 02:11–02:16 UTC. Ask for the original
   plan and revision IDs, portion/altitude, effective event time, record
   entry/dissemination time, authority and FAA acknowledgement. Ask which
   restrictions replaced or overlapped the original notices, when any related
   routing instruction ended, and whether the 01:33 cancellation records a
   handback, a later notice action or a replacement. An official UTC table
   or redacted log excerpt is sufficient. If these records are unavailable,
   ask which operational field could support an explicitly limited proxy.
2. **Adrika** — Reconcile notice versions across responsible facilities and
   link the ZLA originals to the recovered published component catalog.
   Prioritize the 07/173 same-day chain, the 07/174–175 backups, July 21
   duplicates and Transporter 17's offshore component. Log the search dates,
   facility, filters and outcomes. Keep the July 6/20/27 weather and ATCSCC
   applicability review attached to the fixed controls.
3. **Victor** — Share the native boundary coverage and audited historical
   outputs for the ID crosswalk. Check independently sourced DAL443 and the
   fixed control tracks and obtain IFF status/source-handoff semantics. Keep
   120-second/750-knot QC and the fixed cohort. Sample June or August provider
   coverage before acquisition. Only reevaluate common passage endpoints
   from independent geometry and coverage evidence.
4. **Frankie** — Confirm the proxy and sensitivity decision with the team,
   review vehicle/pad/recovery and seasonal coverage before a real simulation,
   and carry the evidence figures and open questions into the December 9
   report and December 15 11:10 a.m. presentation. If the evidence gate
   remains closed, present the scenario inputs and a conditional workflow
   alongside the historical results the team can support.

## FAA Terminal Area Forecast

2025 TAF edition, published March 2026. Downloaded and inspected November 25
from the official zip. The values come from `AirportsOperations.xlsx`,
`Sheet1`, `scenario = 1`, trimmed `locid` and forecast `ayear` 2026/2027.
Columns D/E are itinerant air carrier (`itn_Ac`) and itinerant air taxi/commuter
(`itn_at`). Under the FAA glossary, commercial airport operations equal those
two fields combined. An operation is a takeoff or landing. Multipliers divide
FY2027 by FY2026 using unrounded counts. The federal fiscal year runs October 1
to September 30. The study launch scenarios use calendar years. [FAA release](https://taf.faa.gov/)
· [Source workbook zip](https://taf.faa.gov/Downloads/APO100_TAF_Final_2025.zip)
· [FAA glossary, printed pp. 2–3](https://taf.faa.gov/Downloads/Glossaryfor2025TAF.pdf)

| Airport | Workbook rows | FY26 air carrier + taxi | FY27 air carrier + taxi | Combined multiplier | Air carrier only |
| --- | ---: | ---: | ---: | ---: | ---: |
| LAX | 126019–126020 | 546,039 + 22,773 = 568,812 | 574,963 + 22,121 = 597,084 | 1.049704 (+4.97%) | 1.052971 |
| HNL | 107118–107119 | 161,237 + 92,107 = 253,344 | 164,382 + 93,203 = 257,585 | 1.016740 (+1.67%) | 1.019505 |
| OGG | 154063–154064 | 53,577 + 38,907 = 92,484 | 55,447 + 39,553 = 95,000 | 1.027205 (+2.72%) | 1.034903 |
| KOA | 123648–123649 | 34,674 + 7,686 = 42,360 | 35,380 + 7,767 = 43,147 | 1.018579 (+1.86%) | 1.020361 |
| LIH | 128426–128427 | 32,213 + 72,639 = 104,852 | 32,671 + 73,365 = 106,036 | 1.011292 (+1.13%) | 1.014218 |
| BUR | 56550–56551 | 64,610 + 26,118 = 90,728 | 69,767 + 26,379 = 96,146 | 1.059717 (+5.97%) | 1.079817 |

Source zip SHA-256
`ff3b7048a56ef580fb33a307240c45bc42a189717c3c52b22005719508c2ae12`.
The ancillary airports are corridor context. BUR–HNL had published-window
baseline interactions in the prior exploratory screen. These ratios are
all-route airport totals, include both directions and reflect air taxi,
cargo and unrelated markets to varying degrees. HNL's air-carrier-only
measure is closer to the scheduled mainline study cohort and still spans all
airport markets. The TAF model uses O&D inputs. The public airport workbook
and O&D query do not supply a verified annual directional LAX–HNL flight
count here. Adding or averaging endpoint operations would mix populations
and double-represent the shared flights. [FAA TAF method and release](https://www.faa.gov/data_research/aviation/taf)
· [TAF O&D query](https://taf.faa.gov/originations/)

**Route-level check.** Hawaii DBEDT's November 2026 workbook
`Airseats-2026-11.xlsx`, sheet `CURRENTvsPREVIOUS YEAR FLIGHTS`, Los Angeles
row under the Honolulu columns, has 1,365 vs 1,313 scheduled nonstop flights
for Nov 2026–Jan 2027 vs Nov 2025–Jan 2026 (row 15, **1.0396**). January
2027 vs January 2026 is 428 vs 425 (row 218, **1.0071**). Counts are
inbound schedules, not realized BTS movements. The calendar-month figures
cover one checked 2027 month and cannot proxy summer launch hours or the full
calendar year. The workbook splits Burbank and other origin cities. Match
carrier schedule and airport IDs before upgrading the proxy.
[Hawaii DBEDT publication index](https://dbedt.hawaii.gov/economic/tourism/infrastructure-reports/)
· [November 2026 workbook](https://files.hawaii.gov/dbedt/economic/tourism/airseats/Airseats-2026-11.xlsx)

**Recommendation.** Keep 1.018 as a provisional scenario assumption.
Label its source precisely as the FY2026–2046 average growth of operations
at large hubs, where most activity is commercial (p. 41). The 1.016 case is
long-run commercial activity at FAA and contract towers. The 1.021 case is
informed by air-carrier TRACON operations growth FY2026–2036 (Table 33,
p. 125). Neither is a statistical bound. HNL commercial (1.016740) and
air-carrier-only (1.019505) fall within the existing sensitivity range.
LAX commercial (1.049704) is a useful endpoint stress case. At fixed launch
counts and draws, relative to 1.018, 1.016 changes the scale by −0.20%,
1.021 by +0.29%, HNL combined by −0.12%, and LAX combined by +3.11%.
Potentially affected flight tallies remain model quantities. A future
revision should use directional completed or scheduled flights over comparable
2026/2027 calendar periods, explicitly retaining launch-time traffic mix.
[FAA Aerospace Forecast, printed p. 41](https://www.faa.gov/data_research/aviation/aerospace_forecasts/FY_2026-2046_Full_Forecast_Document_Tables.pdf#page=44)
· [Table 33, printed p. 125](https://www.faa.gov/data_research/aviation/aerospace_forecasts/FY_2026-2046_Full_Forecast_Document_Tables.pdf#page=128)

## Reproduce the tracker and sensitivity figures

The tracker uses PR #2's `notams_2026-07_ZLA.csv` and
`ll2_launch_timelines_2026-07.csv`. Extract them locally from the pinned
PR commit using `git archive`. Use `--coverage` with Victor's
`launch_boundary_coverage.csv` when it is available. The crosswalk requires
mission text and Pacific launch date. `--events` adds a matched historical
model `historical_event_impacts.csv`; only a retained, projection-reviewed
model row with complete primary metrics contributes eligibility. The tracker
does not infer component timing from an event-level result. Its two timing
fields remain blank pending explicit operational evidence.
The tracker CSV/GeoJSON keep each published block and reported cancellation
separate. Use the broader catalog for components outside the ZLA extract. June
and August can use the same input schemas, reviewed notes and native coverage
join as sources become available.

```powershell
.venv/Scripts/python.exe space_launch_data/prediction_eligibility.py --notices PATH_TO_NOTAMS --timelines PATH_TO_TIMELINES --out NEW_TRACKER_DIR
.venv/Scripts/python.exe space_launch_data/prediction_sensitivity.py --synthetic --multiplier 1.016 --multiplier 1.018 --multiplier 1.021 --multiplier 1.016740085 --multiplier 1.049703593 --out NEW_SYNTHETIC_DIR
```

Use `--events PATH_TO_HISTORICAL_EVENT_IMPACTS` in place of `--synthetic`
for eligible data. The reviewed-event summary is
`sensitivity_scenario_summary.csv`. The utility uses the existing mathematical model and
keeps one joint draw matrix per scenario/year for the paired traffic sweep.
All quantiles scale by the same positive multiplier. Leave-one-event-out
sensitivity describes movement in the annual mean when one event is removed.
It is withheld for samples smaller than three to preserve the model minimum of
two. This calculation is distinct from the eight-event holdout. Scenario
histograms use the same bins within each outcome and show conditional 5th to
95th percentile ranges. Those intervals exclude unmeasured geometry, traffic
timing, seasonality, new vehicle/pad mixes, and uncertainty in historical
event estimates. All impact distributions produced for this follow-up use
invented events. The launch-count and scaling diagrams depict assumptions and
model arithmetic.

## Validation on Windows

Ran all 266 active tests by module in the project's Windows virtual
environment. 262 passed, including all seven follow-up regression tests and all
27 memo model/prediction tests. Four pre-existing errors reproduced on the
follow-up branch, two involving open CSV handles, one involving `os.killpg`
and one involving HTML output encoding. All 21 pipeline and storage tests
passed when rerun against an isolated snapshot of Adrika's Windows fix with
the temp directory inside the workspace. The Windows branch still needs team
review or integration. The combined, single-process discovery run exited
before printing a summary on this host.

The generated tracker reproduces all 27 published blocks from the archive
extract and keeps each notice and attempt separate. The synthetic demo ran
10,000 simulations per launch scenario and preserves shared draws across
traffic cases. The final review reproduced the archive tables and figures,
matched fixed-seed sensitivity summaries to the production prediction using
a historical-model fixture, and verified that the production predictor
rejects each synthetic export as input. The native July historical model
output was unavailable in this clone. No reviewed science input, production
scenario multiplier, or shared branch was changed.
