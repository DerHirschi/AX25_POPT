"""
PRIO 105 (doc/protokolle/SERVER_NETROM_IP.md): PoPT's servers over the NET/ROM IP - the helper for a second
listener on the host side of the Linux TUN (routing['ip']['kernel']['ip']). The host's own TCP stack serves; the
sender stays the real NET/ROM address (no NAT), so bans, rates and "local" (loopback only) work unchanged.

    target(name)            -> ((addr, port), '') or (None, reason): where the server's second listener binds
    peer_allowed(ip)        -> True only for a sender from allowed_nets (empty: my_ip/my_bits); never loopback
    is_netrom_ip_peer(ip)   -> the same test without the switch: for "never local" rules of a server
    refuse(service, ip, name)   the security line of a refused sender ('not_whitelisted', detail netrom_ip)
    SecondListener(name, open_fn, close_fn)   start / stop / tick: binds only on kernel.ip, waits (and tries again
                            on tick) while the address is not there (popt0 down, EADDRNOTAVAIL)
    DataListener(owner, port, open_fn, close_fn)   PRIO 145 (ftp_ipoax25.md §2): a data port of a server (passive
                            FTP) on kernel.ip, bound only while the owner's SecondListener listens; at most
                            DATA_PORTS_MAX per owner, never a port of another listener, never below 1024
    data_ports_listening()  the data ports listening right now (the router opens them with the owner's port)
    tick_all()              the core tasker every 10 s: switches, a changed target, retries (owners first)
    state()                 popt0 and every listener, for the status (local only: it holds addresses)
    host_only(cfg)          any server switched on: the router lets NET/ROM reach the kernel only at kernel.ip
                            (there ICMP and TCP to a switched-on server's port)
    unsent_bytes(sock)      bytes not sent yet by the host's TCP (Linux), -1 not known: idle clocks on radio

open_fn(addr, port) -> handle: the server binds and listens there (quickly: it runs in the core tasker) and
returns what close_fn(handle) closes. An OSError is "waiting" (the address is not there yet), anything else
"error"; both are tried again on the next tick.

Tk-free (Python >= 3.8).
"""
import ipaddress
import logging
import sys
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.routing.ip.ip_config import normalize_ip_cfg, server_name_ok

OFF, WAITING, LISTENING, ERROR = 'off', 'waiting', 'listening', 'error'
VIA = 'netrom_ip'           # detail of every security report from a second listener (SECURITY-454 MUSS 2)
# SECURITY-454 SOLL: a sender over radio is unproven - tight defaults for a second listener
RADIO_MAX_CONN = 2          # connections at once per listener (a shared channel)
RADIO_MAX_PER_IP = 1        # connections at once per sender
RADIO_CONNECTS_PER_MIN = 6  # new connections per sender and minute
NO_RADIO_ROLES = ('admin', 'sysop')     # never a login with these rights over radio
RETRY_S = 10.0
WAIT_REASONS = ('kernel_off', 'no_kernel_ip', 'no_device')
REASONS = ('switch_off', 'unknown_server', 'no_port', 'kernel_off', 'no_kernel_ip', 'not_linux', 'no_device',
           'bind', 'open_failed')

_provider = None        # tests: callable() -> (ip cfg, interface state); None: the real config and /sys
_lock = threading.RLock()
_listeners = {}         # name -> SecondListener
_data = {}              # (owner, port) -> DataListener
DATA_PORTS_MAX = 4      # data ports per owner (ftp_server.DATA_PORTS_MAX)
DATA_PORT_MIN = 1024    # a data port below it is refused


def set_provider(fnc):
    """ tests ("a false kernel interface"): fnc() -> (routing ip cfg, {'exists', 'operstate'}); None: the real one """
    global _provider
    _provider = fnc


def _ip_cfg_and_device():
    if _provider is not None:
        cfg, dev = _provider()
        return normalize_ip_cfg(cfg), dict(dev or {})
    from cfg.popt_config import POPT_CFG
    cfg = normalize_ip_cfg(((POPT_CFG.get_CFG_by_key('routing') or {}).get('ip')) or {})
    from core.routing.ip.ip_kernel import interface_state
    return cfg, interface_state(cfg['kernel']['dev'])


def host_only(cfg) -> bool:
    """ a server is switched on: from NET/ROM / AX.25 only kernel.ip is reachable in the kernel (no LAN) """
    cfg = normalize_ip_cfg(cfg)
    return any(entry['on'] for entry in cfg['servers'].values())


def target(name: str):
    """ ((kernel.ip, port), '') or (None, reason) """
    if not server_name_ok(name):
        return None, 'unknown_server'
    try:
        cfg, dev = _ip_cfg_and_device()
    except Exception as ex:     # noqa: BLE001  config not readable: no listener (fail-closed), said in the state
        log_throttled(logger, logging.WARNING, ('ip_servers_cfg',), f'IP servers: config not read: {ex!r}')
        return None, 'kernel_off'
    entry = cfg['servers'].get(name) or {}
    if not entry.get('on'):
        return None, 'switch_off'
    if not entry.get('port'):
        return None, 'no_port'
    kernel = cfg['kernel']
    if not kernel['enabled']:
        return None, 'kernel_off'
    if not kernel['ip']:
        return None, 'no_kernel_ip'
    if _provider is None and not sys.platform.startswith('linux'):
        return None, 'not_linux'
    if not dev.get('exists'):
        return None, 'no_device'
    return (kernel['ip'], int(entry['port'])), ''


def _addr(ip):
    try:
        addr = ipaddress.ip_address(str(ip or '').strip().split('%')[0])
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address):
        addr = addr.ipv4_mapped
    return addr


def _nets(cfg) -> list:
    nets = [ipaddress.IPv4Network(n) for n in cfg['allowed_nets']]
    if not nets and cfg['my_ip']:
        nets = [ipaddress.IPv4Network(f"{cfg['my_ip']}/{cfg['my_bits'] or 32}", strict=False)]
    return nets


def is_netrom_ip_peer(ip) -> bool:
    """ a sender from the NET/ROM IP nets (allowed_nets, else my_ip/my_bits) - never loopback. Also without a
    server switched on: KERNELIF alone lets radio reach the host, so such a sender is never 'private'
    (the security engine's protect list, SECURITY>KOORDINATION-463) """
    addr = _addr(ip)
    if addr is None or addr.is_loopback or addr.is_unspecified:
        return False
    try:
        cfg, _dev = _ip_cfg_and_device()
        return any(addr in net for net in _nets(cfg))
    except Exception as ex:     # noqa: BLE001  not decided: refused (fail-closed)
        log_throttled(logger, logging.WARNING, ('ip_servers_peer',), f'IP servers: sender not checked: {ex!r}')
        return False


def peer_allowed(ip) -> bool:
    """ the second listener takes this sender: from the allowed nets (empty: the own net); nothing else """
    return is_netrom_ip_peer(ip)


def report(service: str, ip, kind: str, **detail):
    """ every security report of a second listener goes through here: it carries via='netrom_ip', so the
    security system can leave out its protect list and private-net exceptions for a sender over radio
    (SECURITY-454 MUSS 2). Never raises. """
    try:
        from core.security import get_security
        sec = get_security()
        if sec is not None:
            sec.report(service, ip, kind, via=VIA, **detail)
    except Exception as ex:     # noqa: BLE001  the report is extra; the server decides on its own
        log_throttled(logger, logging.WARNING, ('ip_servers_report', service), f'IP servers: report failed: {ex!r}')


def refuse(service: str, ip, name: str):
    """ a refused sender: the security line of the server (never raises) """
    report(service, ip, 'not_whitelisted', detail=VIA, server=str(name))


def role_allowed(role) -> bool:
    """ a login over the NET/ROM IP: never with admin or sysop rights (SECURITY-454, N184/N186) """
    return str(role or '').strip().lower() not in NO_RADIO_ROLES


def base_call(call) -> str:
    """ the call without SSID, upper case, without spaces ('' if none) """
    text = ''.join(str(call or '').split()).upper()
    return text.split('-', 1)[0]


def own_calls() -> set:
    """ the base calls of this station: the station calls (stat_cfgs), the box call and the BBS sysop call """
    from cfg.popt_config import POPT_CFG
    calls = {base_call(c) for c in POPT_CFG.get_stat_CFG_keys()}
    bbs = POPT_CFG.get_BBS_cfg()
    calls.update(base_call(bbs.get(key)) for key in ('user', 'sysop'))
    calls.discard('')
    calls.discard('NOCALL')
    return calls


def cli_sysop_check(handler):
    """ call -> True if the call's CLI rights reach routing_sysop or 'all' (with login); None without a user DB """
    if getattr(handler, 'userDB', None) is None:
        return None
    rights = []

    def check(call: str) -> bool:
        if not rights:
            from UserDB.rights_manager import PRPRightsManager
            rights.append(PRPRightsManager(handler))
        from cli.cli_const import CLI_RIGHT_ROUTING_SYSOP
        return bool(rights[0].is_cli_right(call, CLI_RIGHT_ROUTING_SYSOP, True))
    return check


def radio_login_refused(call, *, cli_sysop, user_db=None, calls=None) -> bool:
    """ One rule for every server on the NET/ROM IP (KOORDINATION R71, N184/N186): True = refuse this login, with
    the answer of a wrong password. Refused when one holds:
      1. the CLI rights reach routing_sysop or 'all' (cli_sysop: call -> bool, e.g. cli_sysop_check(handler); a
         required argument - None, no rights check known, refuses: never fail open by leaving it out)
      2. the GUI role (UserDB.rights_manager.gui_role_of) is one of NO_RADIO_ROLES
      3. the base call is an own call of this station or the box (calls: a set of base calls, None: own_calls())
    Fail closed: an error in any step refuses. Never raises. """
    try:
        base = base_call(call)
        if not base:
            return True
        if base in (own_calls() if calls is None else {base_call(c) for c in calls}):
            return True
        from UserDB.rights_manager import gui_role_of
        if not role_allowed(gui_role_of(base, user_db)):
            return True
        if cli_sysop is None:
            log_throttled(logger, logging.WARNING, ('nrip_radio_login', 'no_rights_check'),
                          'NET/ROM IP: radio login without a rights check, refused')
            return True
        return bool(cli_sysop(base))
    except Exception as ex:     # noqa: BLE001  fail closed: a broken check never lets a sysop in over radio
        log_throttled(logger, logging.WARNING, ('nrip_radio_login', type(ex).__name__),
                      f'NET/ROM IP: radio login check failed, refused: {ex!r}')
        return True


class ConnGate:
    """ the default limits of a second listener: at most max_conn at once, max_per_ip per sender, per_min new
    connections per sender and minute. enter(ip) -> True (then leave(ip) when it ends) or False (refuse). """

    def __init__(self, max_conn=RADIO_MAX_CONN, max_per_ip=RADIO_MAX_PER_IP, per_min=RADIO_CONNECTS_PER_MIN):
        self.max_conn, self.max_per_ip, self.per_min = int(max_conn), int(max_per_ip), int(per_min)
        self._lock = threading.Lock()
        self._open = {}         # ip -> count
        self._starts = {}       # ip -> [monotonic]

    def enter(self, ip, now: float = None) -> bool:
        now = time.monotonic() if now is None else now
        ip = str(ip)
        with self._lock:
            starts = [t for t in self._starts.get(ip, []) if now - t < 60.0]
            self._starts[ip] = starts
            if sum(self._open.values()) >= self.max_conn or self._open.get(ip, 0) >= self.max_per_ip \
                    or len(starts) >= self.per_min:
                return False
            starts.append(now)
            self._open[ip] = self._open.get(ip, 0) + 1
            for old in [k for k, v in self._starts.items() if not v and not self._open.get(k)]:
                del self._starts[old]
            return True

    def leave(self, ip):
        ip = str(ip)
        with self._lock:
            count = self._open.get(ip, 0) - 1
            if count > 0:
                self._open[ip] = count
            else:
                self._open.pop(ip, None)


def listening_ports() -> frozenset:
    """ the ports a second listener or a data listener listens on right now (the router opens only these,
    SECURITY-454 MUSS 1) """
    with _lock:
        items = list(_listeners.values()) + list(_data.values())
    return frozenset(li.bound[1] for li in items if li.state == LISTENING and li.bound)


def data_ports_listening(owners=None) -> frozenset:
    """ PRIO 145: the data ports listening right now whose owner listens too (ip_service.kernel_server_ports);
    owners (FILETRANSFER>CORE-5 2): only those of these owners (the servers switched on for the way) """
    with _lock:
        items = list(_data.values())
    return frozenset(d.bound[1] for d in items if d.state == LISTENING and d.bound and d.owner_bound() is not None
                     and (owners is None or d.owner in owners))


# ------------------------------------------------------------------ client ports (FILETRANSFER>CORE-5 1)
# The PoPT FTP client (ftp_ipoax25.md §13.2) binds its sockets to kernel.ip and a port of CLIENT_PORTS. While a
# server listens on the NET/ROM IP, rule 4 passes TCP to kernel.ip only to listening ports - the answers to a
# client socket were dropped (kernel_port_shut). client_port() reserves a port for exactly one remote end
# (ip, port): rule 4 lets TCP to it pass only from there, until release() (or CLIENT_PORT_MAX_S as a last stop).
CLIENT_PORTS = range(30400, 30416)      # below the Linux ephemeral range (32768-60999): no clash with the host's
CLIENT_PORT_MAX_S = 6 * 3600.0          # a forgotten reservation ends at the latest after this
_clients = {}                           # port -> ClientPort
_client_next = [0]                      # round robin (FILETRANSFER>CORE-7): a port just freed rests in TIME_WAIT


class ClientPort:
    """ one reserved client port: .port, .owner, .remote (ip text, port); release() frees it (idempotent) """
    __slots__ = ('port', 'owner', 'remote', 'remote_int', 'since')

    def __init__(self, port, owner, remote_ip, remote_port, remote_int, now):
        self.port, self.owner = port, owner
        self.remote, self.remote_int, self.since = (remote_ip, remote_port), remote_int, now

    def release(self):
        with _lock:
            if _clients.get(self.port) is self:
                del _clients[self.port]

    def __repr__(self):
        return f'ClientPort({self.owner}, {self.port})'


def client_port(owner: str, remote_ip, remote_port, now: float = None):
    """ a free port of CLIENT_PORTS reserved for the remote end remote_ip:remote_port, or None (a bad address
    or port, all taken); never a port a listener or data listener uses """
    from core.routing.ip.ip_codec import ip2int
    try:
        rport = int(remote_port)
        rint = ip2int(str(remote_ip))
    except (TypeError, ValueError):
        return None
    if not 0 < rport < 65536 or not rint:
        return None
    now = time.monotonic() if now is None else now
    with _lock:
        for port, held in list(_clients.items()):
            if now - held.since > CLIENT_PORT_MAX_S:
                del _clients[port]
                log_throttled(logger, logging.WARNING, ('ip_client_port_old', held.owner),
                              f'NET/ROM IP: client port {port} of {held.owner} held over '
                              f'{int(CLIENT_PORT_MAX_S)} s - freed')
        busy = set(_clients) | {li.bound[1] for li in list(_listeners.values()) + list(_data.values()) if li.bound}
        n = len(CLIENT_PORTS)
        order = [CLIENT_PORTS[(_client_next[0] + i) % n] for i in range(n)]
        port = next((p for p in order if p not in busy), None)
        if port is None:
            log_throttled(logger, logging.WARNING, ('ip_client_port_full',),
                          f'NET/ROM IP: no client port free ({len(CLIENT_PORTS)} held) - {owner} refused')
            return None
        held = _clients[port] = ClientPort(port, str(owner), str(remote_ip), rport, rint, now)
        _client_next[0] = (CLIENT_PORTS.index(port) + 1) % n
    return held


def client_port_ok(port: int, src_ip: int, src_port: int, now: float = None) -> bool:
    """ rule 4: TCP to kernel.ip:port passes - a reserved client port, not older than CLIENT_PORT_MAX_S
    (SECURITY>CORE-126 KANN 1: also without a next reservation), and the datagram comes from its remote end """
    held = _clients.get(port)
    if held is None or held.remote_int != src_ip or held.remote[1] != src_port:
        return False
    return (time.monotonic() if now is None else now) - held.since <= CLIENT_PORT_MAX_S


# ------------------------------------------------------------------ accepted data connections (GCV-116)
# A data port listens for exactly one connection (one per EPSV): the FTP server closes its listener right after the
# accept, so data_ports_listening() no longer names the port. Rule 4 dropped every later segment of the client (its
# ACKs and FIN) as kernel_port_shut and every RETR over one TCP window hung. data_conn_open() registers the accepted
# connection (local port, remote address and port): rule 4 passes its segments until release(); a new SYN to the
# port (no ACK) stays refused once the listener is shut.
DATA_CONN_MAX_S = 6 * 3600.0            # a forgotten registration ends at the latest after this
_conns = {}                             # (local port, remote ip int, remote port) -> DataConn


class DataConn:
    """ one accepted data connection: release() ends it for rule 4 (idempotent) """
    __slots__ = ('key', 'owner', 'since')

    def __init__(self, key, owner, now):
        self.key, self.owner, self.since = key, owner, now

    def release(self):
        with _lock:
            if _conns.get(self.key) is self:
                del _conns[self.key]

    def __repr__(self):
        return f'DataConn({self.owner}, {self.key[0]})'


def data_conn_open(owner: str, local_port, remote_ip, remote_port, now: float = None):
    """ GCV-116: the accepted data connection local_port <- remote_ip:remote_port; None for a bad address """
    from core.routing.ip.ip_codec import ip2int
    try:
        key = (int(local_port), ip2int(str(remote_ip)), int(remote_port))
    except (TypeError, ValueError):
        return None
    if not (0 < key[0] < 65536 and 0 < key[2] < 65536 and key[1]):
        return None
    now = time.monotonic() if now is None else now
    with _lock:
        for k, held in list(_conns.items()):
            if now - held.since > DATA_CONN_MAX_S:
                del _conns[k]
        held = _conns[key] = DataConn(key, str(owner), now)
    return held


def data_conn_ok(port: int, src_ip: int, src_port: int, flags: int = 0x10, now: float = None) -> bool:
    """ rule 4 (GCV-116): TCP to kernel.ip:port passes - a segment of an accepted data connection, from its remote
    end, no new SYN (SYN without ACK) """
    held = _conns.get((port, src_ip, src_port))
    if held is None or (flags & 0x02 and not flags & 0x10):
        return False
    return (time.monotonic() if now is None else now) - held.since <= DATA_CONN_MAX_S


def client_ports() -> list:
    """ state for the status: [(owner, port)] - no remote address """
    with _lock:
        return sorted((held.owner, port) for port, held in _clients.items())


class SecondListener:
    def __init__(self, name: str, open_fn, close_fn=None):
        self.name = str(name)
        self._open = open_fn
        self._close = close_fn
        self._lock = threading.RLock()
        self.handle = None
        self.bound = None           # (addr, port) while listening
        self.state = OFF
        self.reason = 'switch_off'
        self.since = time.monotonic()
        self._next_try = 0.0
        with _lock:
            old = _listeners.get(self.name)
            _listeners[self.name] = self
        if old is not None and old is not self:
            old.stop()

    def _set(self, state, reason=''):
        if (state, reason) != (self.state, self.reason):
            self.since = time.monotonic()
        self.state, self.reason = state, reason

    def start(self) -> str:
        with self._lock:
            want, reason = target(self.name)
            if self.handle is not None and want == self.bound:
                return self.state
            if self.handle is not None:
                self._stop_locked()
            if want is None:
                # switched on but popt0 / kernel.ip not there yet: waiting; a config gap or the switch off: off
                self._set(WAITING if reason in WAIT_REASONS and self._switch_on() else OFF, reason)
                return self.state
            try:
                self.handle = self._open(*want)
            except OSError as ex:
                self.handle = None
                self._set(WAITING, 'bind')
                self._next_try = time.monotonic() + RETRY_S
                log_throttled(logger, logging.WARNING, ('ip_servers_bind', self.name),
                              f'IP servers: {self.name} waits for its address ({ex.strerror or ex})')
                return self.state
            except Exception as ex:     # noqa: BLE001  a server fault: no listener, tried again on the next tick
                self.handle = None
                self._set(ERROR, 'open_failed')
                self._next_try = time.monotonic() + RETRY_S
                log_throttled(logger, logging.ERROR, ('ip_servers_open', self.name),
                              f'IP servers: {self.name} did not open: {ex!r}', exc_info=True)
                return self.state
            self.bound = want
            self._set(LISTENING)
            logger.info(f'IP servers: {self.name} listening on the NET/ROM IP, port {want[1]}')
        _follow_owner(self.name)    # data ports made in open_fn (before LISTENING) open now, not a tick later
        return self.state

    def _switch_on(self) -> bool:
        try:
            cfg, _dev = _ip_cfg_and_device()
            return bool((cfg['servers'].get(self.name) or {}).get('on'))
        except Exception:       # noqa: BLE001  not known: off
            return False

    def _stop_locked(self):
        handle, self.handle, self.bound = self.handle, None, None
        if handle is not None and self._close is not None:
            try:
                self._close(handle)
            except Exception as ex:     # noqa: BLE001  closing a gone listener
                log_throttled(logger, logging.WARNING, ('ip_servers_close', self.name),
                              f'IP servers: {self.name} close: {ex!r}')

    def stop(self, forget: bool = False):
        with self._lock:
            self._stop_locked()
            self._set(OFF, 'switch_off')
        if forget:
            with _lock:
                if _listeners.get(self.name) is self:
                    del _listeners[self.name]
        _follow_owner(self.name)            # its data ports close with it

    def tick(self, now: float = None) -> str:
        """ switch off -> closed; switch on and the address there -> listening; a changed target -> again """
        now = time.monotonic() if now is None else now
        with self._lock:
            if self.state in (WAITING, ERROR) and self.reason in ('bind', 'open_failed') and now < self._next_try:
                return self.state
            return self.start()

    def snapshot(self) -> dict:
        with self._lock:
            return dict(name=self.name, state=self.state, reason=self.reason,
                        port=self.bound[1] if self.bound else 0, since=self.since)


class DataListener:
    """ PRIO 145 (ftp_ipoax25.md §2, FILETRANSFER>CORE-4): a data port of the server owner on kernel.ip. It binds
    on the owner's address only while the owner's SecondListener listens, and closes when the owner does (stop,
    switch off, a changed target: at once; else on the next tick). The server decides who may connect there (only
    the sender of its control connection while a passive command waits); the router lets the port through only
    while it listens here. Same interface as SecondListener: start / stop(forget) / tick / snapshot. """

    def __init__(self, owner: str, port: int, open_fn, close_fn=None):
        self.owner = str(owner)
        self.port = int(port) if isinstance(port, int) and not isinstance(port, bool) else 0
        self.name = f'{self.owner}.data.{self.port}'
        self._open = open_fn
        self._close = close_fn
        self._lock = threading.RLock()
        self.handle = None
        self.bound = None
        self.state = OFF
        self.reason = 'owner_off'
        self.since = time.monotonic()
        self._next_try = 0.0
        with _lock:
            old = _data.get((self.owner, self.port))
            _data[(self.owner, self.port)] = self
        if old is not None and old is not self:
            old.stop()

    _set = SecondListener._set

    def owner_bound(self):
        """ (addr, port) of the owner while it listens, else None """
        with _lock:
            owner = _listeners.get(self.owner)
        if owner is None or owner.state != LISTENING or not owner.bound:
            return None
        return owner.bound

    def _refusal(self, owner_bound) -> str:
        if not DATA_PORT_MIN <= self.port < 65536:
            return 'no_port'        # never a system port (22, 25, 80 ...) on kernel.ip (SECURITY>CORE-123 KANN 1)
        if self.port == owner_bound[1]:
            return 'port_taken'
        with _lock:
            others = [li for li in _listeners.values() if li.bound] + \
                     [d for d in _data.values() if d is not self and d.bound]
            mine = sum(1 for (o, _p), d in _data.items() if o == self.owner and d is not self and d.bound)
        if any(li.bound[1] == self.port for li in others):
            return 'port_taken'
        if mine >= DATA_PORTS_MAX:
            return 'too_many'
        return ''

    def start(self) -> str:
        with self._lock:
            owner = self.owner_bound()
            want = (owner[0], self.port) if owner is not None else None
            if self.handle is not None and want == self.bound:
                return self.state
            if self.handle is not None:
                SecondListener._stop_locked(self)
            if want is None:
                self._set(OFF, 'owner_off')
                return self.state
            why = self._refusal(owner)
            if why:
                self._set(ERROR, why)
                log_throttled(logger, logging.WARNING, ('ip_servers_data', self.owner, self.port, why),
                              f'IP servers: {self.owner} data port {self.port} not opened ({why})')
                return self.state
            try:
                self.handle = self._open(*want)
            except OSError as ex:
                self.handle = None
                self._set(WAITING, 'bind')
                self._next_try = time.monotonic() + RETRY_S
                log_throttled(logger, logging.WARNING, ('ip_servers_bind', self.name),
                              f'IP servers: {self.owner} data port {self.port} waits ({ex.strerror or ex})')
                return self.state
            except Exception as ex:     # noqa: BLE001  a server fault: shut, tried again on the next tick
                self.handle = None
                self._set(ERROR, 'open_failed')
                self._next_try = time.monotonic() + RETRY_S
                log_throttled(logger, logging.ERROR, ('ip_servers_open', self.name),
                              f'IP servers: {self.owner} data port {self.port} did not open: {ex!r}', exc_info=True)
                return self.state
            self.bound = want
            self._set(LISTENING)
            return self.state

    def stop(self, forget: bool = False):
        with self._lock:
            SecondListener._stop_locked(self)
            self._set(OFF, 'owner_off')
        if forget:
            with _lock:
                if _data.get((self.owner, self.port)) is self:
                    del _data[(self.owner, self.port)]

    def tick(self, now: float = None) -> str:
        now = time.monotonic() if now is None else now
        with self._lock:
            if self.state in (WAITING, ERROR) and self.reason in ('bind', 'open_failed') and now < self._next_try \
                    and self.owner_bound() is not None:
                return self.state
            return self.start()

    def snapshot(self) -> dict:
        with self._lock:
            return dict(name=self.name, owner=self.owner, state=self.state, reason=self.reason,
                        port=self.bound[1] if self.bound else 0, since=self.since)


def _follow_owner(owner: str):
    """ the data ports of owner follow it now (closed when it no longer listens); never raises """
    with _lock:
        items = [d for (o, _p), d in _data.items() if o == owner]
    for item in items:
        try:
            if item.owner_bound() is None or item.bound is None or item.bound[0] != item.owner_bound()[0]:
                item.start()
        except Exception as ex:     # noqa: BLE001  one data port must not stop the owner
            log_throttled(logger, logging.ERROR, ('ip_servers_data_follow', item.name),
                          f'IP servers: {item.name}: {ex!r}')


def tick_all(now: float = None):
    """ the core tasker (every 10 s): the owners first, then their data ports; never raises """
    with _lock:
        items = list(_listeners.values()) + list(_data.values())
    for item in items:
        try:
            item.tick(now)
        except Exception as ex:     # noqa: BLE001  one listener must not stop the others
            log_throttled(logger, logging.ERROR, ('ip_servers_tick', item.name), f'IP servers: {item.name}: {ex!r}')


def state() -> dict:
    """ popt0 and the listeners (local only: kernel.ip and the nets are addresses) """
    try:
        cfg, dev = _ip_cfg_and_device()
    except Exception as ex:     # noqa: BLE001  not readable: said so
        return dict(error=repr(ex), listeners=[])
    with _lock:
        items = sorted(_listeners.values(), key=lambda li: li.name)
        data = sorted(_data.values(), key=lambda d: d.name)
    return dict(kernel_enabled=cfg['kernel']['enabled'], dev=cfg['kernel']['dev'], kernel_ip=cfg['kernel']['ip'],
                kernel_bits=cfg['kernel']['bits'], exists=bool(dev.get('exists')),
                operstate=str(dev.get('operstate') or ''), host_only=host_only(cfg),
                allowed_nets=[str(n) for n in _nets(cfg)],
                servers={k: dict(v) for k, v in cfg['servers'].items()},
                listeners=[li.snapshot() for li in items], data=[d.snapshot() for d in data])


def unsent_bytes(sock) -> int:
    """ bytes the host's TCP has not sent yet (Linux SIOCOUTQ), -1 when not known: lets a server start its idle
    clock only when the answer is out (1200 Bd: a 30 KB answer takes minutes; BBS>CORE-19) """
    try:
        import fcntl
        import struct
        import termios
        return struct.unpack('i', fcntl.ioctl(sock.fileno(), termios.TIOCOUTQ, b'\0' * 4))[0]
    except (ImportError, OSError, AttributeError, ValueError):
        return -1


def _reset_for_tests():
    with _lock:
        items = list(_listeners.values()) + list(_data.values())
        _listeners.clear()
        _data.clear()
        _clients.clear()
        _conns.clear()
        _client_next[0] = 0
    for item in items:
        item.stop()
