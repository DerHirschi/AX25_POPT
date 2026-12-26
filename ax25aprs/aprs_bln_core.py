"""
Own APRS bulletins in the running station (N128, doc/protokolle/aprs_bulletins.md): BlnService ties the pure
parts (aprs_bln_tx, aprs_bln_users) to the station. AprsStation holds one (self.bln) and calls task() from its
non-prio tasks; that is the only change of aprs_station.py.

    task()                          due frames out (RF ports only, never APRS-IS), sweep, store
    user_start / user_stop / user_delete / user_list    the CLI (ABTX, ABLN MY) goes only through these;
                                    every check of 6.3 / 6.4 is done here again
    sysop_stop / sysop_delete / tx_list                 the core interface (aprs_ui_port)

Off switches (4.2, 6.3, decision Q1 KOORDINATION 26.12.): the master switch aprs_bln_tx_active and the global
beacon switch gui_cfg_beacon stop all lines; the remote lock (core/security/remote_lock) also stops user lines.
After an off switch the start spreading applies again.
"""
import logging
import threading
import time

from cfg.log_helpers import log_throttled, safe_text
from cfg.logger_config import logger
from ax25aprs import aprs_bln_users as users
from ax25aprs.aprs_bln_tx import (BlnError, BlnScheduler, INET_PORT_IDS, SYSOP_ACTIVE_MAX, has_old_inet, info_field,
                                  START_HOLD_S, normalize_cfg, normalize_line, parse_id, tx_path)

STATE_KEY = 'aprs_bln_tx_state'
APRS_SW_ID = 'APZPOP'
_bln_log = logging.getLogger('APRSBulletins')


def _cfg():
    from cfg.popt_config import POPT_CFG
    return POPT_CFG


def _remote_locked() -> bool:
    try:
        from core.security.remote_lock import is_remote_locked
        return is_remote_locked() is not False
    except Exception:           # noqa: BLE001 - unknown: locked (fail closed)
        return True


def _log_refused(action: str, call, bid, group, why, conn_typ: str = ''):
    """ 8 (A2): a refused ABTX / STOP / DEL: one throttled line without the text """
    try:
        log_throttled(_bln_log, logging.INFO, ('bln_refused', action, str(why)[:20], str(call)[:12]),
                      f"user {action} refused · {safe_text(call, 12)} · BLN{safe_text(bid, 1)}{safe_text(group, 5)} · "
                      f"{safe_text(conn_typ, 12)} · {safe_text(why, 40)}")
    except Exception:           # noqa: BLE001 - a log line never breaks the command
        pass


def _log_event(why: str, line: dict, conn_typ: str = '', port=''):
    """ 8: one line of the bulletin log per start/change/stop/delete of a user line """
    try:
        _bln_log.info(f"user {why} · {safe_text(line.get('call', ''), 12)} · BLN{safe_text(line.get('id', ''), 1)}"
                      f"{safe_text(line.get('group', ''), 5)} · {safe_text(conn_typ, 12)} · "
                      f"ports {safe_text(','.join(str(p) for p in line.get('ports', [])), 30)} · "
                      f"{safe_text(line.get('text', ''), 67)}")
    except Exception:           # noqa: BLE001 - a log line never breaks the command
        pass


class BlnService:
    def __init__(self, station, clock=time.time, mono=time.monotonic, cfg_obj=None, locked=None, runtime=None,
                 path_of=None):
        """ cfg_obj, locked, runtime (get, put), path_of: only for the spec-test shims in aprs_bln_tx; the station
        passes none of them (POPT_CFG, the remote lock, aprs_runtime, msg_default_path) """
        self._station = station
        self._cfg_obj, self._locked_fn, self._runtime, self._path_of = cfg_obj, locked, runtime, path_of
        self._clock, self._mono = clock, mono
        self._lock = threading.RLock()
        self._sched = BlnScheduler()
        self._running = False           # sending allowed at the last tick (an off->on change spreads again)
        self._user_ok = None            # user lines allowed at the last tick (A6: off->on spreads them again)
        self._inet_logged = False
        self._state = users.new_state()
        self._loaded = False
        self._dirty = False             # state changed outside the user functions (sysop start times)

    # ---------------------------------------------------------------- config and state
    def _c(self):
        return self._cfg_obj if self._cfg_obj is not None else _cfg()

    def _locked(self) -> bool:
        return (self._locked_fn or _remote_locked)()

    def cfg(self) -> dict:
        raw = {}
        try:
            raw = dict(self._c().get_CFG_aprs_ais() or {})
        except Exception as ex:     # noqa: BLE001
            log_throttled(logger, logging.ERROR, ('bln_cfg', type(ex).__name__), f"APRS-BLN: config not readable: {ex!r}")
        clean, bad = normalize_cfg(raw)
        if bad:
            log_throttled(logger, logging.WARNING, ('bln_cfg_bad', tuple(sorted(set(bad)))),
                          f"APRS-BLN: bad bulletin settings {sorted(set(bad))}, factory values used")
        if has_old_inet(raw) and not self._inet_logged:
            self._inet_logged = True
            logger.info("APRS-BLN: 'inet' of old bulletin lines dropped, bulletins never go over APRS-IS (N128)")
        return clean

    def _load(self):
        if self._loaded:
            return
        self._loaded = True
        try:
            get_runtime = self._runtime[0] if self._runtime else None
            if get_runtime is None:
                from ax25aprs.aprs_runtime import get_runtime
            self._state = users.clean_state(get_runtime(STATE_KEY, {}))
        except Exception as ex:     # noqa: BLE001 - no store (tests, start): empty state
            logger.warning(f"APRS-BLN: runtime state not readable: {ex!r}")

    def _store(self):
        try:
            put_if_changed = self._runtime[1] if self._runtime else None
            if put_if_changed is None:
                from ax25aprs.aprs_runtime import put_if_changed
            put_if_changed(**{STATE_KEY: self._state})
        except Exception as ex:     # noqa: BLE001
            log_throttled(logger, logging.WARNING, ('bln_store', type(ex).__name__),
                          f"APRS-BLN: runtime state not stored: {ex!r}")

    def own_calls(self) -> list:
        calls = []
        try:
            calls += [str(c) for c in self._c().get_stat_CFG_keys()]
            calls.append(str(self._c().get_CFG_aprs_ais().get('ais_call', '') or ''))
        except Exception:           # noqa: BLE001 - config not readable: the calls found so far (the tick logs it)
            calls = calls or []
        return [c.upper() for c in calls if c]

    def _beacon_on(self) -> bool:
        try:
            return bool(self._c().get_guiPARM_main_param_by_key('gui_cfg_beacon'))
        except Exception:           # noqa: BLE001 - unknown: off
            return False

    def _rf_ports(self) -> set:
        try:
            ports = self._station._port_handler.get_all_ports()
        except Exception:           # noqa: BLE001 - no port handler (stopping): no RF port, nothing is sent
            return set()
        return {p for p in ports if str(p) not in INET_PORT_IDS}

    # ---------------------------------------------------------------- lines for the scheduler
    def _expire_sysop(self, line: dict):
        """ 4.4: a sysop line past its lifetime becomes inactive in the config; its start time goes """
        key = (line['id'], line['group'])

        def change(lines):
            for item in lines:
                if (item['id'], item['group']) == key:
                    item['active'] = False
            return lines
        try:
            self._write_sysop(change)
        except Exception as ex:     # noqa: BLE001 - the line is not sent anyway (not in the scheduler list)
            log_throttled(logger, logging.WARNING, ('bln_expire', type(ex).__name__),
                          f"APRS-BLN: expired sysop line not switched off: {ex!r}")
            return
        self._state.get('sysop', {}).pop(f'{key[0]}|{key[1]}', None)
        self._sched.forget(('S',) + key)
        self._dirty = True
        try:
            _bln_log.info(f"sysop expired · BLN{safe_text(key[0], 1)}{safe_text(key[1], 5)}")
        except Exception:           # noqa: BLE001 - a log line never breaks the task
            pass

    def _lines(self, cfg: dict, now: float, user_lines_ok: bool) -> dict:
        lines = {}
        rf = self._rf_ports()
        seen = set()
        sysop = self._state.setdefault('sysop', {})
        expired = []
        for line in cfg['aprs_bln_tx']:
            key = ('S', line['id'], line['group'])
            if not line['active']:
                continue
            skey = f"{line['id']}|{line['group']}"
            seen.add(skey)
            entry = sysop.get(skey)
            if entry is None:
                entry = sysop[skey] = {'started': now, 'text': line['text']}
                self._dirty = True
            elif entry['text'] != line['text']:
                self._sched.due_now(key, now)
                entry['text'] = line['text']
                self._dirty = True
            until = entry['started'] + line['duration_min'] * 60
            if now >= until:
                expired.append(line)        # 4.4: past its lifetime -> inactive, never sent (also after a restart)
                continue
            lines[key] = {'ports': [p for p in line['ports'] if p in rf], 'interval_s': line['interval_min'] * 60,
                          'until': until, 'line': line}
        for skey in [k for k in sysop if k not in seen]:
            del sysop[skey]
            self._dirty = True
        for line in expired:
            self._expire_sysop(line)
        if user_lines_ok:
            user_ports = set(cfg['aprs_bln_user_ports'])
            for line in users.active_lines(self._state):
                key = ('U', line['call'], line['id'], line['group'])
                lines[key] = {'ports': [p for p in line['ports'] if p in rf and p in user_ports],
                              'interval_s': line['interval_min'] * 60,
                              'until': line['started'] + line['duration_min'] * 60, 'line': line}
        return lines

    # ---------------------------------------------------------------- task
    def task(self):
        """ one tick: never raises """
        try:
            with self._lock:
                self._task()
        except Exception as ex:     # noqa: BLE001 - the APRS tasks go on
            log_throttled(logger, logging.ERROR, ('bln_task', type(ex).__name__), f"APRS-BLN: task failed: {ex!r}")

    def _task(self):
        self._load()
        now, mono = self._clock(), self._mono()
        cfg = self.cfg()
        events = users.sweep(self._state, now)
        stopped = users.drop_port(self._state, cfg['aprs_bln_user_ports'], now)
        for why, line in events + [('stop no port', line) for line in stopped]:
            _log_event(why, line)           # 8 (A13): expiry, removal after 24 h and a stop by the port list
        changed = bool(events) or bool(stopped)
        running = cfg['aprs_bln_tx_active'] and self._beacon_on()
        user_ok = running and cfg['aprs_bln_user_tx'] and not self._locked()
        lines = self._lines(cfg, now, user_ok)
        if not running:
            self._running = False
        else:
            if not self._running:
                self._sched.restart(lines, now, mono)
                self._running = True
            elif user_ok and self._user_ok is False:      # A6: remote lock over or user TX on again
                self._sched.spread({k: v for k, v in lines.items() if k[0] == 'U'}, now)
            sysop_call = str(self._c().get_CFG_aprs_ais().get('ais_call', '') or '').upper()
            for key, port in self._sched.tick(lines, now, mono):
                self._send(key, port, lines[key]['line'], sysop_call)
        self._user_ok = bool(user_ok)
        if changed or self._dirty:
            self._dirty = False
            self._store()

    def _send(self, key, port, line: dict, sysop_call: str) -> bool:
        if str(port) in INET_PORT_IDS or port not in self._rf_ports():
            return False
        user = key[0] == 'U'
        from_call = line['call'] if user else sysop_call
        if not users.valid_user_call(users.base_call(from_call)) or from_call in ('', 'NOCALL'):
            log_throttled(logger, logging.WARNING, ('bln_nocall', from_call[:12]),
                          f"APRS-BLN: no valid source call, bulletin BLN{line['id']}{line['group']} not sent")
            return False
        msg_default_path = self._path_of
        if msg_default_path is None:
            from ax25aprs.aprs_msg_store import msg_default_path
        path = tx_path(msg_default_path(port), line.get('via', '') if user else '')
        pack = {'from': from_call, 'to': APRS_SW_ID, 'port_id': str(port), 'tx_port': port, 'path': path,
                'raw_message_text': info_field(line['id'], line['group'], line['text']),
                'digi': user}       # digi=True keeps the H-bit of '<station>*' (ax25dec_enc), destination APZPOP
        try:
            sent = bool(self._station.send_APRS_as_UI(pack))
        except Exception as ex:     # noqa: BLE001
            log_throttled(logger, logging.WARNING, ('bln_send', type(ex).__name__), f"APRS-BLN: send failed: {ex!r}")
            return False
        if not sent:
            log_throttled(logger, logging.WARNING, ('bln_port', str(port)), f"APRS-BLN: port {port} took no frame")
            return False
        self._board_own(line, from_call, port)
        return True

    def _board_own(self, line, from_call, port):
        """ 5: an own frame into the board, as own (never unread, no alarm) """
        sms = getattr(self._station, 'aprs_sms', None)
        add = getattr(sms, '_bulletin_rx', None)
        if not callable(add):
            return
        fmt = 'announcement' if line['id'].isalpha() else ('group-bulletin' if line['group'] else 'bulletin')
        from datetime import datetime
        pack = {'from': from_call, 'addresse': ('BLN' + line['id'] + line['group']), 'format': fmt,
                'message_text': line['text'], 'port_id': str(port), 'unread': False, 'own': True,
                'rx_time': datetime.now()}
        if fmt == 'announcement':
            pack['aid'] = line['id']                # aprslib keys, as bulletin_id() reads them
        else:
            pack['bid'], pack['identifier'] = line['id'], line['group']
        try:
            from ax25aprs.aprs_msg_store import bulletin_id
            pack['bln_id'] = bulletin_id(pack)
            add(pack)
        except Exception as ex:     # noqa: BLE001
            log_throttled(logger, logging.WARNING, ('bln_board', type(ex).__name__), f"APRS-BLN: board: {ex!r}")

    # ---------------------------------------------------------------- user interface (CLI)
    def user_refusal(self, call, proven: bool) -> str:
        cfg = self.cfg()
        locked = not self._beacon_on() or self._locked()
        return users.sender_refusal(call, proven, cfg, self.own_calls(), locked)

    def user_ports(self, ports_ok) -> list:
        """ the user ports of the config that are RF and that ports_ok(port) allows (user_may_send) """
        rf = self._rf_ports()
        out = []
        for port in self.cfg()['aprs_bln_user_ports']:
            try:
                if port in rf and ports_ok(port):
                    out.append(port)
            except Exception:       # noqa: BLE001 - a failing check: the port is left out
                continue
        return out

    def user_start(self, call, bid, group, text, proven: bool, ports_ok, via: str, hours=None, conn_typ=''):
        try:
            return self._user_start(call, bid, group, text, proven, ports_ok, via, hours, conn_typ)
        except BlnError as ex:
            _log_refused('start', call, bid, group, ex, conn_typ)
            raise

    def _user_start(self, call, bid, group, text, proven: bool, ports_ok, via: str, hours=None, conn_typ=''):
        """ -> (status, line copy); BlnError(reason) on any refusal """
        with self._lock:
            self._load()
            why = self.user_refusal(call, proven)
            if why:
                raise BlnError(why)
            ports = self.user_ports(ports_ok)
            if not ports:
                raise BlnError(users.R_NO_PORT)
            now = self._clock()
            status, line = users.start(self._state, call, bid, group, text, ports, via, now, hours)
            key = ('U', line['call'], line['id'], line['group'])
            if status == 'changed':
                self._sched.due_now(key, now)
            self._store()
            _log_event(status, line, conn_typ)
            return status, dict(line)

    def first_frame_at(self) -> float:
        """ epoch of the first frame of a line started now (6.2, A10); user lines that come back after the remote
        lock or user TX off are spread again after the start hold (A6) """
        with self._lock:
            now, mono = self._clock(), self._mono()
            if self._running and self._user_ok is False:
                return now + START_HOLD_S
            return self._sched.first_at(now, mono) if self._running else now + START_HOLD_S

    def user_stop(self, call, bid, group, proven: bool, conn_typ=''):
        try:
            return self._user_stop(call, bid, group, proven, conn_typ)
        except BlnError as ex:
            _log_refused('stop', call, bid, group, ex, conn_typ)
            raise

    def _user_stop(self, call, bid, group, proven: bool, conn_typ=''):
        if not proven:
            raise BlnError(users.R_UNPROVEN)
        with self._lock:
            self._load()
            line = users.stop(self._state, call, bid, group, self._clock())
            self._sched.forget(('U', line['call'], line['id'], line['group']))
            self._store()
            _log_event('stop', line, conn_typ)
            return dict(line)

    def user_delete(self, call, bid, group, proven: bool, conn_typ=''):
        try:
            return self._user_delete(call, bid, group, proven, conn_typ)
        except BlnError as ex:
            _log_refused('delete', call, bid, group, ex, conn_typ)
            raise

    def _user_delete(self, call, bid, group, proven: bool, conn_typ=''):
        if not proven:
            raise BlnError(users.R_UNPROVEN)
        with self._lock:
            self._load()
            line = users.delete(self._state, call, bid, group)
            self._store()
            _log_event('delete', line, conn_typ)
            return dict(line)

    def is_user_line(self, call, bln_id) -> bool:
        """ 5 (A12): source call + bulletin id ('BLN3', 'BLN2CLUB') is a user line of this station, active or stopped.
        Only the base call counts: a user line goes out under it, never with an SSID. """
        call = str(call or '').strip().upper()
        if not call or call != users.base_call(call):
            return False
        text = str(bln_id or '').strip().upper()
        text = text[3:] if text.startswith('BLN') else text
        try:
            with self._lock:
                self._load()
                return users.find(self._state, call, text[:1], text[1:].strip()) is not None
        except Exception:           # noqa: BLE001 - unknown: not own (the frame is taken as a foreign one)
            return False

    def user_list(self, call) -> list:
        with self._lock:
            self._load()
            base = users.base_call(call)
            return [dict(ln) for ln in self._state['lines'] if ln['call'] == base]

    # ---------------------------------------------------------------- sysop (core interface)
    def tx_list(self) -> list:
        """ sysop and user lines with state and seconds left (aprs.bln_tx_list) """
        with self._lock:
            self._load()
            now = self._clock()
            rows = []
            for line in self.cfg()['aprs_bln_tx']:
                key = (line['id'], line['group'])
                started = (self._state.get('sysop', {}).get(f'{key[0]}|{key[1]}') or {}).get('started')
                left = max(0, int(started + line['duration_min'] * 60 - now)) if started and line['active'] else 0
                rows.append({'kind': 'sysop', 'call': '', 'id': line['id'], 'group': line['group'],
                             'text': line['text'], 'ports': list(line['ports']), 'active': line['active'],
                             'left_s': left})
            for line in self._state['lines']:
                left = max(0, int(line['started'] + line['duration_min'] * 60 - now)) if line['active'] else 0
                rows.append({'kind': 'user', 'call': line['call'], 'id': line['id'], 'group': line['group'],
                             'text': line['text'], 'ports': list(line['ports']), 'active': line['active'],
                             'left_s': left})
            return rows

    def sysop_stop(self, call, bid, group):
        with self._lock:
            self._load()
            line = users.stop(self._state, call, bid, group, self._clock())
            self._sched.forget(('U', line['call'], line['id'], line['group']))
            self._store()
            _log_event('stop (sysop)', line, 'local')
            return dict(line)

    def sysop_delete(self, call, bid, group):
        with self._lock:
            self._load()
            line = users.delete(self._state, call, bid, group)
            self._store()
            _log_event('delete (sysop)', line, 'local')
            return dict(line)

    # ---------------------------------------------------------------- sysop lines in the config
    def _write_sysop(self, change):
        """ change(lines) -> new lines, under the config lock (read, change, write) """
        cfg_obj = self._c()
        lock = getattr(cfg_obj, '_cfg_lock', None) or threading.RLock()
        with lock:
            data = cfg_obj.get_CFG_aprs_ais()
            lines, _bad = normalize_cfg(data)
            new = change(list(lines['aprs_bln_tx']))
            if len([ln for ln in new if ln['active']]) > SYSOP_ACTIVE_MAX:
                raise BlnError(f'at most {SYSOP_ACTIVE_MAX} active sysop lines')
            data['aprs_bln_tx'] = new
            cfg_obj.set_CFG_aprs_ais(data)
        return new

    def sysop_set(self, lines) -> int:
        """ aprs.bln_tx_set: the whole sysop list, every line checked (3.1, 3.2, 4.1, RF ports); -> count """
        if not isinstance(lines, (list, tuple)):
            raise BlnError('lines must be a list')
        clean, seen = [], set()
        for idx, line in enumerate(lines):
            item = normalize_line(line, strict=True)
            if item is None:
                raise BlnError(f'line {idx + 1} invalid')
            if (item['id'], item['group']) in seen:
                raise BlnError(f'line {idx + 1}: id twice')
            seen.add((item['id'], item['group']))
            clean.append(item)
        with self._lock:
            self._write_sysop(lambda _old: clean)
        return len(clean)

    def sysop_line_active(self, token, on: bool):
        bid, group = parse_id(token)

        def change(lines):
            for line in lines:
                if (line['id'], line['group']) == (bid, group):
                    line['active'] = bool(on)
                    return lines
            raise BlnError('no line')
        with self._lock:
            self._write_sysop(change)
            key = ('S', bid, group)
            self._load()
            if self._state.get('sysop', {}).pop(f'{bid}|{group}', None) is not None:   # a start counts from now
                self._store()
            self._sched.forget(key)

    def sysop_line_delete(self, token):
        bid, group = parse_id(token)

        def change(lines):
            for line in lines:
                if (line['id'], line['group']) == (bid, group):
                    if line['active']:
                        raise BlnError('stop the line first')
                    return [ln for ln in lines if ln is not line]
            raise BlnError('no line')
        with self._lock:
            self._write_sysop(change)
