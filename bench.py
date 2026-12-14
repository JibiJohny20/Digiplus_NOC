"""Median rows/sec over 3 runs with 1 and 4 workers. Writes the table into README.md."""
import os
import re
import statistics
import subprocess
import sys
from pathlib import Path

speeds = {1: [], 4: []}
for attempt in range(3):
    for workers in speeds:          # alternate, so file caching does not favour one
        out = subprocess.run([sys.executable, "-m", "noc.run", "--data", "data",
                              "--workers", str(workers)],
                             capture_output=True, text=True, check=True).stdout
        speeds[workers].append(int(re.search(r"rows_per_sec:\s*(\d+)", out).group(1)))
        print(f"run {attempt + 1}, {workers} worker(s): {speeds[workers][-1]}")

one, four = (statistics.median(speeds[w]) for w in (1, 4))
table = (f"| workers | median rows/sec | runs |\n|---|---|---|\n"
         f"| 1 | {one} | {speeds[1]} |\n| 4 | {four} | {speeds[4]} |\n\n"
         f"4 workers is {four / one:.2f}x the speed of 1 (machine has {os.cpu_count()} CPUs).")
if four < one:
    table += (" Likely reason (not profiled): one parent process still reads the CSV and writes "
              "SQLite, and sending rows between processes costs more than the per-row work.")
print(table)

readme = Path("README.md")
text = readme.read_text(encoding="utf-8")
readme.write_text(re.sub(r"<!--bench-->.*<!--/bench-->", lambda m: f"<!--bench-->\n{table}\n<!--/bench-->",
                         text, flags=re.S), encoding="utf-8")

# noc.run rebuilds the database, so fill suspects again.
subprocess.run([sys.executable, "-m", "noc.sleeping", "out/noc.db", "data"], check=True,
               capture_output=True)
