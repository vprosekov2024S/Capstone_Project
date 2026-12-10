#!/usr/bin/env python3
"""Draft memo_inputs/windows.csv rows (launch windows only) from the FAA archive notices.

One row per launch (event_id = launch name + NET date). The window is the envelope of that launch's same-day notices
(see build_exposure_table.load): earliest printed start to latest printed end, Los Angeles and offshore together.
time_basis = "published_notam"; every review flag is false and review_source is empty, because only a reviewer can
attest them, so the repo's model will not treat these as reviewed launch windows. No control windows or comparisons.
timing_source lists the FAA notice numbers. Writes window_inputs/windows_published_DRAFT.csv (gitignored folder);
copy rows into memo_inputs/windows.csv only after review. Validated with launch_periods' own column list and the same
checks validate_inputs applies to windows (non-empty fields, unique ids, explicit timezone, positive duration).
"""
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from build_exposure_table import load  # noqa: E402
from launch_periods import WINDOW_COLUMNS, WINDOW_REVIEWS  # noqa: E402
from memo_common import utc  # noqa: E402


def iso(ts):
    """Format a timestamp value as explicit UTC ISO-8601 ('YYYY-MM-DDTHH:MM:SSZ')."""
    return pd.Timestamp(ts).strftime("%Y-%m-%dT%H:%M:%SZ")


def build():
    """Assemble one unreviewed launch-envelope row per launch across ZLA and offshore same-day notices."""
    d = load()
    rows = []
    for (launch, net), g in d.groupby(["launch", "ll2_net_utc"]):
        r = dict.fromkeys(WINDOW_COLUMNS, "")
        # Envelope spans earliest printed start to latest printed end across all notice areas for the launch.
        r.update(window_id=f"faa-{net:%Y%m%d}-{launch.replace(' ', '_')}", event_id=f"{launch} {net:%Y-%m-%d}",
                 kind="launch", start_utc=iso(g.start_utc.min()), end_utc=iso(g.end_utc.max()),
                 time_basis="published_notam",
                 timing_source="FAA NOTAM Search archive notices " + "; ".join(sorted(g.notam_number)),
                 projection_reviewed="false")
        # Leave every review flag explicitly false until a human reviewer attests the row.
        for c in WINDOW_REVIEWS:
            r[c] = "false"
        rows.append(r)
    return pd.DataFrame(rows, columns=WINDOW_COLUMNS).sort_values("start_utc").reset_index(drop=True)


def check(w):
    """The checks launch_periods.validate_inputs applies to the windows table."""
    for col in ["window_id", "kind", "start_utc", "end_utc", "timing_source", "time_basis"]:
        assert not w[col].astype(str).str.strip().eq("").any(), col
    assert not w.window_id.duplicated().any() and w.kind.isin(["launch", "control"]).all()
    s, e = w.start_utc.map(utc), w.end_utc.map(utc)
    assert (e > s).all()
    assert not pd.DataFrame({"k": w.kind, "s": s, "e": e}).duplicated().any()
    assert not w.event_id.duplicated().any() and not w.event_id.eq("").any()


def main():
    """Build and validate draft launch windows, then write windows_published_DRAFT.csv."""
    w = build()
    check(w)
    out = HERE / "window_inputs"
    out.mkdir(exist_ok=True)
    w.to_csv(out / "windows_published_DRAFT.csv", index=False)
    print(len(w), "launch windows;", "all review flags false; time_basis", set(w.time_basis))
    print(w[["event_id", "start_utc", "end_utc"]].to_string(index=False))


if __name__ == "__main__":
    main()
