"""
PRIO 76 U3: PRP datagram hub - request/answer over UI frames without a connection (first use: remote GPIO of
DEV-Plan-Automation). Tk-free; one hub per core, its own worker thread (never the port thread).

Receive (port thread, rx()): only cheap tests, then a bounded queue. Hub thread (process()):
  decode -> datagram of a pair with a key (else dropped quietly) -> old-style repeat of a request already
  answered (same counter and tag)? then the stored answer again -> signature and counter (ui_sig, counter on disk
  before anything is carried out) -> repeat by (service, request id, data)? then the stored answer again (no
  second execution) -> service handler -> answer -> burst planner.
Counters (spec appendix C.3.1, B.4 point 7, B.5): a frame is signed when the burst planner releases it, not when
it is queued, so frames of one pair and direction leave in counter order whatever the planner's priority order.
Every release takes a new counter and tag, repeats of requests and answers sent again included; an answer
carries REQ_COUNTER = the counter of the request send it answers.
Client (request()): stop-and-wait, at most one open request per peer; a repeat (same request id and data, new
counter) after T = max(6 s, quiet_s) + 4 s per digi + 2 x airtime, doubled with a random part, at most
RETRY_MAX repeats, each only when the burst planner finds the channel quiet. An answer to any send of the open
request counts.

Admission (SECURITY>PRP-23): off from the factory (prp_cfg 'ui_enabled'), and a frame is looked at only when
a service is registered for it and a key exists for the pair; anything else is dropped without an answer and
without being stored. Every error drops the frame (fail closed, B-0318), logged throttled.
Commands of services are absolute ("pin 17 = 1 for 600 s"), so even a double execution would do no harm.

Objects (spec appendix C, OPT 41/42, prp_cfg 'ui_obj_enabled', separate from 'ui_enabled'): the hub takes the
frames, checks tags of directed OCTL frames (same pair keys and counters) and hands them to ObjReceiver /
ObjSender (obj_recv.py, obj_send.py); pieces go into the lowest class of the burst planner.
"""
import logging
import random
import secrets
import threading
import time
from collections import OrderedDict, deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from prp.prp_ui import frame as dgram
from prp.prp_ui import obj_frame as of
from prp.prp_ui.burst import BurstPlanner, MODES
from prp.prp_ui.obj_cfg import obj_cfg as _obj_cfg_of, BC_GAP_WAIT_S, GAP_WAIT_MIN_S, BC_NAK_SPREAD_S
from prp.prp_ui.obj_recv import ObjReceiver
from prp.prp_ui.obj_send import ObjSender
from prp.prp_ui.ui_sig import norm_call, base_call

RX_QUEUE_MAX   = 64
DUP_CACHE      = 16             # answered requests kept per peer (repeat -> same answer)
# a repeated request gets the stored answer again - at most RETRY_MAX times and RETRY_BASE_S apart: a recorded
# request played back by a stranger must not make the station send without end (SECURITY>PRP-24 SOLL-A)
RETRY_MAX      = 3
RETRY_BASE_S   = 6.0
DUP_TTL_S      = 180.0          # a cache entry answers repeats this long (SECURITY>PRP-41: 3 repeats over 2 digis),
#                                 counted from the first answer or the last verified repeat (SECURITY>PRP-79 KANN 1)
RETRY_DIGI_S   = 4.0
# R72 bug hunt C1: a request (or its repeat) that cannot leave the planner (a port that is never quiet, a channel
# busy for minutes) is given up after this long: "no answer", the peer is free again
QUEUE_WAIT_S   = 120.0
# R72 bug hunt C2: no repeat leaves later than this after the first send - the answer cache of the other end
# (DUP_TTL_S from its first answer) must still know it, else a SET or PULSE would run twice (PRP_GPIO 3.4)
REPEAT_UNTIL_S = DUP_TTL_S - 40.0
BAUD_DEFAULT   = 1200
AX25_UI_HEAD   = 20             # address, ctl, pid, flags, fcs (no digi)
TICK_S         = 0.2


def airtime_s(info_len: int, digis: int = 0, baud: int = BAUD_DEFAULT) -> float:
    return (AX25_UI_HEAD + 7 * int(digis) + int(info_len)) * 8.0 / max(1, int(baud))


class _Out:
    """ one UI frame waiting in a burst planner. build() -> info signs it on release (new counter each time);
    est_len is the expected info length for the air time estimate before it is built. """
    __slots__ = ('own', 'peer', 'vias', 'info', 'build', 'est_len')

    def __init__(self, own, peer, vias, info=None, build=None, est_len=0):
        self.own, self.peer, self.vias = own, peer, tuple(vias)
        self.info = None if info is None else bytes(info)
        self.build = build
        self.est_len = int(est_len) if info is None else len(self.info)


class _Service:
    __slots__ = ('name', 'handler', 'max_digis', 'enabled', 'keep', 'refusal')

    def __init__(self, name, handler, max_digis, enabled, keep=None, refusal=None):
        self.name, self.handler, self.max_digis, self.enabled = name, handler, max_digis, enabled
        self.keep, self.refusal = keep, refusal     # L1: answers kept on disk (answer_keep.py)


class _Answered:
    """ an answered request (B.4 point 7): found again by (service, request id, data) with a valid tag and a new
    counter, or old-style by the counter and tag of a send seen before. Limits count for both together. """
    __slots__ = ('service', 'req_id', 'data', 'answer', 'vias', 'seen', 'created', 'repeats', 'last')

    def __init__(self, service, req_id, data, answer, vias, counter, tag, now):
        self.service, self.req_id, self.data, self.answer, self.vias = service, req_id, data, answer, vias
        self.seen = {(counter, tag)}
        self.created, self.repeats, self.last = now, 0, now


class _Pending:
    __slots__ = ('own', 'peer', 'port_id', 'vias', 'service', 'req_id', 'data', 'counters', 'out', 'on_done',
                 'due', 'tries', 'wait', 'queued', 'first')


class _ObjCtx:
    """ what the object engines may use of the hub (all calls in the hub thread, under the hub lock) """

    def __init__(self, hub):
        self._hub = hub
        self.store = hub._obj_store

    def clock(self):
        return self._hub._clock()

    def rng(self):
        return self._hub._rng()

    def cfg(self) -> dict:
        return self._hub._obj_cfg_now()

    def has_key(self, own, peer) -> bool:
        return self._hub._has_key(own, peer)

    def put_octl(self, port_id, own, to, vias, typ, oid, fields, signed, from_rx=False):
        return self._hub._put_octl(port_id, own, to, vias, typ, oid, fields, signed, from_rx)

    def port_call(self, port_id) -> str:
        return self._hub._port_call_of(port_id)

    def put_piece(self, port_id, own, to, vias, info):
        planner = self._hub._planner(port_id)
        out = _Out(own, to, vias, info=info)
        return (planner, out) if planner.put(out, low=True) else None

    def low_waiting(self, port_id) -> int:
        return self._hub._planner(port_id).low_waiting

    @staticmethod
    def left(token) -> bool:
        return token[0].left(token[1])

    def quiet_s(self) -> float:
        """ the longer quiet time of the two modes (B.3 and the object mode) """
        return max(MODES.get(self._hub._safe_cfg().get('mode', 'normal'), MODES['normal'])['quiet_s'],
                   MODES[self.cfg()['ui_obj_mode']]['quiet_s'])

    def gap_wait(self, broadcast, digis=0) -> float:
        """ C.5 point 4; at least twice the quiet time of the modes: the answer waits for a quiet channel too """
        quiet = self.quiet_s()
        if broadcast:
            return max(BC_GAP_WAIT_S, 2 * quiet + BC_NAK_SPREAD_S)
        return max(GAP_WAIT_MIN_S, 2 * quiet,
                   2 * (RETRY_BASE_S + RETRY_DIGI_S * digis + 2 * airtime_s(256, digis)))

    def ann_wait(self, t) -> float:
        return self.gap_wait(t.broadcast, len(t.vias))

    def handover(self, sender, ann, data, verified) -> bool:
        return self._hub._obj_handover(sender, ann, data, verified)

    def notice(self, code, sender, text):
        self._hub._obj_notice(code, sender, text)


class PRPDatagramHub:
    def __init__(self, store, send_ui, quiet_for, enabled=lambda: False, cfg=lambda: {}, clock=time.monotonic,
                 rng=random.random, baud=lambda port_id: BAUD_DEFAULT, own_calls=lambda: (),
                 obj_cfg=lambda: {}, obj_store=None, handover=None, notice=None, port_call=None,
                 req_id_start=None, answer_keep=None, can_answer=None):
        """ store: ui_sig.UISigStore; send_ui(port_id, own, peer, vias, info) puts one UI frame out (PID F0);
        quiet_for(port_id) -> s; enabled() -> prp_cfg 'ui_enabled'; cfg() -> burst settings;
        own_calls() -> calls of this station (frames from them are echoes, dropped).
        Objects: obj_cfg() -> prp_cfg (the ui_obj_* keys); obj_store: obj_store.ObjStore (None: objects off);
        handover(sender_base, name, data, verified, mtime) -> bool (DEV-FileTransfer); notice(code, call, text);
        port_call(port_id) -> own call for broadcast GAPS (PRPDAT is a destination only, never a source);
        None: the first of own_calls().
        req_id_start() -> the first REQ_ID per peer (SECURITY>KOORDINATION-540 K5: random after a restart, so a
        request after a restart does not meet the answer cache of the peer with an old REQ_ID; tests: fixed)
        answer_keep: answer_keep.AnswerKeep (None: nothing on disk) - the answers of services registered with
        keep= survive a restart (R72 load bug hunt L1, KOORDINATION)
        can_answer(port_id) -> False for a port that can never send an answer (L2: TNC2-EMU, mesh); a request heard
        there is dropped before the tag check, the service does not run (None: every port can) """
        self._store = store
        self._req_id_start = req_id_start if req_id_start is not None else (lambda: secrets.randbelow(256))
        self._send_ui = send_ui
        self._quiet_for = quiet_for
        self._enabled = enabled
        self._cfg = cfg
        self._clock = clock
        self._rng = rng
        self._baud = baud
        self._own_calls = own_calls
        self._lock = threading.RLock()
        self._services = {}                     # id -> _Service
        self._rx = deque()
        self._planners = {}                     # port id -> BurstPlanner
        self._pending = {}                      # peer -> _Pending
        self._answered = {}                     # peer -> OrderedDict(n -> _Answered), oldest first
        self._answered_n = 0
        self._req_ids = {}                      # peer -> next request id
        self._thread = None
        self._stop = threading.Event()
        self._tickers = []                      # (tick, on_stop): the services' own timers (GPIO release watch)
        self._keep = answer_keep
        self._can_answer = can_answer
        self._answers_out = []                  # L2: (port id, out, queued at) of answers still in a planner
        self._kept = {}                         # (peer, service, req_id, data) -> (answer or None, created)
        if answer_keep is not None:
            now = self._clock()
            for peer, service, req_id, data, answer, age in answer_keep.load():
                self._kept[(peer, service, req_id, data)] = (answer, now - age)
        self._obj_cfg_src = obj_cfg
        self._obj_store = obj_store
        self._handover = handover
        self._notice = notice
        self._port_call = port_call
        ctx = _ObjCtx(self)
        self._obj_rx = ObjReceiver(ctx)
        self._obj_tx = ObjSender(ctx)

    # ------------------------------------------------------------------ services
    def register_service(self, service_id: int, name: str, handler, max_digis=None, enabled=None, keep=None,
                         refusal=None):
        """ handler(peer_call, data: bytes) -> answer data (bytes, <= frame.DATA_MAX); runs in the hub thread.
        The handler checks its own rights (e.g. gpio.read / gpio.set per call); peer_call is the call whose pair
        key made the tag valid.
        max_digis (PRP_GPIO.md section 2): a request over more digipeaters is dropped before the tag check (no
        answer, no counter written). A service registered with it is called handler(peer, data, info) with
        info = {'digis': n, 'port_id': p}, and an answer of None means: no answer at all (not cached).
        enabled() (optional): the service counts as not registered unless it gives True (errors: not).
        keep(data) -> True for a request whose answer must survive a restart (it switches: GPIO SET/PULSE), with
        refusal(data) -> the answer BUSY: written to disk before the handler runs; a request found there after a
        restart gets the stored answer (BUSY if it was still running), a write error or an unreadable file means
        BUSY instead of the handler (fail closed, answer_keep.py). """
        service_id = int(service_id)
        if not 0 < service_id < 256:
            raise ValueError('service id 1..255')
        if max_digis is not None and not 0 <= int(max_digis) <= 7:
            raise ValueError('max_digis 0..7')
        if keep is not None and not callable(refusal):
            raise ValueError('keep needs refusal')
        with self._lock:
            self._services[service_id] = _Service(str(name), handler,
                                                  None if max_digis is None else int(max_digis), enabled,
                                                  keep, refusal)

    def _service(self, service_id):
        """ the registered and switched on service, or None """
        with self._lock:
            svc = self._services.get(service_id)
        if svc is None or svc.enabled is None:
            return svc
        try:
            return svc if svc.enabled() is True else None
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_svc_enabled', svc.name),
                          f"PRP-UI: switch of service {svc.name} not readable ({type(ex).__name__}), off")
            return None

    def unregister_service(self, service_id: int):
        with self._lock:
            self._services.pop(int(service_id), None)

    def _is_on(self) -> bool:
        try:
            return self._enabled() is True
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_enabled', type(ex).__name__),
                          f"PRP-UI: setting not readable ({type(ex).__name__}), off")
            return False

    def _obj_cfg_now(self) -> dict:
        try:
            return _obj_cfg_of(self._obj_cfg_src())
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_obj_cfg', type(ex).__name__),
                          f"PRP-UI objects: settings not readable ({type(ex).__name__}), off")
            return _obj_cfg_of({})

    def _obj_on(self) -> bool:
        return self._obj_store is not None and self._obj_cfg_now()['ui_obj_enabled']

    # ------------------------------------------------------------------ receive (port thread)
    def rx(self, port_id, conf: dict) -> bool:
        """ port thread: True when the frame was taken (queued). Nothing expensive here. """
        try:
            if str(conf.get('pid_hex', '')).lower() != '0xf0':
                return False
            info = conf.get('payload', b'')
            if dgram.is_ui_dgram(info):
                if not self._is_on():
                    return False
            elif not of.is_obj_frame(info) or not self._obj_on():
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
                # signed now, on release (C.3.1): an error raises, the planner logs it and drops the frame
                info = out.build() if out.build is not None else out.info
                self._send_ui(_port, out.own, out.peer, out.vias, info)
            planner = BurstPlanner(lambda _port=port_id: self._quiet_for(_port), send, cfg=self._safe_cfg(),
                                   clock=self._clock, name=f'port {port_id}',
                                   airtime=lambda out, _port=port_id: airtime_s(out.est_len, len(out.vias),
                                                                                self._baud(_port)),
                                   low_cfg={'mode': self._obj_cfg_now()['ui_obj_mode']})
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
        False at once: off, busy (one open request per peer), no key, data too long. The frame is signed when
        it is released (C.3.1); if that fails (disk), on_done(False, None) follows. """
        own, peer = norm_call(own), norm_call(peer)
        vias = tuple(norm_call(c) for c in vias)
        data = bytes(data or b'')
        if not self._is_on():
            return False
        with self._lock:
            if peer in self._pending:
                return False
            try:
                usable = self._store.has_key(own, peer)
            except Exception as ex:
                log_throttled(logger, logging.WARNING, ('prp_ui_key', type(ex).__name__),
                              f"PRP-UI: key for {peer} not readable ({type(ex).__name__})")
                usable = False
            if not usable or len(data) > dgram.DATA_MAX:
                return False
            req_id = self._req_ids[peer] if peer in self._req_ids else int(self._req_id_start()) & 0xFF
            self._req_ids[peer] = (req_id + 1) & 0xFF
            p = _Pending()
            p.own, p.peer, p.port_id, p.vias, p.service, p.req_id, p.data = own, peer, port_id, vias, \
                int(service) & 0xFF, req_id, data
            p.counters = []
            est = dgram.est_len(len(data), answer=False)
            p.out = _Out(own, peer, vias, build=lambda _p=p: self._build_request(_p), est_len=est)
            p.on_done, p.tries = on_done, 0
            # C3 (R72 bug hunt, KOORDINATION): the answer side waits for a quiet channel too (B.6), and our request
            # is a foreign frame there: the repeat waits at least its quiet_s (taken as ours, same modes) + 2 x air
            # time + 4 s per digi - before, the repeat was due before the answer could leave
            quiet = self._planner(port_id).limits['quiet_s']
            p.wait = max(RETRY_BASE_S, quiet) + RETRY_DIGI_S * len(vias) + \
                2 * airtime_s(est, len(vias), self._baud(port_id))
            p.due = None                    # set once the frame left the planner
            p.queued, p.first = self._clock(), None     # C1: put into the planner; C2: first send
            self._pending[peer] = p
            if not self._planner(port_id).put(p.out, prio=False):
                self._pending.pop(peer, None)
                return False
            return True

    def _build_request(self, p) -> bytes:
        """ planner release: sign this send of the request with the next counter """
        try:
            counter, tag = self._store.sign(p.own, p.peer, p.service, p.req_id, p.data)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_sign', type(ex).__name__),
                          f"PRP-UI: request to {p.peer} not sent ({type(ex).__name__})")
            with self._lock:
                if self._pending.get(p.peer) is p:
                    self._finish(p, False)
            raise
        p.counters.append(counter)
        return dgram.encode(dgram.Datagram(p.service, p.req_id, counter, p.data, tag))

    def busy(self, peer) -> bool:
        with self._lock:
            return norm_call(peer) in self._pending

    def _finish(self, p, ok, data=None):
        self._pending.pop(p.peer, None)
        try:
            self._planner(p.port_id).withdraw(p.out)    # a repeat still queued must not go out after the end
        except Exception as ex:             # the planner of a port gone: nothing queued there to take back
            logger.debug(f"PRP-UI: repeat not taken back ({type(ex).__name__})")
        try:
            p.on_done(ok, data)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_on_done', type(ex).__name__),
                          f"PRP-UI: answer handler error ({type(ex).__name__})")

    def _timers(self, now):
        # L2: an answer that cannot leave its planner within QUEUE_WAIT_S is taken back - the sender gave up its
        # repeats by then (REPEAT_UNTIL_S), and a channel that is never free must not fill the port queue for ever
        keep = []
        for port_id, out, queued in self._answers_out:
            planner = self._planner(port_id)
            if planner.left(out):
                continue
            if now - queued >= QUEUE_WAIT_S:
                planner.withdraw(out)
                log_throttled(logger, logging.INFO, ('prp_ui_answer_not_sent', port_id),
                              f"PRP-UI: answer to {out.peer} not sent (channel not free), given up")
                continue
            keep.append((port_id, out, queued))
        self._answers_out = keep
        for p in list(self._pending.values()):
            planner = self._planner(p.port_id)
            if p.due is None:
                if planner.left(p.out):
                    if p.first is None:
                        p.first = now
                    p.due = now + p.wait * (1.0 + 0.25 * self._rng())
                elif now - p.queued >= QUEUE_WAIT_S or p.first is not None and now - p.first >= REPEAT_UNTIL_S:
                    planner.withdraw(p.out)
                    log_throttled(logger, logging.INFO, ('prp_ui_not_sent', p.peer),
                                  f"PRP-UI: request to {p.peer} not sent (channel not free), given up")
                    self._finish(p, False)
                continue
            if now < p.due:
                continue
            if p.tries >= RETRY_MAX or now - p.first >= REPEAT_UNTIL_S:
                log_throttled(logger, logging.INFO, ('prp_ui_no_answer', p.peer),
                              f"PRP-UI: no answer from {p.peer} after {p.tries} repeats")
                self._finish(p, False)
                continue
            p.tries += 1
            p.wait *= 2
            p.due = None
            p.queued = now
            if not planner.put(p.out, prio=False):
                self._finish(p, False)      # planner full: given up now, not left waiting

    # ------------------------------------------------------------------ hub thread
    def process(self):
        """ one round: received frames, timers, bursts """
        if not self._is_on():
            self._end_datagrams()
        if not self._is_on() and not self._obj_on():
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
            if self._obj_on():
                for engine in (self._obj_rx, self._obj_tx):
                    try:
                        engine.tick()
                    except Exception as ex:
                        log_throttled(logger, logging.WARNING, ('prp_ui_obj_tick', type(ex).__name__),
                                      f"PRP-UI objects: timer error ({type(ex).__name__}: {ex})")
            cfg = self._safe_cfg()
            low = {'mode': self._obj_cfg_now()['ui_obj_mode']}
            for planner in list(self._planners.values()):
                planner.set_cfg(cfg, low)
                planner.tick()

    def _end_datagrams(self):
        """ L3 (R72 load bug hunt): PRP-UI off - open requests end now ('no answer', the peer is free again) and no
        request or answer still in a planner goes out later, signed anew, when it is switched on again """
        with self._lock:
            pending, answers = list(self._pending.values()), self._answers_out
            self._answers_out = []
            if not pending and not answers:
                return
            for port_id, out, _queued in answers:
                self._planner(port_id).withdraw(out)
            for p in pending:
                self._finish(p, False)
        logger.info(f"PRP-UI: switched off - {len(pending)} open request(s) ended, {len(answers)} answer(s) "
                    f"not sent")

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
        if of.is_obj_frame(info):
            if self._obj_on():
                self._handle_obj(port_id, peer, own, vias, info, ip)
            return
        if not self._is_on():
            return
        if not self._store.has_key(own, peer):
            return                              # unknown pair: nothing, no answer
        dg = dgram.decode(info)
        if dg.answer:
            self._handle_answer(peer, own, dg, ip)
        else:
            self._handle_request(port_id, peer, own, vias, dg, ip)

    def _cache(self, peer):
        """ the answered requests of peer, entries older than DUP_TTL_S removed """
        cache = self._answered.setdefault(peer, OrderedDict())
        now = self._clock()
        for n in [n for n, e in cache.items() if now - e.created >= DUP_TTL_S]:
            del cache[n]
        return cache

    def _answer_again(self, port_id, own, peer, entry, req_counter) -> None:
        """ a repeat: the stored answer, signed anew on release with req_counter; limits for both kinds of repeat
        together (SECURITY>PRP-24 SOLL-A, SECURITY>PRP-41) """
        now = self._clock()
        if entry.repeats >= RETRY_MAX or now - entry.last < RETRY_BASE_S:
            log_throttled(logger, logging.INFO, ('prp_ui_repeat_drop', peer),
                          f"PRP-UI: repeated request from {peer} not answered again (limit)")
            return
        entry.repeats += 1
        entry.last = now
        self._queue_answer(port_id, own, peer, entry, req_counter)

    def _queue_answer(self, port_id, own, peer, entry, req_counter):
        def build():
            counter, tag = self._store.sign(own, peer, entry.service, entry.req_id, entry.answer,
                                            req_counter=req_counter)
            return dgram.encode(dgram.Datagram(entry.service, entry.req_id, counter, entry.answer, tag,
                                               answer=True, req_counter=req_counter))
        out = _Out(own, peer, tuple(reversed(entry.vias)), build=build,
                   est_len=dgram.est_len(len(entry.answer), answer=True))
        if not self._planner(port_id).put(out, prio=True):
            log_throttled(logger, logging.WARNING, ('prp_ui_queue_full', port_id),
                          f"PRP-UI: port {port_id}: send queue full, answer to {peer} dropped")
            return
        self._answers_out.append((port_id, out, self._clock()))

    def _handle_request(self, port_id, peer, own, vias, dg, ip):
        service = self._service(dg.service)
        if service is None:
            return
        if not self._port_answers(port_id):
            log_throttled(logger, logging.INFO, ('prp_ui_no_answer_port', port_id),
                          f"PRP-UI: request from {peer} on port {port_id} dropped: no answer can leave that port")
            return
        if service.max_digis is not None and len(vias) > service.max_digis:
            log_throttled(logger, logging.INFO, ('prp_ui_digis', service.name),
                          f"PRP-UI: request for {service.name} from {peer} over {len(vias)} digis dropped "
                          f"(at most {service.max_digis})")
            return
        with self._lock:
            cache = self._cache(peer)
            for entry in cache.values():
                if (dg.counter, dg.tag) in entry.seen and entry.service == dg.service and entry.req_id == dg.req_id:
                    # old-style repeat (same counter and tag, senders without C.3.1): no counter check
                    self._answer_again(port_id, own, peer, entry, dg.counter)
                    return
        if not self._store.verify(peer, own, dg.service, dg.req_id, dg.counter, dg.data, dg.tag, ip=ip or None):
            return
        with self._lock:
            cache = self._cache(peer)
            for entry in cache.values():
                if (entry.service, entry.req_id, entry.data) == (dg.service, dg.req_id, dg.data):
                    entry.seen.add((dg.counter, dg.tag))      # repeat with a new counter (C.3.1)
                    # SECURITY>PRP-79 KANN 1: a verified repeat keeps the entry DUP_TTL_S from now on (defence in
                    # depth: a late repeat finds it even if the sender's window was longer); not for the old-style
                    # kind, which a recorder could replay without a valid new counter
                    entry.created = self._clock()
                    self._answer_again(port_id, own, peer, entry, dg.counter)
                    return
            kept = self._keeps(service, dg.data)
            if kept:
                refused = self._kept_answer(port_id, own, peer, vias, dg, service)
                if refused:
                    return
        name, handler = service.name, service.handler
        try:
            if service.max_digis is None:
                answer = bytes(handler(peer, dg.data) or b'')
            else:
                answer = handler(peer, dg.data, {'digis': len(vias), 'port_id': port_id})
                if answer is None:
                    return                      # the service sends no answer (e.g. its rate limit)
                answer = bytes(answer)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_service', name),
                          f"PRP-UI: service {name} error ({type(ex).__name__}), no answer")
            return
        if len(answer) > dgram.DATA_MAX:
            log_throttled(logger, logging.WARNING, ('prp_ui_answer_len', name),
                          f"PRP-UI: answer of service {name} too long ({len(answer)}), not sent")
            return
        if kept:
            try:
                self._keep.put(peer, dg.service, dg.req_id, dg.data, answer)
            except OSError as ex:           # it ran: a repeat after a restart gets BUSY (the running entry)
                log_throttled(logger, logging.WARNING, ('prp_ui_keep_write', type(ex).__name__),
                              f"PRP-UI: answer to {peer} not kept on disk ({type(ex).__name__})")
        with self._lock:
            self._answer_new(port_id, own, peer, vias, dg, answer, self._clock())

    def _answer_new(self, port_id, own, peer, vias, dg, answer, created):
        entry = _Answered(dg.service, dg.req_id, dg.data, answer, tuple(vias), dg.counter, dg.tag, created)
        cache = self._cache(peer)
        self._answered_n += 1
        cache[self._answered_n] = entry
        while len(cache) > DUP_CACHE:
            cache.popitem(last=False)
        self._queue_answer(port_id, own, peer, entry, dg.counter)

    def _port_answers(self, port_id) -> bool:
        if self._can_answer is None:
            return True
        try:
            return self._can_answer(port_id) is not False
        except Exception as ex:             # fail closed: not run when it is not known that the answer can leave
            log_throttled(logger, logging.WARNING, ('prp_ui_can_answer', type(ex).__name__),
                          f"PRP-UI: port {port_id} not known ({type(ex).__name__}), request dropped")
            return False

    def _keeps(self, service, data) -> bool:
        if service.keep is None or self._keep is None:
            return False
        try:
            return service.keep(data) is not False
        except Exception as ex:             # fail closed: kept (the answer survives a restart)
            log_throttled(logger, logging.WARNING, ('prp_ui_keep_kind', type(ex).__name__),
                          f"PRP-UI: kind of request not known ({type(ex).__name__}), kept")
            return True

    def _kept_answer(self, port_id, own, peer, vias, dg, service) -> bool:
        """ L1 (under the lock): True when answered here without running the service - the stored answer of a
        request answered before a restart, or BUSY (it was running then, the file is unreadable, or the entry
        cannot be written); False: the running entry is on disk, the service may run """
        from prp.prp_ui.answer_keep import log_refused
        now = self._clock()
        hit = self._kept.pop((peer, dg.service, dg.req_id, dg.data), None)
        if hit is not None and now - hit[1] < DUP_TTL_S:
            answer, created = hit
            if answer is None:
                log_refused(peer, 'it was running at the last stop')
                answer = bytes(service.refusal(dg.data))
            else:
                logger.info(f"PRP-UI: repeat of {peer} answered from before the restart, not run again")
            self._answer_new(port_id, own, peer, vias, dg, answer, created)
            return True
        why = None
        if self._keep.refusing():
            why = 'answers of before the start not readable'
        else:
            try:
                self._keep.put(peer, dg.service, dg.req_id, dg.data, None)
            except OSError as ex:
                why = f'not written to disk ({type(ex).__name__})'
        if why is None:
            return False
        log_refused(peer, why)
        self._answer_new(port_id, own, peer, vias, dg, bytes(service.refusal(dg.data)), now)
        return True

    def _handle_answer(self, peer, own, dg, ip):
        with self._lock:
            p = self._pending.get(peer)
            if p is None or p.own != own or p.service != dg.service or p.req_id != dg.req_id \
                    or dg.req_counter not in p.counters:
                return                          # late or foreign answer (any send of the open request counts)
        if not self._store.verify(peer, own, dg.service, dg.req_id, dg.counter, dg.data, dg.tag,
                                  req_counter=dg.req_counter, ip=ip or None):
            return
        with self._lock:
            if self._pending.get(peer) is p:
                self._finish(p, True, dg.data)

    # ------------------------------------------------------------------ objects (appendix C)
    def _has_key(self, own, peer) -> bool:
        try:
            return bool(self._store.has_key(own, peer))
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_key', type(ex).__name__),
                          f"PRP-UI: key store not readable ({type(ex).__name__})")
            return False

    def send_object(self, own, peer, port_id, data, name='', kind=of.KIND_FILE, mtime=0, vias=(),
                    on_done=None) -> bool:
        """ start sending an object (peer = a call: directed, signed; 'PRPDAT': broadcast).
        on_done(ok, result) later from the hub thread. False at once when objects are off or not allowed now. """
        if not self._obj_on():
            return False
        own, peer = norm_call(own), norm_call(peer)
        with self._lock:
            return self._obj_tx.send(own, peer, port_id, bytes(data or b''), name, kind, mtime,
                                     tuple(norm_call(c) for c in vias), on_done)

    def obj_snapshot(self) -> dict:
        """ plain values for the display (GUI thread): store entries and running sends """
        with self._lock:
            store = self._obj_store.snapshot() if self._obj_store is not None else []
            return {'store': store, 'sending': self._obj_tx.snapshot()}

    def _put_octl(self, port_id, own, to, vias, typ, oid, fields, signed, from_rx):
        def build():
            if signed:      # C.3.1: counter on release; an error raises, the planner drops the frame (logged)
                counter, tag = self._store.sign_obj(own, to, of.OPT_OCTL, typ, oid, fields)
                return of.encode_octl(of.Octl(typ, oid, counter, fields, tag, from_rx), True)
            return of.encode_octl(of.Octl(typ, oid, 0, fields, b'', from_rx), False)
        out = _Out(own, to, tuple(vias), build=build, est_len=7 + 14 + len(fields) + (6 if signed else 0))
        planner = self._planner(port_id)
        if not planner.put(out):
            log_throttled(logger, logging.WARNING, ('prp_ui_queue_full', port_id),
                          f"PRP-UI: port {port_id}: send queue full, {of.TYPE_NAMES.get(typ)} dropped")
            return None
        return planner, out

    def _port_call_of(self, port_id) -> str:
        try:
            if self._port_call is not None:
                call = self._port_call(port_id)
                if call:
                    return norm_call(call)
            calls = sorted(norm_call(c) for c in self._own_calls() if c)
            return calls[0] if calls else ''
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_port_call', type(ex).__name__),
                          f"PRP-UI objects: own call of port {port_id} not readable ({type(ex).__name__})")
            return ''

    def _obj_notice(self, code, sender, text):
        try:
            if self._notice is not None:
                self._notice(code, sender, text)
            else:
                from core.security import get_security
                get_security().notice('prp', code, severity='warn', ref=f'call:{base_call(sender)}', text=text)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_obj_notice', type(ex).__name__),
                          f"PRP-UI objects: security notice not stored ({type(ex).__name__})")

    def _obj_handover(self, sender, ann, data, verified) -> bool:
        """ True: handed over (the store forgets it); False: stays in the store (C.10) """
        if ann.kind != of.KIND_FILE:
            log_throttled(logger, logging.INFO, ('prp_ui_obj_kind', ann.kind),
                          f"PRP-UI objects: object kind {ann.kind} from {sender} has no receiver yet, dropped")
            return True
        if self._handover is None:
            log_throttled(logger, logging.WARNING, 'prp_ui_obj_no_handover',
                          "PRP-UI objects: file hand-over not available, object kept in the piece store")
            return False
        try:
            return self._handover(base_call(sender), ann.name, data, bool(verified), ann.mtime) is True
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_obj_handover', type(ex).__name__),
                          f"PRP-UI objects: hand-over of {ann.name!r} from {sender} failed "
                          f"({type(ex).__name__}), kept in the piece store")
            return False

    def _handle_obj(self, port_id, frm, to, vias, info, ip):
        opt = of.frame_opt(info)
        if to.startswith(of.BC_CALL + '-'):
            return                              # other SSIDs of PRPDAT: not ours (C.3)
        broadcast = to == of.BC_CALL
        cfg = self._obj_cfg_now()
        with self._lock:
            if opt == of.OPT_PIECE:
                self._obj_rx.on_piece(frm, of.decode_piece(info))
                return
            if broadcast:
                o = of.decode_octl(info, signed=False)
                if o.typ == of.T_GAPS:
                    self._obj_tx.on_gaps(frm, o.oid, o.value, directed=False)
                    self._obj_rx.on_gaps_heard(frm, o.oid, o.value)
                    return
                if base_call(frm) not in cfg['ui_obj_bc_from']:
                    return                      # broadcasts only from the allow list (C.9)
                if o.typ == of.T_ANN:
                    self._obj_rx.on_ann(port_id, frm, to, vias, o, 'broadcast')
                elif o.typ == of.T_QRY:
                    self._obj_rx.on_qry(frm, o.oid, o.value, directed=False)
                else:
                    self._obj_rx.on_done(frm, o.oid, directed=False)
                return
        if self._has_key(to, frm):
            o = of.decode_octl(info, signed=True)
            if not self._store.verify_obj(frm, to, of.OPT_OCTL, o.typ, o.oid, o.counter, o.fields, o.tag,
                                          ip=ip or None):
                return                          # never read as a broadcast (C.3, KANN 7)
            with self._lock:
                if o.typ == of.T_ANN:
                    self._obj_rx.on_ann(port_id, frm, to, vias, o, 'directed')
                elif o.typ == of.T_QRY:
                    self._obj_rx.on_qry(frm, o.oid, o.value, directed=True)
                elif o.typ == of.T_GAPS:
                    self._obj_tx.on_gaps(frm, o.oid, o.value, directed=True)
                else:
                    self._obj_rx.on_done(frm, o.oid, directed=True)
                    self._obj_tx.on_stop(frm, o.oid)
            return
        if not cfg['ui_obj_passive'] or self._is_own(to):
            return                              # for an own call without a key, or no passive collection
        o = of.decode_octl(info, signed=True)   # others' directed transfer: structure only, tag not ours
        with self._lock:
            if o.typ == of.T_ANN:
                self._obj_rx.on_ann(port_id, frm, to, vias, o, 'listener')
            elif o.typ in (of.T_DONE, of.T_CANCEL):
                self._obj_rx.on_done(frm, o.oid, directed=False)

    # ------------------------------------------------------------------ thread
    def start(self):
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name='PRP-UI-Hub', daemon=True)
        self._thread.start()

    def add_ticker(self, tick, on_stop=None):
        """ tick() every hub round, also while PRP-UI is off (a service ends what it started when it is switched
        off); on_stop() when the hub stops. Both in the hub thread / the stopping thread, never under the hub
        lock; an error is logged, the hub goes on """
        self._tickers.append((tick, on_stop))

    def stop(self):
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(2.0)
        for _tick, on_stop in list(self._tickers):
            if on_stop is not None:
                self._call_ticker(on_stop)

    def _call_ticker(self, fn):
        try:
            fn()
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('prp_ui_ticker', type(ex).__name__),
                          f"PRP-UI: service timer failed ({type(ex).__name__}: {ex})")

    def _run(self):
        while not self._stop.wait(TICK_S):
            try:
                self.process()
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('prp_ui_loop', type(ex).__name__),
                              f"PRP-UI: hub round failed ({type(ex).__name__}: {ex})")
            for tick, _on_stop in list(self._tickers):
                self._call_ticker(tick)
