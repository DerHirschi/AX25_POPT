"""
AX.25 exceptions. Log guide: exceptions do not log themselves (that gave 2-3 lines per error,
also for exceptions that were caught and handled); the place that handles them writes one
line, str(exception) carries the context.
"""
import errno

from cfg.logger_config import logger
from cfg.log_helpers import host_is_local, mask_host


class AX25EncodingERROR(Exception):
    """ Frame could not be encoded. """
    def __init__(self, frame=None, reason: str = ''):
        super().__init__()
        self.payload = getattr(frame, 'payload', None) if frame is not None else None
        self.reason = reason        # why ('call not sendable'); the catcher logs it (CORE-114: no log per frame here)

    def __str__(self):
        return ('AX.25 encoding error' + (f': {self.reason}' if self.reason else '')
                + (f', payload {self.payload!r:.80}' if self.payload else ''))


class AX25DecodingERROR(Exception):
    """ Received data is not a valid AX.25 frame. reason says why ('too short');
    the port that received it logs one line with it. """
    def __init__(self, frame=None, reason: str = ''):
        super().__init__(reason)
        self.payload = getattr(frame, 'payload', None) if frame is not None else None
        self.reason = str(reason or '')

    def __str__(self):
        return 'AX.25 decoding error' + (f': {self.reason}' if self.reason else '')


class AX25DeviceERROR(Exception):
    """ Error of a running port device (socket/serial). """
    def __init__(self, e=None, port=None):
        super().__init__(e)
        self.error = e
        self.port_id = getattr(port, 'port_id', None)

    def __str__(self):
        prefix = f'Port {self.port_id}: ' if self.port_id is not None else ''
        return f'{prefix}device error: {self.error}' if self.error is not None else f'{prefix}device error'


class AX25DeviceFAIL(Exception):
    """ Port device could not be initialised. """
    def __init__(self, port=None):
        super().__init__()
        self.port_id = getattr(port, 'port_id', None)

    def __str__(self):
        return (f'Port {self.port_id}: ' if self.port_id is not None else '') + 'device init failed'


def log_device_fail(port=None, reason=''):
    """ One ERROR line for a port whose device init failed (replaces the old pattern of creating
    AX25DeviceFAIL(port) only for its log lines). """
    text = str(AX25DeviceFAIL(port))
    logger.error(f'{text}: {reason}' if reason else text, stacklevel=2)


def log_close_error(port_id, ex: Exception):
    """ Closing a device that is already gone (EBADF, ENOTCONN, EPIPE) is normal at shutdown: DEBUG.
    Anything else while closing: one WARNING line. """
    if isinstance(ex, OSError) and ex.errno in (errno.EBADF, errno.ENOTCONN, errno.EPIPE):
        logger.debug(f"Port {port_id}: closing device: {ex}", stacklevel=2)
        return
    logger.warning(f"Port {port_id}: error while closing device: {ex!r}", stacklevel=2)


def fmt_addr(addr) -> str:
    """ (host, port) of a device or client -> 'host-<hash>:port' (no addresses in the logs) """
    if not addr or not addr[0]:
        return '-'
    return f'{mask_host(addr[0])}:{addr[1] if len(addr) > 1 else ""}'


def fmt_bind(addr) -> str:
    """ KOORDINATION>CORE-244: an own bind / listen address (host, port) for a log line - loopback, wildcard and
    localhost plain (cfg.log_helpers.host_is_local: with two instances on one computer the taken address is what
    the user needs, PRIO 194), any other host masked like fmt_addr. Never for a peer's address. """
    if not addr or not addr[0]:
        return '-'
    if not host_is_local(addr[0]):
        return fmt_addr(addr)
    host = str(addr[0]).strip()
    host = f'[{host}]' if ':' in host and not host.startswith('[') else host
    return f'{host}:{addr[1] if len(addr) > 1 else ""}'


class AX25ConnectionERROR(Exception):
    """ AX25Conn could not be created. Never logs the station config (may hold passwords). """
    def __init__(self, conn=None):
        super().__init__()
        self.port_id = getattr(conn, 'port_id', None)
        self.uid = getattr(conn, 'uid', None)

    def __str__(self):
        return f'AX.25 connection init failed (port {self.port_id}, uid {self.uid})'


#####################################################
# MCast
class MCastInitError(Exception):
    pass
