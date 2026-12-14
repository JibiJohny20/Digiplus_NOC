"""Data profiling only, not part of the pipeline. Usage: python profile_data.py data"""
import re
import sys

import pandas as pd

from noc import config

data = sys.argv[1] if len(sys.argv) > 1 else "data"
kpi = pd.read_csv(f"{data}/kpi_5min.csv", dtype=str, keep_default_na=False, encoding="utf-8-sig")
cells = pd.read_csv(f"{data}/cells.csv", dtype=str, keep_default_na=False, encoding="utf-8-sig")
maint = pd.read_csv(f"{data}/maintenance.csv", dtype=str, keep_default_na=False, encoding="utf-8-sig")


def title(text):
    print(f"\n=== {text} ===")


def check(name, bad, frame):
    print(f"{'PASS' if not bad.sum() else 'FAIL'}  {name}: {int(bad.sum())} rows")
    if bad.sum():
        print(frame[bad].head(3).to_string(index=False))
        print(frame[bad].groupby("vendor").size().to_string())


title("Headers and samples")
for name, frame in [("kpi", kpi), ("cells", cells), ("maintenance", maint)]:
    print(f"\n{name}: {len(frame)} rows")
    print(frame.head(5).to_string(index=False))

header = list(kpi.columns)
col = {k: header[config.find_column(header, k)] for k in ("cell", "ts", "seq", "bytes", "avail", "prb")}
cheader = list(cells.columns)
ccell = cheader[config.find_column(cheader, "cell")]
cvendor = cheader[config.find_column(cheader, "vendor")]
kpi["vendor"] = kpi[col["cell"]].map(dict(zip(cells[ccell], cells[cvendor]))).fillna("UNKNOWN")

title("Timestamp formats per vendor (9 = any digit)")
shape = kpi[col["ts"]].map(lambda s: re.sub(r"\d", "9", s))
print(kpi.groupby(["vendor", shape]).size().to_string())

kpi["t"] = kpi[col["ts"]].map(config.parse_ts)
for key in ("seq", "bytes", "avail", "prb"):
    kpi[key] = pd.to_numeric(kpi[col[key]], errors="coerce")

title("Time range per vendor (a shifted vendor suggests a time zone problem)")
for vendor, g in kpi.groupby("vendor"):
    print(vendor, config.iso(g.t.min()), "->", config.iso(g.t.max()), f"slots={g.t.nunique()}")
check("timestamp on a 5-minute boundary", kpi.t % 300 != 0, kpi)

title("Value ranges per vendor")
for key in ("avail", "prb", "bytes"):
    print(f"\n{key}")
    print(kpi.groupby("vendor")[key].describe().round(2).to_string())
check("PRB within 0-100", (kpi.prb < 0) | (kpi.prb > 100), kpi)
check("avail_sec within 0-300", (kpi.avail < 0) | (kpi.avail > 300), kpi)
print("empty values per column:", {k: int((kpi[col[k]] == "").sum()) for k in col})

title("Duplicates")
key = [col["cell"], "t"]
dup = kpi[kpi.duplicated(key, keep=False)]
print("extra rows:", int(kpi.duplicated(key).sum()))
if len(dup):
    differing = dup.groupby(key)[["bytes", "avail", "prb"]].nunique(dropna=False).gt(1).any(axis=1)
    print("duplicate groups with different values:", int(differing.sum()), "of", len(differing))

title("Lateness in arrival order (minutes behind the newest timestamp seen)")
late = (kpi.t.cummax() - kpi.t) / 60
print(late.groupby(kpi.vendor).max().to_string())
print("file sorted by ingest_seq:", kpi.seq.is_monotonic_increasing)
check("at most 125 minutes late", late > config.HOLD_SEC / 60, kpi)

title("Counter behaviour after R1")
clean = kpi.sort_values("seq").drop_duplicates(key, keep="last").sort_values(key)
step = clean.groupby(col["cell"]).bytes.diff()
print("counter drops per vendor:\n", clean[step < 0].groupby("vendor").size().to_string())
print("\npositive 5-minute volume per vendor (a factor of ~1000 means a unit problem):")
print(step[step > 0].groupby(clean.vendor[step > 0]).describe().round(0).to_string())

title("Coverage")
in_kpi, in_cells = set(kpi[col["cell"]]), set(cells[ccell])
print("in KPI, not in cells.csv:", sorted(in_kpi - in_cells)[:10])
print("in cells.csv, not in KPI:", sorted(in_cells - in_kpi)[:10])
slots = (kpi.t.max() - kpi.t.min()) // 300 + 1
missing = slots - clean.groupby(col["cell"]).size()
print(f"slots={slots}, missing (cell, slot) pairs={int(missing.sum())}")
print(missing.sort_values(ascending=False).head(10).to_string())

title("Read these by eye: cells.csv other columns, and maintenance windows (time zone?)")
for c in cheader:
    if cells[c].nunique() <= 20:
        print(c, cells[c].value_counts().to_dict())
print(maint.to_string(index=False))
