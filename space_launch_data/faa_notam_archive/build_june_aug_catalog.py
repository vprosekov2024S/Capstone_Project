#!/usr/bin/env python3
"""Write the partial June/August FAA ZLA catalog and check it with the repo's CARF parser.

Values were transcribed from FAA NOTAM Search archive results (retrieved 2026-11-30). Notice text is
rebuilt from the repeated polygon strings; each row is checked against its own time stamp and parsed.
Only 9 of 15 June/August launch dates were retrieved before the FAA site returned 403 Access Denied.
"""
import csv
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from restriction_catalog import parse_carf  # noqa: E402

P = {
    "jun": "320300N1210800W TO 320200N1211300W TO 335800N1205000W TO 343900N1203800W TO 343800N1203400W TO 343400N1203300W TO 331500N1205100W",
    "nrolA": "343900N1203200W TO 343900N1203900W TO 343100N1204000W TO 342700N1203400W TO 324600N1192800W TO 324900N1192300W TO 343000N1202400W",
    "nrolB": "314300N1185200W TO 322800N1191700W TO 323300N1191300W TO 314700N1184400W",
    "jul": "344000N1203300W TO 343800N1204000W TO 341200N1204900W TO 320100N1211500W TO 320400N1210300W TO 343600N1202900W",
    "augA": "344000N1203300W TO 343800N1204000W TO 341200N1204900W TO 320100N1211500W TO 320300N1210700W TO 332000N1204600W TO 343600N1202900W",
    "B": "311500N1211200W TO 310900N1212700W TO 294800N1214500W TO 291300N1220100W TO 291300N1213700W",
}
CAUTION = "CAUTION SPACE LAUNCH / HAZARDOUS OPS AND POSSIBILITY OF FALLING SPACE DEBRIS "
NET = {"G17-47": "2026-06-03 15:40:39", "G17-43": "2026-06-07 04:24:45", "G17-44": "2026-06-11 15:05:59",
       "G17-54": "2026-06-15 15:34:35", "NROL-179": "2026-06-19 08:50:45", "G17-28": "2026-06-21 16:39:06",
       "G17-45": "2026-06-25 03:30:38", "G17-40": "2026-06-28 16:09:18", "17-53": "2026-08-04 17:05:03"}

# num, mission, label, area("A","B",""), order("before"/"after"), poly, status, issue, start, cancel, end, extra, search_date
R = [
 ("06/051","G17-47","STRLNK G17-47 26-31","A","before","jun","Cancelled","0603 1310","0605 1400","0603 1550","0605 1824","","06-03"),
 ("06/012","G17-47","STRLNK G17-47 26-31","A","before","jun","Cancelled","0602 1030","0604 1400","0603 1549","0604 1824","","06-03"),
 ("06/010","G17-47","STRLNK G17-47 26-31","A","before","jun","Cancelled","0601 1641","0603 1400","0603 1548","0603 1824","","06-03"),
 ("06/152","G17-44","STARLINK G17-44 26-33","","before","jun","Cancelled","0607 1146","0610 1400","0609 1519","0610 1824","","06-07"),
 ("06/109","G17-43","STARLINK G17-43 26-32","A","before","jun","Cancelled","0606 0952","0608 0200","0607 1005","0608 0624","","06-07"),
 ("06/076","G17-43","STARLINK G17-43 26-32","A","before","jun","Expired","0604 1051","0607 0200","","0607 0624","","06-07"),
 ("06/178","G17-44","STARLINK G17-44 26-33","A","before","jun","Cancelled","0609 1043","0611 1400","0611 1514","0611 1824","","06-11"),
 ("06/212","G17-44","STARLINK G17-44 26-33","A","before","jun","Cancelled","0610 1007","0612 1400","0611 1514","0612 1824","","06-11"),
 ("06/245","G17-54","STARLINK G17-54 26-34","A","before","jun","Cancelled","0613 0945","0615 1400","0615 1544","0615 1824","","06-15"),
 ("06/252","G17-54","STARLINK G17-54 26-34","A","before","jun","Cancelled","0614 1021","0616 1400","0615 1542","0616 1824","","06-15"),
 ("06/311","NROL-179","STRLNK NROL-179 26-35","A","before","nrolA","Cancelled","0617 1855","0620 0826","0619 1022","0620 0925","","06-19"),
 ("06/312","NROL-179","STRLNK NROL-179 26-35","B","before","nrolB","Cancelled","0617 1856","0620 0826","0619 1022","0620 0925","","06-19"),
 ("06/295","NROL-179","STRLNK NROL-179 26-35","A","before","nrolA","Expired","0616 1651","0619 0840","","0619 0939","","06-19"),
 ("06/297","NROL-179","STRLNK NROL-179 26-35","B","before","nrolB","Expired","0616 1655","0619 0840","","0619 0939","","06-19"),
 ("06/326","G17-28","STARLINK G17-28","A","before","jun","Cancelled","0619 1037","0621 1400","0621 1648","0621 1824",CAUTION,"06-19"),
 ("06/337","G17-28","STARLINK G17-28","A","before","jun","Cancelled","0620 1018","0622 1400","0622 1040","0622 1824","","06-21"),
 ("06/394","G17-45","STARLINK G17-45 26-37","A","before","jun","Cancelled","0623 2108","0626 0248","0625 0959","0626 0512","","06-25"),
 ("06/380","G17-45","STARLINK G17-45 26-37","","before","jun","Expired","0623 1956","0625 0248","","0625 0512","","06-25"),
 ("06/441","G17-40","STARLINK G17-40 26-38","A","before","jul","Cancelled","0627 1314","0628 1400","0628 1656","0628 1823","","06-28"),
 ("06/446","G17-40","STARLINK G17-40 26-38","A","before","jul","Cancelled","0627 1318","0629 1400","0628 1639","0629 1823","","06-28"),
 ("06/455","G17-40","STARLINK G17-40 26-38","A","before","jul","Cancelled","0628 0200","0630 1400","0628 1635","0630 1823","","06-28"),
 ("08/004","17-53","STRLNK 17-53 26-47","A","after","augA","Cancelled","0802 1030","0804 1400","0804 1744","0804 1823","","08-04"),
 ("08/005","17-53","STRLNK 17-53 26-47","B","after","B","Cancelled","0802 1033","0804 1400","0804 1744","0804 1825","","08-04"),
 ("08/018","17-53","STRLNK 17-53 26-47","B","after","B","Cancelled","0803 1028","0805 1400","0804 1715","0805 1825","","08-04"),
 ("08/016","17-53","STRLNK 17-53 26-47","A","after","augA","Cancelled","0803 1025","0805 1400","0804 1714","0805 1823","","08-04"),
 ("08/040","17-53","STRLNK 17-53 26-47","A","after","augA","Cancelled","0804 1020","0806 1400","0804 1714","0806 1823","","08-04"),
 ("08/038","17-53","STRLNK 17-53 26-47","B","after","B","Cancelled","0804 1017","0806 1400","0804 1713","0806 1825","","08-04"),
]


def utc(s):
    return datetime.strptime("2026" + s, "%Y%m%d %H%M").strftime("%Y-%m-%d %H:%M") if s else ""


def text(num, label, area, order, poly, start, end, extra):
    a = "AREA " + area if area else ""
    head = ("%s STNR ALT RESERVATION" % a if order == "before" else "STNR ALT RESERVATION %s" % a).strip()
    stamp = lambda s: "26" + s.replace(" ", "")
    return "!CARF %s ZLA AIRSPACE DCC SX %s %s WI AN AREA DEFINED AS %s TO POINT OF ORIGIN SFC-UNL %s%s-%s" % (
        num, label, head, P[poly], extra, stamp(start), stamp(end))


def main():
    cols = ["notam_number", "facility", "mission", "ll2_net_utc", "area", "attempt", "status", "issue_utc",
            "start_utc", "cancel_utc", "end_utc", "cancel_minus_ll2_net_min", "archive_search_date_utc",
            "notice_text"]
    rows, failures = [], []
    for num, m, label, area, order, poly, status, issue, start, cancel, end, extra, sd in R:
        net = datetime.strptime(NET[m], "%Y-%m-%d %H:%M:%S")
        s = datetime.strptime("2026" + start, "%Y%m%d %H%M")
        e = datetime.strptime("2026" + end, "%Y%m%d %H%M")
        primary = s <= net <= e
        delta = ""
        if primary and cancel:
            delta = round((datetime.strptime("2026" + cancel, "%Y%m%d %H%M") - net).total_seconds() / 60, 1)
        t = text(num, label, area, order, poly, start, end, extra)
        try:
            p = parse_carf(t)
            blk = p["published_time_blocks"][-1]
            assert blk["start_utc"][:16].replace("T", " ") == utc(start)
            assert blk["end_utc"][:16].replace("T", " ") == utc(end)
        except Exception as exc:  # report, never repair
            failures.append((num, str(exc)))
        rows.append([num, "ZLA", label, NET[m], area or "unlabelled",
                     "primary (window contains NET)" if primary else "other attempt window", status,
                     utc(issue), utc(start), utc(cancel), utc(end), delta, "2026-" + sd, t])
    out = HERE / "notams_2026-06_08_ZLA_partial.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(cols)
        w.writerows(rows)
    print("rows", len(rows), "parser/time failures", len(failures), failures)
    for r in rows:
        if r[5].startswith("primary"):
            print(r[0], r[2], r[4], r[6], r[11])
    missing = [n for n in NET if not any(x[2].split()[1].endswith(n.replace("G", "")) or n in x[2]
                                          for x in rows if x[5].startswith("primary"))]
    print("missions without a primary-window notice:", missing)


if __name__ == "__main__":
    main()
