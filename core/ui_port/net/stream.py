"""
S3.1 (fern_gui.md §6): the event stream of one login of the gui listener.

    collector = Collector()                         # one thread 'gui-events' for every login
    stream = EventStream(core, client_id, role, collector)
    answer = stream.wait(seq, wait_s)               # in the HTTP thread of the event connection

- The subscription on the core's bus belongs to the collector thread: it drains every stream's subscription (a
  try per stream: one broken stream never stops the others) and writes into the stream's ring. A long poll only
  waits on a Condition - it never holds the bus, and a slow reader fills only its own ring (overflow: resync).
- Sequence numbers per stream from 1, without gaps, never reset while the login lives.
- The tail: events stay TAIL_S after their delivery (at most QUEUE_MAX); an older or a future seq gets
  {'resync': True, 'seq': last}.
- Bundles: the answer comes at the latest BUNDLE_S after the first new event; job_done and resync end it at once.
- versions: the current version of every snapshot the role may see and that is not local_only. Never values of
  snapshots in the bundle (O8).
"""
import logging
import threading
import time
from collections import deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.clients import registry
from core.ui_port.events import QUEUE_MAX
from core.ui_port.net import BUNDLE_S, TAIL_S, WAIT_DEFAULT_S, WAIT_MAX_S, WAIT_MIN_S
from core.ui_port.net.size_guard import cut_events, result_lost
from core.ui_port.roles import rank

URGENT = frozenset(('job_done', 'resync'))
COLLECT_INTERVAL = 0.02         # seconds between two rounds of the collector


class Collector:
    """ the thread that owns the bus subscriptions of every gui login """

    def __init__(self, interval: float = COLLECT_INTERVAL):
        self.interval = float(interval)
        self._streams = ()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._jobs = ()
        self.thread = threading.Thread(target=self._run, name='gui-events', daemon=True)
        self.thread.start()

    def add(self, stream):
        with self._lock:
            self._streams = self._streams + (stream,)

    def remove(self, stream):
        with self._lock:
            self._streams = tuple(s for s in self._streams if s is not stream)

    def run_in_thread(self, fnc):
        """ runs fnc() in the collector thread and returns its result (the subscription's owner must be it) """
        box = {}
        done = threading.Event()
        with self._lock:
            self._jobs = self._jobs + ((fnc, box, done),)
        if not done.wait(5.0):
            raise RuntimeError('gui-events thread does not answer')
        if 'error' in box:
            raise box['error']
        return box.get('result')

    def _run_jobs(self):
        with self._lock:
            jobs, self._jobs = self._jobs, ()
        for fnc, box, done in jobs:
            try:
                box['result'] = fnc()
            except Exception as ex:     # noqa: BLE001 - handed to the caller
                box['error'] = ex
            done.set()

    def _run(self):
        while not self._stop.is_set():
            self._run_jobs()
            for stream in self._streams:
                try:
                    stream.collect()
                except Exception as ex:     # noqa: BLE001 - one stream never stops the others
                    log_throttled(logger, logging.ERROR, ('gui_events_collect', ex.__class__.__name__),
                                  f'GUI listener: events of {stream.client_id} not collected '
                                  f'({ex.__class__.__name__})', exc_info=True)
            self._stop.wait(self.interval)
        self._run_jobs()

    def stop(self):
        self._stop.set()
        self.thread.join(timeout=2)


class EventStream:
    def __init__(self, core, client_id: str, role: str, collector: Collector, clock=None,
                 tail_s: float = TAIL_S, maxlen: int = QUEUE_MAX, bundle_s: float = BUNDLE_S):
        self.core = core
        self.client_id = client_id
        self.role = role
        self.clock = clock or time.monotonic     # the tail's time (tests set it); waits use time.monotonic
        self.tail_s = float(tail_s)
        self.maxlen = int(maxlen)
        self.bundle_s = float(bundle_s)
        self.seq = 0
        self._ring = deque()            # [seq, time, kind, fields]
        self._delivered = 0             # highest seq given to the client
        self._delivered_at = deque()    # (seq, time) of the answers
        self._cond = threading.Condition()
        self.closed = False
        self._collector = collector
        events = getattr(core, 'ui_events', None)
        if events is None:
            raise RuntimeError('the core has no UI event bus')
        rec = registry(core).get(client_id)
        if rec is None:
            raise RuntimeError(f'{client_id}: not registered')

        def subscribe():
            return events.subscribe(self._on_event, name=f'{client_id}:gui', client=client_id, role=rec.role,
                                    origin=rec.origin, record=rec)       # PRIO 137: admin plain (secret_gate)
        self._sub = collector.run_in_thread(subscribe)
        collector.add(self)

    # ------------------------------------------------------------------ collector side
    def collect(self):
        sub = self._sub
        if sub is not None and sub.has_work():
            sub.drain()

    shape = None        # §5.3: shape(kind, fields) -> (kind, fields), set by GuiApi for a login with caps 'parts'

    def _on_event(self, kind: str, fields: dict):
        shape = self.shape
        if shape is not None:
            try:
                kind, fields = shape(kind, fields)      # once, before the tail: a repeat gets the same transfer
            except Exception:       # noqa: BLE001  never a large result unshaped: a job_done fails, others as they are
                log_throttled(logger, logging.ERROR, ('gui_stream_shape', kind), 'GUI stream: shape failed',
                              exc_info=True)
                if kind == 'job_done' and isinstance(fields, dict) and fields.get('result') is not None:
                    fields = dict(fields, **result_lost(fields, 'result not delivered'))
        with self._cond:
            if self.closed:
                return
            self.seq += 1
            self._ring.append([self.seq, time.monotonic(), kind, fields])
            while len(self._ring) > self.maxlen:
                self._ring.popleft()        # not yet delivered: the client gets resync (its seq is too old)
            self._cond.notify_all()

    def wake(self):
        with self._cond:
            self._cond.notify_all()

    # ------------------------------------------------------------------ the long poll
    def _trim(self, now: float):
        """ lock held: events delivered longer than tail_s ago go """
        limit = 0
        while self._delivered_at and now - self._delivered_at[0][1] > self.tail_s:
            limit = self._delivered_at.popleft()[0]
        while self._ring and self._ring[0][0] <= limit:
            self._ring.popleft()

    def _resync_needed(self, seq: int) -> bool:
        if seq > self.seq:
            return True
        first = self._ring[0][0] if self._ring else self.seq + 1
        return seq < first - 1

    def wait(self, seq, wait_s=None, still_bound=None) -> dict:
        """ every event after seq, in order: {'seq', 'events', 'versions'}; {'resync': True, 'seq'} when seq is not
        in the tail. Waits up to wait_s for a first event, then up to bundle_s for more (job_done/resync: at once).
        still_bound(): False ends the wait (the event connection was taken away) """
        seq = int(seq)
        wait_s = WAIT_DEFAULT_S if wait_s is None else max(WAIT_MIN_S, min(WAIT_MAX_S, float(wait_s)))
        start = time.monotonic()
        with self._cond:
            self._trim(self.clock())
            if self._resync_needed(seq):
                return {'resync': True, 'seq': self.seq}
            end = start + wait_s
            while self.seq <= seq and not self.closed:
                left = end - time.monotonic()
                if left <= 0 or (still_bound is not None and not still_bound()):
                    break
                self._cond.wait(min(left, 0.5))
            if self.seq > seq and not self.closed:
                first_t = next(e[1] for e in self._ring if e[0] > seq) if self._ring and self._ring[-1][0] > seq \
                    else time.monotonic()
                bundle_end = min(end, first_t + self.bundle_s)
                while not self.closed and not any(e[2] in URGENT for e in self._ring if e[0] > seq):
                    left = bundle_end - time.monotonic()
                    if left <= 0:
                        break
                    self._cond.wait(left)
            if self._resync_needed(seq):            # the ring overflowed while we waited
                return {'resync': True, 'seq': self.seq}
            # TW-P147-1: at most size_guard.EVENTS_BYTES per answer, the rest with the next request
            events = cut_events({'seq': e[0], 'kind': e[2], 'f': e[3]} for e in self._ring if e[0] > seq)
            last = events[-1]['seq'] if events else seq
            if last > self._delivered:
                self._delivered = last
                self._delivered_at.append((last, self.clock()))
        return {'seq': last, 'events': events, 'versions': self.versions()}

    def versions(self) -> dict:
        """ {name: version} of the snapshots this role may see (not local_only, role high enough) """
        from core.ui_port.queries import SNAPSHOTS
        snaps = getattr(self.core, 'ui_snapshots', None)
        out = {}
        if snaps is None:
            return out
        mine = rank(self.role)
        for name, q in list(SNAPSHOTS.items()):
            if rank(q.role) > mine or getattr(q, 'secret_result', False) or (
                    q.local_only and _net_refused(q, self.role)):
                continue
            try:
                out[name] = int(snaps.get(name)[0])
            except Exception:       # noqa: BLE001 - a snapshot not built yet has no version
                out[name] = 0
        return out

    # ------------------------------------------------------------------ end
    def close(self):
        with self._cond:
            self.closed = True
            self._cond.notify_all()
        self._collector.remove(self)
        sub, self._sub = self._sub, None
        events = getattr(self.core, 'ui_events', None)
        if sub is not None and events is not None:
            events.unsubscribe(sub)


def _net_refused(q, role) -> bool:
    """ S4: a local_only snapshot is open to a network admin but for the core's table (net_admin) """
    from core.ui_port import net_admin
    return bool(net_admin.refusal(q, 'net', role, probe=True))
