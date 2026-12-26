"""
Client connections of the TNC2 emulator (spec §10): TCP server, PTY (Linux/macOS) and serial line.

All transports have the same small interface, used from the port thread only:
    open()                  raises TransportError if the transport cannot start
    poll(timeout) -> bytes  waits at most timeout seconds, handles (dis)connects, returns client bytes
    write(data) -> bool     sends to the client; False = no client / refused
    close()
    connected, peer         is a client there, and its name (IP, device, PTY path)
    on_client               callback(connected: bool, peer: str) on every change of 'connected'
"""
import errno
import os
import queue
import re
import select
import socket
import threading
import time
from collections import deque

import logging

from cfg.logger_config import logger
from fnc.socket_fnc import set_listen_reuse
from cfg.log_helpers import log_throttled, mask_host
from .emu_const import (  # noqa: F401  (R60: in emu_const for the settings page; the names stay here)
    LOCAL_BINDS, TCP_DEFAULT_PORT, norm_bind, parse_ser_format, pty_available,
)

SEC_SERVICE = 'tnc_emu'
SEC_HEAD_LEN = 8                # first bytes of a TCP session checked for foreign protocols


def get_security():
    """ core.security on first use (R59): config, settings model and the console import this module without
    loading the security core and its state """
    from core.security import get_security as _get_security
    return _get_security()


SER_REOPEN = 5.0                # seconds between tries to reopen a lost serial device
SER_BUSY = 60.0                 # serial: a client counts as present this long after its last byte (PRIO 35)
LOCAL_IN_MAX = 64              # local terminal: input chunks waiting for the port thread
LOCAL_OUT_MAX = 65536          # local terminal: output bytes kept for the window (oldest dropped)
SER_POLL = 0.05                 # read timeout of the serial device (poll() waits at most this)
TX_PENDING_MAX = 65536          # bytes waiting for a slow client (TCP/PTY); more: TCP closes, PTY drops (SOLL-7)
TX_STALL_S = 10.0               # TCP: no byte taken this long while data waits -> client closed (SOLL-7)
PTY_EXCL_CHECK_S = 2.0          # PTY without client: this often check that the slave can still be opened (F1)

# Browser attack (review R19f 4.3): a web page can POST to 127.0.0.1:<port>; in terminal mode ESC lines of
# the body would run as TF commands. The emulator decides HTTP itself, without the 256 byte cut of
# core/security/detect.py: request line "METHOD /..." (origin form), "METHOD *" or "METHOD http(s):..."
# (absolute form). The bytes are held back until that is decided. Methods are case-sensitive as in HTTP.
HTTP_METHODS = (b'GET', b'POST', b'HEAD', b'PUT', b'OPTIONS', b'CONNECT', b'DELETE', b'PATCH', b'PROPFIND',
                b'TRACE')
_HTTP_TARGETS = (b'/', b'*', b'http:', b'https:')
# second line of defence (D2, SECURITY>TNC-6): a complete HTTP request line at the start of any line in the first
# bytes of a session. Header lines alone (Host:, Origin:, ...) no longer count: a terminal user may type them, a
# browser always sends the request line first.
HTTP_REQUEST_RE = re.compile(rb'^(?:' + b'|'.join(HTTP_METHODS) + rb') \S+ HTTP/\d(?:\.\d)?$')
HTTP_HOLD_MAX = 64               # held bytes while only empty lines came (TNC-S5)
HTTP_SCAN_LEN = 4096            # bytes at the start of a session searched for request lines
HTTP_LINE_MAX = 512             # a longer line is no request line of interest (kept tail for split lines)
_LINE_END = re.compile(rb'[\r\n]')


def http_verdict(head: bytes):
    """ Start of a TCP session -> True (HTTP request line), False (no HTTP), None (more bytes needed).
    Leading empty lines are skipped, as an HTTP server does (RFC 9112 2.2, review R19g TNC-S5). """
    head = bytes(head).lstrip(b'\r\n')
    if not head:
        return None
    for method in HTTP_METHODS:
        start = method + b' '
        if not (head.startswith(start) or start.startswith(head)):
            continue
        rest = head[len(start):]
        if len(head) <= len(start):
            return None
        target = rest[:6].lower()
        for mark in _HTTP_TARGETS:
            if target.startswith(mark):
                return True
            if mark.startswith(target):
                return None
        return False
    return False


def http_request_line(line: bytes) -> bool:
    """ one line without its CR/LF: is it an HTTP request line (method in capitals, target, version)? """
    return HTTP_REQUEST_RE.match(bytes(line)) is not None


class TransportError(Exception):
    pass


def probe_expect(mode: str, channel_count: int, head: bytes):
    """
    Security probe for the first bytes (spec §10). Returns the 'expect' value for check_data or None
    (no check). [PoPT] Hostmode blocks start with a channel number and the byte 0/1; some of them look
    like SOCKS requests (04 01 …, 05 01 00 …), so a block that starts with a valid channel is not
    probed.
    """
    if mode == 'kiss':
        return 'kiss'
    if mode == 'host' and head and (head[0] <= channel_count or head[0] == 0xFF):
        return None
    return 'any'


def whitelist_active(security=None) -> bool:
    """ Has the security system an enabled whitelist with networks for 'tnc_emu'? Asks is_active(), not
    'active': that one is True even when the system is switched off (HAERTE R40, B-0318), and an
    enabled whitelist of a switched-off system checks nothing. """
    security = security or get_security()
    is_active = getattr(security, 'is_active', None)
    try:
        running = bool(is_active()) if callable(is_active) else False
    except Exception as ex:
        logger.error(f'TNC2-EMU: security state query failed: {ex!r}')
        running = False
    if not running or getattr(security, 'admin', None) is None:
        return False
    try:
        ent = security.admin.get_cfg().get('whitelist', {}).get(SEC_SERVICE) or {}
    except Exception as ex:
        logger.error(f'TNC2-EMU: whitelist query failed: {ex!r}')
        return False
    return bool(ent.get('enabled')) and bool(ent.get('nets'))


class BaseTransport:
    kind = ''

    def __init__(self, cfg: dict, port_id: int = -1):
        self.cfg = dict(cfg or {})
        self.port_id = port_id
        self.connected = False
        self.peer = ''
        self.on_client = None
        self.on_notice = None       # L14/L15: callable(text key, *args): an event the sysop must see (the port)
        self.problem = ''           # L15: what is wrong right now, for the port settings ('' nothing)
        self.rx_bytes = 0
        self.tx_bytes = 0
        self.last_rx = 0.0          # time.monotonic() of the last received bytes
        self.suspended = False      # the local terminal window has the port: no new external client

    def occupant(self) -> str:
        """ Who uses the port from outside, '' if nobody (local terminal window: PRIO 35). """
        return f'{self.kind} {self.peer}' if self.connected else ''

    def _set_client(self, connected: bool, peer: str = ''):
        if connected == self.connected and (not connected or peer == self.peer):
            return
        self.connected = connected
        self.peer = peer if connected else ''
        shown = mask_host(peer) if self.kind == 'tcp' else peer      # no IP in clear text (HAERTE R40 SOLL-2)
        logger.info(f'Port {self.port_id}: TNC2-EMU {self.kind}: client '
                    f'{"connected" if connected else "disconnected"} {shown}')
        if self.on_client:
            self.on_client(connected, peer)

    def _notice(self, key: str, *args):
        if self.on_notice is not None:
            try:
                self.on_notice(key, *args)
            except Exception as ex:
                logger.error(f'Port {self.port_id}: TNC2-EMU {self.kind}: notice {key} failed: {ex!r}')

    def device_name(self) -> str:
        """ L15: the device the client program opens ('' none / not open), for the port settings """
        return ''

    def open(self):
        raise NotImplementedError

    def close(self):
        pass

    def poll(self, timeout: float = 0.0) -> bytes:
        raise NotImplementedError

    def write(self, data: bytes) -> bool:
        raise NotImplementedError


# ---------------------------------------------------------------------------------------------- TCP
class TcpTransport(BaseTransport):
    """ TCP server with exactly one client. Further clients are refused (and logged). """
    kind = 'tcp'

    def __init__(self, cfg: dict, port_id: int = -1, security=None, probe=None):
        super().__init__(cfg, port_id)
        self.bind = str(self.cfg.get('tcp_bind', '127.0.0.1') or '127.0.0.1')
        self.port = int(self.cfg.get('tcp_port', TCP_DEFAULT_PORT))
        self._security = security
        self.probe = probe              # callable(head) -> expect | None; default 'any'
        self.server = None
        self.client = None
        self._out = bytearray()         # bytes the client has not taken yet (SOLL-7: never block the port thread)
        self._out_stall = 0.0           # monotonic time since the client took nothing (0: nothing waits)
        self._head = None               # bytes held back until the HTTP check is decided; None: decided
        self._scan = None               # unfinished line in the first HTTP_SCAN_LEN bytes; None: scan done
        self._scanned = 0
        self._probe_head = None         # first SEC_HEAD_LEN bytes for core security (check_data)
        self.refused = 0
        self.http_refused = 0

    @property
    def sec(self):
        return self._security or get_security()

    @property
    def local_address(self):
        return self.server.getsockname() if self.server is not None else None

    def open(self):
        if self.bind not in LOCAL_BINDS and not whitelist_active(self.sec):
            raise TransportError(f'bind {self.bind} needs an active security whitelist "{SEC_SERVICE}"')
        family = socket.AF_INET6 if ':' in self.bind else socket.AF_INET
        server = None
        try:
            server = socket.socket(family, socket.SOCK_STREAM)
            set_listen_reuse(server)      # Windows: exclusive, a port in use fails (P11)
            server.bind((self.bind, self.port))
            server.listen(1)
            server.setblocking(False)
        except OSError as ex:
            if server is not None:
                server.close()
            raise TransportError(f'TCP {self.bind}:{self.port}: {ex}')
        self.server = server
        self.sec.register_service(SEC_SERVICE, proto='tcp', port_id=self.port_id,
                                  local=server.getsockname()[:2])

    def close(self):
        self._drop_client()
        if self.server is not None:
            try:
                self.server.close()
            except OSError:
                pass
            self.server = None
            self.sec.unregister_service(SEC_SERVICE, port_id=self.port_id)

    def _drop_client(self):
        client, self.client = self.client, None
        self._head = self._scan = self._probe_head = None
        self._out = bytearray()
        self._out_stall = 0.0
        if client is not None:
            try:
                client.close()
            except OSError:
                pass
        self._set_client(False)

    def _accept(self):
        try:
            conn, addr = self.server.accept()
        except (BlockingIOError, InterruptedError):
            return
        except OSError as ex:
            logger.warning(f'Port {self.port_id}: TNC2-EMU tcp: accept failed: {ex}')
            return
        ip = addr[0]
        # SOLL-1: the whitelist rule of open() for every client - it may have been switched off since
        no_whitelist = self.bind not in LOCAL_BINDS and not whitelist_active(self.sec)
        if (self.client is not None or self.suspended or no_whitelist
                or not self.sec.accept(SEC_SERVICE, ip, port_id=self.port_id)):
            self.refused += 1
            why = ('second client' if self.client is not None else 'local terminal' if self.suspended
                   else 'no active whitelist' if no_whitelist else 'security')
            # SOLL-2: a flood of connects gives one line a minute per port and reason, IP masked
            log_throttled(logger, logging.WARNING, ('t2e_tcp_refused', self.port_id, why),
                          f'Port {self.port_id}: TNC2-EMU tcp: client {mask_host(ip)} refused ({why})')
            try:
                conn.close()
            except OSError:
                pass
            return
        conn.setblocking(False)
        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self.client = conn
        self._head = b''
        self._scan = b''
        self._scanned = 0
        self._probe_head = b''
        self._set_client(True, ip)

    def poll(self, timeout: float = 0.0) -> bytes:
        if self.server is None:
            time.sleep(timeout)
            return b''
        socks = [self.server] + ([self.client] if self.client is not None else [])
        wsocks = [self.client] if self.client is not None and self._out else []
        try:
            readable, writable = select.select(socks, wsocks, [], timeout)[:2]
        except (OSError, ValueError):
            readable = writable = []
        if self.client is not None and self._out:
            self._flush()
        if self.client is not None and not self.sec.allow(SEC_SERVICE, self.peer):
            logger.warning(f'Port {self.port_id}: TNC2-EMU tcp: client {mask_host(self.peer)} banned, closing')
            self._drop_client()
            return b''
        data = b''
        if self.client is not None and self.client in readable:
            try:
                data = self.client.recv(4096)
            except (BlockingIOError, InterruptedError):
                data = None
            except OSError:
                data = b''
            if data == b'':
                self._drop_client()
            data = data or b''
        # Fehlerjagd R42 B3: a client that sent its last bytes and closed is still there in this round (its EOF
        # comes with the next recv). A new client waiting now would be refused as a second one: take it next
        # round, when the old one is gone (or refused then, if the old one stays).
        if self.server in readable and not data:
            self._accept()
        if data:
            self.rx_bytes += len(data)
            self.last_rx = time.monotonic()
            self.sec.count(SEC_SERVICE, self.peer, rx=len(data), port_id=self.port_id)
            data = self._check_http(data)
            if data and not self._check_head(data):
                return b''
        return data

    def _http_refuse(self, head: bytes, why: str):
        self.http_refused += 1
        logger.warning(f'Port {self.port_id}: TNC2-EMU tcp: {why} from {mask_host(self.peer)}, closing')
        try:
            self.sec.report(SEC_SERVICE, self.peer, 'protocol_probe', self.port_id, probe='http',
                            detail=f'HTTP request on the TNC2 emulator ({why})', head=bytes(head[:32]).hex())
        except Exception as ex:
            logger.error(f'Port {self.port_id}: TNC2-EMU tcp: security report: {ex!r}')
        self._drop_client()

    def _check_http(self, data: bytes) -> bytes:
        """ Holds the first bytes back until the request line check is decided; looks for HTTP header
        lines in the first HTTP_SCAN_LEN bytes. Returns the bytes for the session (b'' if held or closed). """
        if self._head is not None:
            self._head += data
            verdict = http_verdict(self._head)
            if verdict is None:
                if len(self._head) > HTTP_HOLD_MAX:
                    # only empty lines so far: keep the last ones, they are empty lines for the session
                    self._head = self._head[-HTTP_HOLD_MAX:]
                return b''
            data, self._head = self._head, None
            if verdict:
                self._http_refuse(data, 'HTTP request line')
                return b''
        if self._scan is not None:
            if self._scan == b'' and data[:1] and data[0] < 0x20 and data[:1] not in (b'\x1b', b'\r', b'\n'):
                self._scan = None           # hostmode / KISS (binary start): no header lines to look for
            else:
                part = data[:HTTP_SCAN_LEN - self._scanned]
                lines = _LINE_END.split(self._scan + part)
                # complete lines only; the last piece is kept, a request line may be split over two reads
                if any(http_request_line(line) for line in lines[:-1]):
                    self._http_refuse(data, 'HTTP request line at a line start')
                    return b''
                self._scanned += len(part)
                self._scan = None if self._scanned >= HTTP_SCAN_LEN else lines[-1][-HTTP_LINE_MAX:]
        return data

    def _check_head(self, data: bytes) -> bool:
        if self._probe_head is None:
            return True
        self._probe_head += data
        if len(self._probe_head) < SEC_HEAD_LEN:
            return True
        head, self._probe_head = self._probe_head, None
        expect = self.probe(head) if self.probe else 'any'
        if expect is None or self.sec.check_data(SEC_SERVICE, self.peer, head, expect, self.port_id):
            return True
        logger.warning(f'Port {self.port_id}: TNC2-EMU tcp: foreign protocol from {mask_host(self.peer)}, closing')
        self._drop_client()
        return False

    def write(self, data: bytes) -> bool:
        """ Never blocks (SOLL-7): what the client does not take now waits in _out and goes out with the
        next poll(). A client that leaves more than TX_PENDING_MAX bytes or takes nothing for TX_STALL_S
        is closed (before: up to 2 s blocking in the port thread per write). """
        if self.client is None or not data:
            return False
        if not self.sec.allow_tx(SEC_SERVICE, self.peer):
            return False
        if len(self._out) + len(data) > TX_PENDING_MAX:
            self._client_stalls(f'{TX_PENDING_MAX} bytes not taken')
            return False
        self._out += data
        self.sec.count(SEC_SERVICE, self.peer, tx=len(data), port_id=self.port_id)
        self._flush()
        return self.client is not None

    def _flush(self):
        while self._out and self.client is not None:
            try:
                sent = self.client.send(self._out)
            except (BlockingIOError, InterruptedError):
                now = time.monotonic()
                if not self._out_stall:
                    self._out_stall = now
                elif now - self._out_stall > TX_STALL_S:
                    self._client_stalls(f'nothing taken for {TX_STALL_S:.0f} s')
                return
            except OSError:
                self._drop_client()
                return
            del self._out[:sent]
            self.tx_bytes += sent
            self._out_stall = 0.0

    def _client_stalls(self, why: str):
        logger.warning(f'Port {self.port_id}: TNC2-EMU tcp: client {mask_host(self.peer)} does not read '
                       f'({why}), closing')
        self._drop_client()


# ---------------------------------------------------------------------------------------------- PTY
class PtyTransport(BaseTransport):
    """
    Pseudo terminal (Linux/macOS). The client program opens the slave side (or the symlink pty_link).
    A client counts as connected while the slave is open: with no slave open, reading the master
    side fails (EIO), which is how the end of a client is seen.
    """
    kind = 'pty'

    def __init__(self, cfg: dict, port_id: int = -1):
        super().__init__(cfg, port_id)
        self.link = str(self.cfg.get('pty_link', '') or '')
        self.master = None
        self.slave_name = ''
        self._link_made = False
        self._out = bytearray()         # bytes the client has not read yet (SOLL-7)
        self._excl_checked = 0.0
        self.renewed = 0                # PTY pairs made new because a dead client left the slave locked (F1)

    def open(self):
        if not pty_available():
            raise TransportError('PTY is not available on this system')
        import tty
        try:
            master, slave = os.openpty()
            # first thing: only the PoPT user (devpts creates the node with its mount mode, usually 0620
            # group tty; umask does not apply there and is process wide, so it is not changed)
            os.fchmod(slave, 0o600)
            self.slave_name = os.ttyname(slave)
            tty.setraw(slave)
            os.close(slave)
            os.set_blocking(master, False)
        except OSError as ex:
            raise TransportError(f'PTY: {ex}')
        self.master = master
        self.problem = ''
        logger.info(f'Port {self.port_id}: TNC2-EMU pty: {self.slave_name}')
        if self.link:
            self._make_link()
        # L15 (gap audit r42 part 2): the name changes with every open, before it stood only in the log
        self._notice('t2e_sysmsg_pty_ready', self.slave_name, self.link if self._link_made else '-')

    def device_name(self) -> str:
        if self.master is None or not self.slave_name:
            return ''
        return f'{self.slave_name} ({self.link})' if self._link_made else self.slave_name

    def _make_link(self):
        link = self.link
        try:
            if os.path.islink(link):
                os.unlink(link)
            elif os.path.exists(link):
                logger.error(f'Port {self.port_id}: TNC2-EMU pty: {link} exists and is no link, not replaced')
                self._link_failed(link, 'exists and is no link')
                return
            folder = os.path.dirname(link)
            if folder:
                os.makedirs(folder, exist_ok=True)
            os.symlink(self.slave_name, link)
            self._link_made = True
        except OSError as ex:
            logger.error(f'Port {self.port_id}: TNC2-EMU pty: link {link} not made: {ex}')
            self._link_failed(link, ex.strerror or str(ex))

    def _link_failed(self, link: str, why: str):
        """ L15: the client program configured for the link finds nothing """
        self.problem = f'{link}: {why}'
        self._notice('t2e_sysmsg_pty_link_failed', link, why, self.slave_name)

    def close(self):
        if self._link_made:
            try:
                if os.path.islink(self.link) and os.path.realpath(self.link) == os.path.realpath(self.slave_name):
                    os.unlink(self.link)
            except OSError:
                pass
            self._link_made = False
        if self.master is not None:
            try:
                os.close(self.master)
            except OSError:
                pass
            self.master = None
        self._set_client(False)

    def poll(self, timeout: float = 0.0) -> bytes:
        if self.master is None:
            time.sleep(timeout)
            return b''
        try:
            readable = select.select([self.master], [self.master] if self._out else [], [], timeout)[0]
        except (OSError, ValueError):
            readable = []
        if self._out:
            self._flush()
        if not readable:
            return b''
        try:
            data = os.read(self.master, 4096)
        except BlockingIOError:
            return b''
        except OSError:
            # no slave open (EIO): no client; wait so the loop does not spin
            self._out = bytearray()
            self._set_client(False)
            self._check_locked()
            time.sleep(timeout)
            return b''
        if data:
            self._set_client(True, self.slave_name)
            self.rx_bytes += len(data)
            self.last_rx = time.monotonic()
        return data

    def write(self, data: bytes) -> bool:
        """ Never blocks (SOLL-7): the rest waits in _out for the next poll(); above TX_PENDING_MAX the new
        data is dropped (the client does not read, like a full TNC buffer). """
        if self.master is None or not self.connected or not data:
            return False
        if len(self._out) + len(data) > TX_PENDING_MAX:
            return False
        self._out += data
        self._flush()
        return True

    def _check_locked(self):
        """ Fehlerjagd R42 F1: a client that sets exclusive mode (TIOCEXCL: screen, minicom, pyserial
        exclusive=True) and dies without clearing it leaves the slave locked as long as the master is open:
        every new open fails with EBUSY until the port restarts. Without a client, try to open the slave now
        and then; if it is locked, make a new PTY pair and point the link to it. """
        now = time.monotonic()
        if now - self._excl_checked < PTY_EXCL_CHECK_S or not self.slave_name:
            return
        self._excl_checked = now
        try:
            os.close(os.open(self.slave_name, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK))
            return
        except OSError as ex:
            if ex.errno != errno.EBUSY:
                return              # gone or no right: nothing a new pair would mend
        old = self.slave_name
        self.close()
        try:
            self.open()
        except TransportError as ex:
            logger.error(f'Port {self.port_id}: TNC2-EMU pty: {old} locked by a closed client, new PTY failed: {ex}')
            return
        self.renewed += 1
        logger.warning(f'Port {self.port_id}: TNC2-EMU pty: {old} was left locked (exclusive mode) by a closed '
                       f'client, new PTY {self.slave_name}' + (f', link {self.link}' if self.link else ''))

    def _flush(self):
        while self._out and self.master is not None:
            try:
                sent = os.write(self.master, self._out)
            except BlockingIOError:
                return
            except OSError:
                self._out = bytearray()
                self._set_client(False)
                return
            del self._out[:sent]
            self.tx_bytes += sent


# ---------------------------------------------------------------------------------------------- serial


class SerialTransport(BaseTransport):
    """ Serial line via pyserial. Counts as connected while the device is open. """
    kind = 'serial'

    def __init__(self, cfg: dict, port_id: int = -1, clock=time.monotonic):
        super().__init__(cfg, port_id)
        self.device = str(self.cfg.get('ser_dev', '') or '')
        self.baud = int(self.cfg.get('ser_baud', 9600))
        self.fmt = parse_ser_format(self.cfg.get('ser_format', '8N1'))
        self.rtscts = bool(self.cfg.get('ser_rtscts', False))
        self.serial = None
        self.clock = clock
        self._next_try = 0.0
        self._out = bytearray()         # bytes the line has not taken yet (R66 T1, SOLL-7)
        self._out_stall = 0.0           # clock() since the line took nothing while bytes wait (0: none wait)
        self.stalled = False            # the client took nothing for TX_STALL_S: what waited was dropped
        self.tx_dropped = 0             # bytes dropped (buffer full or stalled client)

    def occupant(self) -> str:
        """ An open serial line is always 'connected': a client counts only while it sent lately. """
        if self.serial is None or not self.last_rx or self.clock() - self.last_rx > SER_BUSY:
            return ''
        return f'serial {self.device}'

    def _open_device(self):
        import serial
        bits, parity, stop = self.fmt
        dev = serial.serial_for_url(self.device, do_not_open=True)
        dev.baudrate = self.baud
        dev.bytesize = bits
        dev.parity = parity
        dev.stopbits = stop
        dev.rtscts = self.rtscts
        dev.timeout = SER_POLL
        # Fehlerjagd R66 T1: never block the port thread (SOLL-7, like TCP and PTY): write() takes what the line
        # takes now, the rest waits in _out. Before, a fixed 2 s timeout took a slow line (1200 baud, full tty
        # buffer) for lost: closed, the client's session reset, reopened 5 s later
        # pyserial's loop:// (tests) takes nothing with timeout 0 and never blocks without one
        dev.write_timeout = None if self.device.startswith('loop://') else 0
        dev.open()
        return dev

    def open(self):
        if not self.device:
            raise TransportError('serial: no device')
        try:
            self.serial = self._open_device()
        except Exception as ex:         # serial.SerialException, OSError, ValueError
            raise TransportError(f'serial {self.device}: {ex}')
        self._set_client(True, self.device)

    def close(self):
        self._out = bytearray()
        self._out_stall = 0.0
        if self.serial is not None:
            try:
                self.serial.close()
            except Exception:
                pass
            self.serial = None
        self._set_client(False)

    def _lost(self, ex):
        logger.warning(f'Port {self.port_id}: TNC2-EMU serial {self.device}: {ex}')
        self.close()
        self._next_try = self.clock() + SER_REOPEN

    def poll(self, timeout: float = 0.0) -> bytes:
        if self.serial is None:
            if self.clock() >= self._next_try:
                try:
                    self.serial = self._open_device()
                except Exception as ex:
                    # AP-10 A3: before silent, the port looked dead; one line per device and minute
                    self._open_fails = getattr(self, '_open_fails', 0) + 1
                    self._next_try = self.clock() + SER_REOPEN
                    log_throttled(logger, logging.WARNING, ('t2e_serial_open', self.port_id, self.device),
                                  f'Port {self.port_id}: TNC2-EMU serial {self.device}: open failed '
                                  f'(attempt {self._open_fails}), next try in {SER_REOPEN:g} s: {ex}')
                    # L15 (gap audit r42 part 2): the port looks running, the client gets nothing
                    self.problem = f'{self.device}: {ex}'
                    self._notice('t2e_sysmsg_ser_open_failed', self.device, SER_REOPEN)
                else:
                    if getattr(self, '_open_fails', 0):
                        logger.info(f'Port {self.port_id}: TNC2-EMU serial {self.device}: open again after '
                                    f'{self._open_fails} failed attempt(s)')
                    self._open_fails = 0
                    self.problem = ''
                    self._set_client(True, self.device)
            time.sleep(timeout)
            return b''
        if self._out:
            self._flush()
            if self.serial is None:
                return b''
        try:
            waiting = self.serial.in_waiting
            data = self.serial.read(waiting or 1)       # waits at most SER_POLL if nothing is there
            if data and not waiting and self.serial.in_waiting:
                data += self.serial.read(self.serial.in_waiting)
        except Exception as ex:
            self._lost(ex)
            return b''
        self.rx_bytes += len(data)
        if data:
            self.last_rx = self.clock()
        return data

    def write(self, data: bytes) -> bool:
        """ Never blocks (SOLL-7): what the line does not take now waits in _out for the next poll(). Above
        TX_PENDING_MAX the new data is dropped (like a full TNC buffer); the line stays open. """
        if self.serial is None or not data:
            return False
        if len(self._out) + len(data) > TX_PENDING_MAX:
            self._drop(len(data), f'{TX_PENDING_MAX} bytes not taken')
            return False
        self._out += data
        self._flush()
        return self.serial is not None

    def _flush(self):
        while self._out and self.serial is not None:
            try:
                sent = self.serial.write(bytes(self._out))
            except Exception as ex:
                if not _is_write_timeout(ex):
                    self._lost(ex)
                    return
                sent = 0                # non-blocking line, nothing taken now
            sent = int(sent or 0)
            if sent <= 0:
                now = self.clock()
                if not self._out_stall:
                    self._out_stall = now
                elif now - self._out_stall > TX_STALL_S:
                    self._stalls()
                return
            del self._out[:sent]
            self.tx_bytes += sent
            self._out_stall = 0.0
            self.stalled = False

    def _drop(self, size: int, why: str):
        self.tx_dropped += size
        log_throttled(logger, logging.WARNING, ('t2e_serial_tx_drop', self.port_id),
                      f'Port {self.port_id}: TNC2-EMU serial {self.device}: client does not read ({why}), '
                      f'{self.tx_dropped} bytes dropped so far')

    def _stalls(self):
        """ the client took nothing for TX_STALL_S (handshake held, program hangs): what waits goes, the line
        stays open - a serial client cannot be closed, it may read again """
        size = len(self._out)
        self._out = bytearray()
        self._out_stall = 0.0
        self.stalled = True
        self._drop(size, f'nothing taken for {TX_STALL_S:.0f} s')


def _is_write_timeout(ex) -> bool:
    """ pyserial's SerialTimeoutException (imported only where pyserial is loaded) """
    import sys
    timeout_cls = getattr(sys.modules.get('serial'), 'SerialTimeoutException', None)
    return isinstance(timeout_cls, type) and isinstance(ex, timeout_cls)


# ------------------------------------------------------------------------------------- local window
class LocalTransport(BaseTransport):
    """ The TNC terminal window of PoPT as the client (PRIO 35): no socket, two buffers.
    GUI thread: send(), take(), closed. Port thread: open(), poll(), write(), close(). """
    kind = 'local'
    PEER = 'PoPT terminal'

    def __init__(self, port_id: int = -1):
        super().__init__({}, port_id)
        self._in = queue.Queue(maxsize=LOCAL_IN_MAX)
        self._out = deque()
        self._out_len = 0
        self._lock = threading.Lock()
        self.out_dropped = 0
        self.closed = False
        self.busy_with = ''         # set when the port refused it after all (an external client was faster)

    # GUI thread
    def send(self, data: bytes) -> bool:
        if self.closed or not data:
            return False
        try:
            self._in.put_nowait(bytes(data))
        except queue.Full:
            return False
        return True

    def take(self) -> bytes:
        with self._lock:
            data = b''.join(self._out)
            self._out.clear()
            self._out_len = 0
        return data

    # port thread
    def open(self):
        self.closed = False
        self._set_client(True, self.PEER)

    def close(self):
        self.closed = True
        self._set_client(False)

    def poll(self, timeout: float = 0.0) -> bytes:
        try:
            data = self._in.get(timeout=timeout) if timeout > 0 else self._in.get_nowait()
        except queue.Empty:
            return b''
        chunks = [data]
        while True:
            try:
                chunks.append(self._in.get_nowait())
            except queue.Empty:
                break
        data = b''.join(chunks)
        self.rx_bytes += len(data)
        self.last_rx = time.monotonic()
        return data

    def write(self, data: bytes) -> bool:
        if not self.connected or not data:
            return False
        data = bytes(data)
        with self._lock:
            self._out.append(data)
            self._out_len += len(data)
            while self._out_len > LOCAL_OUT_MAX and len(self._out) > 1:
                old = self._out.popleft()
                self._out_len -= len(old)
                self.out_dropped += len(old)
        self.tx_bytes += len(data)
        return True


def make_transport(cfg: dict, port_id: int = -1) -> BaseTransport:
    kind = str((cfg or {}).get('transport', 'tcp'))
    if kind == 'tcp':
        return TcpTransport(cfg, port_id)
    if kind == 'pty':
        return PtyTransport(cfg, port_id)
    if kind == 'serial':
        return SerialTransport(cfg, port_id)
    raise TransportError(f'unknown transport {kind!r}')
