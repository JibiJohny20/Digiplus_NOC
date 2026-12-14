"""SQLite. Only the parent process writes."""
import os
import sqlite3

SCHEMA = """
CREATE TABLE traffic(cell_id TEXT, ts TEXT, site_id TEXT, vol_bytes INTEGER,
                     prb REAL, avail_sec REAL, PRIMARY KEY(cell_id, ts));
CREATE TABLE cells(cell_id TEXT PRIMARY KEY, site_id TEXT, vendor TEXT,
                   cluster TEXT, status TEXT, decommissioned_at TEXT);
CREATE TABLE incidents(id INTEGER PRIMARY KEY, site_id TEXT, start_ts TEXT, end_ts TEXT,
                       cells TEXT, planned INTEGER);
CREATE TABLE suspects(cell_id TEXT, start_ts TEXT, end_ts TEXT, expected_bytes INTEGER,
                      observed_bytes INTEGER, score REAL, reason TEXT);
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
"""


def create(path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    return con


def insert_traffic(con, rows):
    con.executemany("INSERT INTO traffic VALUES (?,?,?,?,?,?)", rows)
