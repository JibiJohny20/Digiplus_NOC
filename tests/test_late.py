import sqlite3

from noc.late import apply
from noc.run import run

HEADER = "ingest_seq,ts,cell_id,dl_bytes_total,prb_util,avail_sec\n"


def row(seq, minute, counter, avail=300):
    return f"{seq},2026-12-07T00:{minute:02d}:00Z,S1-1,{counter},10,{avail}\n"


def make(folder, main, late=""):
    folder.mkdir()
    (folder / "cells.csv").write_text("cell_id,vendor\nS1-1,ALPHA\n")
    (folder / "maintenance.csv").write_text("ticket,site_id,activity,start_ist,end_ist\n")
    (folder / "kpi_5min.csv").write_text(HEADER + "".join(main))
    (folder / "kpi_late.csv").write_text(HEADER + late)
    db = str(folder / "noc.db")
    run(str(folder), 1, db)
    return db


def table(db):
    con = sqlite3.connect(db)
    return con.execute("SELECT * FROM traffic ORDER BY ts").fetchall()


def test_late_file_equals_having_had_the_rows_on_time(tmp_path):
    first, gap, wrong = row(1, 0, 100), row(2, 5, 250), row(3, 10, 300)
    fixed, last = row(9, 10, 400), row(4, 15, 600)

    db = make(tmp_path / "a", [first, wrong, last], late=gap + fixed)
    for _ in range(2):   # applying twice must change nothing
        result = apply(str(tmp_path / "a"), str(tmp_path / "a" / "kpi_late.csv"), db)

    expected = make(tmp_path / "b", [first, gap, fixed, last])
    assert table(db) == table(expected)
    assert result["gaps_filled"] == 0 and result["clean_readings"] == 4
