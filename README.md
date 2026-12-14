<receipt: paste here after the final answers>

# NOC KPI pipeline

Put `kpi_5min.csv`, `cells.csv` and `maintenance.csv` in `data/`. Python 3.11+. The pipeline uses the standard library only; the console and checks need the packages below.

    python -m pip install fastapi uvicorn httpx pytest pandas
    python -m noc.run --data data --workers 4    # writes out/noc.db
    python -m noc.sleeping out/noc.db data       # run after every noc.run
    python -m uvicorn noc.api:app                # console at http://127.0.0.1:8000
    python profile_data.py data                  # profiling (needs pandas)
    python -m pytest -q                          # needs pytest
    python answers.py                            # A1-A5 with their queries
    python crosscheck.py                         # independent pandas check of A1-A4
    python bench.py                              # fills the rows/sec table below

## What is wrong in the dictionary
CHARLIE reports `prb_util` as a fraction (0-1), not 0-100.

| vendor | readings | min | mean | max |
|---|---|---|---|---|
| ALPHA | 137673 | 0.0 | 42.16 | 99.5 |
| BRAVO | 90670 | 0.0 | 42.17 | 99.5 |
| CHARLIE | 44623 | 0.0 | 0.42 | 0.995 |

CHARLIE is multiplied by 100 while cleaning (`PRB_SCALE`). This moves mean PRB from 35.34 to 42.14.

## Findings
- 278422 rows read, 5456 duplicates removed, 0 late rows dropped, 272966 clean readings.
- 480 cells x 576 intervals is 276480, so 3514 readings are missing. Missing is not counted as down.
- Total traffic: 66428.83 GB.
- Incidents: 18 unplanned, 6 planned.
- Maintenance times are IST, while KPI times are UTC.
- Sleeping cells on 8 Dec (times UTC), all carrying 0.0% of expected traffic:

| cell | from | to |
|---|---|---|
| MH9221-2 | 07:25 | 12:15 |
| MH8523-1 | 09:05 | 12:45 |
| MH4898-3 | 04:30 | 09:20 |
| MH2410-2 | 06:35 | 09:30 |

The same four are found at thresholds of 2%, 5% and 10% and run lengths of 6, 12 and 24 slots.

## Design
1. One parent reads the CSV in arrival order and routes each row by site to a worker.
2. Bounded queues stop the reader running ahead of the workers.
3. Each worker removes duplicates, holds rows for late arrivals, then releases them in time order.
4. Workers turn the running counter into volume; only the parent writes SQLite.
5. Incidents: 2+ down intervals, merged per site; planned only if fully inside a window.
6. Sleeping cells: a separate step comparing day 2 with the day-1 median at the same time.
7. FastAPI reads the database only; the console is plain HTML, JS and canvas.
8. Rule numbers and thresholds live in `noc/config.py`.

## What I cut
- No login, live refresh, framework or build step.
- No incremental load: every run rebuilds the database.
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
