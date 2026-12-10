#!/usr/bin/env python3
"""Notice reconciliation table for the July ZLA launch notices.

Reads notams_2026-07_ZLA.csv and faa_notam_polygons.csv (this folder) and writes
notice_reconciliation.csv: one row per notice with its chain, duplicate group, timing relative to the
published end/start, and whether its geometry matches the primary notice for the same area.

Facts only. "checked_against_team_catalog" is always "not checked": the team's recovered catalog
(restrictions/july_2026) is not in the repo. Cancel time is not verified release time.
"""
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent


def main():
    """Join July ZLA notices with polygon IDs, label duplicate groups, and write notice_reconciliation.csv."""
    n = pd.read_csv(HERE / "notams_2026-07_ZLA.csv", dtype=str, keep_default_na=False)
    g = pd.read_csv(HERE / "faa_notam_polygons.csv", dtype=str, keep_default_na=False)[["notam_number", "geometry_id", "area_km2"]]
    d = n.merge(g, on="notam_number", how="left")
    for c in ("issue_utc", "start_utc", "cancel_utc", "end_utc"):
        d[c + "_t"] = pd.to_datetime(d[c].replace("", pd.NaT))
    d["is_backup"] = d.attempt_role.str.contains("backup")
    d["cancel_minutes_before_published_end"] = ((d.end_utc_t - d.cancel_utc_t).dt.total_seconds() / 60).round(0)
    # Only backup notices can be cancelled before their own printed start window begins.
    d["cancel_minutes_before_own_start"] = ((d.start_utc_t - d.cancel_utc_t).dt.total_seconds() / 60).round(0)
    d.loc[~d.is_backup, "cancel_minutes_before_own_start"] = pd.NA

    # Duplicate groups: same launch, area, geometry and printed window under different notice numbers.
    key = ["mission", "area", "geometry_id", "start_utc", "end_utc", "attempt_role"]
    sizes = d.groupby(key).notam_number.transform("count")
    d["duplicate_group"] = ""
    gid = 0
    for _, grp in d[sizes > 1].groupby(key):
        gid += 1
        d.loc[grp.index, "duplicate_group"] = "D%02d" % gid
    d["duplicate_of_notice"] = ""
    for gname, grp in d[d.duplicate_group != ""].groupby("duplicate_group"):
        nums = sorted(grp.notam_number)
        for i in grp.index:
            d.loc[i, "duplicate_of_notice"] = ", ".join(x for x in nums if x != d.loc[i, "notam_number"])

    # Does a backup notice use the same geometry as the primary notice for the same launch and area?
    prim = d[~d.is_backup].groupby(["mission", "area"]).geometry_id.agg(lambda s: set(s))
    def same_geom(r):
        """Return 'yes'/'no' if a backup notice shares a geometry_id with the area's primary notice, else ''."""
        if not r.is_backup:
            return ""
        return "yes" if r.geometry_id in prim.get((r.mission, r.area), set()) else "no"
    d["backup_geometry_matches_primary"] = d.apply(same_geom, axis=1)

    # Mark team-catalog verification explicitly unchecked since restrictions/july_2026 is external to the repo.
    out = d.assign(chain=d.mission, checked_against_team_catalog="not checked")[[
        "chain", "notam_number", "area", "attempt_role", "status", "geometry_id", "area_km2", "issue_utc", "start_utc",
        "cancel_utc", "end_utc", "cancel_minutes_before_published_end", "cancel_minutes_before_own_start",
        "duplicate_group", "duplicate_of_notice", "backup_geometry_matches_primary", "checked_against_team_catalog"]]
    out = out.sort_values(["chain", "attempt_role", "area", "notam_number"]).reset_index(drop=True)
    out.to_csv(HERE / "notice_reconciliation.csv", index=False)

    print("rows", len(out), "| duplicate groups", out.duplicate_group.replace("", pd.NA).nunique())
    focus = out[out.chain.str.contains("15-14|17-39")]
    print(focus.drop(columns=["chain", "issue_utc", "geometry_id", "checked_against_team_catalog"]).to_string(index=False))


if __name__ == "__main__":
    main()
