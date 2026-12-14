import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from noc.cleaner import Cleaner
from noc.config import HOLD_SEC
from noc.traffic import Traffic

ROOT = Path(__file__).resolve().parent.parent


def test_r1_highest_ingest_seq_wins():
    cleaner = Cleaner()
    for seq, counter in [(2, 200), (3, 300), (1, 100)]:
        cleaner.add("S-1", 1000, seq, counter, 300, 1.0)
    assert [row[2] for row in cleaner.flush()] == [300]
    assert cleaner.duplicates == 2


def test_r2_row_within_hold_is_kept_and_older_is_dropped():
    cleaner = Cleaner()
    newest = 100_000
    out = cleaner.add("S-1", newest, 1, 1, 300, 1.0)
    out += cleaner.add("S-1", newest - 7200, 2, 1, 300, 1.0)         # 2 h late: kept
    out += cleaner.add("S-1", newest - HOLD_SEC - 1, 3, 1, 300, 1.0)  # too late
    out += cleaner.flush()
    assert [row[1] for row in out] == [newest - 7200, newest]
    assert cleaner.late_dropped == 1


def test_r3_counter_difference_and_restart():
    traffic = Traffic()
    assert [traffic.volume("S-1", n) for n in (500, 800, 100, 150)] == [0, 300, 100, 50]


def write_data(folder):
    folder.mkdir()
    cells, rows, seq = [], [], 0
    for site in ("S1", "S2", "S3"):
        for n, vendor in ((1, "ALPHA"), (2, "CHARLIE")):
            cell = f"{site}-{n}"
            cells.append(f"{cell},{site},c,{vendor},1800,active,")
            counter = 0
            for i in range(576):
                ts = datetime(2026, 12, 7) + timedelta(minutes=5 * i)
                avail = 0 if cell == "S1-1" and 100 <= i < 104 else 300
                asleep = cell == "S2-1" and 400 <= i < 420
                counter += 0 if asleep or avail == 0 else 100_000_000
                prb = "" if i == 5 else ("0.5" if vendor == "CHARLIE" else "50")
                seq += 1
                rows.append((i, f"{seq},{ts:%Y-%m-%dT%H:%M:%S}Z,{cell},{counter},{prb},1,0,1,{avail}"))
    rows.sort()                                    # arrival order: by time
    lines = [r[1] for r in rows] + [rows[-1][1]]   # plus one duplicate
    (folder / "kpi_5min.csv").write_text(
        "ingest_seq,ts,cell_id,dl_bytes_total,prb_util,rrc_conn,drop_calls,call_attempts,avail_sec\n"
        + "\n".join(lines) + "\n")
    (folder / "cells.csv").write_text(
        "cell_id,site_id,cluster,vendor,band_mhz,status,decommissioned_at\n" + "\n".join(cells) + "\n")
    (folder / "maintenance.csv").write_text("ticket,site_id,activity,start_ist,end_ist\n")


def run_pipeline(folder, workers):
    # A copy of noc/ keeps the test away from your real out/noc.db.
    shutil.copytree(ROOT / "noc", folder / "noc", ignore=shutil.ignore_patterns("__pycache__"))
    for command in (["noc.run", "--data", "data", "--workers", str(workers)],
                    ["noc.sleeping", "out/noc.db", "data"]):
        subprocess.run([sys.executable, "-m", *command], cwd=folder, check=True, capture_output=True)
    return sqlite3.connect(folder / "out" / "noc.db")


def test_r7_and_one_and_four_workers_give_the_same_tables(tmp_path):
    results = []
    for workers in (1, 4):
        folder = tmp_path / str(workers)
        folder.mkdir()
        write_data(folder / "data")
        con = run_pipeline(folder, workers)
        # R7: CHARLIE scaled to percent and empty values skipped, so the mean is exactly 50.
        assert con.execute("SELECT AVG(prb), COUNT(*) - COUNT(prb) FROM traffic").fetchone() == (50, 6)
        tables = {}
        for table, columns in [("traffic", "*"), ("cells", "*"), ("suspects", "*"),
                               ("incidents", "site_id, start_ts, end_ts, cells, planned")]:
            tables[table] = sorted(con.execute(f"SELECT {columns} FROM {table}").fetchall())
            assert tables[table], table
        results.append(tables)
        con.close()
    assert results[0] == results[1]
