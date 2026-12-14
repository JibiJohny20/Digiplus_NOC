from noc.config import parse_ts
from noc.sleeping import DAY_SEC, day2_slots, find_runs, ist_to_epoch

DAY1 = parse_ts("2026-12-07T00:00:00Z")
NOON = DAY1 + DAY_SEC + 12 * 3600


def series(quiet_slots):
    """Two days of 100 MB slots, with zero traffic in the given day-2 slots."""
    data = {DAY1 + i * 300: (100_000_000, 40, 300) for i in range(576)}
    for i in quiet_slots:
        data[NOON + i * 300] = (0, 0, 300)
    return data


def runs(data, windows=None):
    return find_runs(day2_slots({"c1": "s1"}, {"c1": data}, windows or {}))


def test_one_hour_is_flagged_but_55_minutes_is_not():
    assert len(runs(series(range(12)))) == 1
    assert runs(series(range(11))) == []


def test_one_missing_row_is_bridged_but_two_are_not():
    data = series(range(18))
    del data[NOON + 8 * 300]
    assert len(runs(data)) == 1
    del data[NOON + 9 * 300]
    assert runs(data) == []


def test_down_is_not_sleeping():
    data = series([])
    for i in range(12):
        data[NOON + i * 300] = (0, None, 0)
    assert runs(data) == []


def test_maintenance_in_ist_is_excluded():
    assert ist_to_epoch("2026-12-08 17:30") == NOON
    window = {"s1": [(NOON, NOON + 12 * 300)]}
    assert runs(series(range(12)), window) == []
