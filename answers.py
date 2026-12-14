"""Print A1-A5 from out/noc.db. Run after noc.run and noc.sleeping."""
import sqlite3

from noc.config import STRONG_SCORE

QUERIES = {
    "A1 clean readings": "SELECT COUNT(*) FROM traffic",
    "A2 total GB": "SELECT printf('%.2f', SUM(vol_bytes) / 1e9) FROM traffic",
    "A3 unplanned incidents": "SELECT COUNT(*) FROM incidents WHERE planned = 0",
    "A4 mean PRB %": "SELECT printf('%.2f', AVG(prb)) FROM traffic",   # AVG skips NULL
}
CELLS = """SELECT cell_id FROM suspects GROUP BY cell_id
           HAVING MIN(score) {} ? ORDER BY cell_id"""

NOTES = """
Ambiguities
- Time zone: KPI times are UTC (Z). Maintenance times are IST and converted (-5:30).
- Units: 1 GB = 1,000,000,000 bytes.
- Vendors: CHARLIE reports PRB as 0-1; it is multiplied by 100 while cleaning.
- Rounding: A2 and A4 are rounded to two decimals only when printed.
- Volume after a missing row includes the traffic of the gap (R3).
- A3: incidents that only touch (one ends as the next starts) may or may not count as overlapping.
"""

conn = sqlite3.connect("out/noc.db")
for name, sql in QUERIES.items():
    print(f"{name}: {conn.execute(sql).fetchone()[0]}\n    {sql}")
for name, op in (("A5 sleeping cells (strong)", ">="), ("borderline, not submitted", "<")):
    sql = CELLS.format(op)
    cells = ",".join(r[0] for r in conn.execute(sql, (STRONG_SCORE,)))
    print(f"{name}: {cells or 'none'}\n    {' '.join(sql.split())}  [? = {STRONG_SCORE}]")
print(NOTES)
