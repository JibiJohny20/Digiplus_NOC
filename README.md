<receipt: DGP1.eyJ2IjoxLCJyIjoiMjMxMTIzIiwibiI6IkppYmkgSm9obnkiLCJzIjoxNzk3MjI2ODA3MTc5LCJhIjp7ImExIjoiMjcyOTY2IiwiYTMiOiIxOCIsImEyIjoiNjY0MjguODMiLCJhNCI6IjQyLjE0IiwiYTUiOiJNSDkyMjEtMixNSDg1MjMtMSxNSDQ4OTgtMyxNSDI0MTAtMiIsImE2IjoiNjY0MzUuMzUiLCJhNyI6IjE2In0sInQiOnsiYTEiOlsyMjkyNDY5LDIyOTI0NjldLCJhMyI6WzIzMTAwMDAsMjMxMDAwMF0sImEyIjpbMzkxMDQ4MiwzOTEwNDgyXSwiYTQiOls0MTUwOTA1LDQxNTA5MDVdLCJhNSI6WzQ5NDUzMDksNDk0NTMwOV0sImE2IjpbODI4OTg5MCw4Mjg5ODkwXSwiYTciOls4MzAwMDY2LDgzMDAwNjZdfSwiY3IiOjc3ODUyODEsImciOjg0MjM3OTJ9.2gdtnk>

# NOC KPI pipeline

Put `kpi_5min.csv`, `cells.csv`, `maintenance.csv` and `kpi_late.csv` in `data/`. Python 3.11+.
The pipeline uses the standard library only; the console and checks need the packages below.

    python -m pip install fastapi uvicorn httpx pytest pandas
    python -m noc.run --data data --workers 4    # 1. load the feed into out/noc.db
    python -m noc.late --data data               # 2. change request: apply data/kpi_late.csv
    python -m noc.sleeping out/noc.db data       # 3. sleeping cells
    python -m uvicorn noc.api:app                # 4. console at http://127.0.0.1:8000

`noc.run` rebuilds the database, so run steps 2 and 3 again after it.

Optional:

    python -m pytest -q                          # tests
    python profile_data.py data                  # data profiling
    python answers.py                            # answers with their queries
    python crosscheck.py                         # pandas check of the feed without late rows
    python bench.py                              # rows/sec table; rerun steps 1-3 afterwards

## What is wrong in the dictionary
CHARLIE reports `prb_util` as a fraction (0-1), not 0-100.

| vendor | readings | min | mean | max |
|---|---|---|---|---|
| ALPHA | 137673 | 0.0 | 42.16 | 99.5 |
| BRAVO | 90670 | 0.0 | 42.17 | 99.5 |
| CHARLIE | 44623 | 0.0 | 0.42 | 0.995 |

CHARLIE is multiplied by 100 while cleaning (`PRB_SCALE`). This moves mean PRB from 35.34 to 42.14.

## Findings
| | before the change | after the change |
|---|---|---|
| clean readings | 272966 | 273044 |
| total traffic, GB | 66428.83 | 66435.35 |
| unplanned incidents | 18 | 16 |
| planned incidents | 6 | 6 |

- Feed: 278422 rows read, 5456 duplicates removed, 0 rows more than 2 hours late.
- Late file: 99 rows, 78 filled gaps, 27 cells recalculated.
- 480 cells x 576 intervals is 276480. Missing readings are not counted as down.
- Maintenance times are IST, while KPI times are UTC.
- Sleeping cells on 8 Dec (times UTC), all carrying 0.0% of expected traffic:

| cell | from | to |
|---|---|---|
| MH9221-2 | 07:25 | 12:15 |
| MH8523-1 | 09:05 | 12:45 |
| MH4898-3 | 04:30 | 09:20 |
| MH2410-2 | 06:35 | 09:30 |

The same four are found at thresholds of 2%, 5% and 10% and run lengths of 6, 12 and 24 slots.

## Change request
- Incidents now need 3 down intervals instead of 2 (`MIN_DOWN_SLOTS` in `noc/config.py`).
- `noc.late` applies the late rows (R1 still holds) and recalculates only the affected cells.
- The first version did not store raw counters, so `noc.late` reads the feed once to save them.
  Later late files are applied without reading the feed again.

## Design
1. One parent reads the CSV in arrival order and routes each row by site to a worker.
2. Bounded queues stop the reader running ahead of the workers.
3. Each worker removes duplicates, holds rows for late arrivals, then releases them in time order.
4. Workers turn the running counter into volume; only the parent writes SQLite.
5. Incidents: 3+ down intervals, merged per site; planned only if fully inside a window.
6. Sleeping cells: a separate step comparing day 2 with the day-1 median at the same time.
7. FastAPI reads the database only; the console is plain HTML, JS and canvas.
8. Rule numbers and thresholds live in `noc/config.py`.

## What I cut
- No login, live refresh, framework or build step.
- `noc.run` rebuilds the database each time; only late files are applied incrementally.
- Sleeping detection needs two days and uses only day 1 as the baseline.
- The console has no automated tests.

## Rows per second
<!--bench-->
| workers | median rows/sec | runs |
|---|---|---|
| 1 | 21442 | [20723, 21852, 21442] |
| 4 | 30187 | [30187, 30620, 26713] |

4 workers is 1.41x the speed of 1 (machine has 2 CPUs).
<!--/bench-->
