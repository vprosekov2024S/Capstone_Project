# Launch-day weather screen, LAX and HNL (June-August 2026)

Contributed by Adrika Zafor. Descriptive only: it says nothing about whether any launch affected any flight.

## What was done
- Collected airport weather with the repo's `collect.py --sources weather --airports LAX HNL` for
  2026-06-01 to 2026-08-31 (Iowa Environmental Mesonet ASOS, public; HNL maps to PHNL). 4,409 observations;
  92 days at each station with no empty station-days.
- `weather_launch_day_check.py PATH_TO_COLLECT_RUN` builds daily values per airport (maximum wind, maximum gust,
  minimum visibility, any ceiling below 1,000 ft, any thunderstorm code) and compares each of the 23
  Vandenberg launch days (Pacific date of the Launch Library NET) with same-weekday days 1-3 weeks before and
  after (launch days excluded). Raw observations are not committed; `weather_daily_LAX_HNL_2026-06_08.csv` is.
- Screen limits are adapted from `COMPARISON_REVIEW.md`: 10 kt wind difference, 3 mi visibility difference,
  ceiling-presence mismatch (launch day versus whether most comparison days had one), plus any thunderstorm.
  They are exploratory screening limits, not operational criteria, and here are applied to **daily** values,
  not to flight endpoints as in the team's screen.

## Results
| Airport | Launch days | Wind flag | Visibility flag | Ceiling flag | Thunderstorm | Any flag |
|---|---|---|---|---|---|---|
| LAX | 23 | 0 | 2 | 8 | 0 | 8 |
| HNL | 23 | 0 | 0 | 0 | 0 | 0 |

- No thunderstorm codes at either airport on any of the 92 days.
- LAX had a ceiling below 1,000 ft on 8 of 23 launch days (35%) versus 31 of 92 days overall (34%); mean daily
  maximum wind was 13.8 kt on launch days and on all days. Launch days were not unusual in this weather.
- HNL had no low ceilings; daily minimum visibility was at least 5 mi on all but one day.
- `launch_day_weather_screen.csv` lists every launch/airport row; `launch_day_weather.png` shows the daily series
  with launch days marked.

## Limits
- Airport weather at two endpoints, not en-route weather; day-level, not at flight times.
- Comparison days are simple same-weekday days, not the team's matched controls.
- Launch times are scheduled (NET), not verified liftoff.
- Only LAX and HNL; other airports and the flight cohorts for June and August are not covered.
