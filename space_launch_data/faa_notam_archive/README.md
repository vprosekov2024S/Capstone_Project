# FAA NOTAM archive catalog (ZLA)

Original FAA NOTAM records, to check the archived CARF copies used by
`restriction_catalog.py`. Contributed by Adrika Zafor.

## Source and method
- FAA NOTAM Search, https://notams.aim.faa.gov/notamSearch/nsapp.html#/
  (Archive Search, location ZLA, one UTC date). Retrieved 2026-11-19 ~18:48 UTC.
- The archive lists NOTAMs active on the selected date. The date `2026-07-14`
  returned 156 NOTAMs; only launch-related ones are catalogued.
- Per-notice fields (issue, start, **cancel**, end, text) come from each
  notice's details page.

## `notams_2026-07-14_ZLA.csv`
Five launch-related notices from the 7/14 search: Starlink G15-14 26-42
(Areas A/B, primary 7/14 and next-day backup 7/15) and SDA-T1TL-E 26-43.
All are status Cancelled.

## What this does and does not show
- `cancel_utc` is the time the FAA cancelled the NOTAM. It is **not** a verified
  actual release or reopening time, and is not liftoff.
- The primary Starlink notices (07/172, 07/173) were cancelled 01:35 / 01:33 UTC,
  about 1 h earlier than their published ends (02:39 / 02:38).
- The next-day backup notices (07/174, 07/175) were cancelled at 01:35 / 01:36 UTC
  on 7/14, before their 7/15 start, consistent with the primary attempt flying.
  This is an inference to confirm, not a recorded fact.
- Not catalogued: three "UNMANNED ROCKET" NOTAMs (07/040, 07/042, 07/053) near
  Edwards (EDW339022; 352102N1174826W). They are not Vandenberg launches by
  location; the list view shows them cancelled but they were not opened.
- Other July dates are not yet retrieved. Polygons have not yet been compared
  with `restrictions/july_2026/`, which is not in the repo.
