"""
Peer parameters, estimated passively (doc/protokolle/AX25_GEGENSTATION_PARAMETER.md, R43, KOORDINATION>AX25-59).

The measuring side of DEV-AX25: one LinkMeter per link of ours (AX25Conn) listens to the link's frames - nothing
is sent for it - and keeps samples in memory. Once when the link ends, and at most every WRITE_EVERY_S on a long
link, the link hands a record (format of UserDB/peer_params.py, version 1) to the outbox. The core tasker drains
the outbox and gives each record to PeerParamsStore.put_link() (DEV-UserDB), which merges it in one DB
transaction (peer_params_update). The port thread never touches the DB (spec 5).

Estimators (spec 3), each O(1) per frame:
    t1      3.1 a: two consecutive polls of the peer (command with P) that we both answered with RNR F (we are busy)
    resp    3.2: our I frame without P (the last frame we sent) -> the first frame of the peer that acknowledges it;
            weight 1 with the 'ptt' TX confirmation of its end (on_frame_transmitted), else 0.5 (queue time in it)
    t3      3.3: a poll of the peer (RR/RNR command with P) with nothing outstanding on either side and us not busy:
            time since the last frame on the link (either side); not when that last frame was a poll of the peer
            (then it is its T1 repeat)
    n2      3.4: the peer ends the link (DISC, DM, SABM/SABME) right after a run of >= N2_MIN_RUN polls spaced like
            a timer (each gap <= N2_GAP_MAX_S and within N2_GAP_SPREAD of the first) with no other frame of the
            peer in between; sample = number of those polls (a lower bound: polls lost on the way are not counted).
            Never from a run we answered with RNR F (the peer got our final: its own busy limit) and never after our
            own DISC/DM
    maxframe_min, paclen_min (3.5): outstanding I frames of the peer for its in-sequence I frame (N(S) - our last
            N(R) sent + 1), largest I field
    modulo, dama, sw, xid (3.6): link modulus, dama_hint of the peer's frames, the first station ID/SID or a known
            banner in its first I data (at most SW_SCAN_BYTES are looked at, nothing else of the QSO is kept),
            the decoded XID of the peer (AX25Conn.xid_peer)
General rules (spec 3): no timer sample on a digipeated link; a timer sample is dropped when we sent anything else
between its two frames, or - on a radio port - when a third station was heard between them (CSMA wait in it; the
port counts every frame it hears except our own heard back, AX25Port._note_heard -> heard_seq); out of the plausible range (spec 3.7) it is dropped.
Samples use the monotonic clock, time stamps in the record wall time (spec 7). No Tk, no I/O, never raises into
the RX/TX path.
"""
import collections
import logging
import re
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.stat_batch import holding as stat_batch_holding

RECORD_VER = 1
PARAMS = ('t1', 'resp', 't3', 'n2')
RANGES = {'t1': (0.5, 300.0), 'resp': (0.0, 30.0), 't3': (10.0, 3600.0), 'n2': (1, 50)}
RING_LEN = 32
SW_MAX = 40
SW_SCAN_BYTES = 1024            # first I data of the peer looked at for its station ID / banner
WRITE_EVERY_S = 600.0           # spec 5: at most every 10 min on a long link
N2_MIN_RUN = 3
N2_GAP_MAX_S = 60.0
N2_GAP_SPREAD = 0.5             # each gap within +-50 % of the first gap of the run
OUTBOX_MAX = 500
DRAIN_MAX = 50                  # records per core tasker round
DRAIN_BUDGET_S = 0.2            # ... and at most this long (a locked DB must not hold the core tasker, CORE>AX25-39)
WRITER_INTERVAL_S = 1.0         # R48: the writer thread looks into the outbox this often (the tasker did every 1 s)
EXIT_FLUSH_S = 2.0              # R49: at PoPT exit the writer empties the outbox for at most this long

_POLL_FLAGS = ('RR', 'RNR', 'REJ', 'I')
_NR_FLAGS = ('I', 'RR', 'RNR', 'REJ')
_END_FLAGS = ('DISC', 'DM', 'SABM', 'SABME')

# station ID {NAME-VER-FLAGS} or BBS SID [NAME-VER-FLAGS$] alone on a line; banners of known node/BBS software
_ID_RE = re.compile(r'^[ \t]*([{\[][A-Za-z][^\s{}\[\]]{2,60}[}\]])[ \t]*(?=\n|\Z)', re.M)   # line end without '$' (R73)
_BANNER_RE = re.compile(r'\b(TheNetNode|TNN|BPQ32|BPQ|OpenBCM|FBB|JNOS|XNET|Xrouter|FlexNet)[ /\-]?(v|V)?'
                        r'([0-9][0-9A-Za-z.\-]{0,15})?')


def enabled() -> bool:
    """ switch peer_params (spec 5, default on; key db_maint_cfg.peer_params next to peer_params_max, DEV-Config).
        Read when a link starts measuring and when the core writes, never per frame. Unreadable -> on. """
    try:
        from cfg.popt_config import POPT_CFG
        return bool((POPT_CFG.get_db_maint_cfg() or {}).get('peer_params', True))
    except Exception as ex:     # noqa: a broken setting must not stop a link
        logger.debug(f'peer_params switch: {ex!r}')
        return True


def paclen_auto_on() -> bool:
    """ C4 (KOORDINATION>CORE-237): switch db_maint_cfg.peer_paclen_auto (default on), only with peer_params on.
        Read at link start, never per frame. Unreadable -> on (like enabled()) """
    try:
        from cfg.popt_config import POPT_CFG
        cfg = POPT_CFG.get_db_maint_cfg() or {}
        return bool(cfg.get('peer_params', True)) and bool(cfg.get('peer_paclen_auto', True))
    except Exception as ex:     # noqa: a broken setting must not stop a link
        logger.debug(f'peer_paclen_auto switch: {ex!r}')
        return True


def in_range(param, value) -> bool:
    lo, hi = RANGES[param]
    return value is not None and lo <= value <= hi


class LinkMeter:
    """ Measures one link. Fed by AX25Conn (rx, tx, tx_end); take() gives the record to write. """

    def __init__(self, call: str, port_id, direct: bool = True, radio: bool = True, modulo: int = 8,
                 heard=None, clock=time.monotonic, wall=time.time):
        self.call = str(call or '').upper()
        self.port_id = port_id
        self.direct = bool(direct)          # no digipeater in the path: timer samples allowed
        self.radio = bool(radio)            # shared channel: the third-station rule applies
        self.modulo = 128 if modulo == 128 else 8
        self._heard = heard if callable(heard) else (lambda: 0)
        self._clock, self._wall = clock, wall
        now = clock()
        self._started = now
        self._last_write = now
        self._written = False               # first record of the link counts the link (links 1), later parts 0
        self._first_seen = int(wall())
        self.samples = {p: [] for p in PARAMS}
        self.rejected = 0
        self.maxframe_min = None
        self.paclen_min = None
        self.dama = None
        self.sw = ''
        self._sw_scanned = 0
        self.xid = {}
        self._rx_n = 0                      # frames of the peer on this link (for the third-station count)
        self._tx_n = 0                      # frames we sent on this link
        self._last_nr_sent = 0
        self._last_any = None               # (t, 'rx'|'tx', peer poll?)
        self._last_tx = None                # dict of the last frame we sent
        self._busy_poll = None              # (t, heard mark, tx mark) of the peer poll we answered with RNR F
        self._poll_open = None              # (t, heard mark, tx mark) of the last peer poll, not answered yet
        self._run = []                      # times of the peer's polls in a row (n2)
        self._we_end = False

    # ------------------------------------------------------------------ helpers
    def _mark(self):
        """ (heard count of the port, own peer frames, frames we sent) now """
        try:
            heard = int(self._heard() or 0)
        except Exception:       # noqa: a port without the counter: no third-station rule
            heard = 0
        return heard, self._rx_n, self._tx_n

    def _quiet_since(self, mark, own_tx=0) -> bool:
        """ since mark: no third station heard (radio port) and we sent at most own_tx frames """
        heard, rx_n, tx_n = self._mark()
        if self._tx_n - mark[2] > own_tx:
            return False
        if self.radio and heard:          # heard 0: the port has no counter, no third-station rule
            foreign = (heard - mark[0]) - (rx_n - mark[1])
            if foreign > 0:
                return False
        return True

    def _sample(self, param, value, weight=1.0):
        if value is None or not in_range(param, value):
            self.rejected += 1
            return
        ring = self.samples[param]
        ring.append([round(float(value), 3) if param != 'n2' else int(value), 1.0 if weight >= 1.0 else 0.5,
                     int(self._wall()), 0])
        if len(ring) > RING_LEN:
            del ring[0]

    # ------------------------------------------------------------------ frames
    def rx(self, flag: str, cmd: bool, pf: bool, ns=None, nr=None, info: bytes = b'', vr=None, dama=None,
           ours_open: bool = False, theirs_open: bool = False, busy: bool = False):
        """ a frame of the peer on this link (after the modulo decode). vr: our V(R) before the frame is handled;
            ours_open: we have unacknowledged I frames; theirs_open: we have not acknowledged all of its I frames;
            busy: we are busy (we answer its polls with RNR). theirs_open is also set when V(R) is not the last
            N(R) we sent. """
        try:
            self._rx(flag, cmd, pf, ns, nr, info, vr, dama, ours_open, theirs_open, busy)
        except Exception as ex:     # noqa: never into the RX path
            logger.debug(f'peer_params rx: {ex!r}')

    def _rx(self, flag, cmd, pf, ns, nr, info, vr, dama, ours_open, theirs_open, busy):
        now = self._clock()
        self._rx_n += 1
        if dama is not None:
            self.dama = bool(dama) or bool(self.dama)
        poll = bool(cmd and pf and flag in _POLL_FLAGS)
        timers = self.direct
        # resp (3.2): the first frame of the peer after our I without P that was the last frame we sent
        last = self._last_tx
        if last is not None and last['flag'] == 'I' and not last['pf']:
            if timers and flag in _NR_FLAGS and nr is not None and (nr - last['ns'] - 1) % self.modulo \
                    < self.modulo // 2 and self._quiet_since(last['mark']):
                self._sample('resp', now - last['t'], 1.0 if last['confirmed'] else 0.5)
            self._last_tx = None
        if flag == 'I':
            size = len(info or b'')
            if size:
                self.paclen_min = max(self.paclen_min or 0, size)
                self._scan_sw(info)
            if ns is not None and vr is not None and ns == vr:
                out = (ns - self._last_nr_sent) % self.modulo + 1
                if out <= (7 if self.modulo == 8 else 127):
                    self.maxframe_min = max(self.maxframe_min or 0, out)
        # n2 (3.4): the peer ends the link right after a run of timer polls
        if flag in _END_FLAGS:
            self._n2_end(now)
            self._run = []
        elif poll:
            self._run.append(now)
        else:
            self._run = []
        if poll and timers:
            prev_any = self._last_any
            # t1 (3.1 a): two polls in a row both answered with RNR F
            bp = self._busy_poll
            if busy and bp is not None and self._quiet_since(bp[1], own_tx=1):
                self._sample('t1', now - bp[0])
            self._busy_poll = None          # this poll starts the next sample only once we answer it with RNR F
            theirs_open = theirs_open or (vr is not None and vr != self._last_nr_sent)
            # t3 (3.3): idle poll, nothing outstanding, not a repeat of its own poll
            if (flag in ('RR', 'RNR') and not busy and not ours_open and not theirs_open and prev_any is not None
                    and not prev_any[2] and self._quiet_since(prev_any[3])):
                self._sample('t3', now - prev_any[0])
            self._poll_open = (now, self._mark())
        elif not poll:
            self._busy_poll = None
            self._poll_open = None
        self._last_any = (now, 'rx', poll, self._mark())

    def _n2_end(self, now):
        run = self._run
        if not self.direct or self._we_end or len(run) < N2_MIN_RUN:
            return
        gaps = [b - a for a, b in zip(run, run[1:])]
        first = gaps[0]
        if first <= 0 or any(g > N2_GAP_MAX_S or abs(g - first) > N2_GAP_SPREAD * first for g in gaps):
            return
        if now - run[-1] > 1.5 * max(gaps) + 2.0:
            return              # the end came later than the next timer run out: not the poll run ending
        self._sample('n2', len(run))

    def tx(self, flag: str, cmd: bool, pf: bool, ns=None, nr=None, frame=None):
        """ a frame of ours on this link, as it goes to the TNC (after nr_at_tx) """
        try:
            now = self._clock()
            self._tx_n += 1
            if flag in _NR_FLAGS and nr is not None:
                self._last_nr_sent = int(nr)
            if flag == 'RNR' and pf and not cmd:
                self._run = []          # n2 (3.4): the peer got our final, a busy run is never N2 (PP>AX25-66)
            elif flag in ('DISC', 'DM'):
                self._run = []
                self._we_end = True     # the link ends from our side: its DISC/DM/UA after it is no N2
            if flag == 'RNR' and pf and not cmd and self._poll_open is not None:
                # our busy answer to its poll: the poll may start a T1 sample (only this answer between, 3.1 a)
                t, mark = self._poll_open
                self._busy_poll = (t, (mark[0], mark[1], self._tx_n - 1))
            elif not (flag in ('RR', 'RNR', 'REJ') and pf and not cmd):
                self._busy_poll = None
            self._poll_open = None
            self._last_tx = {'flag': flag, 'pf': bool(pf), 'ns': ns, 't': now, 'confirmed': False,
                             'frame': frame, 'mark': self._mark()}
            self._last_any = (now, 'tx', False, self._mark())
        except Exception as ex:     # noqa: never into the TX path
            logger.debug(f'peer_params tx: {ex!r}')

    def tx_end(self, frame_id, t_end_wall):
        """ 'ptt' TX confirmation (AX25Conn.on_frame_transmitted): our last frame left the transmitter then """
        last = self._last_tx
        if last is None or frame_id is None or getattr(last.get('frame'), 'tx_frame_id', None) != frame_id:
            return          # the driver numbers the frame after we saw it go out: compare on the frame itself
        try:
            last['t'] = self._clock() - (self._wall() - float(t_end_wall))
            last['confirmed'] = True
        except (TypeError, ValueError):
            pass        # a broken time: the sample stays marked (queue time in it), as without confirmation

    def _scan_sw(self, info):
        if self.sw or self._sw_scanned >= SW_SCAN_BYTES:
            return
        chunk = bytes(info[:SW_SCAN_BYTES - self._sw_scanned])
        self._sw_scanned += len(chunk)
        text = chunk.decode('latin-1').replace('\r', '\n')
        hit = _ID_RE.search(text)
        if hit:
            self.sw = hit.group(1)[1:-1][:SW_MAX]
            return
        hit = _BANNER_RE.search(text)
        if hit:
            self.sw = ''.join(g for g in (hit.group(1), ' ' if hit.group(3) else '', hit.group(3) or ''))[:SW_MAX]

    # ------------------------------------------------------------------ record
    def due(self) -> bool:
        """ a part record is due on a long link (spec 5: at most every WRITE_EVERY_S) """
        return self._clock() - self._last_write >= WRITE_EVERY_S and any(self.samples.values())

    def take(self, final: bool = False, xid=None) -> dict:
        """ the record of what was measured since the last take (UserDB/peer_params format, version 1); the samples
            go with it. The first record of a link counts it (links 1), later parts are links 0 (merge_records).
            None when nothing worth writing (no frame of the peer on a link never written). """
        if xid:
            self.xid = {k: v for k, v in dict(xid).items() if k != 'unknown' and isinstance(v, (bool, int, float))}
        if not self._written and not self._rx_n:
            return None
        now_wall = int(self._wall())
        rec = {'ver': RECORD_VER, 'call': self.call, 'port': self.port_id, 'first_seen': self._first_seen,
               'last_seen': now_wall, 'links': 0 if self._written else 1,
               'samples': {p: [list(s) for s in self.samples[p]] for p in PARAMS},
               'maxframe_min': self.maxframe_min, 'paclen_min': self.paclen_min, 'modulo': self.modulo,
               'dama': self.dama, 'xid': dict(self.xid), 'sw': self.sw}
        self._written = True
        self._last_write = self._clock()
        self._first_seen = now_wall
        self.samples = {p: [] for p in PARAMS}
        return rec


# ---------------------------------------------------------------------- outbox (port thread -> core tasker)
_OUTBOX = collections.deque(maxlen=OUTBOX_MAX)


def submit(rec):
    """ port thread: hand a record over (deque append is thread safe); the oldest goes when the outbox is full """
    if rec:
        _OUTBOX.append(rec)


def pending() -> int:
    return len(_OUTBOX)


def drain(store, limit: int = DRAIN_MAX, budget_s: float = DRAIN_BUDGET_S, clock=time.monotonic) -> int:
    """ core tasker: write up to limit records with store.put_link(); without a store (DB off, store not started)
        they are dropped - measuring costs nothing then and the outbox never grows; so they are with the switch off
        (records of links that were measuring when it went off). Stops after budget_s; the rest waits for the next
        round. Returns records handled. """
    n = 0
    put = getattr(store, 'put_link', None)
    closed = bool(getattr(store, 'closed', False)) or not enabled()     # switched off: the rest is dropped
    end = clock() + budget_s
    while _OUTBOX and n < limit and (n == 0 or clock() < end):
        try:
            rec = _OUTBOX.popleft()
        except IndexError:
            break
        n += 1
        if put is None or closed:
            continue
        try:
            put(rec)
        except Exception as ex:     # noqa: a store error must not stop the core tasker
            logger.warning(f'peer_params: put_link {rec.get("call")} port {rec.get("port")}: {ex!r}')
    return n


# ---------------------------------------------------------------------- writer thread (R48, KOORDINATION>AX25-74)
class PeerParamsWriter:
    """ Writes the outbox in its own thread, not in the core tasker. In the U3 run (TESTBBS>KOORDINATION-108)
        _peer_params_task took up to 2.26 s: the time budget of drain() is checked between records, but ONE
        put_link waits for the DB lock (a BBS mail being stored, an index build, the first write creating the
        table), and the core tasker skipped up to 11 tasks after it. With the writer running the task does nothing
        (writer_running()); if the thread cannot start or ends, the tasker drains as before. Like
        core/conn_hist_worker. get_store: callable -> the PeerParamsStore or None (read at every round). """

    def __init__(self, get_store, interval: float = WRITER_INTERVAL_S):
        self._get_store = get_store
        self._interval = float(interval)
        self._stop = threading.Event()
        self._thread = None
        self._flush_s = 0.0             # stop(): 0 = one last portion; > 0 = the whole outbox, at most this long

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self.running:
            return True
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name='PeerParamsWriter', daemon=True)
        self._thread.start()
        return True

    def stop(self, timeout: float = 2.0, flush_s: float = 0.0):
        """ ends the thread. Before it ends it writes one last portion of the outbox (DRAIN_MAX records or
            DRAIN_BUDGET_S, H48-CORE-5 a), with flush_s > 0 the whole outbox for at most flush_s: at PoPT exit
            popt_core stops it after the ports closed and before the store closes (R49), so the records of the
            links ending at the exit are written too. Still busy after timeout (DB slow): the thread is kept,
            running stays True until it has ended, so the core tasker does not write next to it (H48-CORE-5 c) """
        self._flush_s = max(0.0, float(flush_s or 0.0))
        self._stop.set()
        thread = self._thread
        if thread is None:
            return
        thread.join(timeout)
        if thread.is_alive():
            logger.warning(f'peer_params: writer still busy after {timeout} s (database slow)')
            return
        if self._thread is thread:
            self._thread = None

    def round(self) -> int:
        """ one round: the whole outbox, in portions of DRAIN_MAX; stops early when asked to """
        n = 0
        if stat_batch_holding():
            return 0                # PRIO 164 S3: the StatBatch writes the outbox at its flush (batch_drain)
        while pending() and not self._stop.is_set():
            store = self._get_store() if callable(self._get_store) else None
            done = drain(store)
            n += done
            if not done:
                break
        return n

    def _run(self):
        try:
            while not self._stop.wait(self._interval):
                try:
                    self.round()
                except Exception as ex:     # noqa: the thread goes on
                    log_throttled(logger, logging.ERROR, 'peer_params_writer',
                                  f'peer_params: writer failed: {ex!r}', exc_info=True)
            self._last_portion()
        finally:
            if not self._stop.is_set():
                logger.error('peer_params: writer ended unexpectedly, the core tasker writes again')


    def _last_portion(self):
        """ asked to stop: one last portion (bounded like a tasker round), or with _flush_s the whole outbox
            until that time is up (R49: PoPT exit); the store is still open """
        end = time.monotonic() + self._flush_s
        try:
            while pending():
                store = self._get_store() if callable(self._get_store) else None
                if not drain(store) or time.monotonic() >= end:
                    break
        except Exception as ex:     # noqa: shutdown goes on
            logger.warning(f'peer_params: last write at stop failed: {ex!r}')
        left = pending()
        if left and self._flush_s:
            logger.warning(f'peer_params: {left} records not written at exit (database slow)')


def batch_drain(get_store, budget_s: float = 1.0, clock=time.monotonic) -> int:
    """ PRIO 164 S3: the StatBatch's source (inside its one transaction): the outbox in portions of DRAIN_MAX,
        at most budget_s (the DB lock is held meanwhile; the rest waits for the next flush) """
    n, end = 0, clock() + budget_s
    while pending() and clock() < end:
        store = get_store() if callable(get_store) else None
        done = drain(store, clock=clock)
        n += done
        if not done:
            break
    return n


_WRITER = [None]
_WRITER_LOCK = threading.Lock()


def start_writer(get_store):
    """ popt_core: start the writer thread; None (the core tasker writes as before) when it cannot start.
        A writer that runs already is kept and returned: one writer only, else two threads write and the order
        per peer is lost (Testwache H48-CORE-5) """
    with _WRITER_LOCK:
        running = _WRITER[0]
        if running is not None and running.running:
            return running
        writer = PeerParamsWriter(get_store)
        try:
            writer.start()
        except Exception as ex:     # noqa: never stops the core start
            logger.error(f'peer_params: writer not started, the core tasker writes: {ex!r}')
            return None
        _WRITER[0] = writer
        return writer


def stop_writer(timeout: float = 2.0, flush_s: float = 0.0):
    """ ends the writer (flush_s: see PeerParamsWriter.stop); one still busy after timeout stays registered
        (writer_running() True) until its thread has ended, so the core tasker never writes next to it
        (H48-CORE-5 c) """
    with _WRITER_LOCK:
        writer = _WRITER[0]
    if writer is None:
        return
    writer.stop(timeout, flush_s=flush_s)
    with _WRITER_LOCK:
        if _WRITER[0] is writer and not writer.running:
            _WRITER[0] = None


def writer_running() -> bool:
    writer = _WRITER[0]
    return writer is not None and writer.running
