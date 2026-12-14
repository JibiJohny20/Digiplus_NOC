"""R1 and R2: deduplicate, hold for late rows, release in time order."""
from noc.config import HOLD_SEC


class Cleaner:
    def __init__(self):
        self.slots = {}       # ts -> {cell: (seq, bytes, avail, prb)}
        self.newest = 0
        self.duplicates = 0
        self.late_dropped = 0

    def add(self, cell, ts, seq, counter, avail, prb):
        """Store one row. Return the rows that are now final."""
        if ts < self.newest - HOLD_SEC:
            self.late_dropped += 1
            return []
        slot = self.slots.setdefault(ts, {})
        old = slot.get(cell)
        if old is not None:
            self.duplicates += 1
        if old is None or seq > old[0]:          # R1: highest ingest_seq wins
            slot[cell] = (seq, counter, avail, prb)
        if ts <= self.newest:
            return []
        self.newest = ts                         # time moved on, release old slots
        return self._release(ts - HOLD_SEC)

    def flush(self):
        return self._release(float("inf"))

    def _release(self, before):
        out = []
        for ts in sorted(t for t in self.slots if t < before):
            for cell, row in self.slots.pop(ts).items():
                out.append((cell, ts) + row[1:])
        return out
