"""One process: cleans and converts the rows of its own sites."""
from noc.cleaner import Cleaner
from noc.config import site_of
from noc.traffic import Traffic


def run_worker(inbox, outbox):
    cleaner, traffic = Cleaner(), Traffic()

    def emit(rows):
        if rows:
            outbox.put(("rows", [
                (cell, ts, site_of(cell), traffic.volume(cell, counter), prb, avail)
                for cell, ts, counter, avail, prb in rows
            ]))

    while True:
        batch = inbox.get()
        if batch is None:           # end of file
            break
        ready = []
        for row in batch:
            ready.extend(cleaner.add(*row))
        emit(ready)
    emit(cleaner.flush())
    outbox.put(("done", (cleaner.duplicates, cleaner.late_dropped)))
