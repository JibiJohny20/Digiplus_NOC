"""Recompute A1-A4 with pandas, without importing noc/, and list every difference."""
import sqlite3

import pandas as pd

kpi = pd.read_csv("data/kpi_5min.csv", encoding="utf-8-sig")
cells = pd.read_csv("data/cells.csv", encoding="utf-8-sig")
maint = pd.read_csv("data/maintenance.csv", encoding="utf-8-sig")
kpi["ts"] = pd.to_datetime(kpi["ts"], utc=True)

# R1 (R2 is not re-applied: the pipeline reports late_dropped = 0)
df = kpi.sort_values("ingest_seq").drop_duplicates(["cell_id", "ts"], keep="last")
df = df.sort_values(["cell_id", "ts"]).reset_index(drop=True)

# R3
previous = df.groupby("cell_id")["dl_bytes_total"].transform(lambda s: s.ffill().shift())
now = df["dl_bytes_total"]
df["vol"] = (now - previous).where(now >= previous, now).where(previous.notna(), 0).fillna(0)

# Vendor PRB units, then R7 (mean() skips empty values)
vendor = df["cell_id"].map(cells.set_index("cell_id")["vendor"])
df["prb"] = df["prb_util"].where(vendor != "CHARLIE", df["prb_util"] * 100)

# R4 and R5: runs of 2+ down intervals per cell
step = pd.Timedelta(minutes=5)
down = df[df["avail_sec"] == 0].copy()
down["site"] = down["cell_id"].str.rsplit("-", n=1).str[0]
new_run = (down["cell_id"] != down["cell_id"].shift()) | (down["ts"].diff() != step)
runs = down.groupby(new_run.cumsum()).agg(site=("site", "first"), start=("ts", "first"),
                                          end=("ts", "last"), n=("ts", "size"))
runs = runs[runs["n"] >= 2].assign(end=lambda r: r["end"] + step)

# R5: merge overlapping runs on one site
merged = []
for r in runs.sort_values(["site", "start"]).itertuples():
    if merged and merged[-1][0] == r.site and r.start < merged[-1][2]:
        merged[-1][2] = max(merged[-1][2], r.end)
    else:
        merged.append([r.site, r.start, r.end])

# R6
for column in ("start_ist", "end_ist"):
    maint[column] = pd.to_datetime(maint[column]).dt.tz_localize("Asia/Kolkata").dt.tz_convert("UTC")


def planned(site, start, end):
    w = maint[maint["site_id"] == site]
    return bool(((w["start_ist"] <= start) & (w["end_ist"] >= end)).any())


mine = {(s, a, b, planned(s, a, b)) for s, a, b in merged}

con = sqlite3.connect("out/noc.db")
db = pd.read_sql("SELECT cell_id, ts, vol_bytes, prb FROM traffic", con)
db["ts"] = pd.to_datetime(db["ts"], utc=True)
theirs = {(s, pd.Timestamp(a), pd.Timestamp(b), bool(p)) for s, a, b, p in
          con.execute("SELECT site_id, start_ts, end_ts, planned FROM incidents")}

totals = [
    ("A1", len(df), len(db)),
    ("A2", round(df["vol"].sum() / 1e9, 2), round(db["vol_bytes"].sum() / 1e9, 2)),
    ("A3", sum(not i[3] for i in mine), sum(not i[3] for i in theirs)),
    ("A4", round(df["prb"].mean(), 2), round(db["prb"].mean(), 2)),
]
for name, pandas_value, db_value in totals:
    print(f"{name}: pandas={pandas_value} db={db_value}", "OK" if pandas_value == db_value else "DIFF")

both = df.merge(db, on=["cell_id", "ts"], how="outer", suffixes=("", "_db"), indicator=True)
bad = both[(both["_merge"] != "both")
           | ((both["vol"] - both["vol_bytes"].fillna(0)).abs() > 0)
           | ((both["prb"].fillna(-1) - both["prb_db"].fillna(-1)).abs() > 1e-6)]
print("Rows that differ:", len(bad))
if len(bad):
    print(bad[["cell_id", "ts", "vol", "vol_bytes", "prb", "prb_db"]].head(20).to_string())
print("Incidents only in pandas:", sorted(mine - theirs) or "none")
print("Incidents only in db:", sorted(theirs - mine) or "none")
