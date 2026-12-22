""" Converse host link over TCP (PRIO 56 S1: PoPT dials PoPT, TNN or a Linux conversd).

TcpHostLink looks like the part of an AX25Conn that LocalConverse uses for a host link, like
L4HostLink (cli/converse_l4.py): send_data, conn_disco, l3_state_id, get_tx_buff_len,
cli.reset_input/cli_exec. Differences:
- no node prompt and no 'convers': once TCP is up our /..HOST goes out at once (direct_host);
- radio = False: the engine keeps lines of this link off radio links and radio users unless the
  partner is set 'to_radio' (radio boundary, default off).

S2: a server (TcpNet.listen, default off) accepts host links of configured partners only; the
accept callback of LocalConverse runs in the network thread, without name lookups (the addresses of
the partners are resolved before, LocalConverse._resolve_tcp_peers). An incoming link checks its
first bytes with the security system (check_data) and must start with 'convers' or /..HOST.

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

from cfg.log_helpers import log_throttled, mask_host
from cfg.logger_config import logger
from fnc.socket_fnc import set_listen_reuse
from cli.cli_frontends.cliConvLink import LineAssembler

SERVICE         = 'converse_tcp'
CONNECT_TIMEOUT = 20.0
TX_MAX          = 64 * 1024     # queued bytes; more is a dead partner: the link is closed
RX_CHUNK        = 4096
HOST_LINE       = b'/\xff\x80HOST'   # converse/hostproto PREFIX_B + HOST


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
        self._listener = None       # (socket, on_accept) of the server (S2)
        self.listen_error = ''      # why the server is not listening ('' = fine or off)

    # ------------------------------------------------------------------ API (any thread)
    def add(self, link, sock):
        self._call('add', link, sock)

    def close(self, link):
        self._call('close', link)

    def listen(self, bind: str, port: int, on_accept) -> bool:
        """ Starts the server: on_accept(sock, ip) in the network thread for every connection.
        False (and listen_error) when the address cannot be bound. """
        self.unlisten()
        try:
            family = socket.AF_INET6 if ':' in bind else socket.AF_INET
            sock = socket.socket(family, socket.SOCK_STREAM)
            set_listen_reuse(sock)        # Windows: exclusive, a port in use fails (P11)
            sock.bind((bind, int(port)))
            sock.listen(8)
            sock.setblocking(False)
        except OSError as ex:
            try:
                sock.close()
            except (OSError, UnboundLocalError):
                pass    # cleanup only: the socket/selector is gone anyway
            self.listen_error = f'port {port}: {ex.strerror or ex}'
            logger.error(f"Converse TCP: server not started on {self.listen_error}")     # log rule 7: no address
            return False
        self.listen_error = ''
        try:
            _security().register_service(SERVICE, proto='tcp', local=(bind, int(port)))
        except Exception as ex:
            # only the service list of the security tab; every accept is still checked
            logger.warning(f"Converse TCP: security service not registered: {ex!r}")
        self._call('listen', sock, on_accept)
        logger.info(f"Converse TCP: server listens on port {port}"
                    f"{' (this computer only)' if bind in ('127.0.0.1', '::1') else ''}")
        return True

    def unlisten(self):
        with self._lock:
            had = self._listener is not None or any(t[0] == 'listen' for t in self._todo)
        if had:
            self._call('unlisten')
            try:
                _security().unregister_service(SERVICE)
            except Exception as ex:
                logger.warning(f"Converse TCP: security service not unregistered: {ex!r}")

    @property
    def listening(self) -> bool:
        with self._lock:
            return self._listener is not None or any(t[0] == 'listen' for t in self._todo)

    def wake(self):
        w = self._wake_w
        if w is not None:
            try:
                w.send(b'x')
            except OSError:
                pass    # wake buffer full (the thread wakes anyway) or closed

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
                    if not self._links and not self._todo and self._listener is None:
                        break               # idle: the next add starts a new thread
                self._update_events()
                for key, mask in self._sel.select(timeout=1.0):
                    if key.data is None:
                        self._drain_wake()
                        continue
                    if key.data == 'listen':
                        self._accept(key.fileobj)
                        continue
                    try:
                        self._io(key.data, key.fileobj, mask)
                    except Exception as ex:
                        # one broken link never ends the thread with every link and the server (R40 SOLL-4)
                        log_throttled(logger, logging.ERROR, ('conv_tcp_io', type(ex).__name__),
                                      f"Converse TCP: host link {getattr(key.data, 'name', '?')} failed: {ex!r}",
                                      exc_info=True)
                        self._drop(key.fileobj, key.data, 'error')
        except Exception as ex:
            logger.error(f"Converse TCP: network thread failed: {ex!r}", exc_info=True)
        finally:
            self._shutdown()

    def _accept(self, lsock):
        try:
            sock, addr = lsock.accept()
        except (BlockingIOError, InterruptedError):
            return
        except OSError as ex:
            log_throttled(logger, logging.WARNING, ('conv_tcp_accept', type(ex).__name__),
                          f"Converse TCP: accept failed: {ex!r}")
            return
        listener = self._listener
        try:
            listener[1](sock, addr[0])
        except Exception as ex:
            # an error in the accept path never lets the connection in (fail closed)
            log_throttled(logger, logging.ERROR, ('conv_tcp_on_accept', type(ex).__name__),
                          f"Converse TCP: connection from {mask_host(addr[0])} refused, accept failed: {ex!r}")
            try:
                sock.close()
            except OSError:
                pass    # cleanup only: the socket/selector is gone anyway

    def _close_listener(self):
        listener, self._listener = self._listener, None
        if listener is None:
            return
        try:
            self._sel.unregister(listener[0])
        except (KeyError, ValueError, OSError):
            pass    # cleanup only: the socket/selector is gone anyway
        try:
            listener[0].close()
        except OSError:
            pass    # cleanup only: the socket/selector is gone anyway

    def _do(self, item):
        if item[0] == 'listen':
            self._close_listener()
            try:
                self._sel.register(item[1], selectors.EVENT_READ, 'listen')
            except (OSError, ValueError) as ex:
                logger.error(f"Converse TCP: server socket not usable: {ex!r}")
                item[1].close()
                return
            with self._lock:
                self._listener = (item[1], item[2])
            return
        if item[0] == 'unlisten':
            with self._lock:
                self._close_listener()
            return
        if item[0] == 'add':
            _op, link, sock = item
            if link.ended:
                try:
                    sock.close()            # disconnected while the add waited
                except OSError:
                    pass    # cleanup only: the socket/selector is gone anyway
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
                        pass    # cleanup only: the socket/selector is gone anyway
                link.closed_by_net('')

    def _update_events(self):
        for sock, link in list(self._links.items()):
            want = selectors.EVENT_READ | (selectors.EVENT_WRITE if link.tx_pending else 0)
            try:
                if self._sel.get_key(sock).events != want:
                    self._sel.modify(sock, want, link)
            except (KeyError, ValueError, OSError):
                pass    # cleanup only: the socket/selector is gone anyway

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
            pass    # cleanup only: the socket/selector is gone anyway
        try:
            sock.close()
        except OSError:
            pass    # cleanup only: the socket/selector is gone anyway
        link.closed_by_net(reason)

    def _drain_wake(self):
        try:
            while self._wake_r.recv(256):
                pass
        except (BlockingIOError, InterruptedError, OSError):
            pass    # wake socket empty: nothing more to read

    def _shutdown(self):
        with self._lock:
            links, self._links = dict(self._links), {}
            todo, self._todo = self._todo, []
            restart = bool(todo) and not self._stop
            if restart:
                listener, self._listener = self._listener, None     # the new thread takes it over
            else:
                listener = None
                self._close_listener()
        for sock, link in links.items():
            try:
                sock.close()
            except OSError:
                pass    # cleanup only: the socket/selector is gone anyway
            link.closed_by_net('shutdown')
        for item in todo:
            if item[0] == 'listen' and not restart:
                try:
                    item[1].close()
                except OSError:
                    pass    # cleanup only: the socket/selector is gone anyway
            if item[0] == 'add' and not restart:
                try:
                    item[2].close()
                except OSError:
                    pass    # cleanup only: the socket/selector is gone anyway
                item[1].closed_by_net('shutdown')
        for s in (self._wake_r, self._wake_w):
            try:
                s.close()
            except (OSError, AttributeError):
                pass    # cleanup only: the socket/selector is gone anyway
        try:
            self._sel.close()
        except Exception:
            pass    # cleanup only: the socket/selector is gone anyway
        with self._lock:
            self._wake_r = self._wake_w = None
            if restart:
                # an add came after the idle check: a new thread takes it
                if listener is not None:
                    todo = [('listen', listener[0], listener[1])] + todo
                self._todo = todo + self._todo
            if self._todo and not self._stop:
                # work that came while this thread was ending (it was still alive, so _call started no
                # new one): never left lying - a listen or add there was lost (R40, test_login_deadline)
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
        self.to_call_str = f"{name}@{mask_host(addr)}:{port}"     # for logs: never the address (log rule 7)
        self.l3_state_id = 0    # 5 = connected, like AX.25 state 5
        self.cli         = self
        self.incoming    = False
        self._checked    = True     # incoming: first bytes not checked yet (check_data)
        self._greeting   = 0        # incoming: lines seen before /..HOST

    @classmethod
    def accepted(cls, converse, name: str, sock, ip: str, port: int, to_radio: bool = False,
                 net: TcpNet = None):
        """ An incoming link of a configured partner (S2); net.add follows by the caller """
        link = cls(converse, name, ip, port, to_radio=to_radio, net=net)
        link.incoming = True
        link._checked = False
        link.ip, link.sock = ip, sock
        link.to_call_str = f"{name}<{mask_host(ip)}:{port}"
        return link

    def start(self):
        """ Incoming: the socket goes to the network thread """
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        except OSError:
            pass            # keepalive is only a help to find dead links
        self._net.add(self, self.sock)
        self.l3_state_id = 5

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
                              f"Converse TCP: security check for {mask_host(ip)} failed, no connect: {ex!r}")
                allowed = None
            if allowed is None:
                last = 'tcp_blocked: security check failed'
                continue            # fail closed
            if not allowed:
                last = 'tcp_blocked: banned'         # reason goes to INFO and the GUI: no address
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
                pass        # keepalive is only a help to find dead links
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
        if not self._checked:
            self._checked = True
            if not self._first_data_ok(data):
                return
        if not self._ended:
            self.cli_exec(data)

    def _first_data_ok(self, data: bytes) -> bool:
        """ Incoming: HTTP, TLS, SSH ... are reported by the security system itself (protocol_probe);
        False or an error closes the link (fail closed) """
        try:
            ok = _security().check_data(SERVICE, self.ip, bytes(data), expect='text')
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('conv_tcp_check', type(ex).__name__),
                          f"Converse TCP: first data of {mask_host(self.ip)} not checked, closed: {ex!r}")
            ok = False
        if not ok:
            self._converse.note_close_reason(self, 'tcp_blocked: foreign protocol')
            self._net.close(self)
        return bool(ok)

    def _greeting_ok(self, line: bytes) -> bool:
        """ Incoming: before the HOST line (/..HOST) at most one 'convers' (TNN, conversd); anything else is no
        converse host (report decode_error: a warning, no ban) """
        if line[:7].upper() == HOST_LINE:
            self._greeting = -1
            return True
        if self._greeting == 0 and line.strip().lower() == b'convers':
            self._greeting = 1
            return True
        try:
            _security().report(SERVICE, self.ip, 'decode_error')
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('conv_tcp_report', type(ex).__name__),
                          f"Converse TCP: decode_error of {mask_host(self.ip)} not reported: {ex!r}")
        log_throttled(logger, logging.WARNING, ('conv_tcp_greeting',),
                      f"Converse TCP: {self.to_call_str} sent no converse HOST line, closed")
        self._converse.note_close_reason(self, 'no HOST line')
        self._net.close(self)
        return False

    def tx_peek(self) -> bytes:
        with self._lock:
            return bytes(self._tx[:RX_CHUNK * 4])

    def tx_done(self, sent: int):
        if sent <= 0:
            return
        with self._lock:
            del self._tx[:sent]
        _count(self.ip, tx=sent)

    def _tx_limit(self) -> int:
        """ link_queue of the engine: the TCP queue must hold at least that much (R40 SOLL-3) """
        try:
            return int(self._converse.link_queue())
        except Exception:
            return 0            # older facade / test stub: TX_MAX alone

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
            if len(self._tx) + len(data) > max(TX_MAX, self._tx_limit()):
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
            if self.incoming and self._greeting >= 0:
                if not self._greeting_ok(line):
                    break
                if self._greeting > 0:
                    continue            # 'convers': nothing for the engine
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


def plain_ip(ip) -> str:
    """ '::ffff:192.0.2.1' -> '192.0.2.1'; anything else as ipaddress writes it ('' = no address) """
    import ipaddress
    try:
        addr = ipaddress.ip_address(str(ip).split('%')[0])
    except ValueError:
        return ''
    mapped = getattr(addr, 'ipv4_mapped', None)
    return str(mapped or addr)


def is_public(ip: str) -> bool:
    import ipaddress
    try:
        return ipaddress.ip_address(ip).is_global
    except ValueError:
        return False


def _same_address(ips: dict, ip: str, name: str):
    """ Two partners with one address: only the last one can come over TCP (the HOST check keeps
    them apart, so no security issue) - the sysop is told (DEV-Security S2 NIT-1) """
    other = ips.get(ip)
    if other and other != name:
        log_throttled(logger, logging.WARNING, ('conv_tcp_same_addr', ip),
                      f"Converse TCP: partners {other} and {name} have the same address, only {name} "
                      f"can come in over TCP")


class TcpServer:
    """ The server side of the TCP host links (PRIO 56 S2, default off).

    Accepts only addresses of configured partners: their names are resolved here before (a short
    thread, again every RESOLVE_EVERY s), never in the accept path. Every connection is first
    checked by the security system (accept: ban and whitelist), an unknown address is reported as
    'not_whitelisted' and closed. on_link(name, sock, ip, port) of LocalConverse makes the link;
    False closes the socket. """
    RESOLVE_EVERY = 600.0

    def __init__(self, on_link, net: TcpNet = None, clock=None):
        import time
        self._on_link  = on_link
        self._net      = net or NET
        self._clock    = clock or time.monotonic
        self._lock     = threading.Lock()
        self._peers    = ()         # (name, addr) of the partners that may come over TCP
        self._ips      = {}         # ip -> partner name
        self._resolved = 0.0
        self._resolving = False
        self._want     = None       # (bind, port) while the server shall run
        self._check_on = False
        self.bind      = ''
        self.port      = 0

    # ------------------------------------------------------------------ settings (any thread)
    def configure(self, run: bool, bind: str, port: int, peers):
        """ peers: [(name, addr)] of the enabled partners with a TCP address """
        peers = tuple((str(n), str(a)) for n, a in peers if a)
        with self._lock:
            changed = peers != self._peers
            self._peers = peers
        if changed:
            self._resolve(peers)
        want = (str(bind), int(port)) if run else None
        if want == self._want and (want is None or self._net.listening):
            return
        self._want = want
        if want is None:
            self._net.unlisten()
            return
        self.bind, self.port = want
        self._net.listen(want[0], want[1], self._accept)
        self._register_check()

    def stop(self):
        self._want = None
        self._net.unlisten()

    def tick(self):
        """ 1-s clock: the addresses of the partners again every RESOLVE_EVERY s """
        if self._want is not None and self._clock() - self._resolved > self.RESOLVE_EVERY:
            with self._lock:
                peers = self._peers
            self._resolve(peers)

    @property
    def listening(self) -> bool:
        return self._want is not None and self._net.listening

    @property
    def error(self) -> str:
        return self._net.listen_error if self._want is not None else ''

    def peer_of(self, ip: str) -> str:
        with self._lock:
            return self._ips.get(plain_ip(ip), '')

    # ------------------------------------------------------------------ addresses
    def _resolve(self, peers):
        """ Literal addresses at once, names in a short thread (never in the accept path) """
        ips, names = {}, []
        for name, addr in peers:
            ip = plain_ip(addr)
            if ip:
                _same_address(ips, ip, name)
                ips[ip] = name
            else:
                names.append((name, addr))
        self._resolved = self._clock()
        with self._lock:
            # a name keeps its old addresses until the new lookup is done
            looked_up = {nm for nm, _a in names}
            old = {ip: n for ip, n in self._ips.items() if n in looked_up}
            self._ips = dict(old, **ips)
            if not names or self._resolving:
                return
            self._resolving = True
        threading.Thread(target=self._lookup, args=(names, ips), name='ConverseTCPdns', daemon=True).start()

    def _lookup(self, names, ips):
        found = dict(ips)
        for name, addr in names:
            try:
                for info in socket.getaddrinfo(addr, None, 0, socket.SOCK_STREAM):
                    ip = plain_ip(info[4][0])
                    if found.get(ip) != name:
                        _same_address(found, ip, name)
                    found[ip] = name
            except (OSError, UnicodeError) as ex:
                log_throttled(logger, logging.WARNING, ('conv_tcp_dns', name),
                              f"Converse TCP: address of partner {name} ({mask_host(addr)}) not found: {ex}")
        with self._lock:
            self._ips = found
            self._resolving = False

    # ------------------------------------------------------------------ accept (network thread)
    def _accept(self, sock, ip):
        ip = plain_ip(ip)
        try:
            sec = _security()
            allowed = sec.accept(SERVICE, ip) if sec is not None else None
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('conv_tcp_accept_sec', type(ex).__name__),
                          f"Converse TCP: security check of {mask_host(ip)} failed, connection refused: {ex!r}")
            allowed = None
        if not allowed:
            # banned, not on the whitelist of the service or no security system: never a byte
            self._close(sock)
            return
        name = self.peer_of(ip)
        if not name:
            try:
                sec.report(SERVICE, ip, 'not_whitelisted')
            except Exception as ex:
                log_throttled(logger, logging.WARNING, ('conv_tcp_report', type(ex).__name__),
                              f"Converse TCP: not_whitelisted of {mask_host(ip)} not reported: {ex!r}")
            # one key for all addresses: a scan gives one line (+n suppressed), the security system counts per IP
            log_throttled(logger, logging.WARNING, ('conv_tcp_unknown',),
                          f"Converse TCP: connection from {mask_host(ip)} refused: no host link partner has this address")
            self._close(sock)
            return
        if not self._on_link(name, sock, ip, self.port):
            self._close(sock)

    @staticmethod
    def _close(sock):
        try:
            sock.close()
        except OSError:
            pass            # already closed by the peer: nothing left to free

    # ------------------------------------------------------------------ setup check (security tab)
    def _register_check(self):
        if self._check_on:
            return
        try:
            _security().register_check(SERVICE, self.setup_hints)
            self._check_on = True
        except Exception as ex:
            logger.warning(f"Converse TCP: setup check not registered: {ex!r}")

    def setup_hints(self) -> list:
        """ WARN: the server listens beyond this computer and a partner has a public address - host
        links have no password (TNN, conversd), only the address protects them """
        if self._want is None:
            return []
        import ipaddress
        try:
            local = ipaddress.ip_address(self.bind).is_loopback
        except ValueError:
            local = False
        if local:
            return []
        with self._lock:
            public = sorted({n for ip, n in self._ips.items() if is_public(ip)})
        if not public:
            return []
        from core.security import setup_check
        where = f'{self.bind}:{self.port}'
        return [setup_check.hint('converse_tcp_public', where,
                                 f"Converse TCP server on {where} accepts host links without a password from "
                                 f"public addresses ({', '.join(public)}): only the address protects them.",
                                 addr=where, partners=', '.join(public))]
