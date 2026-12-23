"""
    PoPT - built-in APRS server, APRS-IS compatible (PRIO 74 stage 1, SKIZZE_APRS_SERVER.md; reviews
    SECURITY>APRS-1..4; user decision 21.12. via coordination: S1-S7, S3 public networks allowed). Tk-free.

    Own APRS programs (Xastir, YAAC, APRSIS32 ...) connect to PoPT instead of the real APRS-IS and get what PoPT
    hears on RF (and, switch feed_is, what PoPT gets from its own APRS-IS connection).
    Stage 1 has NO way out: nothing a client sends ever goes on air or into the APRS-IS (S5/S6 not built), and
    a client packet never triggers a transmission (no ack, no answer, no query reply; MUSS-2).

    Off by default, 127.0.0.1:14580. Outside loopback the own server password is required (else the server does
    not start there); public clients may only read (#filter). One thread with selectors for all connections.
    Clients from the machine itself (127.0.0.1 / ::1) log in without the server password also when the server
    listens on a network address; they have their own slots, outside clients cannot fill them (R40 SOLL-3).
    The password check (pbkdf2) runs only for passwords of the minimum length and at most PBKDF2_BUDGET times in
    PBKDF2_WINDOW seconds for all clients together (SECURITY>APRS-9 MUSS-1: no CPU DoS of the server thread).

        srv = APRSServer(cfg, server_name='MD1ABC-10', on_client_packet=fnc)
        ok, reason = srv.start()
        srv.feed(line, pack, 'rf' | 'is' | 'own')      # any thread
        srv.status() / srv.stop()
"""
import ipaddress
import logging
import queue
import selectors
import socket
import threading
import time
from collections import deque

from ax25aprs.aprs_passcode import passcode_matches
from ax25aprs.aprs_srv_filter import APRSServerFilter
from ax25aprs.aprs_srv_sec import APRSServerSecurity, address_class, network_is_private, norm_ip
from cfg.default_config import getNew_APRS_srv_cfg
from cfg.log_helpers import log_throttled, mask_host
from cfg.logger_config import logger
from fnc.socket_fnc import set_listen_reuse

# fixed limits (SECURITY>APRS-2 MUSS-P3: no setting goes beyond them)
MAX_CLIENTS = 16
MAX_PER_IP = 2
LOOPBACK_MAX = 4                # own slots of clients on this machine (R40 SOLL-3)
PBKDF2_BUDGET = 6               # password checks for all clients together per window (R40 MUSS-1)
PBKDF2_WINDOW = 10.0
SECRET_MAX_LEN = 128
LOGIN_TIMEOUT_LOCAL = 15.0
LOGIN_TIMEOUT_PUBLIC = 10.0
IDLE_TIMEOUT = 30 * 60.0
STALL_TIMEOUT = 60.0
KEEPALIVE = 20.0
RX_LINES_PER_SEC = 10
LINE_MAX = 510
INBUF_MAX = 4096
OUT_LINES_MAX = 256
OUT_BYTES_MAX = 64 * 1024
FEED_QUEUE_MAX = 5000
SECRET_MIN_LEN = 12
DEFAULT_PORT = 14580
LOOPBACK_BINDS = ('127.0.0.1', '::1', 'localhost')


def is_loopback_bind(bind: str) -> bool:
    if bind in LOOPBACK_BINDS:
        return True
    try:
        return ipaddress.ip_address(bind).is_loopback
    except ValueError:
        return False


def parse_allow(allow) -> list:
    nets = []
    for text in allow or ():
        try:
            nets.append(ipaddress.ip_network(str(text).strip(), strict=False))
        except ValueError:
            continue
    return nets


def check_config(cfg: dict) -> str:
    """ '' = startable, else the reason (text key suffix) """
    bind = str(cfg.get('bind', '') or '')
    try:
        port = int(cfg.get('port', 0))
    except (TypeError, ValueError):
        return 'bad_port'
    if not 1024 <= port <= 65535:
        return 'bad_port'
    if not is_loopback_bind(bind):
        try:
            ipaddress.ip_address(bind)
        except ValueError:
            return 'bad_bind'
        if not cfg.get('secret'):
            return 'no_secret'          # MUSS-P1: outside loopback only with server password
        allow = [a for a in (cfg.get('allow') or ()) if str(a).strip()]
        nets = parse_allow(allow)
        if len(nets) != len(allow):
            return 'bad_allow'          # R40 SOLL-4: an unreadable entry would widen the reach, not narrow it
        if any(not network_is_private(n) for n in nets) or not nets:
            if not cfg.get('public'):
                return 'not_confirmed'  # public reach only after the local confirmation
    return ''


def cfg_from_form(old: dict, on: bool, bind: str, port, allow_text: str, max_clients, feed_is: bool,
                  new_pw: str = '', new_pw2: str = '', clear_pw: bool = False):
    """ settings tab -> (cfg, error, error_arg, needs_confirm); Tk-free. error '' = ok. A new password is
    hashed here, the clear text is not kept. needs_confirm: public reach that was not confirmed yet. """
    cfg = dict(getNew_APRS_srv_cfg(), **(old or {}))
    bind = str(bind or '').strip() or '127.0.0.1'
    try:
        port = int(str(port).strip())
    except (TypeError, ValueError):
        return cfg, 'bad_port', '', False
    try:
        max_clients = max(1, min(MAX_CLIENTS, int(str(max_clients).strip())))
    except (TypeError, ValueError):
        max_clients = 4
    allow = [part for part in str(allow_text or '').replace(',', ' ').split() if part][:32]
    for part in allow:
        try:
            ipaddress.ip_network(part, strict=False)
        except ValueError:
            return cfg, 'bad_allow', part[:40], False
    if new_pw or new_pw2:
        if new_pw != new_pw2:
            return cfg, 'pw_differ', '', False
        if len(new_pw) < SECRET_MIN_LEN:
            return cfg, 'pw_short', '', False
    old_reach = (cfg.get('bind'), list(cfg.get('allow') or []))
    cfg.update(on=bool(on), bind=bind, port=port, allow=allow, max_clients=max_clients, feed_is=bool(feed_is))
    if clear_pw:
        cfg['secret'] = ''
    if new_pw:
        cfg['secret'] = hash_secret(new_pw)
    if (bind, allow) != old_reach:
        cfg['public'] = False           # a new reach needs a new confirmation
    reason = check_config(cfg)
    if reason == 'not_confirmed':
        return cfg, '', '', bool(on)
    if reason and on:
        return cfg, reason, '', False
    return cfg, '', '', False


def verify_secret(password: str, stored: str) -> bool:
    if not stored or not password:
        return False
    from ax25.ax25_ports.telnet.telnet_auth import verify_password
    try:
        return bool(verify_password(password, stored))
    except Exception as ex:     # noqa: BLE001 - unreadable hash: refuse
        log_throttled(logger, logging.WARNING, ('aprs_srv_secret', type(ex).__name__),
                      f'APRS server: stored password not readable: {ex}')
        return False


def hash_secret(password: str) -> str:
    from ax25.ax25_ports.telnet.telnet_auth import hash_password
    return hash_password(password)


def _valid_call(call: str) -> bool:
    base, _, ssid = call.partition('-')
    return 1 <= len(base) <= 9 and base.isalnum() and (not ssid or (len(ssid) <= 2 and ssid.isalnum()))


class _Client:
    __slots__ = ('sock', 'ip', 'cls', 'since', 'last_rx', 'last_tx', 'logged_in', 'call', 'verified',
                 'secret_ok', 'filter', 'inbuf', 'out', 'out_bytes', 'stall_since', 'first_checked',
                 'rate_t', 'rate_n', 'dropped')

    def __init__(self, sock, ip, now):
        self.sock = sock
        self.ip = ip
        self.cls = address_class(ip)
        self.since = self.last_rx = self.last_tx = now
        self.logged_in = False
        self.call = ''
        self.verified = False
        self.secret_ok = False
        self.filter = APRSServerFilter('')
        self.inbuf = bytearray()
        self.out = deque()
        self.out_bytes = 0
        self.stall_since = 0.0
        self.first_checked = False
        self.rate_t = now
        self.rate_n = 0
        self.dropped = 0


class APRSServer:
    def __init__(self, cfg: dict, server_name: str, on_client_packet=None, own_pos=None, version='',
                 security=None, clock=time.time):
        self._cfg = dict(getNew_APRS_srv_cfg(), **(cfg or {}))
        self.name = str(server_name or 'POPT')[:9].upper()
        self._on_client_packet = on_client_packet
        self._own_pos = own_pos             # () -> (lat, lon) or None
        self._version = str(version or '')
        self.sec = security if security is not None else APRSServerSecurity(clock=clock)
        self._clock = clock
        self._sel = None
        self._lsock = None
        self._wake_r = self._wake_w = None
        self._thread = None
        self._stop = threading.Event()
        self._feed = queue.Queue(maxsize=FEED_QUEUE_MAX)
        self._clients = {}
        self._nets = parse_allow(self._cfg.get('allow'))
        self._public = False
        self.counts = {'accepted': 0, 'rx': 0, 'tx': 0, 'drop': 0, 'refused': 0, 'login_fail': 0, 'busy': 0}
        self._pbkdf2_times = deque()
        self.problem = ''

    # ------------------------------------------------------------------ control
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        """ -> (ok, reason) """
        if self.running:
            return True, ''
        reason = check_config(self._cfg)
        if reason:
            self.problem = reason
            logger.warning(f'APRS server: not started ({reason})')
            return False, reason
        bind, port = str(self._cfg['bind']), int(self._cfg['port'])
        if bind == 'localhost':
            bind = '127.0.0.1'
        family = socket.AF_INET6 if ':' in bind else socket.AF_INET
        lsock = None
        try:
            lsock = socket.socket(family, socket.SOCK_STREAM)
            set_listen_reuse(lsock)       # Windows: exclusive, a port in use fails (P11)
            lsock.bind((bind, port))
            lsock.listen(8)
            lsock.setblocking(False)
        except OSError as ex:
            if lsock is not None:
                lsock.close()           # R40 NIT: no socket left open after a failed bind
            self.problem = 'bind_failed'
            logger.warning(f'APRS server: cannot listen on port {port}: {ex.strerror or ex}')
            return False, 'bind_failed'
        self._lsock = lsock
        self._wake_r, self._wake_w = socket.socketpair()
        self._wake_r.setblocking(False)
        self._sel = selectors.DefaultSelector()
        self._sel.register(lsock, selectors.EVENT_READ, None)
        self._sel.register(self._wake_r, selectors.EVENT_READ, 'wake')
        self._stop.clear()
        self._public = not is_loopback_bind(bind) and (not self._nets or any(not network_is_private(n) for n in self._nets))
        self.sec.register((bind, port))
        if self._public:
            self.sec.public_notice(True)
        self.problem = ''
        self._thread = threading.Thread(target=self._run, name='APRS-Server', daemon=True)
        self._thread.start()
        logger.info(f"APRS server: listening on {'loopback' if is_loopback_bind(bind) else 'network'} port {port}")
        return True, ''

    def stop(self, timeout: float = 3.0):
        if self._thread is None:
            return
        self._stop.set()
        self._wake()
        self._thread.join(timeout)
        self._thread = None
        if self._public:
            self.sec.public_notice(False)
            self._public = False
        self.sec.unregister()
        logger.info('APRS server: stopped')

    def feed(self, line: str, pack: dict, source: str):
        """ a packet PoPT heard (rf / is) or sent (own); any thread, never blocks """
        if not self.running or not line:
            return
        if source == 'is' and not self._cfg.get('feed_is'):
            return
        try:
            self._feed.put_nowait((line, pack or {}, source))
        except queue.Full:
            self.counts['drop'] += 1
            return
        self._wake()

    def status(self) -> dict:
        return dict(self.counts, running=self.running, problem=self.problem, public=self._public,
                    clients=len(self._clients))

    # ------------------------------------------------------------------ thread
    def _wake(self):
        try:
            if self._wake_w is not None:
                self._wake_w.send(b'\0')
        except OSError:
            pass    # wake socket full or closed: the select timeout wakes the loop anyway

    def _run(self):
        last_ka = self._clock()
        try:
            while not self._stop.is_set():
                for key, mask in self._sel.select(timeout=1.0):
                    if key.data is None:
                        self._accept()
                    elif key.data == 'wake':
                        self._drain_wake()
                    else:
                        client = key.data
                        if mask & selectors.EVENT_READ:
                            self._read(client)
                        if mask & selectors.EVENT_WRITE and client.sock.fileno() != -1:
                            self._flush(client)
                self._deliver()
                now = self._clock()
                if now - last_ka >= KEEPALIVE:
                    last_ka = now
                    self._keepalive(now)
                self._timeouts(now)
        except Exception as ex:     # noqa: BLE001 - the server thread must end cleanly and say why
            logger.error(f'APRS server: stopped by error: {ex!r}', exc_info=True)
            self.problem = 'error'
        finally:
            for client in list(self._clients.values()):
                self._close(client)
            for sock in (self._lsock, self._wake_r, self._wake_w):
                try:
                    if sock is not None:
                        sock.close()
                except OSError:
                    pass    # closing anyway
            try:
                self._sel.close()
            except OSError:
                pass    # closing anyway
            self._lsock = self._wake_r = self._wake_w = None

    def _drain_wake(self):
        try:
            while self._wake_r.recv(4096):
                pass
        except (BlockingIOError, OSError):
            pass    # nothing more to read

    def _accept(self):
        try:
            sock, addr = self._lsock.accept()
        except (BlockingIOError, OSError):
            return
        ip = norm_ip(addr[0])
        # SECURITY>APRS-4: sec.accept before any byte; refused -> close without a byte
        if not self._allowed_addr(ip):
            if not is_loopback_bind(str(self._cfg.get('bind', ''))):
                self.sec.not_allowed(ip)        # a loopback bind never sees outside addresses
            self.counts['refused'] += 1
            sock.close()
            return
        if not self.sec.admit(ip):
            self.counts['refused'] += 1
            sock.close()
            return
        now = self._clock()
        if address_class(ip) == 'loopback':
            # R40 SOLL-3: own slots, before the limits that outside clients can fill
            full = sum(1 for c in self._clients.values() if c.cls == 'loopback') >= LOOPBACK_MAX
        else:
            others = [c for c in self._clients.values() if c.cls != 'loopback']
            same_ip = sum(1 for c in others if c.ip == ip)
            pre_login = sum(1 for c in others if not c.logged_in)
            max_clients = max(1, min(MAX_CLIENTS, int(self._cfg.get('max_clients', 4) or 4)))
            full = (len(others) >= max_clients or same_ip >= MAX_PER_IP
                    or pre_login >= max(1, max_clients // 2))
        if full:
            self.counts['refused'] += 1
            sock.close()
            return
        sock.setblocking(False)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        except OSError:
            pass    # keepalive is a nicety
        client = _Client(sock, ip, now)
        self._clients[sock.fileno()] = client
        self._sel.register(sock, selectors.EVENT_READ, client)
        self.counts['accepted'] += 1
        greet = '# PoPT aprs-srv'
        if client.cls != 'public' and self._version:
            greet += f' {self._version}'        # no version fingerprint to the outside
        self._queue(client, greet)

    def _allowed_addr(self, ip: str) -> bool:
        cls = address_class(ip)
        if cls == 'loopback':
            return True
        if is_loopback_bind(str(self._cfg.get('bind', ''))):
            return False
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return False
        if self._nets:
            return any(addr in net for net in self._nets)
        return cls == 'private' or bool(self._cfg.get('public'))

    def _read(self, client):
        try:
            data = client.sock.recv(4096)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            self._close(client)
            return
        if not data:
            self._close(client)
            return
        now = self._clock()
        client.last_rx = now
        if not client.first_checked:
            client.first_checked = True
            if not self.sec.check_first(client.ip, data):
                self._close(client)
                return
        client.inbuf += data
        while True:
            idx = client.inbuf.find(b'\n')
            if idx < 0:
                break
            raw = bytes(client.inbuf[:idx]).rstrip(b'\r')
            del client.inbuf[:idx + 1]
            if not self._line(client, raw, now) or client.sock.fileno() == -1:
                return
        if len(client.inbuf) > INBUF_MAX:
            self._close(client)

    def _rate_ok(self, client, now) -> bool:
        if now - client.rate_t >= 1.0:
            client.rate_t, client.rate_n = now, 0
        client.rate_n += 1
        return client.rate_n <= RX_LINES_PER_SEC

    def _line(self, client, raw: bytes, now) -> bool:
        """ False: the client was closed """
        if len(raw) > LINE_MAX:
            self.counts['drop'] += 1
            return True
        text = raw.decode('utf-8', errors='replace')
        if any(ch < ' ' and ch != '\t' for ch in text):
            self.counts['drop'] += 1
            return True
        if not client.logged_in:
            return self._login(client, text)
        if not self._rate_ok(client, now):
            self.counts['drop'] += 1
            return True
        if text.startswith('#'):
            if text[1:].lower().startswith('filter'):
                ignored = client.filter.set(text[7:].strip())
                self._queue(client, f'# filter {client.filter.text} active')
                for part in ignored[:8]:
                    self._queue(client, f'# filter part ignored: {part[:40]}')
            return True
        self._client_packet(client, text)
        return True

    def _login(self, client, text: str) -> bool:
        words = text.split()
        if len(words) < 2 or words[0].lower() != 'user':
            return True     # APRS-IS ignores other lines before the login
        call = words[1].upper()[:12]
        password = ''
        flt = ''
        i = 2
        while i < len(words):
            word = words[i].lower()
            if word == 'pass' and i + 1 < len(words):
                password = words[i + 1]
                i += 2
            elif word == 'filter':
                flt = ' '.join(words[i + 1:])
                break
            else:
                i += 1
        if not _valid_call(call):
            if client.cls != 'loopback':
                self.sec.login_fail(client.ip, call, 'bad_call')
            self._close(client)
            return False
        if client.cls != 'loopback' and self.sec.login_wait(client.ip, call) > 0:
            self._close(client)         # waiting address: no check, no new report (SECURITY>APRS-2 P2)
            return False
        secret_ok = False
        if SECRET_MIN_LEN <= len(password) <= SECRET_MAX_LEN and self._cfg.get('secret'):
            # R40 MUSS-1: pbkdf2 only for a password that can be right, and within the budget of all clients
            if not self._pbkdf2_allowed():
                self.counts['busy'] += 1
                if client.cls != 'loopback':
                    self._close(client)     # no check now; not counted as a failed login
                    return False
            else:
                secret_ok = verify_secret(password, self._cfg.get('secret', ''))
        passcode_ok = passcode_matches(call, password)
        if client.cls != 'loopback' and not secret_ok:
            reason = 'no_secret' if password.lstrip('-').isdigit() or not password else 'bad_secret'
            self.sec.login_fail(client.ip, call, reason)
            self.counts['login_fail'] += 1
            self._queue(client, f'# logresp {call} unverified, server {self.name}')
            self._flush(client)
            self._close(client)
            return False
        client.logged_in = True
        client.call = call
        client.secret_ok = secret_ok
        client.verified = secret_ok or passcode_ok
        if client.cls != 'loopback':
            self.sec.login_ok(client.ip, call)
        if flt:
            client.filter.set(flt)
        state = 'verified' if client.verified else 'unverified'
        self._queue(client, f'# logresp {call} {state}, server {self.name}')
        return True

    def _pbkdf2_allowed(self) -> bool:
        now = self._clock()
        while self._pbkdf2_times and now - self._pbkdf2_times[0] > PBKDF2_WINDOW:
            self._pbkdf2_times.popleft()
        if len(self._pbkdf2_times) >= PBKDF2_BUDGET:
            return False
        self._pbkdf2_times.append(now)
        return True

    def _client_packet(self, client, text: str):
        """ MUSS-P4: public clients only read; MUSS-2: nothing a client sends leads to a transmission """
        if client.cls == 'public' or not client.verified:
            self.counts['drop'] += 1
            return
        head, sep, _info = text.partition(':')
        frm = head.split('>', 1)[0].upper()
        if not sep or '>' not in head or frm.split('-')[0] != client.call.split('-')[0]:
            self.counts['drop'] += 1
            return
        if ',q' in head or f',{self.name}' in head.upper():
            self.counts['drop'] += 1        # already went through an APRS-IS server, or a loop
            return
        line = f'{head},qAC,{self.name}:{text[len(head) + 1:]}'
        pack = self._parse(line)
        if pack is None:
            self.counts['drop'] += 1
            return
        self.counts['rx'] += 1
        self._broadcast(line, pack, exclude=client)
        if self._on_client_packet is not None:
            try:
                self._on_client_packet(dict(pack), bool(client.secret_ok))
            except Exception as ex:     # noqa: BLE001 - a display error must not stop the server
                log_throttled(logger, logging.WARNING, ('aprs_srv_client_pack', type(ex).__name__),
                              f'APRS server: client packet: {ex}')

    @staticmethod
    def _parse(line: str):
        try:
            import aprslib
            return aprslib.parse(line)
        except Exception:   # noqa: BLE001 - foreign packet that does not parse is dropped and counted
            return None

    # ------------------------------------------------------------------ output
    def _deliver(self):
        for _ in range(FEED_QUEUE_MAX):
            try:
                line, pack, _source = self._feed.get_nowait()
            except queue.Empty:
                return
            self._broadcast(line, pack)

    def _broadcast(self, line: str, pack: dict, exclude=None):
        own = None
        for client in list(self._clients.values()):
            if client is exclude or not client.logged_in:
                continue
            if own is None:
                own = self._own_pos() if self._own_pos is not None else False
            if client.filter.match(pack, own or None):
                self._queue(client, line)

    def _queue(self, client, line: str):
        data = (line[:LINE_MAX] + '\r\n').encode('utf-8', errors='replace')
        client.out.append(data)
        client.out_bytes += len(data)
        while len(client.out) > OUT_LINES_MAX or client.out_bytes > OUT_BYTES_MAX:
            old = client.out.popleft()
            client.out_bytes -= len(old)
            client.dropped += 1
            self.counts['drop'] += 1
            if not client.stall_since:
                client.stall_since = self._clock()
        self._flush(client)

    def _flush(self, client):
        if client.sock.fileno() == -1:
            return
        if client.out and not self.sec.allow_tx(client.ip):
            self._close(client)
            return
        while client.out:
            data = client.out[0]
            try:
                sent = client.sock.send(data)
            except (BlockingIOError, InterruptedError):
                break
            except OSError:
                self._close(client)
                return
            client.last_tx = self._clock()
            self.counts['tx'] += 1
            if sent < len(data):
                client.out[0] = data[sent:]
                client.out_bytes -= sent
                break
            client.out.popleft()
            client.out_bytes -= len(data)
        events = selectors.EVENT_READ | (selectors.EVENT_WRITE if client.out else 0)
        if not client.out:
            client.stall_since = 0.0
        try:
            self._sel.modify(client.sock, events, client)
        except (KeyError, ValueError, OSError):
            pass    # just closed

    def _keepalive(self, now):
        stamp = time.strftime('%d %b %Y %H:%M:%S GMT', time.gmtime(now))
        for client in list(self._clients.values()):
            if client.logged_in:
                self._queue(client, f'# PoPT aprs-srv {stamp}')

    def _timeouts(self, now):
        for client in list(self._clients.values()):
            limit = LOGIN_TIMEOUT_PUBLIC if client.cls == 'public' else LOGIN_TIMEOUT_LOCAL
            if not client.logged_in and now - client.since > limit:
                self._close(client)             # conn_flood counts it via accept(), no login_fail
            elif now - max(client.last_rx, client.last_tx) > IDLE_TIMEOUT:
                self._close(client)
            elif client.stall_since and now - client.stall_since > STALL_TIMEOUT:
                self._close(client)

    def _close(self, client):
        fileno = client.sock.fileno()
        if fileno != -1:
            try:
                self._sel.unregister(client.sock)
            except (KeyError, ValueError):
                pass    # not registered (any more)
            try:
                client.sock.close()
            except OSError:
                pass    # closing anyway
        for key, val in list(self._clients.items()):
            if val is client:
                del self._clients[key]

    def client_rows(self) -> list:
        """ for the GUI/status: [(masked host, class, call, logged in)]; copied, no secrets """
        return [(mask_host(c.ip), c.cls, c.call, c.logged_in) for c in list(self._clients.values())]
