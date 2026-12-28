"""
TX confirmation from the radio's PTT line on a GPIO input (R79 S2, KOORDINATION>DIREWOLF-34, SECURITY>DIREWOLF-33;
spec doc/protokolle/TX_BESTAETIGUNG.md section 7b). Port setting parm_tx_confirm 'gpio' (edge_service.ptt_gpio_cfg).

The port tells the tracker every frame it writes to its TNC (expect), as with the source 'ptt'. The PTT input gives
the confirmed changes of the line with the kernel's time stamp (edge_service.edge_ptt_changes). There are no frame
lines, so frames are matched by time only, and nothing is guessed:

- PTT on at t_on: every frame written before t_on that waits is on the air in this transmission.
- PTT off at t_off: those frames are sent, t_end = t_off, source 'gpio' (or 'gpio_poll': input without edges).
  A transmission much shorter than the air time of its frames (less than half) cannot have carried them: all of
  them get 'none' and count as a failure.
- A frame written while PTT is on (t_on <= written < t_off) may or may not be in that transmission: 'none'.
- Frames past their time limit get 'none'. MAX_FAIL failures in a row switch the tracker off until the port
  restarts; lost changes (the ring ran over) end the running transmission with 'none'.
- A transmission of another source (a beacon of the TNC, a digipeat) before our frames can at most confirm them a
  little early. That is never earlier than today's behaviour (T1 from handing over).

Pure: no thread, no I/O of its own; the reader is a callable. Python >= 3.8, Tk-free.
"""
import threading
import time
from collections import deque
from typing import Callable, List, Optional

from cfg.logger_config import logger
from core.ext_process.tx_confirm import (BASE_TIMEOUT_S, MAX_FAIL, MAX_PENDING, SOURCE_NONE, Confirm)

SOURCE_GPIO = 'gpio'
SOURCE_GPIO_POLL = 'gpio_poll'
SHORT_FACTOR = 0.5          # a transmission shorter than this part of its frames' air time did not carry them


class _Item:
    __slots__ = ('frame_id', 'since', 'deadline', 'airtime', 'on_air')

    def __init__(self, frame_id, since, deadline, airtime):
        self.frame_id = frame_id
        self.since = since
        self.deadline = deadline
        self.airtime = airtime
        self.on_air = False


class GpioTxConfirm:
    """ one tracker per port. reader(since) -> (changes [(on, t)], edges, lost, source) or None (input gone) """

    def __init__(self, reader: Callable, channel: int = 0, name: str = '',
                 clock: Callable[[], float] = time.monotonic, base_timeout_s: float = BASE_TIMEOUT_S,
                 max_fail: int = MAX_FAIL):
        self.channel = int(channel)
        self.name = name
        self._reader = reader
        self._clock = clock
        self._base = float(base_timeout_s)
        self._max_fail = int(max_fail)
        self._lock = threading.Lock()
        self._pending = deque()
        self._out = []
        self._fails = 0
        self._n = 0                 # changes of the input read so far
        self._on_t = None           # PTT on since (time.monotonic()), None = off
        self._source = SOURCE_GPIO
        self._started = False       # the first read only takes the count (changes before the start are old)
        self.enabled = True
        self.stats = dict(gpio=0, none=0, short=0, during=0, lost=0, stray=0)

    # ------------------------------------------------------------------ input
    def _pull(self):
        """ under the lock: the new changes of the PTT input """
        if not self.enabled:
            return
        try:
            got = self._reader(self._n)
        except Exception as ex:     # noqa: BLE001  a broken reader: no confirmation, today's behaviour
            logger.debug(f"TX confirmation {self.name}: PTT input: {ex!r}")
            got = None
        if got is None:
            self._off('PTT input gone')
            return
        changes, edges, lost, source = got
        self._source = SOURCE_GPIO_POLL if source == SOURCE_GPIO_POLL else SOURCE_GPIO
        self._n = int(edges)
        if not self._started:
            self._started = True
            last = list(changes)[-1:] if changes else []
            self._on_t = last[0][1] if last and last[0][0] else None
            return
        if lost:
            self.stats['lost'] += 1
            self._end_unknown()
        for on, t in changes:
            if on:
                self._ptt_on(t)
            else:
                self._ptt_off(t)

    def _ptt_on(self, t: float):
        if self._on_t is not None:
            return
        self._on_t = t
        for item in self._pending:
            if not item.on_air and item.since < t:
                item.on_air = True

    def _ptt_off(self, t: float):
        t_on, self._on_t = self._on_t, None
        if t_on is None:
            self.stats['stray'] += 1
            return
        done = [it for it in self._pending if it.on_air]
        during = [it for it in self._pending if not it.on_air and t_on <= it.since < t]
        if not done and not during:
            return                  # a transmission of another source (beacon, digipeat, another client)
        self._pending = deque(it for it in self._pending if it not in done and it not in during)
        for item in during:         # written while on the air: in this transmission or not - never guessed
            self._none(item)
            self.stats['during'] += 1
        if not done:
            return
        need = sum(it.airtime for it in done)
        if need > 0.0 and (t - t_on) < SHORT_FACTOR * need:
            self.stats['short'] += 1
            for item in done:
                self._none(item)
            self._failed()
            return
        for item in done:
            self._out.append(Confirm(item.frame_id, t, self._source))
        self.stats['gpio'] += len(done)
        self._fails = 0

    def _end_unknown(self):
        """ changes were lost: the frames on the air get 'none', the line state comes with the next change """
        for item in [it for it in self._pending if it.on_air]:
            self._pending.remove(item)
            self._none(item)
        self._on_t = None

    # ------------------------------------------------------------------ results
    def _none(self, item: _Item):
        self._out.append(Confirm(item.frame_id, None, SOURCE_NONE))
        self.stats['none'] += 1

    def _failed(self):
        self._fails += 1
        if self._fails >= self._max_fail:
            self._off(f"{self._fails} transmissions without a clean match in a row")

    def _off(self, why: str):
        if not self.enabled:
            return
        self.enabled = False
        logger.info(f"TX confirmation {self.name}: {why} - off until the port restarts (T1 as before)")
        while self._pending:
            self._none(self._pending.popleft())
        self._on_t = None

    def reset(self):
        """ port restart: switched on, nothing pending (the caller dropped its frames); old changes are skipped """
        with self._lock:
            self._pending.clear()
            self._out = []
            self._fails = 0
            self._on_t = None
            self._started = False
            self.enabled = True

    def expect(self, frame_id, frame_bytes: bytes, airtime_s: float = 0.0, modulo: int = 8) -> bool:
        """ the port wrote this frame to its TNC. False = no confirmation will come (tracker off, too many
            waiting): the caller keeps today's behaviour for it """
        now = self._clock()
        with self._lock:
            self._pull()
            if not self.enabled or len(self._pending) >= MAX_PENDING:
                return False
            airtime = max(0.0, float(airtime_s or 0.0))
            start = max(now, self._pending[-1].deadline - self._base) if self._pending else now
            self._pending.append(_Item(frame_id, now, start + self._base + 2.0 * airtime, airtime))
            return True

    def pop_confirms(self, now: Optional[float] = None) -> List[Confirm]:
        """ port thread: the confirmations since the last call, frames past their time limit as 'none' """
        now = self._clock() if now is None else now
        with self._lock:
            self._pull()
            late = [it for it in self._pending if it.deadline <= now]
            for item in late:
                self._pending.remove(item)
                self._none(item)
            if any(it.on_air for it in late):
                self._failed()              # PTT on, but the end never came in time (stuck line)
            out, self._out = self._out, []
        return out

    def is_waiting(self, frame_id) -> Optional[bool]:
        """ True: written, PTT not yet on since; False: on the air, end not yet confirmed; None: not known here """
        with self._lock:
            if not self.enabled:
                return None
            for item in self._pending:
                if item.frame_id == frame_id:
                    return not item.on_air
            return None

    def waiting_ids(self) -> list:
        with self._lock:
            if not self.enabled:
                return []
            return [it.frame_id for it in self._pending if not it.on_air]

    def pending(self) -> int:
        with self._lock:
            return len(self._pending)
