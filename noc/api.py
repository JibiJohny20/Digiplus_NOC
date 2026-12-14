"""Read-only API over out/noc.db, plus the static console."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from noc.config import BYTES_PER_GB, HANDOVER_REF, INTERVAL_SEC, iso, parse_ts

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "out" / "noc.db"

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def reply(payload, status=200):
    """Every JSON response goes through here."""
    return JSONResponse({**payload, "handover_ref": HANDOVER_REF}, status_code=status)


@app.exception_handler(HTTPException)
def http_error(request, exc):
    return reply({"error": exc.detail}, exc.status_code)


@app.exception_handler(RequestValidationError)
def invalid_request(request, exc):
    return reply({"error": "Invalid request"}, 422)


@app.exception_handler(Exception)
def server_error(request, exc):
    return reply({"error": "Server error, see the server log"}, 500)


def query(sql, args=()):
    # mode=ro: never create an empty database by accident.
    with closing(sqlite3.connect(f"{Path(DB_PATH).as_uri()}?mode=ro", uri=True)) as conn:
        return conn.execute(sql, args).fetchall()


def incidents_list():
    return [{"id": i, "site_id": site, "start": start, "end": end,
             "cells": json.loads(cells), "planned": bool(planned)}
            for i, site, start, end, cells, planned in query(
                "SELECT id, site_id, start_ts, end_ts, cells, planned FROM incidents")]


def suspects_list():
    return [{"cell_id": cell, "start": start, "end": end,
             "expected_gb": expected / BYTES_PER_GB, "observed_gb": observed / BYTES_PER_GB,
             "score": score, "reason": reason}
            for cell, start, end, expected, observed, score, reason in query(
                """SELECT cell_id, start_ts, end_ts, expected_bytes, observed_bytes,
                          score, reason FROM suspects ORDER BY score DESC, cell_id""")]


@app.get("/api/summary")
def summary():
    meta = dict(query("SELECT key, value FROM meta"))
    incidents = incidents_list()
    planned = sum(i["planned"] for i in incidents)
    total = query("SELECT COALESCE(SUM(vol_bytes), 0) FROM traffic")[0][0]
    return reply({"total_gb": round(total / BYTES_PER_GB, 2),
                  "rows_read": int(meta.get("rows_read", 0)),
                  "duplicates": int(meta.get("duplicates", 0)),
                  "unplanned": len(incidents) - planned, "planned": planned,
                  "suspects": len(suspects_list())})


@app.get("/api/incidents")
def incidents():
    return reply({"items": incidents_list()})


@app.get("/api/suspects")
def suspects():
    return reply({"items": suspects_list()})


@app.get("/api/heatmap")
def heatmap():
    cells = query("SELECT cell_id, vendor FROM cells ORDER BY site_id, cell_id")
    rows = query("SELECT cell_id, ts, avail_sec FROM traffic")
    epochs = {ts: parse_ts(ts) for ts in {r[1] for r in rows}}
    first = min(epochs.values(), default=0)
    last = max(epochs.values(), default=-INTERVAL_SEC)
    slots = range(first, last + 1, INTERVAL_SEC)

    states = {cell: ["2"] * len(slots) for cell, _ in cells}       # 2 = missing
    for cell, ts, avail in rows:
        if cell in states:
            states[cell][(epochs[ts] - first) // INTERVAL_SEC] = "1" if avail == 0 else "0"
    for s in suspects_list():
        line = states.get(s["cell_id"], [])
        start, end = parse_ts(s["start"]), parse_ts(s["end"])     # end is exclusive
        for i, t in enumerate(slots):
            if start <= t < end and i < len(line) and line[i] == "0":
                line[i] = "3"

    return reply({"cells": [c for c, _ in cells], "vendors": [v for _, v in cells],
                  "intervals": [iso(t) for t in slots],
                  "states": ["".join(states[c]) for c, _ in cells]})


@app.get("/api/cells/{cell_id}")
def cell_series(cell_id: str):
    if not query("SELECT 1 FROM cells WHERE cell_id = ?", (cell_id,)):
        raise HTTPException(404, "Unknown cell")
    rows = query("""SELECT ts, vol_bytes, prb, avail_sec FROM traffic
                    WHERE cell_id = ? ORDER BY ts""", (cell_id,))
    return reply({"cell_id": cell_id, "series": [
        {"ts": ts, "vol_bytes": vol, "prb": None if prb == "" else prb, "avail_sec": avail}
        for ts, vol, prb, avail in rows]})


@app.get("/api/analytics")
def analytics():
    rows = query("""SELECT substr(ts, 1, 10), CAST(substr(ts, 12, 2) AS INTEGER),
                    SUM(vol_bytes) FROM traffic GROUP BY 1, 2""")
    # An hour whose rows are all NULL sums to NULL: leave it out so it stays a gap.
    values = {(day, hour): vol / BYTES_PER_GB for day, hour, vol in rows if vol is not None}
    days = sorted({day for day, _, _ in rows})[:2]
    days += [None] * (2 - len(days))             # always return day1 and day2, even with one day of data
    hourly = {f"day{n}": [values.get((day, h)) for h in range(24)]
              for n, day in enumerate(days, start=1)}
    # Empty-string PRB means "missing"; AVG would count it as 0 and pull the mean down.
    mean_prb = query("SELECT AVG(CAST(prb AS REAL)) FROM traffic WHERE prb IS NOT NULL AND prb <> ''")[0][0]
    return reply({"hourly": hourly, "mean_prb": mean_prb})


# Mounted last, so the /api routes win.
app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")