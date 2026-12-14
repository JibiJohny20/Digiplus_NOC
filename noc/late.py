"""Apply a file of very late rows to an existing out/noc.db.

python -m noc.late --data data

The first run stores the raw readings (table raw), because traffic only holds volumes and a
late row needs the counters around it. That reads the feed once. After that, a late file is
applied without touching the feed, and only the cells named in it are recalculated.
"""
import argparse
import csv
import math
import os

from noc import config, db, incidents
from noc.traffic import Traffic

UPSERT_RAW = """INSERT INTO raw VALUES (?,?,?,?,?,?)
ON CONFLICT(cell_id, ts) DO UPDATE SET
  seq=excluded.seq, counter=excluded.counter, avail=excluded.avail, prb=excluded.prb
WHERE excluded.seq > raw.seq"""                       # R1: highest ingest_seq wins

UPSERT_TRAFFIC = """INSERT INTO traffic VALUES (?,?,?,?,?,?)
ON CONFLICT(cell_id, ts) DO UPDATE SET
  vol_bytes=excluded.vol_bytes, prb=excluded.prb, avail_sec=excluded.avail_sec"""


def read_rows(path, vendors):
    """Stream a KPI file as (cell, ts, seq, counter, avail, prb)."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        header = next(reader)
        c, t, s, b, a, p = [config.find_column(header, k)
                            for k in ("cell", "ts", "seq", "bytes", "avail", "prb")]
        for line in reader:
            vendor = vendors.get(line[c], "")
            ts = config.parse_ts(line[t]) + config.VENDOR_SHIFT_SEC.get(vendor, 0)
            counter, avail, prb = line[b].strip(), line[a].strip(), line[p].strip()
            yield (line[c], config.iso(ts), int(line[s]),
                   int(counter) if counter else None,
                   float(avail) if avail else None,
                   float(prb) * config.PRB_SCALE.get(vendor, 1) if prb else None)


def build_raw(con, data_dir, vendors):
    if con.execute("SELECT 1 FROM sqlite_master WHERE name='raw'").fetchone():
        return
    con.execute("""CREATE TABLE raw(cell_id TEXT, ts TEXT, seq INTEGER, counter INTEGER,
                   avail REAL, prb REAL, PRIMARY KEY(cell_id, ts))""")
    con.executemany(UPSERT_RAW, read_rows(os.path.join(data_dir, config.KPI_FILE), vendors))
    raw = con.execute("SELECT COUNT(*) FROM raw").fetchone()[0]
    clean = con.execute("SELECT COUNT(*) FROM traffic").fetchone()[0]
    if raw != clean:
        raise SystemExit(f"raw has {raw} readings, traffic has {clean}. Rerun python -m noc.run")


def recalculate(con, cell):
    """R3 again for one cell, from its raw counters in time order."""
    traffic = Traffic()
    rows = con.execute("SELECT ts, counter, avail, prb FROM raw WHERE cell_id=? ORDER BY ts",
                       (cell,)).fetchall()
    con.executemany(UPSERT_TRAFFIC,
                    [(cell, ts, config.site_of(cell), traffic.volume(cell, counter), prb, avail)
                     for ts, counter, avail, prb in rows])


def apply(data_dir, late_path, db_path):
    vendors = config.load_cell_vendors(os.path.join(data_dir, config.CELLS_FILE))
    con = db.sqlite3.connect(db_path)
    build_raw(con, data_dir, vendors)

    late_rows, cells = 0, set()
    before = con.execute("SELECT COUNT(*) FROM raw").fetchone()[0]
    for row in read_rows(late_path, vendors):
        con.execute(UPSERT_RAW, row)
        cells.add(row[0])
        late_rows += 1
    filled = con.execute("SELECT COUNT(*) FROM raw").fetchone()[0] - before
    for cell in cells:
        recalculate(con, cell)

    con.execute("DELETE FROM incidents")
    found = incidents.build(con, os.path.join(data_dir, config.MAINTENANCE_FILE))

    clean, total = con.execute("SELECT COUNT(*), SUM(vol_bytes) FROM traffic").fetchone()
    prbs = [x for (x,) in con.execute("SELECT prb FROM traffic WHERE prb IS NOT NULL")]
    result = {
        "late_rows": late_rows,
        "gaps_filled": filled,
        "cells_recalculated": len(cells),
        "clean_readings": clean,
        "total_gb": round((total or 0) / config.BYTES_PER_GB, 2),
        "mean_prb": round(math.fsum(prbs) / len(prbs), 2) if prbs else None,
        **found,
    }
    con.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)",
                    [(k, str(v)) for k, v in result.items()])
    con.commit()
    con.close()
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default="data")
    parser.add_argument("--late", default="data/kpi_late.csv")
    parser.add_argument("--db", default="out/noc.db")
    args = parser.parse_args()
    for key, value in apply(args.data, args.late, args.db).items():
        print(f"{key:>20}: {value}")


if __name__ == "__main__":
    main()
