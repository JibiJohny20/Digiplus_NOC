"""R4, R5, R6: down runs per cell, merged per site, then matched to maintenance windows."""
import csv
import json
from datetime import datetime, timedelta, timezone
from itertools import groupby

from noc import config


def cell_runs(slots):
    """slots: (ts, avail) of one cell in time order. Yields (start, end), end exclusive."""
    start = last = None
    for ts, avail in slots:
        down = avail == 0                                   # R4: empty or missing is not down
        if start is not None and (not down or ts != last + config.INTERVAL_SEC):
            if (last - start) // config.INTERVAL_SEC + 1 >= config.MIN_DOWN_SLOTS:
                yield start, last + config.INTERVAL_SEC
            start = None
        if down:
            start = ts if start is None else start
            last = ts
    if start is not None and (last - start) // config.INTERVAL_SEC + 1 >= config.MIN_DOWN_SLOTS:
        yield start, last + config.INTERVAL_SEC


def merge(runs):
    """runs: (start, end, cell) of one site. Overlapping runs become one; touching runs do not."""
    merged = []
    for start, end, cell in sorted(runs):
        if merged and start < merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
            merged[-1][2].add(cell)
        else:
            merged.append([start, end, {cell}])
    return merged


def window_time(text):
    text = text.strip()
    try:
        d = datetime.fromisoformat(text)
    except ValueError:
        d = datetime.strptime(text, "%d-%m-%Y %H:%M")
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone(timedelta(hours=config.MAINTENANCE_TZ_HOURS)))
    return int(d.timestamp())


def load_windows(path):
    windows = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            windows.setdefault(r["site_id"], []).append(
                (window_time(r["start_ist"]), window_time(r["end_ist"])))
    return windows


def is_planned(start, end, windows, shift=0):
    return any(a + shift <= start and end <= b + shift for a, b in windows)    # R6


def build(con, maintenance_path):
    rows = con.execute("SELECT site_id, cell_id, ts, avail_sec FROM traffic ORDER BY site_id, cell_id, ts")
    found = []
    for site, site_rows in groupby(rows, key=lambda r: r[0]):
        runs = []
        for cell, cell_rows in groupby(site_rows, key=lambda r: r[1]):
            slots = ((config.parse_ts(r[2]), r[3]) for r in cell_rows)
            runs += [(a, b, cell) for a, b in cell_runs(slots)]
        found += [(site, a, b, cells) for a, b, cells in merge(runs)]

    windows = load_windows(maintenance_path)
    planned = [is_planned(a, b, windows.get(site, [])) for site, a, b, _ in found]
    con.executemany(
        "INSERT INTO incidents(site_id, start_ts, end_ts, cells, planned) VALUES (?,?,?,?,?)",
        [(site, config.iso(a), config.iso(b), json.dumps(sorted(cells)), int(p))
         for (site, a, b, cells), p in zip(found, planned)])

    # Time zone check: how many would be planned if KPI ts were really IST wall clock?
    if_ist = sum(is_planned(a, b, windows.get(site, []), shift=19800) for site, a, b, _ in found)
    return {
        "unplanned": planned.count(False),
        "planned": planned.count(True),
        "planned_if_kpi_ist": if_ist,
    }
