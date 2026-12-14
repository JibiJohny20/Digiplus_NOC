from noc.incidents import cell_runs, is_planned, merge


def slots(pattern):
    """'x' down, '.' up, ' ' missing row."""
    return [(i * 300, 0 if c == "x" else 300) for i, c in enumerate(pattern) if c != " "]


def test_single_down_slot_is_not_an_incident():
    assert list(cell_runs(slots("..x.."))) == []


def test_two_down_slots_are_no_longer_enough():
    assert list(cell_runs(slots(".xx."))) == []


def test_missing_row_breaks_a_run():
    assert list(cell_runs(slots("xx x"))) == []
    assert list(cell_runs(slots("xxx xxx"))) == [(0, 900), (1200, 2100)]


def test_overlap_merges_but_touching_does_not():
    chain = [(0, 900, "A-1"), (600, 1500, "A-2"), (1200, 2100, "A-3")]
    assert merge(chain) == [[0, 2100, {"A-1", "A-2", "A-3"}]]
    assert len(merge([(0, 600, "A-1"), (600, 1200, "A-2")])) == 2


def test_planned_only_when_fully_inside():
    windows = [(1000, 2000)]
    assert is_planned(1000, 2000, windows)
    assert not is_planned(700, 1500, windows)
