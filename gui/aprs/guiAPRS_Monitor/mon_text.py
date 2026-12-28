"""
APRS monitor text over the S2 facade (R58, KOORDINATION>APRS-56): the core writes the text of each packet
(slow query aprs.mon_text, aprs_dec.format_aprs_f_aprs_mon as before), the window only inserts it. Tk-free.

One batch is open at a time, so the texts come back in the order the packets arrived. reset() (filter change,
buffer deleted) drops what is waiting and any answer still under way.

    q = MonTextQueue(send, insert)      send(packs, done) -> job (0 = refused); done(ok, error, texts)
                                        insert(texts) in the order of the packets
    q.add(packs)                        packets that pass the monitor filter
    q.retry()                           from the tasker: the next batch (R77: one per round, never from inside an
                                        answer), a refused batch (busy, no connection yet) goes out again, a batch
                                        without answer after OPEN_MAX_S is given up
"""
import logging
import time
from collections import deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

BATCH_MAX = 200             # packets per query (the RX buffer on opening goes in several)
WAIT_MAX = 5000             # packets waiting for their text; older ones are dropped (counted)
OPEN_MAX_S = 30.0           # a batch without answer this long counts as lost (its job_done got lost)


class MonTextQueue:
    def __init__(self, send, insert, clock=time.monotonic):
        self._clock = clock
        self._since = 0.0
        self._send = send
        self._insert = insert
        self._wait = deque()
        self._open = False          # a batch is under way
        self._gen = 0               # answers of an older generation (before reset) are dropped
        self.dropped = 0

    def pending(self) -> int:
        return len(self._wait)

    def reset(self):
        self._wait.clear()
        self._gen += 1
        self._open = False

    def add(self, packs):
        for pack in packs:
            if len(self._wait) >= WAIT_MAX:
                self._wait.popleft()
                self.dropped += 1
            self._wait.append(pack)
        self._next()

    def retry(self):
        if self._open and self._clock() - self._since > OPEN_MAX_S:
            self._gen += 1              # its answer, should it still come, is dropped
            self._open = False
            log_throttled(logger, logging.WARNING, ('aprs_mon_text_lost',),
                          f"APRS-Monitor: no monitor text within {OPEN_MAX_S:.0f} s, batch given up")
        self._next()

    def _next(self):
        if self._open or not self._wait:
            return
        batch = [self._wait.popleft() for _ in range(min(BATCH_MAX, len(self._wait)))]
        gen = self._gen
        self._open = True
        self._since = self._clock()

        def done(ok, error, texts):
            if gen != self._gen:
                return                  # reset meanwhile: the new generation has its own batch
            self._open = False
            if ok and isinstance(texts, list):
                self._insert([t for t in texts if isinstance(t, str) and t])
            else:
                log_throttled(logger, logging.WARNING, ('aprs_mon_text', str(error)[:40]),
                              f"APRS-Monitor: no monitor text from the core: {error}")
            # R77: the next batch from the tasker (retry), not from inside this answer - else the opening chain
            # of batches runs in one collector drain without a Tk update in between

        job = self._send(batch, done)          # asynchronous (aprs_ui.query_then, job_done.result)
        if job:
            return
        # refused: the core's limit of open queries or no connection yet; ui_access logs the reason
        # (throttled). The batch goes out again, first, on the next retry(): order kept, WAIT_MAX bounds it
        self._open = False
        self._wait.extendleft(reversed(batch))
