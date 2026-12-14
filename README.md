<receipt: paste here after the final answers>

# NOC KPI pipeline

Put `kpi_5min.csv`, `cells.csv` and `maintenance.csv` in `data/`. Python 3.11+, standard library only.

    python -m noc.run --data data --workers 4    # writes out/noc.db
    python profile_data.py data                  # profiling (needs pandas)
    python -m pytest -q                          # needs pytest
