"""R3: running counter to volume. Feed rows in time order per cell."""


class Traffic:
    def __init__(self):
        self.last = {}   # cell -> previous counter reading

    def volume(self, cell, counter):
        if counter is None:          # empty reading: no volume, keep the previous counter
            return None
        previous = self.last.get(cell)
        self.last[cell] = counter
        if previous is None:         # first reading counts as zero
            return 0
        if counter < previous:       # restart
            return counter
        return counter - previous
