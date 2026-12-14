"""Every header name, rule number and threshold lives here."""
import csv
from datetime import datetime, timedelta, timezone

KPI_FILE = "kpi_5min.csv"
CELLS_FILE = "cells.csv"
MAINTENANCE_FILE = "maintenance.csv"
MAINTENANCE_TZ_HOURS = 5.5   # columns are start_ist / end_ist

# First name found in the CSV header wins. Add your real header if it is missing.
COLUMNS = {
    "cell": ["cell_id", "cell"],
    "ts": ["ts", "timestamp", "interval_start", "ts_start", "time"],
    "seq": ["ingest_seq"],
    "bytes": ["dl_bytes_total"],
    "avail": ["avail_sec"],
    "prb": ["prb_util", "prb_utilisation", "prb_dl", "prb_pct", "prb"],
    "vendor": ["vendor"],
}

INTERVAL_SEC = 300
HOLD_SEC = 2 * 3600 + INTERVAL_SEC   # R2: 2 h lateness plus one interval
BYTES_PER_GB = 1_000_000_000         # R3
MIN_DOWN_SLOTS = 3                   # R5, was 2 before the change request
BATCH_ROWS = 1000
QUEUE_BATCHES = 8                    # bounded queue = back pressure on the reader

# Set these only if profiling proves it.
NAIVE_TZ_HOURS = 0       # zone of timestamps that carry no offset
VENDOR_SHIFT_SEC = {}    # e.g. {"BRAVO": -19800} if one vendor writes local time


def find_column(header, key, required=True):
    for name in COLUMNS[key]:
        if name in header:
            return header.index(name)
    if required:
        raise SystemExit(f"No '{key}' column. Header is {header}. Edit COLUMNS in noc/config.py")
    return None


def parse_ts(text):
    """Return UTC epoch seconds. Accepts epoch s/ms or ISO 8601."""
    text = text.strip()
    if text.isdigit():
        n = int(text)
        return n // 1000 if n > 10**11 else n
    d = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone(timedelta(hours=NAIVE_TZ_HOURS)))
    return int(d.timestamp())


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def site_of(cell_id):
    return cell_id.rsplit("-", 1)[0]


def load_cell_vendors(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        r = csv.reader(f)
        header = next(r)
        c, v = find_column(header, "cell"), find_column(header, "vendor", required=False)
        return {row[c]: (row[v] if v is not None else "") for row in r}

# P3 sleeping cells
BASELINE_WINDOW_SLOTS = 6      # +/- 6 slots = +/- 30 min
MIN_BASELINE_SLOTS = 4         # fewer day-1 readings than this: no baseline
BASELINE_FLOOR_BYTES = 50e6    # per slot; quieter than this is not judged. TUNE ON REAL DATA
SLEEP_RATIO = 0.05             # suspicious when observed < 5% of baseline
MIN_RUN_SLOTS = 12             # 12 slots = 1 hour
NEAR_RATIO = 0.10              # near-miss report: looser ratio,
NEAR_MIN_SLOTS = 6             # shorter run,
NEAR_FLOOR_BYTES = 25e6        # and lower floor
SENSITIVITY_RATIOS = [0.02, 0.05, 0.10]
SENSITIVITY_SLOTS = [6, 12, 24]
MAINT_SITE, MAINT_START, MAINT_END = "site_id", "start_ist", "end_ist"
SITE_COLUMN, DECOMMISSIONED_COLUMN = "site_id", "decommissioned_at"
MAX_MISSING_SLOTS = 1          # a sleeping run may bridge this many missing rows

# P4 API
HANDOVER_REF = "NOC-2135"

# Data finding: CHARLIE reports PRB as a fraction 0-1, everyone else 0-100
PRB_SCALE = {"CHARLIE": 100}

# A5: a suspect is "strong" when it carried under 1% of expected traffic
STRONG_SCORE = 0.99
