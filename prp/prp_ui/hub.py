"""
PRIO 76 U3: PRP datagram hub - request/answer over UI frames without a connection (first use: remote GPIO of
DEV-Plan-Automation). Tk-free; one hub per core, its own worker thread (never the port thread).

Receive (port thread, rx()): only cheap tests, then a bounded queue. Hub thread (process()):
  decode -> datagram of a pair with a key (else dropped quietly) -> duplicate of a request already answered?
  then the stored answer again (no second execution) -> signature and counter (ui_sig, counter on disk before
  anything is carried out) -> service handler -> answer signed with the request counter -> burst planner.
Client (request()): stop-and-wait, at most one open request per peer; a repeat sends the very same frame
(same counter and tag) after T = 6 s + 4 s per digi + 2 x airtime, doubled with a random part, at most
RETRY_MAX repeats, each only when the burst planner finds the channel quiet.

Admission (SECURITY>PRP-23): off from the factory (prp_cfg 'ui_enabled'), and a frame is looked at only when
a service is registered for it and a key exists for the pair; anything else is dropped without an answer and
without being stored. Every error drops the frame (fail closed, B-0318), logged throttled.
Commands of services are absolute ("pin 17 = 1 for 600 s"), so even a double execution would do no harm.
"""
import logging
import random
import threading
import time
from collections import OrderedDict, deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from prp.prp_ui import frame as dgram
from prp.prp_ui.burst import BurstPlanner
from prp.prp_ui.ui_sig import norm_call

RX_QUEUE_MAX   = 64
DUP_CACHE      = 16             # answered requests kept per peer (repeat -> same answer)
# a repeated request gets the stored answer again - at most RETRY_MAX times and RETRY_BASE_S apart: a recorded
# request played back by a stranger must not make the station send without end (SECURITY>PRP-24 SOLL-A)
RETRY_MAX      = 3
RETRY_BASE_S   = 6.0
RETRY_DIGI_S   = 4.0
BAUD_DEFAULT   = 1200
AX25_UI_HEAD   = 20             # address, ctl, pid, flags, fcs (no digi)
TICK_S         = 0.2


def airtime_s(info_len: int, digis: int = 0, baud: int = BAUD_DEFAULT) -> float:
    return (AX25_UI_HEAD + 7 * int(digis) + int(info_len)) * 8.0 / max(1, int(baud))


class _Out:
    """ one UI frame waiting in a burst planner """
    __slots__ = ('own', 'peer', 'vias', 'info')

    def __init__(self, own, peer, vias, info):
        self.own, self.peer, self.vias, self.info = own, peer, tuple(vias), bytes(info)


class _Answered:
    __slots__ = ('out', 'repeats', 'last')

    def __init__(self, out, now):
        self.out, self.repeats, self.last = out, 0, now


class _Pending:
    __slots__ = ('own', 'peer', 'port_id', 'vias', 'service', 'req_id', 'counter', 'out', 'on_done',
                 'due', 'tries', 'wait')


class PRPDatagramHub:
    def __init__(self, store, send_ui, quiet_for, enabled=lambda: False, cfg=lambda: {}, clock=time.monotonic,
                 rng=random.random, baud=lambda port_id: BAUD_DEFAULT, own_calls=lambda: ()):
        """ store: ui_sig.UISigStore; send_ui(port_id, own, peer, vias, info) puts one UI frame out (PID F0);
        quiet_for(port_id) -> s; enabled() -> prp_cfg 'ui_enabled'; cfg() -> burst settings;
        own_calls() -> calls of this station (frames from them are echoes, dropped) """
        self._store = store
        self._send_ui = send_ui
        self._quiet_for = quiet_for
        self._enabled = enabled
        self._cfg = cfg
        self._clock = clock
        self._rng = rng
        self._baud = baud
        self._own_calls = own_calls
        self._lock = threading.RLock()
        self._services = {}                     # id -> (name, handler)
        self._rx = deque()
        self._planners = {}                     # port id -> BurstPlanner
        self._pending = {}                      # peer -> _Pending
        self._answered = {}                     # peer -> OrderedDict((service, id, counter, tag) -> _Answered)
        self._req_ids = {}                      # peer -> next request id
        self._thread = None
        self._stop = threading.Event()

    # ------------------------------------------------------------------ services
    def register_service(self, service_id: int, name: str, handler):
        """ handler(peer_call, data: bytes) -> answer data (bytes, <= frame.DATA_MAX); runs in the hub thread.
        The handler checks its own rights (e.g. gpio_read / gpio_sysop per call). """
        service_id = int(service_id)
        if not 0 < service_id < 256:
            raise ValueError('service id 1..255')
        with self._lock:
            self._services[service_id] = (str(name), handler)

    def unregister_service(self, service_id: int):
        with self._lock:
            self._services.pop(int(service_id), None)

    def _is_on(self) -> bool:
        try:
            return bool(self._enabled())
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_enabled', type(ex).__name__),
                          f"PRP-UI: setting not readable ({type(ex).__name__}), off")
            return False

    # ------------------------------------------------------------------ receive (port thread)
    def rx(self, port_id, conf: dict) -> bool:
        """ port thread: True when the frame was taken (queued). Nothing expensive here. """
        try:
            if not self._is_on() or str(conf.get('pid_hex', '')).lower() != '0xf0':
                return False
            info = conf.get('payload', b'')
            if not dgram.is_ui_dgram(info):
                return False
            vias = conf.get('via_calls_str_c_bit') or []
            if vias and not vias[-1][1]:
                return False                    # heard before the last digi repeated it: wait for the copy
            with self._lock:
                if len(self._rx) >= RX_QUEUE_MAX:
                    log_throttled(logger, logging.WARNING, 'prp_ui_rx_full', "PRP-UI: receive queue full, dropped")
                    return True
                self._rx.append((port_id, norm_call(conf.get('from_call_str')), norm_call(conf.get('to_call_str')),
                                 tuple(norm_call(c) for c, _h in vias), bytes(info),
                                 (conf.get('axip_add') or ('', 0))[0]))
            return True
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_rx', type(ex).__name__),
                          f"PRP-UI: receive error ({type(ex).__name__}), frame dropped")
            return False

    # ------------------------------------------------------------------ send
    def _planner(self, port_id) -> BurstPlanner:
        planner = self._planners.get(port_id)
        if planner is None:
            def send(out, _port=port_id):
                self._send_ui(_port, out.own, out.peer, out.vias, out.info)
            planner = BurstPlanner(lambda _port=port_id: self._quiet_for(_port), send, cfg=self._safe_cfg(),
                                   clock=self._clock, name=f'port {port_id}',
                                   airtime=lambda out, _port=port_id: airtime_s(len(out.info), len(out.vias),
                                                                                self._baud(_port)))
            self._planners[port_id] = planner
        return planner

    def _safe_cfg(self) -> dict:
        try:
            cfg = self._cfg()
            return cfg if isinstance(cfg, dict) else {}
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_cfg', type(ex).__name__),
                          f"PRP-UI: burst settings not readable ({type(ex).__name__}), defaults")
            return {}

    # ------------------------------------------------------------------ client
    def request(self, own, peer, port_id, service: int, data: bytes, on_done, vias=()) -> bool:
        """ send a signed request; on_done(ok: bool, answer_data: bytes or None) later from the hub thread.
        False at once: off, busy (one open request per peer), no key, or the counter could not be stored. """
        own, peer = norm_call(own), norm_call(peer)
        vias = tuple(norm_call(c) for c in vias)
        if not self._is_on():
            return False
        with self._lock:
            if peer in self._pending:
                return False
            req_id = self._req_ids.get(peer, 0)
            self._req_ids[peer] = (req_id + 1) & 0xFF
            try:
                counter, tag = self._store.sign(own, peer, service, req_id, data)
                info = dgram.encode(dgram.Datagram(service, req_id, counter, data, tag))
            except Exception as ex:
                log_throttled(logger, logging.WARNING, ('prp_ui_sign', type(ex).__name__),
                              f"PRP-UI: request to {peer} not sent ({type(ex).__name__})")
                return False
            p = _Pending()
            p.own, p.peer, p.port_id, p.vias, p.service, p.req_id, p.counter = own, peer, port_id, vias, \
                int(service) & 0xFF, req_id, counter
            p.out, p.on_done, p.tries = _Out(own, peer, vias, info), on_done, 0
            p.wait = RETRY_BASE_S + RETRY_DIGI_S * len(vias) + 2 * airtime_s(len(info), len(vias),
                                                                             self._baud(port_id))
            p.due = None                    # set once the frame left the planner
            self._pending[peer] = p
            if not self._planner(port_id).put(p.out, prio=False):
                self._pending.pop(peer, None)
                return False
            return True

    def busy(self, peer) -> bool:
        with self._lock:
            return norm_call(peer) in self._pending

    def _finish(self, p, ok, data=None):
        self._pending.pop(p.peer, None)
        try:
            p.on_done(ok, data)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_on_done', type(ex).__name__),
                          f"PRP-UI: answer handler error ({type(ex).__name__})")

    def _timers(self, now):
        for p in list(self._pending.values()):
            planner = self._planner(p.port_id)
            if p.due is None:
                if not self._queued(planner, p.out):
                    p.due = now + p.wait * (1.0 + 0.25 * self._rng())
                continue
            if now < p.due:
                continue
            if p.tries >= RETRY_MAX:
                log_throttled(logger, logging.INFO, ('prp_ui_no_answer', p.peer),
                              f"PRP-UI: no answer from {p.peer} after {RETRY_MAX} repeats")
                self._finish(p, False)
                continue
            p.tries += 1
            p.wait *= 2
            p.due = None
            planner.put(p.out, prio=False)

    @staticmethod
    def _queued(planner, out) -> bool:
        with planner._lock:
            return out in planner._queue or out in planner._prio

    # ------------------------------------------------------------------ hub thread
    def process(self):
        """ one round: received frames, timers, bursts """
        if not self._is_on():
            with self._lock:
                self._rx.clear()
            return
        while True:
            with self._lock:
                if not self._rx:
                    break
                item = self._rx.popleft()
            try:
                self._handle(*item)
            except Exception as ex:
                log_throttled(logger, logging.WARNING, ('prp_ui_handle', type(ex).__name__),
                              f"PRP-UI: datagram dropped ({type(ex).__name__}: {ex})")
        with self._lock:
            now = self._clock()
            self._timers(now)
            cfg = self._safe_cfg()
            for planner in list(self._planners.values()):
                planner.set_cfg(cfg)
                planner.tick()

    def _is_own(self, call) -> bool:
        try:
            return call in {norm_call(c) for c in self._own_calls()}
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_own_calls', type(ex).__name__),
                          f"PRP-UI: own calls not readable ({type(ex).__name__}), frame dropped")
            return True                         # fail-closed: not known as foreign -> not taken

    def _handle(self, port_id, peer, own, vias, info, ip):
        if self._is_own(peer):
            return                              # echo of an own frame (digi, second port): never ours to answer
        if not self._store.has_key(own, peer):
            return                              # unknown pair: nothing, no answer
        dg = dgram.decode(info)
        if dg.answer:
            self._handle_answer(peer, own, dg, ip)
        else:
            self._handle_request(port_id, peer, own, vias, dg, ip)

    def _handle_request(self, port_id, peer, own, vias, dg, ip):
        with self._lock:
            service = self._services.get(dg.service)
            if service is None:
                return
            cache = self._answered.setdefault(peer, OrderedDict())
            key = (dg.service, dg.req_id, dg.counter, dg.tag)
            old = cache.get(key)
            if old is not None:                 # repeat: the same answer, not executed again (limited, SOLL-A)
                now = self._clock()
                if old.repeats >= RETRY_MAX or now - old.last < RETRY_BASE_S:
                    log_throttled(logger, logging.INFO, ('prp_ui_repeat_drop', peer),
                                  f"PRP-UI: repeated request from {peer} not answered again (limit)")
                    return
                old.repeats += 1
                old.last = now
                self._planner(port_id).put(old.out, prio=True)
                return
        if not self._store.verify(peer, own, dg.service, dg.req_id, dg.counter, dg.data, dg.tag, ip=ip or None):
            return
        name, handler = service
        try:
            answer = bytes(handler(peer, dg.data) or b'')
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_service', name),
                          f"PRP-UI: service {name} error ({type(ex).__name__}), no answer")
            return
        if len(answer) > dgram.DATA_MAX:
            log_throttled(logger, logging.WARNING, ('prp_ui_answer_len', name),
                          f"PRP-UI: answer of service {name} too long ({len(answer)}), not sent")
            return
        counter, tag = self._store.sign(own, peer, dg.service, dg.req_id, answer, req_counter=dg.counter)
        info = dgram.encode(dgram.Datagram(dg.service, dg.req_id, counter, answer, tag, answer=True,
                                           req_counter=dg.counter))
        out = _Out(own, peer, tuple(reversed(vias)), info)
        with self._lock:
            cache[key] = _Answered(out, self._clock())
            while len(cache) > DUP_CACHE:
                cache.popitem(last=False)
            self._planner(port_id).put(out, prio=True)

    def _handle_answer(self, peer, own, dg, ip):
        with self._lock:
            p = self._pending.get(peer)
            if p is None or p.own != own or p.service != dg.service or p.req_id != dg.req_id \
                    or dg.req_counter != p.counter:
                return                          # late or foreign answer
        if not self._store.verify(peer, own, dg.service, dg.req_id, dg.counter, dg.data, dg.tag,
                                  req_counter=p.counter, ip=ip or None):
            return
        with self._lock:
            if self._pending.get(peer) is p:
                self._finish(p, True, dg.data)

    # ------------------------------------------------------------------ thread
    def start(self):
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name='PRP-UI-Hub', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(2.0)

    def _run(self):
        while not self._stop.wait(TICK_S):
            try:
                self.process()
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('prp_ui_loop', type(ex).__name__),
                              f"PRP-UI: hub round failed ({type(ex).__name__}: {ex})")
