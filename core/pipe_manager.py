"""
Pipe service (PRIO 60 S1 = P2, planung/PIPE/SKIZZE_P2.md): the one write path for pipes.

GUI, CLI, PRP and connections no longer touch port.pipes or POPT_CFG.*pipe_CFG* directly, they call:
    list_cfgs() / validate(cfg) / save(cfg, old_key) / remove(key)          configuration
    start(key) / stop(key) / attach_to_conn(conn, cfg) / detach_from_conn(conn)   run time
    init_port(port_id) / close_port(port_id) / close_all()                  port life cycle (PortManager, PoPT exit)
    status(key=None) / task()                                               state for GUI/CLI/PRP, tasker beat
Outside key = the config key '<port>-<own call>' (port -1 = every port). The run time uid stays inside.

S6 (P3b): the pipes run in core/pipe: ONE PipeLoop thread for all backends (core/pipe/loop.py), runtime.UiPipe /
ConnPipe per pipe (core/pipe/runtime.py) and the AX.25 endpoints of DEV-AX25 (ax25_util/pipe_endpoint.py):
UiPipeEndpoint per port (port.add_ui_endpoint), ConnPipeEndpoint as app binder of a connection (attach_to_conn).
Nothing here blocks on the network: backends open, read, write and close in the loop thread; the manager's RLock
covers only its own tables. Old AX25Pipe objects in port.pipes (conn.set_pipe until DEV-AX25 delegates it) are
still closed, listed and ticked. The old method names stay one round as forwarders.
Tk-free. Python >= 3.8.
"""
import collections
import logging
import threading
from functools import partial

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.pipe_cfg import BACKENDS        # one source with the schema (S8)
from cfg.popt_config import POPT_CFG
from core.pipe.loop import Channel, PipeLoop
from core.pipe.runtime import ConnPipe, UiPipe, clamped, file_c_text, line_mode, loopback_client, make_backend, \
    queue_limit

MAX_PORT_ID = 9         # cfg.constant.MAX_PORTS - 1 (read at run time where possible)
PROTO_CONN_MAX = 4      # connections at once on one 'proto' pipe (SECURITY>CORE-5 SOLL-5)
PROTO_CONN_ONE = ('tcp-server', 'serial')  # one listener / one device: a second connection would wait forever
STOP_WAIT_S = 0.5       # stop/replace of a UI pipe waits at most this long for the loop to close its backend


def cfg_key(cfg: dict) -> str:
    """ '<port>-<own call>' as in pipe_cfgs; '' without a call """
    call = str((cfg or {}).get('pipe_parm_own_call', '') or '')
    if not call:
        return ''
    try:
        port = int((cfg or {}).get('pipe_parm_port', -1))
    except (TypeError, ValueError):
        port = -1
    return f'{port}-{call}'


def kind_of(cfg: dict) -> str:
    """ 'proto' = a connection to this call gets the pipe; 'ui' = permanent UI pipe; 'temp' = UI pipe not stored """
    if (cfg or {}).get('pipe_parm_Proto', False):
        return 'proto'
    return 'ui' if (cfg or {}).get('pipe_parm_permanent', False) else 'temp'


def proto_conn_limit(cfg: dict) -> int:
    return 1 if cfg.get('pipe_parm_backend', 'file') in PROTO_CONN_ONE else PROTO_CONN_MAX


def _masked_target(cfg: dict) -> str:
    """ backend target without a clear address (allowed in PRP and logs) """
    import os
    backend = cfg.get('pipe_parm_backend', 'file')
    if backend == 'file':
        names = [os.path.basename(str(cfg.get(k, '') or '')) for k in ('pipe_parm_pipe_tx', 'pipe_parm_pipe_rx')]
        return ' / '.join(n or '-' for n in names)
    addr = cfg.get('pipe_be_address') or ('', 0)
    if backend == 'serial':
        try:
            return f"{os.path.basename(str(addr[0]))} @ {addr[1]}"
        except (TypeError, IndexError):
            return '-'
    try:
        from ax25.ax25Error import fmt_addr
        return fmt_addr(tuple(addr))
    except Exception:       # broken address in an old config: show nothing rather than fail the status
        return '-'


def _max_port_id() -> int:
    try:
        from cfg.constant import MAX_PORTS
        return int(MAX_PORTS) - 1
    except (ImportError, TypeError, ValueError):
        return MAX_PORT_ID


class PipeManager:
    def __init__(self, popt_handler):
        logger.info("Pipe-Manager: Init")
        self._popt_handler = popt_handler
        self._lock = threading.RLock()
        self._last_error = {}           # key -> last start error (status)
        self._loop = None               # core/pipe PipeLoop, built with the first pipe (S6)
        self._ui = {}                   # key -> runtime.UiPipe
        self._conns = {}                # token -> runtime.ConnPipe
        self._ended = collections.deque()   # (token, reason) from on_end of connection endpoints (any thread)

    # ================================================================== configuration
    @staticmethod
    def list_cfgs() -> dict:
        """ copy of pipe_cfgs: {key: cfg} """
        import copy
        return copy.deepcopy(POPT_CFG.get_pipe_CFG())

    @staticmethod
    def validate(cfg: dict) -> list:
        """ [(field, str_key, args)], empty = valid. str_key: text keys for the GUI (DEV-GUI adds them, P6).
            P4/P5 (schema, path rule) add their rules here later """
        from fnc.ax25_fnc import validate_ax25Call
        from fnc.socket_fnc import check_ip_add_format
        errs = []
        cfg = cfg if isinstance(cfg, dict) else {}
        call = str(cfg.get('pipe_parm_own_call', '') or '')
        if not call or not validate_ax25Call(call):
            errs.append(('pipe_parm_own_call', 'pipe_err_call', (call,)))
        address = str(cfg.get('pipe_parm_address_str', '') or '').split()
        if not cfg.get('pipe_parm_Proto', False):
            if not address or not validate_ax25Call(address[0]):
                errs.append(('pipe_parm_address_str', 'pipe_err_dest', (address[0] if address else '',)))
            for via in address[1:]:
                if not validate_ax25Call(via):
                    errs.append(('pipe_parm_address_str', 'pipe_err_via', (via,)))
        try:
            port = int(cfg.get('pipe_parm_port', -1))
        except (TypeError, ValueError):
            port = None
        if port is None or port < -1 or port > _max_port_id():
            errs.append(('pipe_parm_port', 'pipe_err_port', (cfg.get('pipe_parm_port'),)))
        backend = cfg.get('pipe_parm_backend', 'file')
        if backend not in BACKENDS:
            errs.append(('pipe_parm_backend', 'pipe_err_backend', (backend,)))
        elif backend == 'file':
            if not (cfg.get('pipe_parm_pipe_tx') or cfg.get('pipe_parm_pipe_rx')):
                errs.append(('pipe_parm_pipe_tx', 'pipe_err_file', ()))
        else:
            addr = cfg.get('pipe_be_address')
            host, num = '', 0
            try:
                host, num = str(addr[0] or ''), int(addr[1])
            except (TypeError, ValueError, IndexError):
                pass                                    # unreadable address: host '' / port 0 -> error below
            if backend == 'serial':
                if not host or num <= 0:
                    errs.append(('pipe_be_address', 'pipe_err_serial', ()))
            elif backend == 'tcp-server' and addr is None:
                pass                                    # no address: the code uses 127.0.0.1 (PIPE_TCP_DEFAULT_ADDR)
            elif not host or not 0 < num < 65536 or (backend == 'tcp-server' and not check_ip_add_format(host)):
                errs.append(('pipe_be_address', 'pipe_err_addr', ()))
        return errs

    @staticmethod
    def warnings(cfg: dict) -> list:
        """ [(field, str_key, args)]: allowed, but the GUI shows it loudly (SECURITY>CORE-3 SOLL-4) """
        cfg = cfg if isinstance(cfg, dict) else {}
        out = []
        if loopback_client(cfg):
            out.append(('pipe_be_address', 'pipe_warn_loopback', ()))
        return out

    def save(self, cfg: dict, old_key: str = '') -> tuple:
        """ (key, errors). All or nothing: check, then config and run time together.
            'ui' pipes are (re)started; a failed start keeps the old config and starts the old pipe again.
            'proto' pipes are stored only (a connection takes them). 'temp' pipes are started, never stored. """
        errs = self.validate(cfg)
        if errs:
            return '', errs
        cfg = dict(cfg)
        key, kind = cfg_key(cfg), kind_of(cfg)
        with self._lock:
            cfgs = POPT_CFG.get_pipe_CFG()
            if kind != 'temp' and key != old_key and key in cfgs:
                return '', [('pipe_parm_own_call', 'pipe_err_exists', (key,))]
            old_cfg = cfgs.get(old_key) if old_key else None
            if kind in ('ui', 'temp'):
                if old_key:
                    self._stop_key(old_key)
                if key != old_key:
                    self._stop_key(key)
                if not self._start_cfg(key, cfg):
                    error = self._last_error.get(key, '')
                    if old_cfg is not None and kind_of(old_cfg) == 'ui':
                        self._start_cfg(old_key, old_cfg)
                        self._last_error[old_key] = f'change not applied: {error}'   # old one runs again
                    return '', [('pipe_parm_backend', 'pipe_err_start', (error,))]
            elif old_key and old_cfg is not None and kind_of(old_cfg) == 'ui':
                self._stop_key(old_key)                 # was a UI pipe, now a proto pipe
            if kind != 'temp':
                if old_key and old_key != key:
                    POPT_CFG.del_pipe_CFG(old_key)
                POPT_CFG.set_pipe_CFG(cfg)
        logger.info(f"Pipe-Manager: saved {key} ({kind})")
        return key, []

    def remove(self, key: str) -> bool:
        """ config away and the running pipe(s) of the key closed """
        with self._lock:
            known = key in POPT_CFG.get_pipe_CFG()
            if known:
                POPT_CFG.del_pipe_CFG(key)
            stopped = self._stop_key(key)
            self._last_error.pop(key, None)
        return bool(known or stopped)

    # ================================================================== run time
    def start(self, key: str) -> bool:
        """ build or replace the pipe(s) of a stored UI pipe; True = runs on at least one port """
        with self._lock:
            cfg = POPT_CFG.get_pipe_CFG().get(key)
            if not cfg or kind_of(cfg) != 'ui':
                return False
            self._stop_key(key)
            return self._start_cfg(key, cfg)

    def stop(self, key: str) -> bool:
        with self._lock:
            return self._stop_key(key)

    def attach_to_conn(self, conn, cfg: dict = None) -> bool:
        """ S6: a connection to an own call with a 'proto' pipe gets backend + ConnPipeEndpoint (app binder of
            DEV-AX25) instead of the CLI. False: no pipe (config missing, backend not buildable, attach refused at
            once). A refusal in the port job comes later through on_end and is cleaned up in task(). """
        if cfg is None:
            cfg = POPT_CFG.get_pipe_CFG_fm_UID(call=str(getattr(conn, 'my_call_str', '')), port_id=-1)
        if not cfg or self.validate(cfg):       # incomplete config (e.g. imported without own call): no pipe
            return False
        cfg = dict(cfg)
        key = cfg_key(cfg)
        reconnect = bool(cfg.get('pipe_be_reinit_conn', False))    # old behavior: backend gone -> link ends
        try:
            from ax25.ax25_util.pipe_endpoint import ConnPipeEndpoint
            port_id = int(getattr(getattr(conn, 'own_port', None), 'port_id', -1))
            backend = make_backend(cfg, port_id=port_id, reconnect=reconnect)
            loop = self._get_loop()
            # built now, opened later: the loop gets it in _start_conn_pipes() once the link is accepted
            channel = Channel(backend, queue_limit(cfg), f'{key} {getattr(conn, "uid", "")}', line_mode(cfg))
        except Exception as ex:
            logger.error(f"Pipe-Manager: pipe on connection {getattr(conn, 'uid', '?')} not built: {ex!r}")
            self._last_error[key] = f'not built: {ex!r}'[:200]
            return False
        token = object()
        endpoint = ConnPipeEndpoint(channel, partial(loop.put, channel), partial(self._on_conn_end, token),
                                    paclen=clamped(cfg, 'pipe_parm_PacLen', 0),
                                    maxframe=clamped(cfg, 'pipe_parm_MaxFrame', 0))
        file_c_text(cfg, channel)
        limit = proto_conn_limit(cfg)
        with self._lock:
            busy = sum(1 for cp in self._conns.values() if cp.key == key and not cp.closing)
            if busy < limit:
                self._conns[token] = ConnPipe(key, cfg, channel, endpoint, conn)
        if busy >= limit:
            # SOLL-5: every caller would get its own backend (a tcp-server one waits for its address forever)
            log_throttled(logger, logging.WARNING, ('pipe_busy', key),
                          f"Pipe-Manager: pipe {key} busy ({busy} connection(s), max {limit}): connection refused")
            self._last_error[key] = f'busy: max {limit} connection(s)'
            return False
        ok = endpoint.attach(conn)
        if ok:
            logger.info(f"Pipe-Manager: pipe {key} on connection {getattr(conn, 'uid', '?')}")
            self._start_conn_pipes()        # set on a running link: its backend starts at once
        return bool(ok)

    def _start_conn_pipes(self):
        """ SECURITY>CORE-3 MUSS-1: a backend of a connected pipe opens only when its link is accepted. The
            connection object (and its pipe binding) comes with any first frame (XID, RR, I); the allowlist asks
            at the SABM. Until then nothing reaches the TCP service or the device. """
        with self._lock:
            waiting = [cp for cp in self._conns.values() if not cp.started and not cp.closing]
        for cp in waiting:
            if not cp.link_up():
                continue
            with self._lock:
                if cp.started or cp.closing:
                    continue
                cp.started = True
            try:
                self._get_loop().add_channel(cp.channel)
            except Exception as ex:
                logger.error(f"Pipe-Manager: backend of pipe {cp.key} not started: {ex!r}")
                self._last_error[cp.key] = f'not started: {ex!r}'[:200]
                cp.closing = True
                cp.endpoint.close('backend not started')

    @staticmethod
    def detach_from_conn(conn) -> bool:
        """ pipe away, the link stays and gets its CLI back (as the old pipe). conn.del_pipe_fm_conn runs in the
            port thread: endpoint -> ConnPipeEndpoint.detach -> on_end('detached: ...') -> task() cleans up """
        if getattr(conn, 'pipe', None) is None:
            return False
        try:
            conn.del_pipe_fm_conn()
            return True
        except Exception as ex:
            logger.error(f"Pipe-Manager: removing pipe from connection failed: {ex!r}")
            return False

    def _on_conn_end(self, token, reason: str):
        """ on_end of a ConnPipeEndpoint: any thread (port thread), never blocks; task() cleans up """
        cp = self._conns.get(token)     # no lock: a single dict lookup, the port thread must not wait here
        if cp is not None:
            cp.closing = True           # ended (e.g. detached): no close()/DISC from task/close_port/close_all
        self._ended.append((token, str(reason)))

    def _get_loop(self):
        with self._lock:
            if self._loop is None:
                self._loop = PipeLoop()
            return self._loop

    def _ports(self, port_id: int) -> list:
        """ [(port_id, port)]: one port, or every port with a running device for port -1 (S9) """
        try:
            ports = dict(self._popt_handler.get_all_ports())
        except Exception:       # core not up yet / closing: no ports
            return []
        if port_id == -1:
            return [(pid, p) for pid, p in ports.items() if getattr(p, 'device_is_running', False)]
        port = ports.get(port_id)
        return [(port_id, port)] if port is not None else []

    def _start_cfg(self, key: str, cfg: dict, only_port=None) -> bool:
        """ UI pipe on its port(s); a running pipe of the key keeps its backend and gets the missing endpoints.
            only_port: just this port (init_port). A stored config that does not validate never starts (an import
            brings a new pipe with own_call '' - LOCAL_FIELDS, SECURITY>CORE-3 SOLL-2) """
        errs = self.validate(cfg)
        if errs:
            field, text_key, _args = errs[0]
            self._last_error[key] = f'invalid: {field} ({text_key})'
            log_throttled(logger, logging.WARNING, ('pipe_invalid', key),
                          f"Pipe-Manager: pipe {key} not started, config invalid: {field} ({text_key})")
            return False
        try:
            port_id = int(cfg.get('pipe_parm_port', -1))
        except (TypeError, ValueError):
            port_id = -1
        ports = [(pid, p) for pid, p in self._ports(port_id) if only_port is None or pid == only_port]
        ports = [(pid, p) for pid, p in ports if hasattr(p, 'add_ui_endpoint')]
        if not ports:
            self._last_error.setdefault(key, 'no running port')
            return key in self._ui
        ui = self._ui.get(key)
        new = ui is None
        if new:
            try:
                loop = self._get_loop()
                channel = loop.add(make_backend(cfg, port_id=port_id, reconnect=True), limit=queue_limit(cfg),
                                   name=key, line_mode=line_mode(cfg))
            except Exception as ex:
                logger.error(f"Pipe-Manager: UI pipe {key} not built: {ex!r}")
                self._last_error[key] = f'not built: {ex!r}'[:200]
                return False
            ui = UiPipe(key, cfg, loop, channel)
            file_c_text(cfg, channel)
        for pid, port in ports:
            old = ui.endpoints.pop(pid, None)
            if old is not None:
                old[0].remove_ui_endpoint(old[1])
            ep = ui.new_endpoint()
            if port.add_ui_endpoint(ep):
                ui.endpoints[pid] = (port, ep)
            else:
                self._last_error[key] = f'port {pid}: address already used by another UI pipe'
        if not ui.endpoints:
            if new:
                ui.loop.remove(ui.channel, wait_s=STOP_WAIT_S)
            return False
        self._ui[key] = ui
        self._last_error.pop(key, None)
        logger.info(f"Pipe-Manager: UI pipe {key} on port(s) {sorted(ui.endpoints)}")
        return True

    def _ports_all(self) -> list:
        try:
            return list(dict(self._popt_handler.get_all_ports()).items())
        except Exception:       # core not up yet / closing: no ports
            return []

    def _stop_key(self, key: str) -> bool:
        ui = self._ui.pop(key, None) if key else None
        if ui is None:
            return self._stop_legacy_key(key)
        for port, ep in ui.endpoints.values():
            try:
                port.remove_ui_endpoint(ep)
            except Exception as ex:
                logger.warning(f"Pipe-Manager: removing UI pipe {key} from its port failed: {ex!r}")
        ui.endpoints.clear()
        ui.loop.remove(ui.channel, wait_s=STOP_WAIT_S)
        self._stop_legacy_key(key)
        return True

    def _stop_legacy_key(self, key: str) -> bool:
        """ old AX25Pipe objects in port.pipes (until DEV-AX25 switches conn.set_pipe; tests of the old class) """
        found = []
        for _pid, port in self._ports_all():
            for pipe in list(getattr(port, 'pipes', {}).values()):
                if pipe is None or getattr(pipe, 'get_pipe_connection', lambda: None)() is not None:
                    continue
                try:
                    if cfg_key(pipe.get_cfg_fm_pipe()) == key:
                        found.append((port, pipe))
                except Exception:       # half built pipe without config: not ours
                    continue
        for port, pipe in found:
            try:
                port.del_pipe(pipe)
            except Exception as ex:
                logger.warning(f"Pipe-Manager: removing pipe {key} from its port failed: {ex!r}")
            try:
                pipe.close_pipe()
            except Exception as ex:
                logger.warning(f"Pipe-Manager: closing pipe {key} failed: {ex!r}")
        return bool(found)

    # ================================================================== port life cycle
    def init_port(self, port_id: int):
        """ start the stored UI pipes of this port (and of port -1); idempotent: a second call replaces the
            endpoint, the backend of a running pipe stays """
        with self._lock:
            for key, cfg in POPT_CFG.get_pipe_CFG().items():
                if kind_of(cfg) != 'ui':
                    continue
                try:
                    cfg_port = int(cfg.get('pipe_parm_port', -1))
                except (TypeError, ValueError):
                    continue
                if cfg_port not in (-1, port_id):
                    continue
                logger.info(f"Pipe-Manager: Init Pipe {key} on Port: {port_id}.")
                if not self._start_cfg(key, cfg, only_port=port_id):
                    self._last_error.setdefault(key, f'port {port_id}: start failed (see log)')

    def close_port(self, port_id: int) -> bool:
        """ endpoints of this port away; a UI pipe without ports left closes its backend; pipes of connections on
            this port end with DISC (the port takes the links down anyway) """
        with self._lock:
            for key, ui in list(self._ui.items()):
                entry = ui.endpoints.pop(port_id, None)
                if entry is not None:
                    try:
                        entry[0].remove_ui_endpoint(entry[1])
                    except Exception as ex:
                        logger.warning(f"Pipe-Manager: removing UI pipe {key} from port {port_id} failed: {ex!r}")
                if not ui.endpoints:
                    del self._ui[key]
                    ui.loop.remove(ui.channel, wait_s=STOP_WAIT_S)
            conns = [cp for cp in self._conns.values() if cp.port_id == port_id]
        for cp in conns:
            if cp.closing:              # already ended or closing (a detached pipe keeps its link)
                continue
            cp.closing = True
            cp.endpoint.close('port closed')
        port = self._popt_handler.get_port_by_index(port_id)
        if not hasattr(port, 'pipes'):
            return True
        logger.info(f"Pipe-Manager: Closing Pipes on Port {port_id}")
        for pip_uid, pipe in list(port.pipes.items()):
            if hasattr(pipe, 'close_pipe'):
                try:
                    pipe.close_pipe(disco_ax25=True)
                except Exception as ex:
                    logger.error(f"Pipe-Manager: closing pipe {pip_uid} failed: {ex!r}")
        # entries stay: the port thread walks port.pipes without a lock; the port object goes away anyway
        return True

    def close_all(self):
        """ PoPT exit: every endpoint, every backend (in the loop thread), the loop; old pipes as before """
        with self._lock:
            uis, self._ui = list(self._ui.values()), {}
            conns, self._conns = list(self._conns.values()), {}
            loop, self._loop = self._loop, None
        for ui in uis:
            for port, ep in ui.endpoints.values():
                try:
                    port.remove_ui_endpoint(ep)
                except Exception as ex:     # one broken port must not keep the others open at PoPT exit
                    logger.error(f"Pipe-Manager: removing UI pipe {ui.key} failed: {ex!r}")
        for cp in conns:
            if cp.closing:
                continue
            cp.closing = True
            try:
                cp.endpoint.close('PoPT end')
            except Exception as ex:
                logger.error(f"Pipe-Manager: closing pipe of {cp.conn_uid} failed: {ex!r}")
        if loop is not None:
            logger.info(f"Pipe-Manager: Closing {len(uis) + len(conns)} pipe backends..")
            loop.stop()
        pipes = self.get_all_pipes(running_only=False)      # S8: also ports whose device is down (server sockets)
        for n, pipe in enumerate(pipes, 1):
            if not hasattr(pipe, 'close_pipe'):
                continue
            try:
                pipe.close_pipe(disco_ax25=True)
            except Exception as ex:     # one broken pipe must not keep the others open at PoPT exit
                logger.error(f"Pipe-Manager: closing pipe {n} failed: {ex!r}")

    # ================================================================== state, beat
    def status(self, key: str = None):
        """ one dict per pipe (only plain types, the target masked); key given: the dict of that key or {}.
            state: 'off' | 'starting' | 'up' | 'waiting' (backend retries) | 'error'.
            rx_bytes: air -> backend, tx_bytes: backend -> air, waiting: bytes queued for air """
        rows, seen = [], set()
        with self._lock:        # save/init_port replace endpoints under it: read them under it too (cheap, no I/O)
            for ui in self._ui.values():
                seen.add(ui.key)
                row = self._row(ui.key, ui.cfg, int(ui.cfg.get('pipe_parm_port', -1)), kind_of(ui.cfg), '', '')
                rows.append(self._fill(row, ui.channel, ports=sorted(ui.endpoints), **ui.counters()))
            for cp in self._conns.values():
                seen.add(cp.key)
                row = self._row(cp.key, cp.cfg, cp.port_id, 'conn', '', cp.conn_uid)
                ep = cp.endpoint.status()
                rows.append(self._fill(row, cp.channel, rnr=bool(ep.get('rnr')),
                                       rx_pending=ep.get('rx_pending', 0)))
        for pid, port in self._ports_all():
            for pipe in list(getattr(port, 'pipes', {}).values()):
                if pipe is None:
                    continue
                try:
                    cfg = pipe.get_cfg_fm_pipe()
                    conn = pipe.get_pipe_connection()
                    err = bool(pipe.is_error())
                    running = bool(getattr(pipe, 'is_running', True))
                except Exception:       # half built pipe: left out of the status
                    continue
                k = cfg_key(cfg)
                seen.add(k)
                rows.append(self._row(k, cfg, pid, 'conn' if conn is not None else kind_of(cfg),
                                      'error' if err else ('up' if running else 'off'),
                                      str(getattr(conn, 'uid', '') or '') if conn is not None else ''))
        for k, cfg in POPT_CFG.get_pipe_CFG().items():
            if k not in seen:
                try:
                    port = int(cfg.get('pipe_parm_port', -1))
                except (TypeError, ValueError):
                    port = -1
                rows.append(self._row(k, cfg, port, kind_of(cfg), 'off', ''))
        if key is not None:
            return next((r for r in rows if r['key'] == key), {})
        return rows

    def _row(self, key, cfg, port, kind, state, conn_uid) -> dict:
        address = str(cfg.get('pipe_parm_address_str', '') or '').split()
        return {'key': key, 'port': int(port), 'own_call': str(cfg.get('pipe_parm_own_call', '') or ''),
                'dest': address[0] if address else '', 'kind': kind,
                'backend': str(cfg.get('pipe_parm_backend', 'file')), 'target': _masked_target(cfg),
                'state': state, 'rx_bytes': 0, 'tx_bytes': 0, 'last_error': self._last_error.get(key, ''),
                'since': 0.0, 'conn_uid': conn_uid}

    @staticmethod
    def _fill(row: dict, channel, **extra) -> dict:
        st = channel.status()
        row.update(state=st['state'], rx_bytes=st['rx_bytes'], tx_bytes=st['tx_bytes'], since=st['since'],
                   waiting=len(channel.to_ax25), dropped=st['dropped'], client=st['client'], **extra)
        if st['last_error'] and st['state'] in ('error', 'waiting'):
            row['last_error'] = st['last_error']
        return row

    def task(self):
        """ core tasker beat (0.5 s): ended connection pipes cleaned up, a connection pipe whose backend failed
            for good ends its link; old pipe objects get their cron as before """
        while self._ended:
            token, reason = self._ended.popleft()
            with self._lock:
                cp = self._conns.pop(token, None)
                loop = self._loop
            if cp is None:
                continue
            logger.info(f"Pipe-Manager: pipe {cp.key} of {cp.conn_uid or '?'} ended ({reason})")
            if reason.startswith('refused'):
                self._last_error[cp.key] = reason[:200]
            if loop is not None:
                loop.remove(cp.channel, wait_s=0)       # the loop closes the backend; nothing waits here
        self._start_conn_pipes()
        with self._lock:
            conns = list(self._conns.values())
        for cp in conns:
            if not cp.closing and cp.channel.backend.state == 'error':
                cp.closing = True
                error = cp.channel.backend.last_error or 'backend error'
                self._last_error[cp.key] = error[:200]
                cp.endpoint.close(error)
        for pipe in self.get_all_pipes():
            if not hasattr(pipe, 'cron_exec'):
                continue
            try:
                pipe.cron_exec()
            except Exception as ex:     # one broken pipe must not stop the others nor the core tasker
                log_throttled(logger, logging.ERROR, ('pipe_task', getattr(pipe, 'uid', id(pipe))),
                              f"PipeManager: pipe task failed: {ex!r}")

    def get_all_pipes(self, running_only=True):
        """ the old AX25Pipe objects in port.pipes (the new pipes live in the PipeLoop) """
        ret = []
        for port_id, port in self._ports_all():
            if running_only and not getattr(port, 'device_is_running', False):
                continue
            for pipe_uid, pipe in list(getattr(port, 'pipes', {}).items()):
                if pipe is not None:
                    ret.append(pipe)
        return ret

    # ================================================================== old names (one round, SKIZZE_P2 §5)
    def pipeTool_init_by_port(self, port_id: int):
        return self.init_port(port_id)

    def close_pipes_by_port(self, port_id: int):
        return self.close_port(port_id)

    def close_all_pipes(self):
        return self.close_all()

    def pipeTool_task(self):
        return self.task()
