"""
DX mode (PRIO 53, sketch planung/AUTOMATION/SKIZZE_DXMODUS.md, version 2): when DX comes, the radio channel is made free
(beacons, BBS forward, NODES broadcasts less often, file transfers paused, own texts 'dx', PACLEN/MAXFRAME capped) and
afterwards exactly the state from before comes back.

Rule: the configuration is never changed. The areas ask at run time:
    is_active(port_id) -> bool          DX mode on for the port (GUI, forward start E4)
    beacons_quiet(port_id) -> bool      beacons/MAIL beacon/APRS beacons skip (E2, E3, X4); False when beacons_off is off
    overlay(port_id) -> None | Mapping  'paclen', 'maxframe', 'eax_maxframe' for NEW connections (E8, DEV-AX25)
    nodes_factor(port_id) -> int        NODES broadcast stretch, 1 = normal (E5, DEV-NetRom limits it per neighbour)
These three read exactly one field each (frozenset / dict replaced as a whole when the mode switches): no lock, no
file, no log, never raise - they are called under other locks (routing db.lock, port threads).

Only two areas are pushed: BBS forward (stop_fwd(until_resume) / resume_fwd) and file transfers
(request_set_pause(on, 'dx')). Text variant via cli.station_texts.set_active_variant (P52).
A crash or restart ends the mode by itself; data/automation/dx_mode.json only remembers "was active" for a GUI hint.

Automatic start (X1, auto_on_dx_alarm, off by default) since the station alarm (R41, R42 X-H): only for the alarm
reasons in auto_reasons (default ['dx']; also 'new', 'back', 'rare', 'unknown', 'list'). on_station_alarm(event) is
the MH listener: it only queues, tick() decides. An MH without the station alarm still starts it via on_dx_alarm().

Tk-free, no own thread: tick() runs in the core tasker (1 s). Python >= 3.8.
"""
import json
import os
import threading
import time
from collections import deque
from types import MappingProxyType

from cfg.logger_config import logger
from fnc.os_fnc import replace_retry

DX_CFG_KEY = 'dx_mode_cfg'
_DX_DEFAULTS_FALLBACK = {
    'ports': [],                 # empty = port of the DX alarm; else a fixed list (radio ports only)
    'auto_on_dx_alarm': False,   # X1: by hand only, automatic start is an option
    'tail_min': 10,              # after the DX alarm ends (only when the alarm switched the mode on)
    'max_min': 120,              # X7: maximum time, then the mode ends
    'beacons_off': True,         # E2 + E3 (+ APRS beacons X4, asked by the scheduler)
    'bbs_fwd_off': True,         # E4
    'nodes_factor': 2,           # E5: 1 = normal, n = n times less often (1..4, DEV-NetRom caps it again)
    'ft_pause': True,            # E6
    'text_variant': 'dx',        # E7 ('' = none)
    'port_params': {},           # E8: {port_id: {'paclen': 80, 'maxframe': 1, 'eax_maxframe': 1}}
    'auto_reasons': ['dx'],      # X-H/X10: station alarm reasons that start it automatically (missing = ['dx'])
}
try:        # one source for the defaults: DEV-Config cfg/dx_mode_cfg.py (CONFIG>CORE-12)
    from cfg.dx_mode_cfg import getNew_dx_mode_cfg as _new_cfg
    DX_DEFAULTS = _new_cfg()
except ImportError:     # older config branch: the same values here
    DX_DEFAULTS = dict(_DX_DEFAULTS_FALLBACK)
_CORE_KEYS = ('auto_reasons',)      # read even before DEV-Config's defaults have them (X-H)
AUTO_REASONS = ('new', 'back', 'rare', 'dx', 'unknown', 'list')     # core/station_alarm REASONS ('more' never)
ALARM_QUEUE_MAX = 64
OVERLAY_KEYS = ('paclen', 'maxframe', 'eax_maxframe')
STATE_FILE = os.path.join('automation', 'dx_mode.json')
_EMPTY = MappingProxyType({})


def _radio_port(port_cfg) -> bool:
    """ X2: only ports that go on the air (DEV-Config PRIO 43 'port kind'; fallback by port type) """
    try:
        from cfg.port_kind import port_kind
        return port_kind(port_cfg) == 'radio'
    except ImportError:
        typ = str((port_cfg or {}).get('parm_PortTyp', '')).upper()
        return typ in ('KISSSER', 'KISSTCP', '6PACK', 'AX25KERNEL', 'AGWPE-TCP', 'MESHTASTIC', 'MESHCORE')


class DxMode:
    def __init__(self, core, clock=time.time, cfg_get=None, port_cfg_get=None, data_dir=None, cfg_set=None,
                 cfg_save=None):
        self._core = core
        self._clock = clock
        self._cfg_get = cfg_get
        self._cfg_set = cfg_set                  # tests; else POPT_CFG.set_dx_mode_cfg
        self._cfg_save = cfg_save                # tests; else POPT_CFG.save_MAIN_CFG_to_file
        self._port_cfg_get = port_cfg_get
        self._data_dir = data_dir
        self._lock = threading.RLock()          # writers only (start/stop/alarm/tick); readers never take it
        # ---- the fields the readers see (replaced as a whole, never changed in place)
        self._ports = frozenset()
        self._quiet = frozenset()                # ports whose beacons pause (only with beacons_off)
        self._overlay = _EMPTY
        self._factor = _EMPTY
        # ---- writer state
        self._closed = False                     # close(): PoPT ends, no start any more (H5)
        self._by = ''
        self._since = 0.0
        self._until = 0.0                        # max duration
        self._tail_until = 0.0                   # DX alarm over: end after the tail
        self._by_alarm = False
        self._variant_calls = ()                 # (call, variant) this mode set; reset only while still set
        self._alarms = deque(maxlen=ALARM_QUEUE_MAX)     # (reason, port) from on_station_alarm, for tick()
        self.station_alarm_on = False            # set by popt_core when the MH listener is registered
        self._listeners = []                     # X-G3: fn({'event': 'dx_mode', 'on', 'by', 'ports'})
        self.was_active = self._read_state()     # GUI hint after a restart (X8: never switched on again)

    # ================================================================== readers: one field, no lock, never raise
    def active_ports(self) -> frozenset:
        return self._ports

    def is_active(self, port_id) -> bool:
        return port_id in self._ports

    def beacons_quiet(self, port_id) -> bool:
        return port_id in self._quiet

    def overlay(self, port_id):
        return self._overlay.get(port_id)

    def nodes_factor(self, port_id) -> int:
        return self._factor.get(port_id, 1)

    # ================================================================== X-G3: event for the automation
    def add_dx_mode_listener(self, fnc):
        """ fnc(event) after every switch: {'event': 'dx_mode', 'on': bool, 'by': str, 'ports': [int]}; on=True
            also when a running mode takes more ports (ports = the new ones). Called in the switching thread
            (tasker, GUI, CLI): only queue. Twice counts once """
        if callable(fnc) and fnc not in self._listeners:
            self._listeners = self._listeners + [fnc]

    def remove_dx_mode_listener(self, fnc):
        self._listeners = [f for f in self._listeners if f != fnc]

    def _emit(self, on: bool, by: str, ports):
        for fnc in self._listeners:
            try:
                fnc({'event': 'dx_mode', 'on': bool(on), 'by': str(by), 'ports': sorted(ports)})
            except Exception as ex:
                logger.error(f"DX mode: listener failed: {ex!r}")

    # ================================================================== config
    def cfg(self) -> dict:
        cfg = dict(DX_DEFAULTS)
        try:
            if self._cfg_get is not None:
                own = self._cfg_get()
            else:
                from cfg.popt_config import POPT_CFG
                getter = getattr(POPT_CFG, 'get_dx_mode_cfg', None)    # DEV-Config: clamped and checked
                own = getter() if callable(getter) else POPT_CFG.get_CFG_by_key(DX_CFG_KEY)
            if isinstance(own, dict):
                cfg.update({k: v for k, v in own.items() if k in DX_DEFAULTS or k in _CORE_KEYS})
        except Exception as ex:
            logger.warning(f"DX mode: config not readable, defaults used ({ex!r})")
        return cfg

    def set_cfg(self, changes: dict, by: str = 'hand', save: bool = True) -> dict:
        """ B8 (Lücken-Audit R42): change the DX mode settings, e.g. {'auto_on_dx_alarm': True} from the DX mode
        window or CLI DXMODE AUTO ON. Before, nothing outside cfg/ set them: the automatic start could never be
        switched on. Only the keys of cfg/dx_mode_cfg count (unknown ones: WARNING, ignored); values are
        normalized there (wrong type = unchanged, numbers clamped). Local only (LOCAL_ONLY_SECTIONS): callers
        must not offer it to remote users. Saved to the main config at once (save=False: caller saves).
        Returns the settings now in force. A running mode keeps going; the new values count from its next step. """
        from cfg.dx_mode_cfg import getNew_dx_mode_cfg
        known = set(getNew_dx_mode_cfg())
        changes = dict(changes or {})
        unknown = sorted(str(k) for k in changes if k not in known)
        if unknown:
            logger.warning(f"DX mode: unknown settings ignored: {', '.join(unknown)}")
        with self._lock:
            before = self.cfg()
            new = {k: v for k, v in before.items() if k in known}
            new.update({k: v for k, v in changes.items() if k in known})
            try:
                if self._cfg_set is not None:
                    self._cfg_set(new)
                else:
                    from cfg.popt_config import POPT_CFG
                    POPT_CFG.set_dx_mode_cfg(new)
            except Exception as ex:
                logger.error(f"DX mode: settings not stored: {ex!r}")
                return before
            after = self.cfg()
        diff = [f"{k}: {before.get(k)!r} -> {after.get(k)!r}" for k in sorted(known)
                if before.get(k) != after.get(k)]
        if not diff:
            return after
        logger.info(f"DX mode: settings changed ({by}): {'; '.join(diff)}")
        if save:
            try:
                if self._cfg_save is not None:
                    self._cfg_save()
                else:
                    from cfg.popt_config import POPT_CFG
                    POPT_CFG.save_MAIN_CFG_to_file()
            except Exception as ex:
                logger.error(f"DX mode: settings changed but not saved: {ex!r}")
        return after

    def _port_cfg(self, port_id) -> dict:
        try:
            if self._port_cfg_get is not None:
                return self._port_cfg_get(port_id) or {}
            from cfg.popt_config import POPT_CFG
            return POPT_CFG.get_port_CFG_fm_id(port_id=port_id) or {}
        except Exception:       # unknown port: treated as no radio port
            return {}

    def _dx_alarm_on(self) -> bool:
        """ PRIO 170: the station's DX alarm switch (MH parm_dx_alarm_on, core); off: no automatic start """
        try:
            return bool(getattr(self._core.get_MH, 'parm_dx_alarm_on', True))
        except Exception:       # noqa: BLE001 - no MH (tests, start): as before the switch
            return True

    def _alarm_port(self):
        """ port of the newest DX alarm (MH DX history), None if unknown """
        try:
            mh = self._core.get_MH
            hist = dict(getattr(mh, 'dx_alarm_perma_hist', None) or {})
            if not hist:
                return None
            return int(hist[max(hist)].get('port_id'))
        except Exception:       # MH not there / entry without port: the cfg list decides
            return None

    def _select_ports(self, ports, cfg) -> list:
        if ports is None:
            ports = list(cfg.get('ports') or [])
            if not ports:
                alarm_port = self._alarm_port()
                ports = [] if alarm_port is None else [alarm_port]
        chosen = []
        for port_id in ports:
            try:
                port_id = int(port_id)
            except (TypeError, ValueError):
                continue
            if _radio_port(self._port_cfg(port_id)):
                chosen.append(port_id)
            else:
                logger.info(f"DX mode: port {port_id} is no radio port, left normal")
        return sorted(set(chosen))

    # ================================================================== switch
    def start(self, ports=None, by='hand', max_min=None) -> bool:
        """ by: 'hand' | 'dx_alarm' | 'rule:<id>' | 'cli:<CALL>'. ports None = cfg list or port of the DX alarm.
            A running mode takes more ports; the end time is not moved back. False: no radio port """
        cfg = self.cfg()
        with self._lock:
            if self._closed:
                # H5 (PLAN-AUTOMATION>CORE-15): close_popt closes the mode before the core tasker and the rules
                # stop; a rule/CLI start in that window turned it on again, wrote active=True and pushed into
                # closing areas - the next start then said 'was on when PoPT ended'
                logger.info(f"DX mode: not started ({by}): PoPT is ending")
                return False
            chosen = self._select_ports(ports, cfg)
            if not chosen:
                logger.info(f"DX mode: not started ({by}): no radio port")
                return False
            new_ports = [p for p in chosen if p not in self._ports]
            now = self._clock()
            if not self._ports:
                self._by, self._since = str(by), now
                self._by_alarm = by == 'dx_alarm'
                minutes = cfg.get('max_min') if max_min is None else max_min
                self._until = now + float(minutes) * 60 if minutes else 0.0
            elif by != 'dx_alarm':
                self._by_alarm = False           # taken over by hand/rule: the alarm tail does not end it
            self._tail_until = 0.0
            ports_now = self._ports | frozenset(chosen)
            self._overlay, self._factor = self._fields(ports_now, cfg)
            self._quiet = ports_now if cfg.get('beacons_off', True) else frozenset()
            self._ports = ports_now              # last: the readers see the whole new state
            variant = str(cfg.get('text_variant') or '')
            until = self._until
        # pushes outside the lock (other areas take their own locks)
        if cfg.get('bbs_fwd_off'):
            for port_id in new_ports:
                self._bbs_fwd(port_id, stop=True)
        if cfg.get('ft_pause'):
            for port_id in new_ports:
                self._ft_pause(port_id, True)
        if variant and new_ports:
            self._set_variant(new_ports, variant)
        self._write_state(True)
        if not new_ports:
            # already on for all these ports (KOORDINATION>CORE-31): no log line, message or dx_mode event;
            # a takeover by hand/rule (alarm tail off) is kept in the state file above
            logger.debug(f"DX mode: already on for port(s) {sorted(chosen)} ({by})")
            return True
        end = time.strftime('%H:%M', time.localtime(until)) if until else '-'
        text = f"DX mode on: port(s) {', '.join(map(str, sorted(chosen)))}, by {by}, ends at {end} at the latest"
        logger.info(text)
        self._notify(text)
        self._emit(True, by, new_ports)
        return True

    def stop(self, by='hand', reason='') -> bool:
        """ fixed order (sketch §5): overlay/NODES/beacons off at once (fields), FT pauses of the mode, forward,
            text variant, log + sysop message. False: was not active """
        cfg = self.cfg()
        with self._lock:
            ports = sorted(self._ports)
            if not ports:
                return False
            self._ports = frozenset()
            self._quiet = frozenset()
            self._overlay = _EMPTY
            self._factor = _EMPTY
            since, self._since, self._until, self._tail_until = self._since, 0.0, 0.0, 0.0
            self._by, self._by_alarm = '', False
            calls, self._variant_calls = self._variant_calls, ()
        for port_id in ports:
            self._ft_pause(port_id, False)      # only pauses with origin 'dx' are lifted (DEV-FileTransfer)
        if cfg.get('bbs_fwd_off', True):
            for port_id in ports:
                self._bbs_fwd(port_id, stop=False)
        self._reset_variant(calls)
        self._write_state(False)
        minutes = round((self._clock() - since) / 60) if since else 0
        text = f"DX mode off: port(s) {', '.join(map(str, ports))}, by {by}" + (f" ({reason})" if reason else '') \
               + f", after {minutes} min"
        logger.info(text)
        self._notify(text)
        self._emit(False, by, ports)
        return True

    @staticmethod
    def auto_reasons(cfg) -> frozenset:
        """ X-H: reasons from the config, unknown ones dropped; nothing valid = ['dx'] """
        raw = cfg.get('auto_reasons')
        if isinstance(raw, str):
            raw = [raw]
        try:
            got = frozenset(str(r).strip().lower() for r in raw or ()) & frozenset(AUTO_REASONS)
        except TypeError:
            got = frozenset()
        return got or frozenset(('dx',))

    def on_station_alarm(self, event):
        """ MH add_station_alarm_listener (doc/specs/station_alarm.txt section 5): runs in the tasker thread,
            maybe under the MH lock - only queues; tick() decides """
        if not isinstance(event, dict) or event.get('event') != 'station_alarm':
            return
        reason = str(event.get('reason', ''))
        if reason not in AUTO_REASONS:
            return                                  # 'more' (flood brake summary) and unknown reasons
        port = event.get('port')
        port = port if isinstance(port, int) and not isinstance(port, bool) else None
        self._alarms.append((reason, port))

    def _alarm_queue(self):
        """ tick(): the queued station alarms; only reasons in auto_reasons count (X10: 'dx' by default) """
        cfg = None
        while self._alarms:
            try:
                reason, port = self._alarms.popleft()
            except IndexError:
                return
            if cfg is None:
                cfg = self.cfg()
            if reason not in self.auto_reasons(cfg) or not self._dx_alarm_on():
                continue
            if self._ports:
                with self._lock:
                    self._tail_until = 0.0           # DX again: the tail starts anew later
            if not cfg.get('auto_on_dx_alarm') or (port is not None and port in self._ports):
                continue
            if self._ports or not cfg.get('ports'):
                ports = None if port is None else [port]
            else:
                ports = None                         # fixed port list of the config
            self.start(ports, by='dx_alarm')

    def on_dx_alarm(self, on=True):
        """ E1, from core_api.set_dxAlarm(): on = new DX alarm, off = alarm reset (by hand or auto reset).
            With the station alarm listener (station_alarm_on) the start comes from on_station_alarm with its
            reason (X-H); here only the reset (tail) """
        if on and (self.station_alarm_on or not self._dx_alarm_on()):
            return False
        if on:
            if self._ports:
                with self._lock:
                    self._tail_until = 0.0       # DX again: the tail starts anew later
                if not self.cfg().get('auto_on_dx_alarm'):
                    return False
                port_id = self._alarm_port()
                if port_id is None or port_id in self._ports:
                    return False
                return self.start([port_id], by='dx_alarm')
            if not self.cfg().get('auto_on_dx_alarm'):
                return False
            return self.start(None, by='dx_alarm')
        with self._lock:
            if self._ports and self._by_alarm and not self._tail_until:
                self._tail_until = self._clock() + float(self.cfg().get('tail_min') or 0) * 60
        return False

    def tick(self):
        """ core tasker (1 s): queued station alarms, tail after the DX alarm, maximum time """
        if self._alarms:
            self._alarm_queue()
        if not self._ports:
            return
        now = self._clock()
        if self._until and now >= self._until:
            self.stop('max_time', 'maximum time reached')
        elif self._tail_until and now >= self._tail_until:
            self.stop('dx_alarm', 'DX alarm over')

    def close(self):
        """ PoPT ends: the mode ends with it (nothing in the config to undo), no pushes into closing areas """
        with self._lock:
            self._closed = True
            was = bool(self._ports)
            self._ports, self._quiet, self._overlay, self._factor = frozenset(), frozenset(), _EMPTY, _EMPTY
            self._variant_calls = ()
        if was:
            logger.info("DX mode: ended with PoPT")

    def ack_was_active(self):
        """ GUI/CLI showed the hint 'was on when PoPT ended': clear it (also in the state file) """
        if not self.was_active:
            return
        self.was_active = 0.0
        if not self._ports:
            self._write_state(False)

    def status(self) -> dict:
        """ for GUI/CLI: {'ports', 'by', 'since', 'until', 'left_s', 'tail_until', 'auto', 'auto_reasons'};
        auto/auto_reasons (B8): whether a station alarm starts it by itself and which reasons """
        ports, now = self._ports, self._clock()
        cfg = self.cfg()
        return {'ports': sorted(ports), 'by': self._by, 'since': self._since, 'until': self._until,
                'left_s': max(0, int(self._until - now)) if ports and self._until else 0,
                'tail_until': self._tail_until,
                'auto': bool(cfg.get('auto_on_dx_alarm')), 'auto_reasons': sorted(self.auto_reasons(cfg))}

    # ================================================================== helpers
    @staticmethod
    def _fields(ports, cfg):
        overlay, factor = {}, {}
        params = cfg.get('port_params') or {}
        nodes = cfg.get('nodes_factor', 1)
        for port_id in ports:
            raw = params.get(port_id, params.get(str(port_id))) or {}
            ent = {}
            for key in OVERLAY_KEYS:
                try:
                    val = int(raw[key])
                except (KeyError, TypeError, ValueError):
                    continue
                if val >= 1:
                    ent[key] = val
            if ent:
                overlay[port_id] = MappingProxyType(ent)
            try:
                factor[port_id] = max(1, int(nodes))
            except (TypeError, ValueError):
                factor[port_id] = 1
        return MappingProxyType(overlay), MappingProxyType(factor)

    def _bbs_fwd(self, port_id, stop: bool):
        try:
            bbs = self._core.get_bbs()
            if bbs is None:
                return
            if stop:
                bbs.stop_fwd(port_id, until_resume=True)
            elif hasattr(bbs, 'resume_fwd'):
                bbs.resume_fwd(port_id)
        except TypeError:
            logger.info(f"DX mode: port {port_id}: BBS has no forward stop until resume yet")
        except Exception as ex:
            logger.error(f"DX mode: port {port_id}: BBS forward {'stop' if stop else 'resume'} failed: {ex!r}")

    def _ft_pause(self, port_id, on: bool):
        try:
            port = self._core.port_manager.ax25_ports.get(port_id)
            conns = list(getattr(port, 'connections', {}).values()) if port is not None else []
        except Exception:       # port closing meanwhile: no transfers to pause on it
            conns = []
        for conn in conns:
            ft = getattr(conn, 'ft_obj', None)
            request = getattr(ft, 'request_set_pause', None)
            if not callable(request):
                continue
            try:
                if request(on, 'dx') is False and on:
                    logger.info(f"DX mode: port {port_id}: file transfer can not pause, it goes on")
            except Exception as ex:
                logger.error(f"DX mode: port {port_id}: file transfer pause failed: {ex!r}")

    def _own_calls(self, ports) -> list:
        calls = []
        for port_id in ports:
            for call in self._port_cfg(port_id).get('parm_StationCalls', []) or []:
                if call and call not in calls:
                    calls.append(call)
        return calls

    def _set_variant(self, ports, variant):
        try:
            from cli.station_texts import set_active_variant
        except ImportError:
            return
        done = []
        for call in self._own_calls(ports):
            try:
                if set_active_variant(call, variant):
                    done.append((call, variant))
            except Exception as ex:
                logger.error(f"DX mode: text variant for {call} failed: {ex!r}")
        with self._lock:
            self._variant_calls = tuple(dict.fromkeys(self._variant_calls + tuple(done)))

    @staticmethod
    def _reset_variant(calls):
        """ back to normal, but only where the variant is still the one this mode set: a TEXT VAR of the sysop
            or a scheduler rule set meanwhile stays (whoever sets last wins, CLI>CORE-1) """
        if not calls:
            return
        try:
            from cli.station_texts import set_active_variant, get_active_variant
        except ImportError:
            return
        for call, variant in calls:
            try:
                if get_active_variant(call) != variant:
                    continue
                set_active_variant(call, '')
            except Exception as ex:
                logger.error(f"DX mode: text variant reset for {call} failed: {ex!r}")

    @staticmethod
    def _notify(text):
        try:
            from core import notify
            notify.publish('dx_mode', text)
        except Exception as ex:
            logger.debug(f"DX mode: notify failed: {ex!r}")

    def _state_path(self):
        base = self._data_dir
        if base is None:
            try:
                from cfg.constant import CFG_data_path
                base = CFG_data_path
            except ImportError:
                return None
        return os.path.join(base, STATE_FILE)

    def _read_state(self) -> float:
        """ 'active since' of a mode that was on when PoPT ended (0.0 = no) """
        path = self._state_path()
        try:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
            return float(data.get('active_since') or 0.0) if data.get('active') else 0.0
        except (OSError, ValueError, TypeError, AttributeError):
            return 0.0

    def _write_state(self, active: bool):
        path = self._state_path()
        if path is None:
            return
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump({'active': bool(active), 'active_since': self._since if active else 0.0,
                           'ports': sorted(self._ports)}, f)
            replace_retry(tmp, path)        # Windows: a synced folder / scanner may hold the file shortly
        except OSError as ex:
            logger.warning(f"DX mode: state file not written: {ex!r}")
