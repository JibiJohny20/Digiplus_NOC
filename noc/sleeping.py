"""Sleeping cells: available, but carrying almost no traffic when they normally do.

Times are UTC epoch seconds inside this file, as in config.parse_ts.
"""
import csv
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean, median, quantiles

from noc.config import (
    MAX_MISSING_SLOTS,
    BASELINE_FLOOR_BYTES, BASELINE_WINDOW_SLOTS, BYTES_PER_GB, CELLS_FILE,
    DECOMMISSIONED_COLUMN, INTERVAL_SEC, MAINT_END, MAINT_SITE, MAINT_START,
    MAINTENANCE_FILE, MAINTENANCE_TZ_HOURS, MIN_BASELINE_SLOTS, MIN_RUN_SLOTS,
    NEAR_FLOOR_BYTES, NEAR_MIN_SLOTS, NEAR_RATIO, SENSITIVITY_RATIOS,
    SENSITIVITY_SLOTS, SITE_COLUMN, SLEEP_RATIO, find_column, iso, parse_ts,
)

DAY_SEC = 86400


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def ist_to_epoch(text):
    zone = timezone(timedelta(hours=MAINTENANCE_TZ_HOURS))
    return int(datetime.fromisoformat(text.strip()).replace(tzinfo=zone).timestamp())


def load_windows(path):
    """maintenance.csv -> {site_id: [(start, end), ...]}, end exclusive."""
    windows = {}
    for r in read_csv(path):
        span = (ist_to_epoch(r[MAINT_START]), ist_to_epoch(r[MAINT_END]))
        windows.setdefault(r[MAINT_SITE], []).append(span)
    return windows


def load_active_cells(path):
    """cells.csv -> {cell_id: site_id}, without decommissioned cells."""
    records = read_csv(path)
    header = list(records[0])
    cell_column = header[find_column(header, "cell")]
    return {r[cell_column]: r[SITE_COLUMN] for r in records
            if not r[DECOMMISSIONED_COLUMN].strip()}


def load(conn, data_dir):
    """Return {active cell: site} and {cell: {ts: (vol, prb, avail)}}."""
    sites = load_active_cells(Path(data_dir) / CELLS_FILE)
    rows = {cell: {} for cell in sites}
    for cell, ts, vol, prb, avail in conn.execute(
            "SELECT cell_id, ts, vol_bytes, prb, avail_sec FROM traffic"):
        if cell in rows:
            rows[cell][parse_ts(ts)] = (vol, None if prb == "" else prb, avail)
    return sites, rows


def is_up(row):
    return row is not None and row[2] is not None and row[2] > 0


def baseline(series, ts):
    """Median volume on day 1 at the same time, +/- 30 min. None if too little data."""
    centre = ts - DAY_SEC
    vols = []
    for step in range(-BASELINE_WINDOW_SLOTS, BASELINE_WINDOW_SLOTS + 1):
        t = centre + step * INTERVAL_SEC
        row = series.get(t)
        # Stay inside day 1, and ignore down slots (their zeros would drag the median down).
        if t // DAY_SEC == centre // DAY_SEC and is_up(row):
            vols.append(row[0])
    return median(vols) if len(vols) >= MIN_BASELINE_SLOTS else None


def day2_slots(sites, rows, windows):
    """{cell: [(ts, observed, baseline)]} for the day-2 slots we are allowed to judge."""
    day1 = min((ts for series in rows.values() for ts in series), default=0) // DAY_SEC
    slots = {}
    for cell, series in rows.items():
        slots[cell] = []
        for ts in sorted(series):
            planned = any(ts < end and ts + INTERVAL_SEC > start
                          for start, end in windows.get(sites[cell], []))
            if ts // DAY_SEC != day1 + 1:
                continue
            # expected=None means "do not judge": it still ends a run.
            expected = None if planned or not is_up(series[ts]) else baseline(series, ts)
            slots[cell].append((ts, series[ts][0], expected))
    return slots


def find_runs(slots, ratio=SLEEP_RATIO, min_slots=MIN_RUN_SLOTS, floor=BASELINE_FLOOR_BYTES):
    """List of (cell, run). Down or maintenance ends a run; a short missing gap does not."""
    found = []
    for cell, points in slots.items():
        run = []
        for ts, observed, expected in points:
            suspicious = expected is not None and expected > floor and observed < ratio * expected
            if run and (not suspicious or ts - run[-1][0] > (MAX_MISSING_SLOTS + 1) * INTERVAL_SEC):
                if len(run) >= min_slots:
                    found.append((cell, run))
                run = []
            if suspicious:
                run.append((ts, observed, expected))
        if len(run) >= min_slots:
            found.append((cell, run))
    return found


def average(values):
    values = [v for v in values if v is not None]   # empty PRB is excluded (R7)
    return f"{mean(values):.0f}" if values else "n/a"


def clock(ts):
    return iso(ts)[11:16]


def describe(cell, run, sites, rows):
    """One row for the suspects table, with the evidence in the reason sentence."""
    times = [ts for ts, _, _ in run]
    start, end = times[0], times[-1] + INTERVAL_SEC
    observed = sum(o for _, o, _ in run)
    expected = sum(e for _, _, e in run)

    prb_then = average(rows[cell][t - DAY_SEC][1] for t in times if t - DAY_SEC in rows[cell])
    prb_now = average(rows[cell][t][1] for t in times)

    # Siblings: other cells on the site, compared only on slots present on both days.
    siblings = [c for c, site in sites.items() if site == sites[cell] and c != cell]
    pairs = [(rows[c][t][0], rows[c][t - DAY_SEC][0])
             for c in siblings for t in times
             if t in rows[c] and t - DAY_SEC in rows[c]]
    now, then = sum(p[0] for p in pairs), sum(p[1] for p in pairs)
    if then:
        sibling_text = (f"{len(siblings)} sibling cell(s) carried {now / BYTES_PER_GB:.2f} GB "
                        f"({now / then:.0%} of their day-1 {then / BYTES_PER_GB:.2f} GB)")
    else:
        sibling_text = "no sibling traffic is available to compare"

    reason = (f"Available but carried {observed / BYTES_PER_GB:.2f} GB against {expected / BYTES_PER_GB:.2f} GB "
              f"expected from {clock(start)} to {clock(end)} UTC, with average PRB {prb_then} on day 1 "
              f"and {prb_now} now, while {sibling_text} in the same hours.")
    return (cell, iso(start), iso(end), round(expected), observed,
            round(1 - observed / expected, 3), reason)


def run(conn, data_dir):
    """Fill the suspects table. Returns the number of suspects."""
    sites, rows = load(conn, data_dir)
    windows = load_windows(Path(data_dir) / MAINTENANCE_FILE)
    found = find_runs(day2_slots(sites, rows, windows))
    with conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS suspects(cell_id, start_ts, end_ts,
                        expected_bytes, observed_bytes, score, reason)""")
        conn.execute("DELETE FROM suspects")
        conn.executemany(
            """INSERT INTO suspects(cell_id, start_ts, end_ts, expected_bytes,
                                    observed_bytes, score, reason)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [describe(cell, r, sites, rows) for cell, r in found])
    return len(found)


def label(cell, run_):
    observed = sum(o for _, o, _ in run_)
    expected = sum(e for _, _, e in run_)
    return (f"{cell} {clock(run_[0][0])}-{clock(run_[-1][0] + INTERVAL_SEC)} slots={len(run_)} "
            f"observed={observed / expected:.1%} min_baseline={min(e for *_, e in run_) / 1e6:.0f}MB")


def overlaps(a, b):
    return a[0] == b[0] and a[1][0][0] <= b[1][-1][0] and b[1][0][0] <= a[1][-1][0]


def report(slots):
    """Print what you need to defend the thresholds."""
    all_baselines = [e for points in slots.values() for _, _, e in points if e is not None]
    if len(all_baselines) > 1:
        deciles = quantiles(all_baselines, n=10)
        print("Baseline MB per slot, 10th..90th percentile:", [round(d / 1e6) for d in deciles])

    current = find_runs(slots)
    print(f"\nSUSPECTS at ratio={SLEEP_RATIO} slots={MIN_RUN_SLOTS}: {len(current)}")
    for item in current:
        print("  ", label(*item))

    print("\nSENSITIVITY (+ gained, - lost, compared with the list above)")
    for ratio in SENSITIVITY_RATIOS:
        for min_slots in SENSITIVITY_SLOTS:
            other = find_runs(slots, ratio, min_slots)
            print(f" ratio={ratio:.0%} slots={min_slots}: {len(other)} suspects")
            for item in other:
                if not any(overlaps(item, c) for c in current):
                    print("   +", label(*item))
            for item in current:
                if not any(overlaps(item, o) for o in other):
                    print("   -", label(*item))

    print(f"\nNEAR MISSES (ratio<{NEAR_RATIO:.0%}, slots>={NEAR_MIN_SLOTS}, "
          f"floor>{NEAR_FLOOR_BYTES / 1e6:.0f}MB, not flagged)")
    for item in find_runs(slots, NEAR_RATIO, NEAR_MIN_SLOTS, NEAR_FLOOR_BYTES):
        if not any(overlaps(item, c) for c in current):
            print("  ", label(*item))


if __name__ == "__main__":
    # python -m noc.sleeping out/noc.db data
    db_path, data_folder = sys.argv[1:3]
    conn = sqlite3.connect(db_path)
    print("suspects written:", run(conn, data_folder), "\n")
    sites, rows = load(conn, data_folder)
    windows = load_windows(Path(data_folder) / MAINTENANCE_FILE)
    report(day2_slots(sites, rows, windows))
    conn.close()
