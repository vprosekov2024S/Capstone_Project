# FAA NOTAM archive catalog (ZLA, July 2026)

Original FAA NOTAM records for the eight July 2026 Vandenberg launches, to check
the archived CARF copies used by `restriction_catalog.py`. Contributed by
Adrika Zafor.

## Source and method
- FAA NOTAM Search, https://notams.aim.faa.gov/notamSearch/nsapp.html#/
  (Archive Search, location ZLA, one UTC date). Retrieved 2026-11-19.
- The archive lists NOTAMs that were active on the selected date. Each launch's
  NET date (Launch Library 2, location 11) was searched, and the launch-related
  notices (`DCC SX ... STNR ALT RESERVATION`) were opened one by one to read
  issue, start, **cancel**, end and the full text.
- For every search the number of rows read matched the FAA's own "N NOTAM(s)
  found" total (149, 131, 123, 156, 179, 136, 128), so no rows were dropped.
  The 7/16 SDA notice was found in the 7/14 search.

## `notams_2026-07_ZLA.csv` (27 notices)
| Launch (LL2 NET, UTC) | Search date | Notices |
|---|---|---|
| Starlink 17-46 (7/2 02:58) | 7/2 | 06/482, 06/498 |
| Transporter 17 (7/7 07:12) | 7/7 | 07/042, 07/053 |
| Starlink 17-48 (7/11 03:01) | 7/11 | 07/101, 07/115 |
| Starlink 15-14 (7/14 01:28) | 7/14 | 07/172-175 |
| SDA T1TL-E (7/16 20:32) | 7/14 | 07/181 |
| Starlink 17-39 (7/21 14:49) | 7/21 | 07/258, 259, 261, 262, 291, 292, 295, 296 |
| Starlink 17-51 (7/25 15:51) | 7/25 | 07/350, 351, 366, 367 |
| Starlink 17-52 (8/1 03:08) | 8/1 | 07/414, 416, 432, 433 |

Columns: `attempt_role` is `primary` or `next-day backup`; `status` is the FAA's
(Cancelled or Expired); `cancel_utc` is blank when the notice was never
cancelled (it expired at its published end). `cancel_minus_ll2_net_min` is the
cancel time minus the LL2 NET, filled for primary notices only.

## What the records show (descriptive; see limits)
- **Primary notices cancelled early:** Starlink 15-14, SDA, 17-39 and 17-51 were
  cancelled 4.7-11.4 minutes after the LL2 NET, about 0.5-3 h before the
  published end. Starlink 17-46 was cancelled 81.7 minutes after NET.
- **Primary notices never cancelled:** Transporter 17 (07/042), Starlink 17-48
  (07/101) and 17-52 (07/414, 07/416) show status Expired, so the archive gives
  no earlier reopening time for them.
- **Next-day backups were cancelled** on the launch day for every launch (e.g.
  07/174, 07/175 at 01:35/01:36 UTC on 7/14), consistent with the primary attempt
  flying. This is an inference to confirm, not a recorded fact.
- **Duplicates:** Starlink 17-39 has pairs with identical text and times (Area A
  07/258 and 07/259; Area B 07/261 and 07/262) under different numbers.
  07/350's text repeats "ZLA AIRSPACE" and its time stamp; kept verbatim.
- Cancel times differ by up to a few minutes between Area A and Area B of the
  same launch.
- **Notice numbers are not unique.** "07/042" and "07/053" are each both a
  Transporter 17 CARF notice and a separate ZLA "UNMANNED ROCKET" notice near
  Edwards. Identify a notice by number plus start date.

## Limits
- `cancel_utc` is when the FAA cancelled the NOTAM. It is **not** a verified
  release, reopening or liftoff time. LL2 `NET` is also not verified liftoff, so
  the minutes column is only a rough lag.
- ZLA only. Transporter 17 has a distant North Pacific component (see Victor's
  notes) that is likely under another facility; not searched.
- "Unmanned rocket" NOTAMs near Edwards (EDW339022, 352102N1174826W) also appear
  in these searches. They are not Vandenberg launches and are not catalogued.
- Polygons have not yet been compared with Victor's `restrictions/july_2026/`
  (not in the repo). Texts were captured with a browser script; spot-check
  against the FAA page before relying on a record.

## Release-time estimate comparison (added 2026-11-21)
- `ll2_launch_timelines_2026-07.csv`: Launch Library 2 NET, landing type and site, and MECO, fairing
  separation and booster-landing offsets for the eight July launches (all Falcon 9, all droneship landings).
- `compare_release_estimates.py` writes `release_estimate_comparison.csv`: for each cancelled primary
  notice, cancel time minus NET and minus booster landing, compared with the sponsor's rough estimate
  (first hazard area about 3-10 min after liftoff, second about 10-20 min).
- Result (preliminary): Area A notices were cancelled 4.7 to 9.4 min after NET and Area B notices 6.7 to
  11.4 min; booster landing was 8.3 to 8.6 min after NET. Both areas' cancel times are near the landing time.
  Starlink 17-46 (82 min) and the three never-cancelled launches are outliers or have no estimate.
- Limits: cancel time is not release time, NET is not verified liftoff, ZLA only, and the timeline values
  were transcribed from the API output.
- `LIVE_LAUNCH_WATCH.md`: checklist for recording real timing during an upcoming launch.

## Live watch results (retrieved 2026-11-26)
- `live_watch_2026-11-21_before.csv`: notices before the USSF-317 launch (all Active).
- `live_watch_2026-11-21_results.csv`: outcome from the FAA archive search (ZLA, 2026-11-21; 137 of 137 rows read).
- USSF-317 (Launch Library NET 04:20:35 UTC, successful): both primary notices (11/245, 11/247) show
  **Expired**, so the archive gives no earlier cancellation. A live search at 04:33 UTC still showed Active.
  The backup notices were cancelled at 10:40-10:41 UTC.
- NROL-136 (NET 2026-11-22 12:23:56 UTC, successful): notice 11/298 was cancelled at 12:49 UTC, 25.1 minutes
  after NET. This is later than the 5-11 minutes seen for the July launches.
- Observer notes from the webcast (stage separation about T+2:35, fairing about T+3:04, landing T+8:41) are
  **not confirmed** as actual versus planned times and are not used in any calculation.
- Launch Library had no landing or timeline data for these two records, so landing mode is not stated here.
- Cancel time is not a verified release time.

## June and August (PARTIAL, retrieved 2026-11-30)
- `notams_2026-06_08_ZLA_partial.csv` (made by `build_june_aug_catalog.py`): 27 notices for 9 launches:
  June 3, 7, 11, 15, 19, 21, 25, 28 and August 4. Rows read matched the FAA total for each of these dates.
- **Not retrieved:** August 8, 12, 16, 19, 22 and 26 (6 launches). The FAA site returned 403 Access Denied
  after repeated automated searches, so retrieval stopped. These are unknown, not "no notices".
- Primary notices cancelled early: June 3 (7.3 min after NET), June 11 (8.0), June 15 (9.4), June 21 (8.9),
  June 28 (46.7), August 4 (39.0). Expired (never cancelled early): June 7, June 19 (NROL-179), June 25.
- Notice text was transcribed and rebuilt from repeated polygon strings; all 27 pass the repo's CARF
  parser and match their time stamps. That does not prove the transcription is error-free: spot-check.
- Other STNR ALT notices without "DCC SX" seen on June 3, 7 and 11 were not examined or catalogued.
- Cancel time is not release time; ZLA only.

## Reconciliation table and search log (prepared 2026-12-03)
- `notice_reconciliation.csv` (made by `build_notice_reconciliation.py`): the 27 July ZLA notices by launch chain, with
  geometry id and area, how many minutes before the printed end each was cancelled, how many minutes before its own
  start each backup was cancelled, whether a backup uses the same geometry as its primary, and duplicate groups.
- **Starlink 15-14 (July 14) chain:** primaries 07/173 (Area A) and 07/172 (Area B) were cancelled 65 and 64 minutes
  before their printed ends; backups 07/174 and 07/175 were cancelled on July 14, about 23 hours before their own
  July 15 starts, and use the same geometry as the primaries.
- **Starlink 17-39 (July 21):** four duplicate pairs with identical area, geometry and window under different notice
  numbers: 07/258 and 07/259, 07/261 and 07/262 (primaries), 07/291 and 07/296, 07/292 and 07/295 (backups). Cancel
  minutes differ by up to a few minutes within a pair (07/258 at 14:58 and 07/259 at 14:59 UTC).
- `faa_search_log.csv`: every FAA search, with date, facility, mode, filters, rows found by the FAA, rows read,
  notices found and outcome, plus the discarded first pass, the blocked August requests, and what was not searched.
  Built from this work's record; counts were cross-checked against the catalog files.
- `checked_against_team_catalog` is "not checked": the team's recovered catalog was never shared.
- Cancel time is not verified release time; ZLA only.

## August 8, 12 and 16 added (retrieved 2026-12-03)
- `notams_2026-06_08_ZLA_partial.csv` now has 41 notices for 12 of the 15 June/August launches (was 27 for 9). The
  FAA block lifted, and Aug 8, 12 and 16 were retrieved slowly, one search at a time (rows read matched the FAA total
  each time: 107, 155, 116).
- Starlink 17-38 (Aug 8): primaries cancelled 16 min (Area A) and 27 min (Area B) after the Launch Library NET.
- Starlink 17-49 (Aug 12): both primary notices (08/114, 08/116) Expired, never cancelled early.
- USSF-366 (Aug 16): primaries 08/196 (Area A) and 08/195 (Area B) cancelled 4.2 and 8.2 min after NET.
- Still not retrieved: Aug 19, 22 and 26 (unknown, not zero). Transporter 17's offshore component not searched.
- The label check at the end of `build_june_aug_catalog.py` prints USSF-366 as "without a primary-window notice" only
  because its notices are labelled "R-1 26-53"; 08/195 and 08/196 are its primaries.

## August 19, 22 and 26 added (retrieved 2026-12-04)
- `notams_2026-06_08_ZLA_partial.csv` now has **55 notices for all 15 June/August launches** (ZLA only). Rows read
  matched the FAA total each time (164, 113, 153). The file name keeps "partial" because only ZLA was searched.
- Starlink 17-50 (Aug 19): primaries 08/303 (A) and 08/304 (B) cancelled 24.9 min after the Launch Library NET.
- Starlink 15-20 (Aug 22): primaries 08/367 (A) and 08/368 (B) cancelled 144.7 and 145.7 min after NET, much later
  than most launches. Starlink 15-22 (Aug 26): primaries 08/436 and 08/437 Expired (never cancelled early).
- Backup notices were cancelled on the launch day in every case where a backup existed.
- Other stationary-reservation notices seen on these dates (DCC GAMERA on Aug 20-21, DCC HUNTER on Aug 27) are not
  Vandenberg Starlink launch notices and were not catalogued.
- Not searched: facilities other than ZLA (Transporter 17's offshore component).

## All-launch timing summary (prepared 2026-12-04)
`all_launch_timing_summary.py` combines the July and June-August catalogs for all 23 launches (ZLA only) and writes
`all_launch_timing_summary.csv` and `all_launch_timing.png`. A notice counts as primary when its printed window contains
the scheduled liftoff (Launch Library NET).
- **Outcomes:** 15 launches had a primary notice cancelled early; 8 had only expired primaries (never cancelled).
- **Cancel timing (the 15):** median 8.9 min after NET (range 4.2 to 144.7); 9 of 15 within 12 min. Starlink 17-47 is
  7.35 min (shown as 7.4 here, 7.3 in an earlier table that used different rounding).
- **Printed length:** the notices were printed to end a median 134 min after NET (range 24 to 263). For the 15
  cancelled launches the cancel time is a median 14.5% of the printed end.
- Sensitivity note, not a finding: if cancel time were taken as release time, the "closed" period would be minutes
  rather than hours for the cancelled launches. Cancel time is not verified release time, and the 8 expired launches
  give no earlier time.
- Limits: NET is scheduled, not verified; Los Angeles region only; Transporter 17's offshore component not searched.

## Transporter 17's offshore components (ZAK, retrieved 2026-12-04)
- `notams_2026-07-07_ZAK_transporter17.csv`: four notices filed under Oakland Oceanic (ZAK), found by searching
  KZAK on 2026-07-07 (37 of 37 rows read; ZOA had 60 rows and no Transporter 17 notices). All four pass the repo's parser
  and their time blocks match.
- **Area B** (07/041): 06:08-08:31 UTC on July 7, contains the 07:12 NET; status Expired (never cancelled).
- **Area C** (07/043): 10:01-11:10 UTC, starting about 169 min after NET; cancelled at 10:54 UTC (222 min after NET,
  16 min before its printed end). Area C is very large (about 309,000 km2, centred near 38.6 N, 167 W).
- Next-day backups 07/052 (B) and 07/054 (C) were cancelled on July 7.
- Together with ZLA Area A (07/042, expired), Transporter 17 has three components. Not yet reconciled with the team's
  recovered catalog (never shared). Offshore components for the other launches were searched later (see the section below).

## Offshore notices for the other launches (KZAK, retrieved 2026-12-04)
- Searched KZAK (Oakland Oceanic) on the 22 launch dates other than Transporter 17 (searches S29-S50 in `faa_search_log.csv`;
  every search read all rows the FAA reported). Found **60 offshore notices** for **16 of the 23 launches**: all 16
  Starlink Group 17 launches in June-August, which carry offshore **Area B** (June) or **Areas B and C**
  (from June 28). No offshore notice was found for NROL-179, Starlink 15-14, SDA T1TL-E, USSF-366, Starlink 15-20 or
  Starlink 15-22 (found by a DCC SX text filter; only the August 26 list was inspected by eye). Transporter 17's are in its
  own file above.
- Files: `notams_2026-06_08_KZAK_offshore.csv` (one row per notice), `offshore_vs_zla_timing.csv` (per launch: offshore
  vs Los Angeles earliest primary cancel time), `kzak_offshore_raw_extract.csv` (the fields read from the FAA site) and
  `build_offshore_catalog.py`. Notice text and geometry were not kept for this sweep: look a notice up by number and date.
- Outcome matches Los Angeles for every launch: 11 cancelled, 5 expired (Starlink 17-43, 17-45, 17-48, 17-49, 17-52).
- **Timing.** Offshore minus Los Angeles earliest cancel time: for most launches within -3 to +11 minutes (median +5).
  The four early-June launches with an Area B notice only (Starlink 17-47, 17-44, 17-54, 17-28) differ by about +36 to +46
  minutes: the offshore Area B stayed active after the Los Angeles notice was cancelled (at 44-55 min vs 7-9 min after NET).
  A cancel time is when the FAA cancelled the notice, not a verified release time, and NET is a scheduled liftoff.
- Limits: only KZAK was searched (no ZOA or other facilities except for Transporter 17), 06/500 was not opened for status
  (its row has no cancel time), and none of this is reconciled with the team's recovered catalog (never shared).

## Cross-check against the team's recovered catalog (2026-12-04)
Victor's recovered catalog is on Google Drive (`filtered_sherlock_routes/restrictions/july_2026/restriction_time_blocks.csv`,
42 time blocks, July launches only, sourced from the space-notices.com archive) and `new_months_published_notices/coverage.csv`
(Starlink 17-49, 17-50 and 15-20, August). Compared by notice number, start time and end time:
- Of the 54 notice numbers in the July catalog, **42 are in these FAA files with identical start and end times (0 mismatches)**.
  The other 12 are notices active only on the day before a launch (07/203, 07/225-230, 07/396, 07/397, 07/401, 07/405), which these
  per-launch-date searches do not return, plus **07/353**, a primary Area C notice for Starlink 17-51 that this offshore sweep missed.
- **8 notices in these files are not in his July catalog**: the next-day backups for Starlink 17-51 (07/365-368) and 17-52 (07/432-435).
- His August file covers 17-49 and 17-50 and agrees with these files for every offshore notice except **08/122** (17-49, Area B backup),
  also missed here. The same file shows Starlink 15-20's offshore notices were issued by other FIRs (NTTT, MMFR), not KZAK.
- Cause of the two misses: the offshore sweep found notices by reading "DCC SX" on the same list line as the notice number; a few notices
  print it on the next line. 07/353 was then read from the FAA site (Area C, cancelled 2026-07-25 16:38 UTC; its Area B partner 07/352 was
  cancelled earlier, so Starlink 17-51's earliest offshore cancel time is unchanged). 08/122's times come from the recovered catalog
  and its status was not opened. Counts above are 60 notices for 16 launches.
- **Not re-verified:** whether more notices (for example Area C for the early-June launches, or the dates with no offshore notice) were
  missed the same way. A re-run of those dates was attempted and abandoned because the page loaded only part of the list.

## Restriction exposure per launch: printed window vs cancel time (prepared 2026-12-04)
- Files: `build_exposure_table.py`, `exposure_by_notice.csv`, `exposure_by_launch.csv`, `exposure_by_launch.png`.
- **Definition.** Exposure of a notice = polygon area (km2) x hours in force. Per launch, for the same-day notices (window contains the
  scheduled liftoff, or starts within 6 hours after it, which covers Transporter 17's Area C): *printed* = printed start to printed end;
  *cancelled* = printed start to the FAA cancel time (printed end if never cancelled; zero if cancelled before it started).
- **Defaults.** Next-day backup notices excluded; duplicate notices with identical geometry and window counted once (the later cancel
  time kept); overlapping polygons not de-overlapped; all notices are SFC-UNL so there is no vertical weighting. Los Angeles areas are
  parsed with the repo's `parse_carf`; offshore Starlink areas come from three recurring polygon shapes (B before 2026-06-28: 8,910 km2;
  B from then: 5,615 km2; C: 8,369 km2) because the notice text was not kept for that sweep. Transporter 17's offshore areas are parsed.
- **Results (23 launches).** Across all launches the cancel-time exposure is 73% of the printed exposure (1.36 M of 1.87 M km2 x h).
  Per launch the cancelled share has median 0.71 over all 23 launches and 0.53 over the 16 launches with a notice cancelled early
  (range 0.21 to 0.93; the 7 launches with no early cancellation are 1.00). The offshore notices make up 69% of the printed exposure.
  Because each notice starts about 1.7 h before liftoff, the cancelled share is much higher than the cancel-after-liftoff share in
  `all_launch_timing_summary.csv` (median 15% of the printed end, measured from liftoff).
- **What it is not.** A size-and-duration measure of the restriction, not a count of flights, extra distance or traffic. A cancel time is
  not a verified release time. Foreign-FIR notices (Starlink 15-20) and any KZAK notice missed by the offshore sweep are absent.
