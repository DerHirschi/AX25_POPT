"""
The FTP server over IP over AX.25 / NET/ROM (PRIO 145, ftp_ipoax25.md §2, §7): a second listener of PRIO 105.

- control: ip_servers.SecondListener('ftp'), bound by the core tasker on ip.kernel.ip only; switch and port in
  routing['ip']['servers']['ftp'] (DEV-Core). Off by default.
- data: passive only, on fixed ports (ft_cfg ftp_pasv_ports, empty: control port + 1 and + 2), each an
  ip_servers.DataListener of the owner 'ftp' (DEV-Core) so the router rule lets it through. A data port takes
  exactly one connection for the session that asked for it (EPSV / PASV, DATA_WAIT_S), only from that session's
  address (RFC 2577 port stealing). A sender address is unproven on radio (PLAN-PROTOKOLL M2): a connection from
  another address, or a second one, stops the transfer (425), goes into the audit and to the sysop; connections
  left in the queue are dropped before a port is handed out. Without DataListener there are no data ports
  (EPSV: 425) - fail closed.
- before any protocol byte: ip_servers.peer_allowed, the ban list and a ConnGate (2 sessions, 1 per sender, 6 per
  sender and minute); every security report through ip_servers.report (via='netrom_ip').
- one thread per session (at most RADIO_MAX_CONN); the idle clock stands still while the host's TCP still has
  bytes to send (ip_servers.unsent_bytes); a small send buffer so ABOR and the budget react quickly on 1200 Bd.

    start_service(handler)      the core tasker, once per tick: makes the server once (cheap, never raises)
    get_server() -> FtpServer or None
    server.state() -> dict      local only (holds no address, but the calls of the sessions)

Tk-free, standard library only.
"""
import logging
import os
import select
import socket
import subprocess
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from ax25.ax25_ft import share_upload
from ax25.ax25_ft.ftp import ftp_auth
from ax25.ax25_ft.ftp.ftp_limits import Budget
from ax25.ax25_ft.ftp.ftp_session import FtpSession
from ax25.ax25_ft.ftp.ftp_view import FtpView

SERVICE = 'ftp'
NAME = 'ftp'
DATA_WAIT_S = 60.0              # a data connection must come this soon after EPSV / PASV
STALL_S = 180.0                 # a data connection without progress for this long is closed
IDLE_MIN_S, IDLE_MAX_S = 120, 3600
LINE_MAX = 512
CHUNK = 4096
SNDBUF = 8192
RCVBUF = 8192
WINDOW_CLAMP = 4 * 196          # about 4 MSS of popt0 (MTU 236): no full AX.25 queue (PLAN-PROTOKOLL S6)
LISTEN_BACKLOG = 4
DATA_PORTS_MAX = 4

_lock = threading.Lock()
_server = None


def _ip_servers():
    from core.routing.ip import ip_servers
    return ip_servers


def _load_cfg() -> dict:
    from ax25.ax25_ft.ft_rx_guard import load_ft_cfg
    return load_ft_cfg()


def data_ports(cfg: dict, control_port: int) -> list:
    """ the data ports: ft_cfg ftp_pasv_ports, empty: control port + 1, + 2 (1-65535, at most 4, not the control
        port) """
    want = list(cfg.get('ftp_pasv_ports') or []) or [control_port + 1, control_port + 2]
    out = []
    for p in want:
        try:
            p = int(p)
        except (TypeError, ValueError):
            continue
        if 0 < p < 65536 and p != control_port and p not in out:
            out.append(p)
    return out[:DATA_PORTS_MAX]


class _DataPort:
    __slots__ = ('port', 'sock', 'owner', 'until', 'listener')

    def __init__(self, port):
        self.port, self.sock, self.owner, self.until, self.listener = port, None, None, 0.0, None


class FtpServer:
    def __init__(self, handler=None, *, auth=None, listener_cls=None, data_listener_cls=None, cfg_fn=None,
                 share_root=None, private_root=None, upload_root=None, security=None):
        self._handler = handler
        self._cfg_fn = cfg_fn or _load_cfg
        self.auth = auth or ftp_auth.CodeAuth(refused=self._who_refused)
        self.budget = Budget()
        self._listener_cls = listener_cls
        self._data_listener_cls = data_listener_cls
        self._roots = dict(share_root=share_root, private_root=private_root, upload_root=upload_root)
        self._security = security
        self._lock = threading.RLock()
        self._listener = None
        self._listen_sock = None
        self._accept_thread = None
        self._stop = threading.Event()
        self._gate = None
        self._data = {}             # port -> _DataPort
        self._sessions = {}         # FtpSession -> socket
        self.kernel_ip = ''

    # ------------------------------------------------------------- the ctx of the sessions
    def cfg(self) -> dict:
        return self._cfg_fn()

    def view(self, call: str) -> FtpView:
        return FtpView(call, self.cfg(), **self._roots)

    def _sec(self):
        if self._security is not None:
            return self._security
        from core.security import get_security
        return get_security()

    def audit(self, action: str, call: str, ip: str = '', **detail):
        """ one audit line; never a password, a code or a secret (never raises) """
        try:
            self._sec().audit(SERVICE, action, call=str(call or ''), ip=str(ip or ''), **detail)
        except Exception as ex:     # noqa: BLE001  the audit is extra; the server goes on
            log_throttled(logger, logging.WARNING, ('ftp_audit',), f'FTP: audit failed: {ex!r}')

    def login_failed(self, ip: str, user: str, reason: str):
        _ip_servers().report(SERVICE, ip, 'login_fail', call=str(user or '')[:12], reason=str(reason)[:16])
        if reason == ftp_auth.R_REUSE:
            try:
                self._sec().notice(SERVICE, 'code_reuse', text='FTP: a one-time code was used a second time',
                                   severity='warn', ref=f'call:{share_upload.call_dir_name(user)}')
            except Exception as ex:     # noqa: BLE001  the notice is extra
                log_throttled(logger, logging.WARNING, ('ftp_notice',), f'FTP: notice failed: {ex!r}')

    def open_upload(self, session, name: str):
        cfg = self.cfg()
        root = self._roots['upload_root']
        grant, reason = share_upload.grant_upload(session, session.call, cfg, name, 'ftp', root=root)
        if grant is None:
            return None, reason
        rx = share_upload.UploadRxFile(cfg, name, None, grant, root=root)
        reason = rx.open()
        if reason:
            rx.close()
            share_upload.cancel_grant(session)
            return None, reason
        return rx, ''

    def discard_upload(self, call: str, name: str):
        return share_upload.discard(call, name, self._roots['upload_root'])

    def _who_refused(self, base: str) -> bool:
        """ the radio rule of PRIO 105 (no sysop / admin / own call), the remote lock and the CLI right FS """
        ips = _ip_servers()
        if ips.radio_login_refused(base, cli_sysop=ips.cli_sysop_check(self._handler)):
            return True
        from UserDB.rights_manager import PRPRightsManager, remote_control_locked
        if remote_control_locked():
            return True
        return not PRPRightsManager(self._handler).is_cli_right(base, 'FS', False)

    # ------------------------------------------------------------- data ports
    def passive(self, session):
        """ (port, '') of a data port now kept for this session, or (0, reason) """
        now = time.monotonic()
        with self._lock:
            for dp in self._data.values():
                if dp.owner is session or (dp.owner is not None and now > dp.until):
                    dp.owner = None
            for dp in self._data.values():
                if dp.sock is not None and dp.owner is None:
                    dp.owner, dp.until = session, now + DATA_WAIT_S
                    sock = dp.sock
                    break
            else:
                return 0, 'none' if not any(dp.sock is not None for dp in self._data.values()) else 'busy'
        self._drain(sock, session)
        return dp.port, ''

    def _drain(self, sock, session):
        """ connections still queued on a data port belong to nobody: closed (and reported) before it is
            handed out """
        while True:
            try:
                ready, _w, _x = select.select([sock], [], [], 0)
                if not ready:
                    return
                conn, addr = sock.accept()
            except (OSError, ValueError):
                return
            _close(conn)
            self._foreign(session, str(addr[0]), 'queued')

    def _foreign(self, session, ip: str, why: str):
        self.audit('data_foreign', getattr(session, 'who', ''), ip=ip, why=why)
        try:
            self._sec().notice(SERVICE, 'data_foreign', severity='warn',
                               text='FTP: a foreign data connection was refused (radio: the sender is unproven)')
        except Exception as ex:     # noqa: BLE001  the notice is extra
            log_throttled(logger, logging.WARNING, ('ftp_notice',), f'FTP: notice failed: {ex!r}')

    def _release(self, session):
        with self._lock:
            for dp in self._data.values():
                if dp.owner is session:
                    dp.owner = None

    def take_data(self, session, wait: float = DATA_WAIT_S):
        """ the data connection of the session: only from its address, within the wait; None """
        with self._lock:
            dp = next((d for d in self._data.values() if d.owner is session), None)
        if dp is None or dp.sock is None:
            return None
        deadline = time.monotonic() + wait
        try:
            while not self._stop.is_set():
                left = deadline - time.monotonic()
                if left <= 0:
                    return None
                ready, _w, _x = select.select([dp.sock], [], [], min(left, 1.0))
                if not ready:
                    continue
                conn, addr = dp.sock.accept()
                if str(addr[0]) != session.peer_ip:
                    _close(conn)
                    self._foreign(session, str(addr[0]), 'address')
                    session.data_refused = True     # M2: the transfer stops, it does not wait on
                    return None
                conn.settimeout(STALL_S)
                _small_buffer(conn)
                return conn
            return None
        except (OSError, ValueError):
            return None
        finally:
            self._release(session)

    def _data_open(self, addr, port):
        sock = _listen_socket(addr, port)
        with self._lock:
            dp = self._data.get(int(port))
            if dp is not None:
                dp.sock = sock
        return sock

    def _data_close(self, sock):
        with self._lock:
            for dp in self._data.values():
                if dp.sock is sock:
                    dp.sock, dp.owner = None, None
        _close(sock)

    def _start_data(self, control_port: int):
        cls = self._data_listener_cls or getattr(_ip_servers(), 'DataListener', None)
        if cls is None:
            logger.warning('FTP: no data listener in ip_servers (DEV-Core): no passive data ports')
            return
        for port in data_ports(self.cfg(), control_port):
            dp = _DataPort(port)
            with self._lock:
                self._data[port] = dp
            try:
                dp.listener = cls(NAME, port, self._data_open, self._data_close)
                dp.listener.start()
            except Exception as ex:     # noqa: BLE001  this port stays shut; the others work
                log_throttled(logger, logging.ERROR, ('ftp_data_port', port),
                              f'FTP: data port {port} not started: {ex!r}', exc_info=True)

    def _stop_data(self):
        with self._lock:
            ports, self._data = list(self._data.values()), {}
        for dp in ports:
            if dp.listener is not None:
                try:
                    dp.listener.stop(forget=True)
                except Exception as ex:     # noqa: BLE001  closing a gone listener
                    logger.debug(f'FTP: data port {dp.port} stop: {ex!r}')
            if dp.sock is not None:
                _close(dp.sock)

    # ------------------------------------------------------------- control listener
    def start(self):
        with self._lock:
            if self._listener is not None:
                return
            cls = self._listener_cls or _ip_servers().SecondListener
            self._listener = cls(NAME, self._open_listener, self._close_listener)
        self._listener.start()

    def stop(self):
        with self._lock:
            listener, self._listener = self._listener, None
        if listener is not None:
            listener.stop(forget=True)
        self._close_listener(None)

    def _open_listener(self, addr, port):
        """ the core tasker: bind on kernel.ip (OSError: the helper waits and tries again) """
        sock = _listen_socket(addr, port)
        self._stop.clear()
        self.kernel_ip = str(addr)
        self._gate = _ip_servers().ConnGate()
        self._listen_sock = sock
        self._accept_thread = threading.Thread(target=self._accept_loop, args=(sock,), name='FTP-accept',
                                               daemon=True)
        self._accept_thread.start()
        self._start_data(int(port))
        logger.warning(f'FTP: listening on the NET/ROM IP, port {port}: no encryption over radio, '
                       'password field takes only one-time codes, no sysop login')
        return sock

    def _close_listener(self, sock):
        self._stop.set()
        self._stop_data()
        with self._lock:
            sessions = list(self._sessions.values())
            listen, self._listen_sock = self._listen_sock, None
        for s in sessions:
            _close(s)
        for s in (sock, listen):
            if s is not None:
                _close(s)

    def _accept_loop(self, sock):
        while not self._stop.is_set():
            try:
                ready, _w, _x = select.select([sock], [], [], 1.0)
                if not ready:
                    continue
                conn, addr = sock.accept()
            except (OSError, ValueError):
                if self._stop.is_set():
                    return
                time.sleep(1.0)
                continue
            self._admit(conn, str(addr[0]))

    def _admit(self, conn, ip: str):
        ips = _ip_servers()
        if not ips.peer_allowed(ip):
            ips.refuse(SERVICE, ip, NAME)
            _close(conn)
            return
        try:
            banned = self._sec().is_banned(ip)
        except Exception as ex:     # noqa: BLE001  not known: refused (fail closed)
            log_throttled(logger, logging.WARNING, ('ftp_ban',), f'FTP: ban list not readable: {ex!r}')
            banned = True
        if banned:
            _close(conn)
            return
        if self._gate is None or not self._gate.enter(ip):
            _send(conn, '421 Too many connections over radio, try again later.')
            _close(conn)
            return
        session = FtpSession(_Ctx(self, ip), ip)
        with self._lock:
            self._sessions[session] = conn
        threading.Thread(target=self._run, args=(session, conn), name=f'FTP-{ip}', daemon=True).start()

    # ------------------------------------------------------------- one session
    def _run(self, session, conn):
        try:
            self._serve(session, conn)
        except Exception as ex:     # noqa: BLE001  one session never takes the server down
            logger.error(f'FTP: session {session.peer_ip} failed: {ex!r}', exc_info=True)
            _send(conn, '421 Server error, closing.')
        finally:
            self._release(session)
            with self._lock:
                self._sessions.pop(session, None)
            if self._gate is not None:
                self._gate.leave(session.peer_ip)
            share_upload.cancel_grant(session)
            _close(conn)

    def _idle_s(self) -> int:
        try:
            return max(IDLE_MIN_S, min(IDLE_MAX_S, int(self.cfg().get('ftp_idle_s', 300) or 300)))
        except (TypeError, ValueError):
            return 300

    def _serve(self, session, conn):
        conn.settimeout(1.0)
        _small_buffer(conn)
        _send(conn, session.greeting())
        buf = b''
        last = time.monotonic()
        while not self._stop.is_set():
            try:
                chunk = conn.recv(1024)
            except socket.timeout:
                now = time.monotonic()
                if _ip_servers().unsent_bytes(conn) > 0:
                    last = now          # the answer is not out yet (radio)
                elif now - last > self._idle_s():
                    _send(conn, '421 Idle timeout.')
                    return
                continue
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            while b'\n' in buf:
                raw, buf = buf.split(b'\n', 1)
                if not self._line(session, conn, raw):
                    return
            last = time.monotonic()     # also after a transfer of many minutes (PLAN-PROTOKOLL S5)
            if len(buf) > LINE_MAX:
                _send(conn, '500 Line too long.')
                buf = b''

    def _line(self, session, conn, raw: bytes) -> bool:
        if len(raw) > LINE_MAX:
            return _send(conn, '500 Line too long.')
        try:
            line = raw.decode('utf-8').rstrip('\r')
        except UnicodeDecodeError:
            return _send(conn, '501 Not UTF-8.')
        replies = session.handle(line)
        if session.delay:
            time.sleep(session.delay)
        for reply in replies:
            if not _send(conn, reply):
                return False
        if session.transfer is not None:
            for reply in self._transfer(session, conn):
                if not _send(conn, reply):
                    return False
        return not session.closing

    def _transfer(self, session, conn) -> list:
        tr = session.transfer
        session.data_refused = False
        data = self.take_data(session)
        if data is None:
            if tr.kind == 'stor':
                _drop_upload(tr.rx)
            return session.finish(False, 0, 'foreign' if session.data_refused else 'no_data')
        try:
            if tr.kind == 'list':
                data.sendall(tr.data)
                return session.finish(True, len(tr.data))
            if tr.kind == 'retr':
                return self._retr(session, conn, data, tr)
            return self._stor(session, conn, data, tr)
        except OSError:
            if tr.kind == 'stor':
                _drop_upload(tr.rx)
            return session.finish(False, 0, 'broken')
        finally:
            _close(data)

    def _retr(self, session, conn, data, tr) -> list:
        sent = 0
        want = tr.size - tr.offset
        with tr.located.area.open_entry(tr.located.rel, tr.located.entry) as fh:
            fh.seek(tr.offset)
            left = min(want, tr.limit) if tr.limit else want
            while left > 0:
                if _aborted(conn):
                    return session.finish(False, sent, 'abort')
                block = fh.read(min(CHUNK, left))
                if not block:
                    break
                try:
                    data.sendall(block)
                except OSError:
                    return session.finish(False, sent, 'broken')
                sent += len(block)
                left -= len(block)
        if sent == want:
            return session.finish(True, sent)
        if tr.limit and sent == tr.limit:
            return session.finish(False, sent, 'budget')     # S4: the rest later with REST
        return session.finish(False, sent, 'broken')

    def _stor(self, session, conn, data, tr) -> list:
        rx, got = tr.rx, 0
        while True:
            if _aborted(conn):
                _drop_upload(rx)
                return session.finish(False, got, 'abort')
            block = data.recv(CHUNK)
            if not block:
                break
            if tr.limit and got + len(block) > tr.limit:
                _drop_upload(rx)
                return session.finish(False, got, 'budget_up')
            if not rx.write(block):
                _drop_upload(rx)
                return session.finish(False, got, _reason_kind(rx))
            got += len(block)
        if not rx.finalize():
            _drop_upload(rx)
            return session.finish(False, got, 'store')
        share_upload.cancel_grant(session)
        return session.finish(True, got)

    # ------------------------------------------------------------- status
    def state(self) -> dict:
        """ local only: the listener and the sessions (call or anonymous, bytes this hour) """
        with self._lock:
            sessions = [dict(who=s.who or '-', bytes_hour=self.budget.used(s.call or ''))
                        for s in self._sessions]
            ports = sorted(p for p, dp in self._data.items() if dp.sock is not None)
            listener = self._listener.snapshot() if self._listener is not None else dict(state='off')
        return dict(listener=listener, data_ports=ports, sessions=sessions,
                    utc=time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime()), clock_synced=clock_synced())


_CLOCK = {'t': -1e9, 'v': None}
CLOCK_CHECK_S = 300.0


def clock_synced():
    """ PLAN-PROTOKOLL M4: True / False when the system says whether its clock is synchronised, None when it
        cannot tell. Read only (/run/systemd/timesync, else timedatectl), checked at most every CLOCK_CHECK_S. """
    now = time.monotonic()
    if now - _CLOCK['t'] < CLOCK_CHECK_S:
        return _CLOCK['v']
    value = None
    if os.path.exists('/run/systemd/timesync/synchronized'):
        value = True
    else:
        try:
            out = subprocess.run(['timedatectl', 'show', '-p', 'NTPSynchronized', '--value'],
                                 capture_output=True, text=True, timeout=2, check=False).stdout.strip()
            value = {'yes': True, 'no': False}.get(out)
        except (OSError, subprocess.SubprocessError) as ex:
            logger.debug(f'FTP: clock state not readable: {ex}')    # None: unknown, no warning either way
    _CLOCK['t'], _CLOCK['v'] = now, value
    return value


class _Ctx:
    """ the server as one session sees it (its address goes into the audit) """

    def __init__(self, server: FtpServer, ip: str):
        self._s, self._ip = server, ip
        self.auth, self.budget = server.auth, server.budget

    @property
    def kernel_ip(self):
        return self._s.kernel_ip

    def cfg(self):
        return self._s.cfg()

    def view(self, call):
        return self._s.view(call)

    def passive(self, session):
        return self._s.passive(session)

    def audit(self, action, call, **detail):
        self._s.audit(action, call, ip=self._ip, **detail)

    def login_failed(self, user, reason):
        self._s.login_failed(self._ip, user, reason)

    def open_upload(self, session, name):
        return self._s.open_upload(session, name)

    def discard_upload(self, call, name):
        return self._s.discard_upload(call, name)


# ----------------------------------------------------------------- socket helpers
def _listen_socket(addr, port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((str(addr), int(port)))
        sock.listen(LISTEN_BACKLOG)
    except OSError:
        sock.close()
        raise
    return sock


def _small_buffer(sock):
    """ small buffers and (Linux) a clamped window: the AX.25 queue below stays short """
    opts = [(socket.SOL_SOCKET, socket.SO_SNDBUF, SNDBUF), (socket.SOL_SOCKET, socket.SO_RCVBUF, RCVBUF)]
    clamp = getattr(socket, 'TCP_WINDOW_CLAMP', None)
    if clamp is not None:
        opts.append((socket.IPPROTO_TCP, clamp, WINDOW_CLAMP))
    for level, opt, value in opts:
        try:
            sock.setsockopt(level, opt, value)
        except OSError as ex:
            logger.debug(f'FTP: socket option {opt} not set: {ex}')     # works with the defaults too


def _send(sock, line: str) -> bool:
    try:
        sock.sendall((line + '\r\n').encode('utf-8'))
        return True
    except OSError:
        return False


def _close(sock):
    try:
        sock.close()
    except OSError as ex:
        logger.debug(f'FTP: close: {ex}')       # gone already


def _aborted(conn) -> bool:
    """ an ABOR (or anything) on the control connection during a transfer stops it (RFC 959 4.1.3) """
    try:
        ready, _w, _x = select.select([conn], [], [], 0)
        if not ready:
            return False
        peek = conn.recv(LINE_MAX, socket.MSG_PEEK)
    except (OSError, ValueError):
        return True
    if not peek:
        return True
    if b'\n' in peek:
        line = conn.recv(peek.index(b'\n') + 1).strip(b'\r\n\xff\xf4\xf2').upper()
        return line == b'ABOR' or line.startswith(b'QUIT')
    return False


def _reason_kind(rx) -> str:
    from ax25.ax25_ft.ft_rx_guard import REASON_SIZE, REASON_SPACE
    return {REASON_SIZE: 'size', REASON_SPACE: 'space'}.get(rx.error, 'store')


def _drop_upload(rx):
    """ an upload that did not end well: no partial file is left in the quarantine (no resume for STOR) """
    if rx is None:
        return
    rx.close()
    if rx.part_path and not rx.done:
        try:
            os.unlink(rx.part_path)
        except OSError as ex:
            logger.debug(f'FTP: partial upload not removed: {ex}')     # the part cleanup takes it later


# ----------------------------------------------------------------- service
def start_service(handler=None):
    """ the core tasker, once per tick: the server exists once (its switch is the helper's); never raises """
    global _server
    try:
        with _lock:
            if _server is not None:
                return
            _server = FtpServer(handler)
        _server.start()
    except Exception as ex:     # noqa: BLE001  the core runs on without FTP
        log_throttled(logger, logging.ERROR, ('ftp_start',), f'FTP: not started: {ex!r}', exc_info=True)


def get_server():
    return _server


def _reset_for_tests():
    global _server
    with _lock:
        server, _server = _server, None
    if server is not None:
        server.stop()
