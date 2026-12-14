import sqlite3

from noc.cleaner import Cleaner
from noc.run import run
from noc.traffic import Traffic

T0 = 1_800_000_000


def test_highest_seq_wins():
    c = Cleaner()
    c.add("A-1", T0, 5, 100, 300, 1)
    c.add("A-1", T0, 9, 200, 300, 2)
    c.add("A-1", T0, 7, 150, 300, 3)
    assert c.flush() == [("A-1", T0, 200, 300, 2)]
    assert c.duplicates == 2


def test_late_row_is_reordered():
    c = Cleaner()
    c.add("A-1", T0 + 300, 1, 200, 300, 1)
    c.add("A-1", T0, 2, 100, 300, 1)
    assert [r[1] for r in c.flush()] == [T0, T0 + 300]


def test_counter_and_restart():
    t = Traffic()
    assert [t.volume("A-1", x) for x in (500, 800, None, 900, 40)] == [0, 300, None, 100, 40]


def make_data(path):
    cells = [f"S{s}-{n}" for s in range(8) for n in (1, 2, 3)]
    (path / "cells.csv").write_text("cell_id,vendor\n" + "".join(f"{c},ALPHA\n" for c in cells))
    lines, seq = [], 0
    for i in range(60):
        for c in cells:
            seq += 1
            row = f"{c},{T0 + i * 300},{seq},{(i % 25) * 1000},300,{i % 100}"
            lines.append(row)
            if seq % 17 == 0:
                lines.append(row)          # duplicate
    for i in range(0, len(lines) - 40, 40):
        lines[i:i + 40] = reversed(lines[i:i + 40])   # out of order
    header = "cell_id,ts,ingest_seq,dl_bytes_total,avail_sec,prb_util\n"
    (path / "kpi_5min.csv").write_text(header + "\n".join(lines) + "\n")
    (path / "maintenance.csv").write_text("ticket,site_id,activity,start_ist,end_ist\n")


def test_same_result_for_1_and_4_workers(tmp_path):
    make_data(tmp_path)
    tables, results = [], []
    for n in (1, 4):
        db = str(tmp_path / f"{n}.db")
        results.append(run(str(tmp_path), n, db))
        con = sqlite3.connect(db)
        tables.append(con.execute("SELECT * FROM traffic ORDER BY cell_id, ts").fetchall())
    assert tables[0] == tables[1]
    assert results[0]["clean_readings"] == 24 * 60
    assert results[0]["late_dropped"] == 0
    # per cell: 59 steps of 1000, the two restarts read 0
    assert sum(r[3] for r in tables[0]) == 24 * 57 * 1000
