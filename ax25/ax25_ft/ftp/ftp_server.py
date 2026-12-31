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
from fnc.socket_fnc import set_listen_reuse
from ax25.ax25_ft import share_upload
from ax25.ax25_ft.ftp import ftp_auth, ftp_lan
from ax25.ax25_ft.ftp.ftp_limits import Budget
from ax25.ax25_ft.ftp.ftp_session import FtpSession
from ax25.ax25_ft.ftp.ftp_view import FtpView

SERVICE = 'ftp'
NAME = 'ftp'
WAY_RADIO, WAY_LAN = 'radio', 'lan'
WAYS = (WAY_RADIO, WAY_LAN)
LAN_PORT_ID = -2                # the security engine's port id of the LAN way (the radio way: -1)
DATA_WAIT_S = 60.0              # a data connection must come this soon after EPSV / PASV
STALL_S = 180.0                 # a data connection without progress for this long is closed
IDLE_MIN_S, IDLE_MAX_S = 120, 3600
LINE_MAX = 512
CHUNK = 4096
ACK_POLL_S = 0.05               # GCV-116: how often the end of a transfer looks for the client's last ACK
SNDBUF = 8192
RCVBUF = 8192
WINDOW_CLAMP = 4 * 196          # about 4 MSS of popt0 (MTU 236): no full AX.25 queue (PLAN-PROTOKOLL S6)
LISTEN_BACKLOG = 4
DATA_PORTS_MAX = 4

_lock = threading.Lock()
_server = None
_lan_server = None


def _ip_servers():
    from core.routing.ip import ip_servers
    return ip_servers


def _load_cfg() -> dict:
    from ax25.ax25_ft.ft_rx_guard import load_ft_cfg
    return load_ft_cfg()


def data_ports(cfg: dict, control_port: int) -> list:
    """ the data ports: ft_cfg ftp_pasv_ports, empty: control port + 1, + 2 (1024-65535, at most 4, not the
        control port) """
    want = list(cfg.get('ftp_pasv_ports') or []) or [control_port + 1, control_port + 2]
    out = []
    for p in want:
        try:
            p = int(p)
        except (TypeError, ValueError):
            continue
        if 1024 <= p < 65536 and p != control_port and p not in out:     # never a well-known service port
            out.append(p)
    return out[:DATA_PORTS_MAX]


class _DataPort:
    __slots__ = ('port', 'sock', 'owner', 'until', 'listener', 'busy')

    def __init__(self, port):
        self.port, self.sock, self.owner, self.until, self.listener, self.busy = port, None, None, 0.0, None, False


class FtpServer:
    def __init__(self, handler=None, *, auth=None, listener_cls=None, data_listener_cls=None, cfg_fn=None,
                 share_root=None, private_root=None, upload_root=None, security=None, way=WAY_RADIO, budget=None):
        """ way: WAY_RADIO (the NET/ROM IP and IP over AX.25, both on kernel.ip) or WAY_LAN (ftp_lan.py). The two
            servers of start_service share auth and budget: the brake, the used codes and the hourly budget hold
            for both ways together. """
        self._handler = handler
        self.way = way if way in WAYS else WAY_RADIO
        self._cfg_fn = cfg_fn or _load_cfg
        self.auth = auth or ftp_auth.CodeAuth(refused=self._who_refused)
        self.budget = budget or Budget()
        self._listener_cls = listener_cls
        self._data_listener_cls = data_listener_cls
        self._roots = dict(share_root=share_root, private_root=private_root, upload_root=upload_root)
        self._security = security
        self._plain_seen = False    # F1: a start with the option on gives its audit line too
        self._lock = threading.RLock()
        self._listener = None
        self._listen_sock = None
        self._accept_thread = None
        self._stop = threading.Event()
        self._gate = None
        self._data = {}             # port -> _DataPort (the free list; a port listens only while it is lent)
        self._data_cls = None
        self._sessions = {}         # FtpSession -> socket
        self.kernel_ip = ''

    # ------------------------------------------------------------- the ctx of the sessions
    def cfg(self) -> dict:
        cfg = self._cfg_fn()
        plain = bool(cfg.get('ftp_plain_enabled'))
        if plain != self._plain_seen and self.way == WAY_RADIO:     # one line, not one per way
            self._plain_seen = plain
            self._plain_changed(plain)
        return cfg

    def _plain_changed(self, on: bool):
        """ F1: the plain password option on or off - an audit line, and a notice when it goes on """
        self.audit('plain_on' if on else 'plain_off', '')
        if on:
            try:
                self._sec().notice(SERVICE, 'plain_on', severity='warn',
                                   text='FTP: telnet passwords are taken in plain text over radio')
            except Exception as ex:     # noqa: BLE001  the notice is extra
                log_throttled(logger, logging.WARNING, ('ftp_notice',), f'FTP: notice failed: {ex!r}')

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

    def _report(self, ip: str, kind: str, **detail):
        """ radio: through ip_servers (via='netrom_ip', SECURITY-454 MUSS 2); LAN: straight, via='lan' """
        if self.way == WAY_RADIO:
            _ip_servers().report(SERVICE, ip, kind, **detail)
            return
        try:
            self._sec().report(SERVICE, ip, kind, via=WAY_LAN, **detail)
        except Exception as ex:     # noqa: BLE001  the report is extra
            log_throttled(logger, logging.WARNING, ('ftp_report',), f'FTP: report failed: {ex!r}')

    def login_failed(self, ip: str, user: str, reason: str):
        self._report(ip, 'login_fail', call=str(user or '')[:12], reason=str(reason)[:16])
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
        """ (port, '') of a data port opened now for this session, or (0, reason). SECURITY>FILETRANSFER-32 SOLL 1:
            a data port listens only while an EPSV / PASV waits or its transfer runs (at most DATA_WAIT_S without
            a connection), never as a standing pool - the router lets every listening data port through """
        now = time.monotonic()
        with self._lock:
            done = [dp for dp in self._data.values()
                    if dp.owner is session or (dp.owner is not None and now > dp.until and not dp.busy)
                    or (dp.owner is None and dp.listener is not None)]     # closed from outside (owner off)
        for dp in done:
            self._shut_port(dp)
        with self._lock:
            if not self._data or self._data_cls is None:
                return 0, 'none'
            dp = next((d for d in self._data.values() if d.owner is None and d.listener is None), None)
            if dp is None:
                return 0, 'busy'
            dp.owner, dp.until = session, now + DATA_WAIT_S
        if not self._open_port(dp):
            self._shut_port(dp)
            return 0, 'none'
        self._drain(dp.sock, session)
        return dp.port, ''

    def _open_port(self, dp) -> bool:
        """ the listener of one data port; never called under self._lock (it calls _data_open under its own) """
        try:
            listener = self._data_cls(NAME, dp.port, self._data_open, self._data_close)
            with self._lock:
                dp.listener = listener
            listener.start()
        except Exception as ex:     # noqa: BLE001  this port stays shut; the session gets 425
            log_throttled(logger, logging.ERROR, ('ftp_data_port', dp.port),
                          f'FTP: data port {dp.port} not opened: {ex!r}', exc_info=True)
            return False
        return dp.sock is not None

    def _shut_port(self, dp):
        """ closes and forgets the listener of one data port (tick_all never opens it again); not under the lock """
        with self._lock:
            listener, dp.listener, dp.owner = dp.listener, None, None
        if listener is not None:
            try:
                listener.stop(forget=True)
            except Exception as ex:     # noqa: BLE001  closing a gone listener
                logger.debug(f'FTP: data port {dp.port} stop: {ex!r}')
        with self._lock:
            sock, dp.sock = dp.sock, None
        if sock is not None:
            _close_listening(sock)

    def expire_data(self, now: float = None):
        """ the core tasker: data ports nobody connected to within DATA_WAIT_S close """
        now = time.monotonic() if now is None else now
        with self._lock:
            old = [dp for dp in self._data.values() if dp.listener is not None
                   and (dp.owner is None or (now > dp.until and not dp.busy))]
        for dp in old:
            self._shut_port(dp)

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
        """ the session's data port closes: the transfer is over, or the session """
        with self._lock:
            mine = [dp for dp in self._data.values() if dp.owner is session]
        for dp in mine:
            self._shut_port(dp)

    def take_data(self, session, wait: float = DATA_WAIT_S):
        """ the data connection of the session: only from its address, within the wait; None """
        with self._lock:
            dp = next((d for d in self._data.values() if d.owner is session), None)
        if dp is None or dp.sock is None:
            return None
        dp.busy = True          # expire_data leaves it to this wait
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
                # GCV-116: rule 4 passes the segments of this connection after its listener is shut below
                session.data_conn = _ip_servers().data_conn_open(SERVICE, conn.getsockname()[1], addr[0], addr[1])
                return conn
            return None
        except (OSError, ValueError):
            return None
        finally:
            dp.busy = False
            self._release(session)      # one connection per EPSV: the port closes at once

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
        _close_listening(sock)

    def _start_data(self, control_port: int):
        cls = self._data_listener_cls or (getattr(_ip_servers(), 'DataListener', None) if self.way == WAY_RADIO
                                          else ftp_lan.lan_data_cls(self.cfg))
        if cls is None:
            logger.warning('FTP: no data listener in ip_servers (DEV-Core): no passive data ports')
            return
        ports = (data_ports(self.cfg(), control_port) if self.way == WAY_RADIO
                 else [control_port + 1 + n for n in range(ftp_lan.LAN_DATA_PORTS)])
        with self._lock:
            self._data_cls = cls
            for port in ports:          # only the free list: a port opens on EPSV / PASV (passive)
                self._data[port] = _DataPort(port)

    def _stop_data(self):
        with self._lock:
            ports, self._data = list(self._data.values()), {}
        for dp in ports:
            self._shut_port(dp)

    # ------------------------------------------------------------- control listener
    def start(self):
        clock_check()
        with self._lock:
            if self._listener is not None:
                return
            cls = self._listener_cls or (_ip_servers().SecondListener if self.way == WAY_RADIO
                                         else ftp_lan.lan_listener_cls(self.cfg))
            self._listener = cls(NAME if self.way == WAY_RADIO else f'{NAME}.lan', self._open_listener,
                                 self._close_listener)
        self._listener.start()

    def tick(self):
        """ the core tasker: unused data ports close; the LAN listener follows its switch (the radio one is the
            helper's) """
        self.expire_data()
        listener = self._listener
        if self.way == WAY_LAN and listener is not None and hasattr(listener, 'tick'):
            listener.tick()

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
        self._register(addr, port)
        if self.way == WAY_RADIO:
            logger.warning(f'FTP: listening on the NET/ROM IP, port {port}: no encryption over radio, '
                           'password field takes only one-time codes, no sysop login')
        else:
            logger.warning(f'FTP: listening on the home network {addr}:{port}, private sources only, '
                           'no encryption')
        return sock

    def _port_id(self) -> int:
        return -1 if self.way == WAY_RADIO else LAN_PORT_ID

    def _register(self, addr, port):
        """ the security system lists the listener (Security Center, schema) as it lists the other services """
        try:
            self._sec().register_service(SERVICE, 'tcp', self._port_id(), (str(addr), int(port)))
        except Exception as ex:     # noqa: BLE001  the listing is extra
            log_throttled(logger, logging.WARNING, ('ftp_register',), f'FTP: not registered: {ex!r}')

    def _close_listener(self, sock):
        try:
            self._sec().unregister_service(SERVICE, self._port_id())
        except Exception as ex:     # noqa: BLE001  the listing is extra
            logger.debug(f'FTP: unregister: {ex!r}')
        self._stop.set()
        self._stop_data()
        with self._lock:
            sessions = list(self._sessions.values())
            listen, self._listen_sock = self._listen_sock, None
        for s in sessions:
            _close(s)
        for s in (sock, listen):
            if s is not None:
                _close_listening(s)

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
        if self.way == WAY_RADIO:
            ips = _ip_servers()
            if not ips.peer_allowed(ip):
                ips.refuse(SERVICE, ip, NAME)
                _close(conn)
                return
        elif not ftp_lan.peer_ok(ip):
            self._report(ip, 'not_whitelisted', detail=WAY_LAN, server=f'{NAME}.lan')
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
        try:
            local_ip = str(conn.getsockname()[0])
        except OSError:
            local_ip = ''
        session = FtpSession(_Ctx(self, ip, local_ip), ip)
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
                if not self._all_acked(data):
                    return session.finish(False, 0, 'broken')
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
            held, session.data_conn = getattr(session, 'data_conn', None), None
            if held is not None:
                held.release()

    def _all_acked(self, data) -> bool:
        """ GCV-116: 226 only when the client acknowledged every byte (Linux SIOCOUTQ: sent but unacknowledged and
            unsent bytes); elsewhere the end of our side and the client's close after it; False after STALL_S
            without progress """
        servers = _ip_servers()
        left, last, since = servers.unsent_bytes(data), None, time.monotonic()
        if left < 0:
            return _peer_closes(data)
        while left > 0:
            now = time.monotonic()
            if left != last:
                last, since = left, now
            elif now - since > STALL_S or self._stop.is_set():
                return False
            time.sleep(ACK_POLL_S)
            left = servers.unsent_bytes(data)
        return left == 0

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
            if not self._all_acked(data):
                return session.finish(False, sent, 'broken')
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


BUILD_YEAR = 2026               # F7: a clock before this year is plainly wrong


def clock_check(now=None) -> bool:
    """ F7: False and a log line when the clock is before BUILD_YEAR (codes cannot work then) """
    year = time.gmtime(time.time() if now is None else now).tm_year
    if year < BUILD_YEAR:
        logger.warning(f'FTP: the clock of this computer says {year}: one-time codes will fail - set the clock '
                       f'(NTP) or use the PoPT client (challenge)')
        return False
    return True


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

    def __init__(self, server: FtpServer, ip: str, local_ip: str = ''):
        self._s, self._ip = server, ip
        self.local_ip = local_ip        # the address the client reached (PoPT-H1 binds the answer to it)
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
        set_listen_reuse(sock)          # P11: SO_EXCLUSIVEADDRUSE on Windows, never SO_REUSEADDR there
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


def _close_listening(sock):
    """ shutdown first: a thread waiting in select() on it keeps a closed socket listening until it wakes """
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError as ex:
        logger.debug(f'FTP: shutdown of a listener: {ex}')     # not connected / gone: close does the rest
    _close(sock)


def _peer_closes(sock) -> bool:
    """ GCV-116 without SIOCOUTQ: our side ends, the client closes its side once it has read everything """
    try:
        sock.shutdown(socket.SHUT_WR)
        deadline = time.monotonic() + STALL_S
        while time.monotonic() < deadline:
            ready, _w, _x = select.select([sock], [], [], min(1.0, max(0.0, deadline - time.monotonic())))
            if ready and not sock.recv(CHUNK):
                return True
    except (OSError, ValueError):
        return False
    return False


def _close(sock):
    try:
        sock.close()
    except OSError as ex:
        logger.debug(f'FTP: close: {ex}')       # gone already


def _aborted(conn) -> bool:
    """ an ABOR (or QUIT, or the end of the control connection) during a transfer stops it (RFC 959 4.1.3); any
        other command waits in the buffer and is answered after the transfer """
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
        end = peek.index(b'\n') + 1
        line = peek[:end].strip(b'\r\n\xff\xf4\xf2').upper()
        if line == b'ABOR' or line.startswith(b'QUIT'):
            conn.recv(end)          # taken; any other line stays for the session after the transfer
            return True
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
    """ the core tasker, once per tick: the two servers exist once - the radio way (its switch is the helper's)
        and the LAN way (its switch is ft_cfg ftp_lan_enabled, followed here); never raises """
    global _server, _lan_server
    try:
        with _lock:
            new = _server is None
            if new:
                _server = FtpServer(handler)
                _lan_server = FtpServer(handler, way=WAY_LAN, auth=_server.auth, budget=_server.budget)
        if new:
            _server.start()
            _lan_server.start()
        else:
            _server.tick()
            _lan_server.tick()
    except Exception as ex:     # noqa: BLE001  the core runs on without FTP
        log_throttled(logger, logging.ERROR, ('ftp_start',), f'FTP: not started: {ex!r}', exc_info=True)


def get_server(way: str = WAY_RADIO):
    return _lan_server if way == WAY_LAN else _server


def service_state() -> dict:
    """ F5 / the system schema: ONE FTP node, the ways as its state (DEV-Plan-Wizard draws the box). Local only:
        no addresses go into a remote snapshot (the facade drops 'addr'). Never raises. """
    out = dict(ways={}, sessions=0, plain=False, utc=time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime()),
               clock_synced=None)
    try:
        for way, srv in ((WAY_RADIO, _server), (WAY_LAN, _lan_server)):
            if srv is None:
                out['ways'][way] = dict(state='off', port=0, sessions=0)
                continue
            st = srv.state()
            listener = st.get('listener') or {}
            out['ways'][way] = dict(state=str(listener.get('state', 'off')), port=int(listener.get('port', 0) or 0),
                                    sessions=len(st.get('sessions', [])))
            out['sessions'] += len(st.get('sessions', []))
            out['clock_synced'] = st.get('clock_synced')
        if _server is not None:
            out['plain'] = bool(_server.cfg().get('ftp_plain_enabled'))
    except Exception as ex:     # noqa: BLE001  the state is for a picture
        log_throttled(logger, logging.WARNING, ('ftp_state',), f'FTP: state failed: {ex!r}')
    return out


def _reset_for_tests():
    global _server, _lan_server
    with _lock:
        servers, _server, _lan_server = (_server, _lan_server), None, None
    for server in servers:
        if server is not None:
            server.stop()
