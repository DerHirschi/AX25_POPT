""" Converse host link over TCP (PRIO 56 S1: PoPT dials PoPT, TNN or a Linux conversd).

TcpHostLink looks like the part of an AX25Conn that LocalConverse uses for a host link, like
L4HostLink (cli/converse_l4.py): send_data, conn_disco, l3_state_id, get_tx_buff_len,
cli.reset_input/cli_exec. Differences:
- no node prompt and no 'convers': once TCP is up our /..HOST goes out at once (direct_host);
- radio = False: the engine keeps lines of this link off radio links and radio users unless the
  partner is set 'to_radio' (radio boundary, default off).

One network thread (TcpNet, selectors) serves every TCP host link: reading, and writing what
send_data queued. Dialing (name lookup and connect, which can block) runs in a short thread per try;
the socket then goes to the network thread. Neither thread touches Tk. The security system is asked
before every connect (allow_tx: never to a banned address) and counts the traffic (service
'converse_tcp').
"""
import logging
import selectors
import socket
import threading

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cli.cli_frontends.cliConvLink import LineAssembler

SERVICE         = 'converse_tcp'
CONNECT_TIMEOUT = 20.0
TX_MAX          = 64 * 1024     # queued bytes; more is a dead partner: the link is closed
RX_CHUNK        = 4096


def _security():
    """ The security system (never None: NullSecurity before it runs). Errors are not caught here:
    a failing security system must mean 'no connect' (fail closed, B-0318), never 'allowed'. """
    from core.security import get_security
    return get_security()


def _count(ip, **kw):
    try:
        _security().count(SERVICE, ip, **kw)
    except Exception as ex:
        # statistics only, no blocking path: logged, the link goes on
        log_throttled(logger, logging.WARNING, ('conv_tcp_count', type(ex).__name__),
                      f"Converse TCP: traffic not counted: {ex!r}")


class TcpNet:
    """ The network thread of the TCP host links (started at the first link, ends when idle) """

    def __init__(self):
        self._lock    = threading.Lock()
        self._sel     = None
        self._wake_r  = None
        self._wake_w  = None
        self._thread  = None
        self._links   = {}          # socket -> TcpHostLink
        self._todo    = []          # ('add', link, sock) | ('close', link)
        self._stop    = False
        self._registered = False

    # ------------------------------------------------------------------ API (any thread)
    def add(self, link, sock):
        self._call('add', link, sock)

    def close(self, link):
        self._call('close', link)

    def wake(self):
        w = self._wake_w
        if w is not None:
            try:
                w.send(b'x')
            except OSError:
                pass

    def stop(self):
        with self._lock:
            self._stop = True
        self.wake()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    @property
    def running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def count(self) -> int:
        with self._lock:
            return len(self._links) + sum(1 for t in self._todo if t[0] == 'add')

    # ------------------------------------------------------------------ internals
    def _call(self, *todo):
        with self._lock:
            self._todo.append(todo)
            if self._thread is None or not self._thread.is_alive():
                self._start()
        self.wake()

    def _start(self):
        """ under self._lock """
        if not self._registered:
            try:
                _security().register_service(SERVICE, proto='tcp')
            except Exception as ex:
                # only the service list of the security tab; every connect is still checked (allow_tx)
                logger.warning(f"Converse TCP: security service not registered: {ex!r}")
            self._registered = True
        self._sel = selectors.DefaultSelector()
        self._wake_r, self._wake_w = socket.socketpair()
        self._wake_r.setblocking(False)
        self._wake_w.setblocking(False)
        self._sel.register(self._wake_r, selectors.EVENT_READ, None)
        self._stop = False
        self._thread = threading.Thread(target=self._run, name='ConverseTCP', daemon=True)
        self._thread.start()

    def _run(self):
        try:
            while True:
                with self._lock:
                    todo, self._todo = self._todo, []
                    stop = self._stop
                for item in todo:
                    self._do(item)
                if stop:
                    break
                with self._lock:
                    if not self._links and not self._todo:
                        break               # idle: the next add starts a new thread
                self._update_events()
                for key, mask in self._sel.select(timeout=1.0):
                    if key.data is None:
                        self._drain_wake()
                        continue
                    self._io(key.data, key.fileobj, mask)
        except Exception as ex:
            logger.error(f"Converse TCP: network thread failed: {ex!r}", exc_info=True)
        finally:
            self._shutdown()

    def _do(self, item):
        if item[0] == 'add':
            _op, link, sock = item
            if link.ended:
                try:
                    sock.close()            # disconnected while the add waited
                except OSError:
                    pass
                return
            try:
                sock.setblocking(False)
                self._sel.register(sock, selectors.EVENT_READ, link)
            except (OSError, ValueError) as ex:
                link.closed_by_net(f'socket: {ex}')
                return
            with self._lock:
                self._links[sock] = link
        elif item[0] == 'close':
            link = item[1]
            sock = link.sock
            if sock is not None and sock in self._links:
                self._drop(sock, link, '')
            else:
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
                link.closed_by_net('')

    def _update_events(self):
        for sock, link in list(self._links.items()):
            want = selectors.EVENT_READ | (selectors.EVENT_WRITE if link.tx_pending else 0)
            try:
                if self._sel.get_key(sock).events != want:
                    self._sel.modify(sock, want, link)
            except (KeyError, ValueError, OSError):
                pass

    def _io(self, link, sock, mask):
        if mask & selectors.EVENT_READ:
            try:
                data = sock.recv(RX_CHUNK)
            except (BlockingIOError, InterruptedError):
                data = None
            except OSError as ex:
                self._drop(sock, link, f'read: {ex.strerror or ex}')
                return
            if data == b'':
                self._drop(sock, link, 'closed by partner')
                return
            if data:
                link.received(data)
        if mask & selectors.EVENT_WRITE and sock in self._links:
            chunk = link.tx_peek()
            if chunk:
                try:
                    sent = sock.send(chunk)
                except (BlockingIOError, InterruptedError):
                    sent = 0
                except OSError as ex:
                    self._drop(sock, link, f'write: {ex.strerror or ex}')
                    return
                link.tx_done(sent)

    def _drop(self, sock, link, reason):
        with self._lock:
            self._links.pop(sock, None)
        try:
            self._sel.unregister(sock)
        except (KeyError, ValueError, OSError):
            pass
        try:
            sock.close()
        except OSError:
            pass
        link.closed_by_net(reason)

    def _drain_wake(self):
        try:
            while self._wake_r.recv(256):
                pass
        except (BlockingIOError, InterruptedError, OSError):
            pass

    def _shutdown(self):
        with self._lock:
            links, self._links = dict(self._links), {}
            todo, self._todo = self._todo, []
            restart = bool(todo) and not self._stop
        for sock, link in links.items():
            try:
                sock.close()
            except OSError:
                pass
            link.closed_by_net('shutdown')
        for item in todo:
            if item[0] == 'add' and not restart:
                try:
                    item[2].close()
                except OSError:
                    pass
                item[1].closed_by_net('shutdown')
        for s in (self._wake_r, self._wake_w):
            try:
                s.close()
            except (OSError, AttributeError):
                pass
        try:
            self._sel.close()
        except Exception:
            pass
        with self._lock:
            self._wake_r = self._wake_w = None
            if restart:
                # an add came after the idle check: a new thread takes it
                self._todo = todo + self._todo
                self._start()


NET = TcpNet()


class TcpHostLink:
    port_id     = None          # no radio port: a port reinit never closes it
    direct_host = True          # no node prompt, no 'convers': /..HOST at once
    net_label   = 'TCP'

    def __init__(self, converse, name: str, addr: str, port: int, to_radio: bool = False,
                 net: TcpNet = None, timeout: float = CONNECT_TIMEOUT):
        self._converse   = converse
        self._net        = net or NET
        self._lines      = LineAssembler()
        self._lock       = threading.Lock()
        self._tx         = bytearray()
        self._ended      = False
        self._timeout    = float(timeout)
        self.addr        = str(addr)
        self.tcp_port    = int(port)
        self.ip          = ''
        self.sock        = None
        self.radio       = bool(to_radio)       # True: may reach radio links/users (sysop switch)
        self.to_call_str = f"{name}@{addr}:{port}"
        self.l3_state_id = 0    # 5 = connected, like AX.25 state 5
        self.cli         = self

    # ------------------------------------------------------------------ dialing
    def dial(self):
        """ Starts the connect in its own short thread; the end comes as link_lost """
        threading.Thread(target=self._connect, name='ConverseTCPdial', daemon=True).start()

    def _connect(self):
        try:
            sec = _security()
        except Exception as ex:
            sec = None
            log_throttled(logger, logging.ERROR, ('conv_tcp_sec', type(ex).__name__),
                          f"Converse TCP: security system not available, no connect: {ex!r}")
        if sec is None:
            log_throttled(logger, logging.ERROR, ('conv_tcp_sec', 'none'),
                          f"Converse TCP: no security system, {self.to_call_str} not dialed")
            self._fail('tcp_blocked: security unavailable')     # fail closed (B-0318)
            return
        try:
            infos = socket.getaddrinfo(self.addr, self.tcp_port, 0, socket.SOCK_STREAM)
        except (OSError, UnicodeError) as ex:
            self._fail(f'tcp_dns: {getattr(ex, "strerror", None) or ex}')
            return
        last = 'tcp_refused'
        for family, stype, proto, _canon, sockaddr in infos:
            ip = sockaddr[0]
            try:
                allowed = sec.allow_tx(SERVICE, ip)
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('conv_tcp_allow', type(ex).__name__),
                              f"Converse TCP: security check for {ip} failed, no connect: {ex!r}")
                allowed = None
            if allowed is None:
                last = 'tcp_blocked: security check failed'
                continue            # fail closed
            if not allowed:
                last = f'tcp_blocked: {ip} banned'
                continue
            sock = socket.socket(family, stype, proto)
            sock.settimeout(self._timeout)
            try:
                sock.connect(sockaddr)
            except OSError as ex:
                sock.close()
                last = 'tcp_timeout' if isinstance(ex, socket.timeout) else \
                    f'tcp_refused: {ex.strerror or ex}'
                continue
            with self._lock:
                ended = self._ended
                if not ended:
                    self.sock, self.ip = sock, ip
            if ended:
                sock.close()
                return
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            except OSError:
                pass
            # queued before anyone sees state 5: a close that follows is always handled after the add
            self._net.add(self, sock)
            self.l3_state_id = 5
            return
        self._fail(last)

    def _fail(self, reason: str):
        self._converse.note_close_reason(self, reason)
        self._end()

    # ------------------------------------------------------------------ network thread
    def received(self, data: bytes):
        _count(self.ip, rx=len(data))
        if not self._ended:
            self.cli_exec(data)

    def tx_peek(self) -> bytes:
        with self._lock:
            return bytes(self._tx[:RX_CHUNK * 4])

    def tx_done(self, sent: int):
        if sent <= 0:
            return
        with self._lock:
            del self._tx[:sent]
        _count(self.ip, tx=sent)

    @property
    def tx_pending(self) -> int:
        with self._lock:
            return len(self._tx)

    def closed_by_net(self, reason: str):
        if reason:
            self._converse.note_close_reason(self, reason)
        self._end()

    # ------------------------------------------------------------------ AX25Conn part used by LocalConverse
    def send_data(self, data, use_prp=False):
        with self._lock:
            if self._ended or self.sock is None:
                return False
            if len(self._tx) + len(data) > TX_MAX:
                full = True
            else:
                full = False
                self._tx.extend(bytes(data))
        if full:
            # a lost line breaks the state of both hosts: close, like L4HostLink
            self._converse.note_close_reason(self, 'send queue full')
            self._net.close(self)
            return False
        self._net.wake()
        return True

    def conn_disco(self):
        with self._lock:
            sock = None if self._ended else self.sock
        if sock is not None:
            self._net.close(self)       # the network thread closes the socket, then _end
        self._end()

    @property
    def get_tx_buff_len(self) -> int:
        return self.tx_pending

    get_unACK_buff_len = 0

    # ------------------------------------------------------------------ line input (like ConverseLinkCLI)
    def reset_input(self):
        self._lines.reset()

    def cli_exec(self, inp=b''):
        for line in self._lines.feed(inp):
            if not self._converse.link_line(self, line):
                break
        return ''

    # ------------------------------------------------------------------ helpers
    @property
    def ended(self) -> bool:
        return self._ended

    def _end(self):
        with self._lock:
            if self._ended:
                return
            self._ended = True
            self._tx = bytearray()
        self.l3_state_id = 0
        self._converse.link_lost(self)
