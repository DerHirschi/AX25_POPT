"""
Pipe service (PRIO 60 S1 = P2, planung/PIPE/SKIZZE_P2.md): the one write path for pipes.

GUI, CLI, PRP and connections no longer touch port.pipes or POPT_CFG.*pipe_CFG* directly, they call:
    list_cfgs() / validate(cfg) / save(cfg, old_key) / remove(key)          configuration
    start(key) / stop(key) / attach_to_conn(conn, cfg) / detach_from_conn(conn)   run time
    init_port(port_id) / close_port(port_id) / close_all()                  port life cycle (PortManager, PoPT exit)
    status(key=None) / task()                                               state for GUI/CLI/PRP, tasker beat
Outside key = the config key '<port>-<own call>' (port -1 = every port). The run time uid stays inside.

The running pipes live in port.pipes as before (the port thread reads it without a lock); the manager only changes
it through port.add_pipe/del_pipe. Its own RLock serializes the manager calls. Under it only close_pipe() without
wait (quick: close the sockets) and the pipe start, which for a TCP client still connects at once like before; the
start moves into the pipe loop thread with P3b. The old method names stay one round as forwarders.
Tk-free. Python >= 3.8.
"""
import logging
import threading

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG

BACKENDS = ('file', 'serial', 'tcp-server', 'tcp-client')
MAX_PORT_ID = 9         # cfg.constant.MAX_PORTS - 1 (read at run time where possible)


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

    @staticmethod
    def attach_to_conn(conn, cfg: dict = None) -> bool:
        """ pipe on a connection (today conn.set_pipe; from P3a the AX.25 endpoint of DEV-AX25) """
        try:
            return bool(conn.set_pipe(pipe_cfg=cfg))
        except Exception as ex:
            logger.error(f"Pipe-Manager: pipe on connection failed: {ex!r}")
            return False

    @staticmethod
    def detach_from_conn(conn) -> bool:
        if getattr(conn, 'pipe', None) is None:
            return False
        try:
            conn.del_pipe_fm_conn()
            return True
        except Exception as ex:
            logger.error(f"Pipe-Manager: removing pipe from connection failed: {ex!r}")
            return False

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

    def _start_cfg(self, key: str, cfg: dict) -> bool:
        try:
            port_id = int(cfg.get('pipe_parm_port', -1))
        except (TypeError, ValueError):
            port_id = -1
        started = False
        for pid, port in self._ports(port_id):
            if not hasattr(port, 'add_pipe'):
                continue
            pipe = port.add_pipe(pipe_cfg=dict(cfg))
            if pipe is not None:
                started = True
            else:
                self._last_error[key] = f'port {pid}: start failed (see log)'
        if started:
            self._last_error.pop(key, None)
        elif key not in self._last_error:
            self._last_error[key] = 'no running port'
        return started

    def _own_pipes(self, key: str) -> list:
        """ [(port, pipe)] of the key that belong to no connection """
        found = []
        for pid, port in self._ports_all():
            for pipe in list(getattr(port, 'pipes', {}).values()):
                if pipe is None or getattr(pipe, 'get_pipe_connection', lambda: None)() is not None:
                    continue
                try:
                    if cfg_key(pipe.get_cfg_fm_pipe()) == key:
                        found.append((port, pipe))
                except Exception:       # half built pipe without config: not ours
                    continue
        return found

    def _ports_all(self) -> list:
        try:
            return list(dict(self._popt_handler.get_all_ports()).items())
        except Exception:       # core not up yet / closing: no ports
            return []

    def _stop_key(self, key: str) -> bool:
        found = self._own_pipes(key) if key else []
        for port, pipe in found:
            try:
                port.del_pipe(pipe)
            except Exception as ex:
                logger.warning(f"Pipe-Manager: removing pipe {key} from its port failed: {ex!r}")
        for _port, pipe in found:
            try:
                pipe.close_pipe()
            except Exception as ex:
                logger.warning(f"Pipe-Manager: closing pipe {key} failed: {ex!r}")
        return bool(found)

    # ================================================================== port life cycle
    def init_port(self, port_id: int):
        """ start the stored UI pipes of this port (and of port -1); idempotent: a second call replaces """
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
                port = self._popt_handler.get_port_by_index(port_id)
                if hasattr(port, 'add_pipe'):
                    logger.info(f"Pipe-Manager: Init Pipe on Port: {port_id}.")
                    if port.add_pipe(pipe_cfg=dict(cfg)) is None:
                        self._last_error[key] = f'port {port_id}: start failed (see log)'

    def close_port(self, port_id: int) -> bool:
        port = self._popt_handler.get_port_by_index(port_id)
        if not hasattr(port, 'pipes'):
            logger.error(f"Pipe-Manager: AttributeError Port: {port_id}.")
            return False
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
        pipes = self.get_all_pipes(running_only=False)      # S8: also ports whose device is down (server sockets)
        logger.info(f"Pipe-Manager: Closing {len(pipes)} Pipes..")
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
            state: 'off' | 'up' | 'error' (P2); counters and 'waiting' come with P3b """
        rows, seen = [], set()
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

    def task(self):
        for pipe in self.get_all_pipes():
            if not hasattr(pipe, 'cron_exec'):
                continue
            try:
                pipe.cron_exec()
            except Exception as ex:     # one broken pipe must not stop the others nor the core tasker
                log_throttled(logger, logging.ERROR, ('pipe_task', getattr(pipe, 'uid', id(pipe))),
                              f"PipeManager: pipe task failed: {ex!r}")

    def get_all_pipes(self, running_only=True):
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
