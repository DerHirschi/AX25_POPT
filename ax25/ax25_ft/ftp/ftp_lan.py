"""
The FTP way over the home network (F5, KOORDINATION 2026-12-28; doc/protokolle/ftp_ipoax25.md §2.1).

    lan_listener_cls(cfg_fn)  -> a class with the interface of ip_servers.SecondListener(name, open_fn, close_fn)
    lan_data_cls(cfg_fn)      -> a class with the interface of ip_servers.DataListener(owner, port, open_fn, close_fn)
    lan_target(cfg)           -> ((bind, port), '') or (None, reason)
    peer_ok(ip)               -> True only for a source in the private nets (loopback included)

ft_cfg ftp_lan_enabled (off by default), ftp_lan_bind (an IPv4 address of this computer, default 127.0.0.1),
ftp_lan_port (0 = none). The switch follows the config at every tick (the core tasker), as the helper of the
NET/ROM IP does. Data ports: control port + 1 and + 2 on the same address. The same code login as over radio; the
plain password only with ftp_plain_enabled. A source outside the private nets is refused before any byte (as
N199 for the remote GUI): a LAN listener never becomes an internet server by a port forward.
"""
import ipaddress
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

LAN_DATA_PORTS = 2


def lan_target(cfg: dict) -> tuple:
    if not cfg.get('ftp_lan_enabled'):
        return None, 'switch_off'
    port = cfg.get('ftp_lan_port', 0)
    if not isinstance(port, int) or isinstance(port, bool) or not 1024 <= port <= 65535 - LAN_DATA_PORTS:
        return None, 'no_port'
    bind = str(cfg.get('ftp_lan_bind', '') or '')
    try:
        if ipaddress.ip_address(bind).version != 4:
            return None, 'bad_bind'
    except ValueError:
        return None, 'bad_bind'
    return (bind, port), ''


def peer_ok(ip) -> bool:
    try:
        from core.security.private_source import is_private_source
        return bool(is_private_source(ip))
    except Exception as ex:     # noqa: BLE001  fail closed
        log_throttled(logger, logging.WARNING, ('ftp_lan_peer', type(ex).__name__),
                      f'FTP LAN: source check failed, refused ({type(ex).__name__})')
        return False


def lan_listener_cls(cfg_fn):
    class LanListener:
        """ states off / listening / error; tick() follows the config """

        def __init__(self, name, open_fn, close_fn):
            self.name, self._open, self._close = name, open_fn, close_fn
            self.handle, self.state, self.reason, self.addr = None, 'off', '', None

        def start(self):
            return self.tick()

        def tick(self):
            target, reason = lan_target(cfg_fn())
            if target == self.addr and (self.handle is not None or target is None):
                return self.state
            self.stop()
            if target is None:
                self.state, self.reason = 'off', reason
                return self.state
            try:
                self.handle = self._open(*target)
                self.addr, self.state, self.reason = target, 'listening', ''
            except OSError as ex:
                log_throttled(logger, logging.WARNING, ('ftp_lan_bind', target),
                              f'FTP LAN: {target[0]}:{target[1]} not opened: {ex.strerror or ex}')
                self.addr, self.state, self.reason = target, 'error', 'bind'
            return self.state

        def stop(self, forget=False):
            handle, self.handle = self.handle, None
            if handle is not None:
                self._close(handle)
            self.state = 'off'
            if forget:
                self.addr = None

        @property
        def port(self):
            return self.addr[1] if self.addr else 0

        def snapshot(self):
            return dict(name=self.name, state=self.state, reason=self.reason, port=self.port)

    return LanListener


def lan_data_cls(cfg_fn):
    class LanData:
        def __init__(self, owner, port, open_fn, close_fn):
            self.owner, self.port, self._open, self._close, self.handle = owner, port, open_fn, close_fn, None

        def start(self):
            target, _r = lan_target(cfg_fn())
            if target is None:
                return 'off'
            try:
                self.handle = self._open(target[0], self.port)
            except OSError as ex:
                log_throttled(logger, logging.WARNING, ('ftp_lan_data', self.port),
                              f'FTP LAN: data port {self.port} not opened: {ex.strerror or ex}')
                return 'error'
            return 'listening'

        def stop(self, forget=False):
            handle, self.handle = self.handle, None
            if handle is not None:
                self._close(handle)

    return LanData
