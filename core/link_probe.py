"""
Link probe, receiving side (PRIO 112, doc/protokolle/linkprobe_lmin.md 3.1, 3.3, 3.4, 5).

- Known measurers: exact source address (call+SSID) and port. Their measurement connects get no C-text
  (hold() -> the AX25Conn holds it back like U-6); a probe gets an ACK, with a short status line.
- Link requests: the first input line of an incoming connection within the port's hold time may be a request
  line (full match, call= / test= equal to the source); stored as an open request for the sysop. Nothing is ever
  accepted or blocked by itself.
- Store data/link_probe.json (git-ignored), written atomically as UTF-8 at once after each change, read with a
  size limit; a broken file is kept as .bad and the lists start empty.

Threads: hold() and first_line() run in the port thread of the connection, the sysop calls (facade) in the
caller's thread; one lock guards the lists, the file is written outside it under its own lock.
No Tk. Never raises into a connection: errors are logged, the connection then behaves as without this module.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time

from cfg.cfg_fnc import write_file_atomic
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core import link_probe_proto as lp

FILE_NAME = 'link_probe.json'
FILE_MAX = 256 * 1024
VERSION = 1
KNOWN_MAX = 100
REQ_MAX = 20                    # open requests; a full list drops new ones (Security S3)
REQ_PER_HOUR = 5                # new requests over all sources
REQ_TTL_S = 7 * 24 * 3600
REJECT_WAIT_S = 24 * 3600       # a rejected call may ask again after this
BLOCK_S = 90 * 24 * 3600
BLOCKED_MAX = 200
STATUS_EVERY_S = 60             # per source: one ACK with status
PROBES_PER_MIN = 10             # per source: more get no ACK (normal connect)
ACKS_PER_MIN_PORT = 30          # per port, all sources
QUIET_MAX_S = 60                # after the ACK: the receiver ends a connection the measurer keeps open
SERVICE = 'routing'
# own ports with AX.25 L2 on the air / over IP (SECURITY>CORE-118 SOLL 1): never Telnet, the in-memory INTERN pair,
# the TNC emulator or the mesh text bridges
L2_PORT_TYPES = frozenset(('KISSSER', 'KISSTCP', '6PACK', 'AX25KERNEL', 'AGWPE-TCP', 'AXIP'))


def _call(value) -> str:
    return str(value or '').strip().upper()


def _base(call: str) -> str:
    return call.split('-')[0]


def _norm_ssid(call: str) -> str:
    """ MD1ABC-0 -> MD1ABC (a connection's address without SSID) """
    return call[:-2] if call.endswith('-0') else call


def _audit(action: str, call: str = '', **detail):
    try:
        from core.security import get_security
        get_security().audit(SERVICE, action, call=call, **detail)
    except Exception as ex:     # noqa: BLE001 - the audit never stops the sysop's change
        logger.error(f'Link probe: audit {action} failed: {ex!r}')


class LinkProbe:
    def __init__(self, path: str = '', clock=time.time):
        self._lock = threading.RLock()
        self._file_lock = threading.Lock()
        self._clock = clock
        self.path = path
        self._known = []            # [{call, port_id, since, by}]
        self._requests = []         # [{call, port_id, digis, t, mess}]
        self._blocked = {}          # base call -> until
        self._rejected = {}         # base call -> time (memory only)
        self._status_on = True      # user N205 c: on, only to known measurers (S1)
        self._req_times = []        # times of the new requests of the last hour
        self._acks = {}             # source -> [times of the last minute]
        self._port_acks = {}        # port_id -> [times of the last minute]
        self._status_t = {}         # source -> time of the last status ACK
        if path:
            self._load()

    # ---- store ---------------------------------------------------------------------------------
    def _load(self):
        try:
            if not os.path.exists(self.path):
                return
            if os.path.getsize(self.path) > FILE_MAX:
                raise ValueError(f'larger than {FILE_MAX} bytes')
            with open(self.path, 'rb') as file:
                data = json.loads(file.read(FILE_MAX + 1).decode('utf-8'))
            if not isinstance(data, dict):
                raise ValueError('no object')
        except Exception as ex:     # noqa: BLE001 - a broken file never stops PoPT: empty lists, file kept
            logger.error(f'Link probe: {self.path} not loaded ({ex!r}), kept as .bad')
            try:
                os.replace(self.path, self.path + '.bad')
            except OSError:
                pass        # the file stays where it is; the error line above says enough
            return
        now = self._clock()
        for ent in list(data.get('known', []) or [])[:KNOWN_MAX]:
            call, port_id = self._addr(ent)
            if call and not self._known_index(call, port_id) >= 0:
                self._known.append(dict(call=call, port_id=port_id, since=_num(ent.get('since')),
                                        by=str(ent.get('by', ''))[:20]))
        for ent in list(data.get('requests', []) or [])[:REQ_MAX]:
            call, port_id = self._addr(ent)
            t = _num(ent.get('t'))
            if call and now - t < REQ_TTL_S and not any(r['call'] == call for r in self._requests):
                digis = [d for d in (_call(x) for x in list(ent.get('digis', []) or [])[:2]) if lp.call_ok(d)]
                mess = int(_num(ent.get('mess')))
                self._requests.append(dict(call=call, port_id=port_id, digis=digis, t=t,
                                           mess=mess if lp.MESS_RANGE[0] <= mess <= lp.MESS_RANGE[1] else 0))
        for call, until in list(dict(data.get('blocked', {}) or {}).items())[:BLOCKED_MAX]:
            call = _call(call)
            if lp.call_ok(call) and '-' not in call and _num(until) > now:
                self._blocked[call] = _num(until)
        self._status_on = data.get('status_on', True) is not False

    @staticmethod
    def _addr(ent):
        if not isinstance(ent, dict):
            return '', 0
        call = _norm_ssid(_call(ent.get('call')))
        port_id = ent.get('port_id')
        if not lp.call_ok(call) or not isinstance(port_id, int) or isinstance(port_id, bool) or port_id < 0:
            return '', 0
        return call, port_id

    def _save(self):
        if not self.path:
            return
        with self._lock:
            data = dict(v=VERSION, known=[dict(k) for k in self._known], requests=[dict(r) for r in self._requests],
                        blocked=dict(self._blocked), status_on=self._status_on)
        raw = json.dumps(data, sort_keys=True, ensure_ascii=False).encode('utf-8')
        try:
            with self._file_lock:
                write_file_atomic(self.path, lambda file: file.write(raw))
        except OSError as ex:
            logger.error(f'Link probe: {self.path} not written: {ex!r}')

    # ---- lists ---------------------------------------------------------------------------------
    def _known_index(self, call: str, port_id: int) -> int:
        for i, ent in enumerate(self._known):
            if ent['call'] == call and ent['port_id'] == port_id:
                return i
        return -1

    def _is_blocked(self, call: str, now: float) -> bool:
        until = self._blocked.get(_base(call))
        if until is None:
            return False
        if until <= now:
            self._blocked.pop(_base(call), None)
            return False
        return True

    def _expire(self, now: float):
        self._requests = [r for r in self._requests if now - r['t'] < REQ_TTL_S]
        for call in [c for c, t in self._rejected.items() if now - t >= REJECT_WAIT_S]:
            del self._rejected[call]

    def is_known(self, call: str, port_id: int) -> bool:
        with self._lock:
            return self._known_index(_norm_ssid(_call(call)), int(port_id)) >= 0

    def known(self) -> list:
        with self._lock:
            return [dict(k) for k in self._known]

    def requests(self) -> list:
        with self._lock:
            self._expire(self._clock())
            return [dict(r, digis=list(r['digis'])) for r in self._requests]

    def blocked(self) -> dict:
        with self._lock:
            now = self._clock()
            return {c: u for c, u in self._blocked.items() if u > now}

    def status_on(self) -> bool:
        return self._status_on

    # ---- sysop (facade) ------------------------------------------------------------------------
    def known_add(self, call: str, port_id: int, by: str = '') -> bool:
        call = _norm_ssid(_call(call))
        if not lp.call_ok(call) or not isinstance(port_id, int) or isinstance(port_id, bool) or port_id < 0:
            raise ValueError('call or port invalid')
        with self._lock:
            if self._known_index(call, port_id) >= 0:
                return False
            if len(self._known) >= KNOWN_MAX:
                raise ValueError(f'at most {KNOWN_MAX} known measurers')
            self._known.append(dict(call=call, port_id=port_id, since=self._clock(), by=str(by)[:20]))
        self._save()
        _audit('linkprobe_known_add', call, port_id=port_id, by=str(by)[:20])
        return True

    def known_del(self, call: str, port_id: int, by: str = '') -> bool:
        call = _norm_ssid(_call(call))
        with self._lock:
            i = self._known_index(call, int(port_id))
            if i < 0:
                return False
            del self._known[i]
        self._save()
        _audit('linkprobe_known_del', call, port_id=int(port_id), by=str(by)[:20])
        return True

    def _take_request(self, call: str, port_id=None):
        """ the open request of exactly this source (and port, if given); None if there is none """
        call = _norm_ssid(_call(call))
        for i, req in enumerate(self._requests):
            if req['call'] == call and (port_id is None or req['port_id'] == port_id):
                return self._requests.pop(i)
        return None

    def request_accept(self, call: str, port_id=None, by: str = '') -> dict | None:
        """ the open request of this source -> known measurer; the request (for the GUI's counter link) """
        with self._lock:
            self._expire(self._clock())
            req = self._take_request(call, port_id)
            if req is None:
                return None
            if self._known_index(req['call'], req['port_id']) < 0:
                if len(self._known) >= KNOWN_MAX:
                    self._requests.append(req)
                    raise ValueError(f'at most {KNOWN_MAX} known measurers')
                self._known.append(dict(call=req['call'], port_id=req['port_id'], since=self._clock(),
                                        by=str(by)[:20]))
        self._save()
        _audit('linkprobe_request_accept', req['call'], port_id=req['port_id'], by=str(by)[:20])
        return req

    def request_reject(self, call: str, port_id=None, by: str = '') -> bool:
        with self._lock:
            self._expire(self._clock())
            req = self._take_request(call, port_id)
            if req is None:
                return False
            self._rejected[_base(req['call'])] = self._clock()
        self._save()
        _audit('linkprobe_request_reject', req['call'], port_id=req['port_id'], by=str(by)[:20])
        return True

    def block_list_full(self, call: str) -> bool:
        """ True if blocking call would need a new place and the block list is full (expired blocks not counted) """
        base, now = _base(_norm_ssid(_call(call))), self._clock()
        with self._lock:
            live = [c for c, until in self._blocked.items() if until > now]
            return base not in live and len(live) >= BLOCKED_MAX

    def request_block(self, call: str, port_id=None, by: str = '', need_request: bool = False) -> bool:
        """ removes the open request (if any) and blocks the base call for 90 days; need_request: only for an open
            request of exactly this source and port (the facade, SECURITY>CORE-118), else False """
        call = _norm_ssid(_call(call))
        if not lp.call_ok(call):
            raise ValueError('call invalid')
        with self._lock:
            now = self._clock()
            self._expire(now)
            for old in [c for c, until in self._blocked.items() if until <= now]:
                del self._blocked[old]
            # the limit first: a full block list keeps the request open (SECURITY>CORE-119 KANN)
            if _base(call) not in self._blocked and len(self._blocked) >= BLOCKED_MAX:
                raise ValueError(f'at most {BLOCKED_MAX} blocked calls')
            req = self._take_request(call, port_id)
            if req is None and need_request:
                return False
            self._blocked[_base(call)] = now + BLOCK_S
        self._save()
        _audit('linkprobe_request_block', call, port_id=req['port_id'] if req else -1, by=str(by)[:20])
        return True

    def unblock(self, call: str, by: str = '') -> bool:
        base = _base(_call(call))
        with self._lock:
            if self._blocked.pop(base, None) is None:
                return False
        self._save()
        _audit('linkprobe_unblock', base, by=str(by)[:20])
        return True

    def status_set(self, on: bool, by: str = '') -> bool:
        with self._lock:
            old, self._status_on = self._status_on, bool(on)
        if old != self._status_on:
            self._save()
            _audit('linkprobe_status_set', '', on=self._status_on, by=str(by)[:20])
        return self._status_on

    # ---- connection (port thread) --------------------------------------------------------------
    @staticmethod
    def _source(conn) -> str:
        return _norm_ssid(_call(getattr(conn, 'to_call_str', '')))

    @staticmethod
    def _plain_ax25(conn) -> bool:
        """ an incoming AX.25 L2 connection on an own port with L2 (SECURITY>CORE-118 SOLL 1): no NET/ROM L4
            circuit, no local link, no routing link, no Telnet / INTERN / TNC emulator port, no pipe or app """
        uid = str(getattr(conn, 'uid', ''))
        if not getattr(conn, 'is_incoming_conn', False) or uid.startswith(('NR-', 'LL')):
            return False
        for attr in ('l3_link', 'pipe', 'app_bind'):
            if getattr(conn, attr, None) is not None:
                return False
        return LinkProbe._port_type(conn) in L2_PORT_TYPES

    @staticmethod
    def _port_type(conn) -> str:
        cfg = getattr(conn, '_port_cfg', None)
        if not isinstance(cfg, dict) or 'parm_PortTyp' not in cfg:
            try:
                from cfg.popt_config import POPT_CFG
                cfg = POPT_CFG.get_port_CFG_fm_id(int(conn.port_id)) or {}
            except Exception:     # noqa: BLE001 - unknown port: not an L2 port (fail closed)
                cfg = {}
        return str(cfg.get('parm_PortTyp', '') or '').upper()

    @staticmethod
    def _call_blocked(conn) -> bool:
        """ the port's call block list once more (the port refuses such a connect before; SOLL) """
        try:
            from cfg.popt_config import POPT_CFG
            state = (POPT_CFG.get_block_list_by_id(int(conn.port_id)) or {}).get(_base(LinkProbe._source(conn)), 0)
            return state in (1, 2)
        except Exception as ex:     # noqa: BLE001 - unknown: treat as blocked, i.e. as unknown measurer
            log_throttled(logger, logging.ERROR, ('linkprobe_block', type(ex).__name__),
                          f'Link probe: block list not read: {ex!r}')
            return True

    def _denied(self, conn) -> bool:
        """ blocks first, before the known list (TW-P112-3): the own block list of link requests and the port's
            call block list; a blocked known measurer is treated as unknown """
        with self._lock:
            mine = self._is_blocked(self._source(conn), self._clock())
        return mine or self._call_blocked(conn)

    @staticmethod
    def port_hold_s(port_id) -> float:
        try:
            from cfg.popt_config import POPT_CFG
            from core.routing.config import ctext_hold_default
            return float(ctext_hold_default(POPT_CFG.get_port_CFG_fm_id(int(port_id)) or {}))
        except Exception as ex:     # noqa: BLE001 - no hold: the connection behaves as before
            log_throttled(logger, logging.ERROR, ('linkprobe_hold', type(ex).__name__),
                          f'Link probe: hold time not read: {ex!r}')
            return 0.0

    def hold(self, conn) -> float:
        """ seconds to hold back C-text and prompt: > 0 only for a known measurer's exact address and port """
        try:
            if not self._plain_ax25(conn):
                return 0.0
            if self._denied(conn) or not self.is_known(self._source(conn), int(conn.port_id)):
                return 0.0
            return self.port_hold_s(conn.port_id)
        except Exception as ex:     # noqa: BLE001 - never breaks a connect
            log_throttled(logger, logging.ERROR, ('linkprobe_hold2', type(ex).__name__),
                          f'Link probe: hold check failed: {ex!r}')
            return 0.0

    def first_line(self, conn, data) -> str:
        """ the first input line of an incoming connection, within its window: 'probe' (ACK sent, the connection
            stays quiet), 'req' (request taken or dropped: not to the CLI), '' (nothing of ours: as before) """
        try:
            if not self._plain_ax25(conn):
                return ''
            nonce = lp.parse_probe(data)
            if nonce:
                return self._probe(conn, nonce)
            req = lp.parse_req(data)
            if req is not None:
                return self._request(conn, req)
        except Exception as ex:     # noqa: BLE001 - never breaks a connection: the line goes on as before
            log_throttled(logger, logging.ERROR, ('linkprobe_line', type(ex).__name__),
                          f'Link probe: input check failed: {ex!r}')
        return ''

    @staticmethod
    def _recent(times: list, now: float, span: float = 60.0) -> list:
        times[:] = [t for t in times if now - t < span]
        return times

    def _probe(self, conn, nonce: str) -> str:
        source, port_id = self._source(conn), int(conn.port_id)
        if self._denied(conn) or not self.is_known(source, port_id):
            return ''                       # only a held connection takes a probe; else the CLI gets the line
        now = self._clock()
        with self._lock:
            mine = self._recent(self._acks.setdefault(source, []), now)
            port = self._recent(self._port_acks.setdefault(port_id, []), now)
            if len(mine) >= PROBES_PER_MIN or len(port) >= ACKS_PER_MIN_PORT:
                log_throttled(logger, logging.WARNING, ('linkprobe_rate', port_id),
                              f'Link probe: port {port_id}: too many probes ({source}), answered as a connect')
                return ''
            mine.append(now)
            port.append(now)
            status = self._status_on and now - self._status_t.get(source, 0.0) >= STATUS_EVERY_S
            if status:
                self._status_t[source] = now
        fields = self.status_fields(conn) if status else None
        conn.send_data(lp.ack_line(nonce, fields), gui_echo=False)
        logger.debug(f'Link probe: probe of {source} on port {port_id} answered')
        return 'probe'

    def _request(self, conn, req) -> str:
        call, test, mess = req
        source, port_id = self._source(conn), int(conn.port_id)
        now = self._clock()
        why = ''
        with self._lock:
            self._expire(now)
            if call != _base(source) or test != source:
                why = 'call= / test= not the source'
            elif self._is_blocked(source, now) or self._call_blocked(conn):
                why = 'blocked'
            elif _base(source) in self._rejected:
                why = 'rejected less than 24 h ago'
            elif self._known_index(source, port_id) >= 0:
                why = 'already known'
            else:
                old = next((r for r in self._requests if r['call'] == source), None)
                if old is not None:
                    old['t'] = now          # a repeated request only renews its time
                    old['port_id'], old['mess'] = port_id, mess
                    old['digis'] = self._back_path(conn)
                elif len(self._requests) >= REQ_MAX:
                    why = 'request list full'
                elif len(self._recent(self._req_times, now, 3600.0)) >= REQ_PER_HOUR:
                    why = 'too many requests this hour'
                else:
                    self._req_times.append(now)
                    self._requests.append(dict(call=source, port_id=port_id, digis=self._back_path(conn), t=now,
                                               mess=mess))
        if why:
            log_throttled(logger, logging.INFO, ('linkprobe_req_drop', why),
                          f'Link probe: link request of {source} on port {port_id} dropped: {why}')
            return 'req'
        self._save()
        log_throttled(logger, logging.INFO, ('linkprobe_req', source),
                      f'Link probe: link request of {source} on port {port_id} (open for the sysop)')
        _audit('linkprobe_request_in', source, port_id=port_id)
        return 'req'

    @staticmethod
    def _back_path(conn) -> list:
        """ the digis of the connection, reversed (the way back to the measurer); at most 2 """
        digis = []
        for via in list(getattr(conn, 'via_calls', None) or [])[::-1]:
            call = _norm_ssid(_call(via))
            if lp.call_ok(call):
                digis.append(call)
        return digis[:2]

    # ---- status line (3.3) ----------------------------------------------------------------------
    @staticmethod
    def status_fields(conn) -> dict:
        """ sw, up, ports, lq, rx, rej (2.2): nothing about third parties, users, addresses, config """
        from cfg.constant import VER
        fields = {'sw': f'PoPT/{VER}'}
        handler = getattr(conn, '_popt_handler', None)
        try:
            start = handler.get_stat_timer() if handler is not None else None
            if start is not None:
                from datetime import datetime
                fields['up'] = min(99999, max(0, int((datetime.now() - start).total_seconds() // 3600)))
        except Exception as ex:     # noqa: BLE001 - a missing field only
            logger.debug(f'Link probe: uptime: {ex!r}')
        try:
            ports = dict(handler.get_all_ports() or {}) if handler is not None else {}
            if ports:
                running = sum(1 for p in ports.values() if getattr(p, 'device_is_running', False))
                fields['ports'] = f'{min(99, running)}/{min(99, len(ports))}'
        except Exception as ex:     # noqa: BLE001
            logger.debug(f'Link probe: ports: {ex!r}')
        source = LinkProbe._source(conn)
        try:
            engine = handler.get_routing_engine() if handler is not None else None
            if engine is not None and getattr(engine, 'enabled', False):
                from core.routing.constants import HOST_MASK
                quality = int(engine.db.find_best(_base(source), HOST_MASK)[0] or 0)
                if 0 < quality <= lp.FIELD_MAX['lq']:
                    fields['lq'] = quality
        except Exception as ex:     # noqa: BLE001
            logger.debug(f'Link probe: lq: {ex!r}')
        try:
            mh = handler.get_mh() if handler is not None and hasattr(handler, 'get_mh') else None
            ent = mh.mh_get_data_fm_call(source, int(conn.port_id)) if mh is not None else None
            if ent:
                fields['rx'] = min(lp.FIELD_MAX['rx'], int(getattr(ent, 'pac_n', 0) or 0))
                fields['rej'] = min(lp.FIELD_MAX['rej'], int(getattr(ent, 'rej_n', 0) or 0))
        except Exception as ex:     # noqa: BLE001
            logger.debug(f'Link probe: mh: {ex!r}')
        return fields


def _num(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


_INSTANCE = None
_INSTANCE_LOCK = threading.Lock()


def get_link_probe() -> LinkProbe:
    """ the one receiver store of the process (data/link_probe.json) """
    global _INSTANCE
    with _INSTANCE_LOCK:
        if _INSTANCE is None:
            from cfg.constant import CFG_data_path
            _INSTANCE = LinkProbe(os.path.join(CFG_data_path, FILE_NAME))
        return _INSTANCE


def set_link_probe(instance):
    """ tests: their own store (None: the next get_link_probe() reads the file again) """
    global _INSTANCE
    with _INSTANCE_LOCK:
        _INSTANCE = instance
