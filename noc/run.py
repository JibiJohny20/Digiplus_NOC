"""python -m noc.run --data data --workers 4"""
import argparse
import csv
import math
import multiprocessing as mp
import os
import queue
import time
import zlib

from noc import config, db, incidents
from noc.worker import run_worker


def number(text, scale=1):
    text = text.strip()
    return float(text) * scale if text else None


def run(data_dir, workers, db_path):
    started = time.perf_counter()
    vendors = config.load_cell_vendors(os.path.join(data_dir, config.CELLS_FILE))
    con = db.create(db_path)
    with open(os.path.join(data_dir, config.CELLS_FILE), newline="", encoding="utf-8-sig") as f:
        con.executemany("INSERT INTO cells VALUES (?,?,?,?,?,?)",
                        [(r["cell_id"], config.site_of(r["cell_id"]), r.get("vendor"), r.get("cluster"),
                          r.get("status"), r.get("decommissioned_at")) for r in csv.DictReader(f)])

    outbox = mp.Queue()
    inboxes = [mp.Queue(config.QUEUE_BATCHES) for _ in range(workers)]
    procs = [mp.Process(target=run_worker, args=(q, outbox), daemon=True) for q in inboxes]
    for p in procs:
        p.start()

    stats = {"done": 0, "duplicates": 0, "late_dropped": 0}

    def handle(message):
        kind, payload = message
        if kind == "rows":
            db.insert_traffic(con, [(r[0], config.iso(r[1])) + r[2:] for r in payload])
        else:
            stats["done"] += 1
            stats["duplicates"] += payload[0]
            stats["late_dropped"] += payload[1]

    def drain():
        while True:
            try:
                handle(outbox.get_nowait())
            except queue.Empty:
                return

    def send(i, item):
        while True:
            try:
                inboxes[i].put(item, timeout=0.05)
                return
            except queue.Full:
                drain()
                if not procs[i].is_alive():
                    raise SystemExit(f"worker {i} died, see the error above")

    rows_read = 0
    batches = [[] for _ in range(workers)]
    route = {}   # cell -> (worker, time shift)
    with open(os.path.join(data_dir, config.KPI_FILE), newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        header = next(reader)
        c, t, s, b, a, p = [config.find_column(header, k)
                            for k in ("cell", "ts", "seq", "bytes", "avail", "prb")]
        for line in reader:
            rows_read += 1
            cell = line[c]
            if cell not in route:
                vendor = vendors.get(cell, "")
                route[cell] = (zlib.crc32(config.site_of(cell).encode()) % workers,
                               config.VENDOR_SHIFT_SEC.get(vendor, 0),
                               config.PRB_SCALE.get(vendor, 1))
            i, shift, scale = route[cell]
            counter = line[b].strip()
            batches[i].append((cell, config.parse_ts(line[t]) + shift, int(line[s]),
                               int(counter) if counter else None,
                               number(line[a]), number(line[p], scale)))
            if len(batches[i]) >= config.BATCH_ROWS:
                send(i, batches[i])
                batches[i] = []
                drain()

    for i in range(workers):
        if batches[i]:
            send(i, batches[i])
        send(i, None)
    while stats["done"] < workers:        # drain before join, or it can deadlock
        try:
            handle(outbox.get(timeout=1))
        except queue.Empty:
            if any(p.exitcode not in (None, 0) for p in procs):
                raise SystemExit("a worker died, see the error above")
    for p in procs:
        p.join()

    found = incidents.build(con, os.path.join(data_dir, config.MAINTENANCE_FILE))
    seconds = time.perf_counter() - started
    clean, total_bytes = con.execute("SELECT COUNT(*), SUM(vol_bytes) FROM traffic").fetchone()
    prbs = [x for (x,) in con.execute("SELECT prb FROM traffic WHERE prb IS NOT NULL")]
    result = {
        "rows_read": rows_read,
        "clean_readings": clean,
        "duplicates": stats["duplicates"],
        "late_dropped": stats["late_dropped"],
        "total_gb": round((total_bytes or 0) / config.BYTES_PER_GB, 2),
        "mean_prb": round(math.fsum(prbs) / len(prbs), 2) if prbs else None,
        **found,
        "workers": workers,
        "seconds": round(seconds, 2),
        "rows_per_sec": round(rows_read / seconds),
    }
    con.executemany("INSERT INTO meta VALUES (?,?)", [(k, str(v)) for k, v in result.items()])
    con.commit()
    con.close()
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default="data")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--db", default="out/noc.db")
    args = parser.parse_args()
    result = run(args.data, args.workers, args.db)
    for key, value in result.items():
        print(f"{key:>15}: {value}")
    if result["late_dropped"]:
        print("WARNING: R2 says nothing is this late. Check time zones per vendor before trusting results.")


if __name__ == "__main__":
    main()
