# Live launch watch: record actual timing for one Vandenberg launch

Purpose: get one launch with real liftoff, booster-landing, and FAA notice cancel times, to test the
estimates in `release_estimate_comparison.csv`. Launch times can move (weather, holds), so check the
schedule first. Do not rely on the LLM-generated times in the sponsor email; record what you observe.

## Target launches (Launch Library 2 schedule, checked 2026-11-21 00:17 UTC)
| Launch | Scheduled liftoff (UTC) | Notes |
|---|---|---|
| USSF-317 | 2026-11-21 04:20:35 | Window 02:32 to 06:32 UTC; status Go |
| NROL-136 | 2026-11-22 12:16 | Window 12:16 to 12:46 UTC; status Go |

## Before liftoff (about 30-60 minutes)
1. Open the FAA NOTAM Search (the normal search, not Archive), location **ZLA**.
2. Find the launch notices (`DCC SX ... STNR ALT RESERVATION`, mission name in the text). For each, open
   the details page and record: notice number, area (A/B/none), start and end (UTC), status.
3. Open the SpaceX webcast and the schedule page; note the stated target time.

## During the launch (use a clock showing UTC)
| Event | Time (UTC, to the second if possible) |
|---|---|
| Liftoff | |
| Main engine cutoff (MECO) | |
| Fairing separation (if shown) | |
| Booster landing (touchdown) | |
| Landing site (droneship or Vandenberg landing zone) | |
| Any hold, scrub, or delay (and new time) | |

## After the launch (repeat every 10-15 minutes for the first hour, then once later)
1. Re-search ZLA and open each launch notice. Record status and **Cancel Date UTC** when it appears.
2. Note that the FAA page warns recently entered NOTAMs may be delayed, so cancel times may appear late.
3. Record the time you checked, so a late-appearing cancel time is not mistaken for a late release.

## What to save
- The table above and the notice details, in a CSV or note, with who recorded it and when.
- Screenshots only if useful; do not paste credentials or personal data.

## How to use it
- Add the launch as a new row to `ll2_launch_timelines_2026-07.csv`-style data (a new file for November),
  then compare cancel time minus actual liftoff with the estimates.
- Cancel time is not a verified release time; say so when reporting.
