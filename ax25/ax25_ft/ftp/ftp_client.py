"""
The PoPT FTP client over the NET/ROM IP (PRIO 148, doc/protokolle/ftp_ipoax25.md §13): the core side, no GUI.

    cl = FtpClient('192.0.2.7', 10093, call='MD1ABC', secret=b'...')
    cl.connect()                     -> the greeting line; FtpError on a refusal
    cl.login()                       -> 'h1' | 'code' | 'anonymous' (FtpError 530 ...)
    cl.listing('/PRIVAT')            -> [Entry(name, size, mtime, is_dir)]
    cl.cwd('/docs'); cl.pwd()
    cl.retr('big.bin', folder, progress=fn, resume=True) -> Result(ok, done, code, text, path)
    cl.stor(local_path, 'name.txt', progress=fn)         -> Result
    cl.abort()                       (from another thread: the running transfer sends ABOR)
    cl.quit()

- Login (§13.3): with a secret only the PoPT-H1 challenge of the 331 line (the RFC 6238 code only with
  code_without_challenge, a per-peer setting). F9 (KOORDINATION 2026-12-28): a user and password only to a server
  of the home network (password_allowed, set by the session from the way, never on a radio way); else anonymous.
- Passive only: EPSV, else PASV - and of PASV only the port; the address is always that of the control
  connection (no bounce, RFC 2577).
- Ports (§13.2): every socket binds to (source_ip, port of client_port(...)) when the core offers
  ip_servers.client_port; without it a free port (works only while no server is on the NET/ROM IP).
- RETR goes into <name>.part in the folder, with REST when a .part is there (resume); only a whole file gets its
  name (an existing name: name_1, name_2 ...). A 426 at the server's budget keeps the .part for later.
- One transfer at a time; stall STALL_S without a byte ends it. Small socket buffers as the server's.
No PoPT import beyond ftp_auth: the tests run it against the PoPT server and against a stdlib peer.
"""
import errno
import os
import re
import socket
import stat
import threading
import time

from ax25.ax25_ft.ftp import ftp_auth
from fnc.socket_fnc import set_listen_reuse

STALL_S = 180.0
CONNECT_S = 60.0
PORT_TRIES = 4          # fixed client ports of the core tried in turn when one still sits in TIME_WAIT (13.2)
CHUNK = 1024
BUF = 8192
LINE_MAX = 2048
REPLY_LINES_MAX = 600            # a reply longer than this is broken (a LIST goes over the data connection)
PART = '.part'
_EPSV_RE = re.compile(r'\((.)\1\1(\d{1,5})\1\)')
_PASV_RE = re.compile(r'(\d{1,3}),(\d{1,3}),(\d{1,3}),(\d{1,3}),(\d{1,3}),(\d{1,3})')
_SAFE_NAME_RE = re.compile(r'[^A-Za-z0-9._\-]')


NO_CHALLENGE = 'ftp_no_challenge'   # the server offered no PoPT challenge and the code is not allowed for it
PLAIN_RADIO = 'ftp_plain_radio'     # F9: a password never goes over a radio way
DISK_FULL = 'ftp_disk_full'         # the file would leave less than the FT minimum free on the disk
NOT_REGULAR = 'ftp_not_regular'     # an upload that is no regular file (a link is never followed)


def _release(held):
    """ gives a reservation of the core back; never stops the client """
    try:
        held.release()
    except Exception:   # noqa: BLE001  a reservation of the core
        pass        # the core drops it after its own time anyway


class FtpError(Exception):
    def __init__(self, code: int, text: str):
        super().__init__(f'{code} {text}')
        self.code, self.text = code, text


class Entry:
    __slots__ = ('name', 'size', 'mtime', 'is_dir')

    def __init__(self, name, size=0, mtime='', is_dir=False):
        self.name, self.size, self.mtime, self.is_dir = name, size, mtime, is_dir

    def __repr__(self):
        return f'Entry({self.name!r}, {self.size}, {self.mtime!r}, dir={self.is_dir})'


class Result:
    __slots__ = ('ok', 'done', 'code', 'text', 'path')

    def __init__(self, ok, done, code=0, text='', path=''):
        self.ok, self.done, self.code, self.text, self.path = ok, done, code, text, path

    def __repr__(self):
        return f'Result(ok={self.ok}, done={self.done}, {self.code} {self.text!r})'


def disk_room(folder: str, need: int) -> bool:
    """ need bytes are free on folder's disk; unknown: False (fail closed) """
    import shutil
    try:
        return shutil.disk_usage(folder).free >= max(int(need), 0)
    except OSError:
        return False


def local_name(name: str) -> str:
    """ a remote name as a file name of this computer: no folder part, nothing but [A-Za-z0-9._-] """
    base = str(name or '').replace('\\', '/').rsplit('/', 1)[-1].strip().lstrip('.')
    base = _SAFE_NAME_RE.sub('_', base)[:120]
    return base or 'file'


def display_name(name: str, limit: int = 120) -> str:
    """ a remote name for the window (KANN 3): no control, format or bidi characters (Cc, Cf, Zl, Zp), at most
        limit characters - the name itself stays as the server sent it for RETR """
    import unicodedata
    text = ''.join(ch for ch in str(name or '') if unicodedata.category(ch) not in ('Cc', 'Cf', 'Zl', 'Zp', 'Cs'))
    return text[:limit] + ('…' if len(text) > limit else '')


def free_target(folder: str, name: str) -> str:
    """ folder/name, or name_1, name_2 ... when taken (the FT rule of RxFile) """
    stem, ext = os.path.splitext(name)
    path, n = os.path.join(folder, name), 0
    while os.path.exists(path):
        n += 1
        path = os.path.join(folder, f'{stem}_{n}{ext}')
    return path


def _default_client_port():
    try:
        from core.routing.ip import ip_servers
        return getattr(ip_servers, 'client_port', None)
    except ImportError:
        return None


class FtpClient:
    def __init__(self, host: str, port: int, call: str = '', secret=None, source_ip: str = '',
                 client_port=None, timeout: float = STALL_S, clock=time.time, max_kb: int = 0,
                 code_without_challenge: bool = False, user: str = '', password: str = '',
                 password_allowed: bool = False):
        self.host, self.port = str(host), int(port)
        self.call = str(call or '').upper()
        self._secret = bytes(secret) if secret else b''
        self.source_ip = str(source_ip or '')
        self._client_port = _default_client_port() if client_port is None else client_port
        self.timeout = float(timeout)
        self._clock = clock
        self.max_kb = int(max_kb or 0)
        # SECURITY>FILETRANSFER-33 SOLL 1: a server without the PoPT challenge gets a one-time code only when the
        # sysop allowed it for that peer (off by default) - else a false server on the channel strips H1, takes
        # the code and logs in with it at the real one within the step
        self.code_without_challenge = code_without_challenge is True
        self._user, self._password = str(user or ''), str(password or '')
        self.password_allowed = password_allowed is True        # F9: the home network only
        self._sock = None
        self._file = None
        self._held = []             # the control connection's reservation of client_port, released in close()
        self._data_held = None      # the data connection's, released when it closes
        self._abort = threading.Event()
        self._busy = threading.Lock()
        self.greeting = ''
        self.login_kind = ''
        self.port_note = ''         # '' or 'free_port' (no client_port: works only while no server is on)

    # ------------------------------------------------------------ sockets
    def _open(self, port: int, data: bool = False) -> socket.socket:
        """ a TCP connection to self.host:port, bound as §13.2 says. A fixed client port of the core whose last
            connection to the same end still sits in TIME_WAIT (EADDRINUSE / EADDRNOTAVAIL: the server lends its
            data ports from a small range) is kept aside while the next one is tried, then given back """
        fnc = self._client_port
        if not callable(fnc):
            self.port_note = 'free_port'
            return self._connect_from((self.source_ip, 0) if self.source_ip else None, port)
        spoiled = []
        try:
            for attempt in range(PORT_TRIES):
                held = fnc('ftp', self.host, port)
                if held is None:
                    raise FtpError(425, 'no client port free')
                try:
                    sock = self._connect_from((self.source_ip, int(held.port)), port)
                except OSError as ex:
                    spoiled.append(held)
                    if ex.errno in (errno.EADDRINUSE, errno.EADDRNOTAVAIL) and attempt + 1 < PORT_TRIES:
                        continue
                    raise
                if data:
                    self._data_held = held
                else:
                    self._held.append(held)
                return sock
            raise FtpError(425, 'no client port free')      # not reached: the last attempt raises
        finally:
            for held in spoiled:
                _release(held)

    def _connect_from(self, bind, port: int) -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            for opt, value in ((socket.SO_SNDBUF, BUF), (socket.SO_RCVBUF, BUF)):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, opt, value)
                except OSError:
                    pass        # the defaults work too
            if bind is not None:
                if bind[1]:
                    # a fixed client port of the core (13.2): the last connection on it may sit in TIME_WAIT
                    set_listen_reuse(sock)
                sock.bind(bind)
            sock.settimeout(min(self.timeout, CONNECT_S))
            sock.connect((self.host, port))
            sock.settimeout(self.timeout)
        except OSError:
            sock.close()
            raise
        return sock

    def _release_data(self):
        held, self._data_held = self._data_held, None
        if held is not None:
            _release(held)

    def _data_close(self, data):
        try:
            data.close()
        finally:
            self._release_data()

    def connect(self) -> str:
        self._sock = self._open(self.port)
        self._file = self._sock.makefile('rb')
        code, text = self._reply()
        self.greeting = text
        if code != 220:
            self.close()
            raise FtpError(code, text)
        return text

    # ------------------------------------------------------------ replies
    def _line(self) -> str:
        raw = self._file.readline(LINE_MAX + 1)
        if not raw:
            raise FtpError(421, 'connection closed')
        if len(raw) > LINE_MAX:
            raise FtpError(421, 'reply line too long')
        return raw.decode('utf-8', 'replace').rstrip('\r\n')

    def _reply(self) -> tuple:
        """ (code, text of all lines) - RFC 959 4.2: 'nnn-' starts lines up to 'nnn ' """
        first = self._line()
        if len(first) < 3 or not first[:3].isdigit():
            raise FtpError(421, 'no FTP reply')
        code, lines = int(first[:3]), [first[4:]]
        if first[3:4] == '-':
            for _ in range(REPLY_LINES_MAX):
                line = self._line()
                if line[:3] == first[:3] and line[3:4] == ' ':
                    lines.append(line[4:])
                    break
                lines.append(line[4:] if line[:3] == first[:3] and line[3:4] == '-' else line)
            else:
                raise FtpError(421, 'reply too long')
        return code, '\n'.join(lines)

    def _send(self, line: str):
        if '\r' in line or '\n' in line:
            raise FtpError(501, 'line break in a command')
        self._sock.sendall((line + '\r\n').encode('utf-8'))

    def cmd(self, line: str) -> tuple:
        self._send(line)
        return self._reply()

    def _want(self, line: str, *codes) -> str:
        code, text = self.cmd(line)
        if code not in codes:
            raise FtpError(code, text)
        return text

    # ------------------------------------------------------------ login
    def login(self) -> str:
        if self._password and not self._secret:
            return self._password_login()
        if not (self.call and self._secret):
            self._want('USER anonymous', 331, 230)
            self._want('PASS popt@', 230)       # no address of this station
            self.login_kind = 'anonymous'
            return self.login_kind
        code, text = self.cmd(f'USER {self.call}')
        if code != 331:
            raise FtpError(code, text)
        nonce = ftp_auth.h1_nonce_of(text.splitlines()[-1] if text else '')
        if nonce:
            answer, kind = ftp_auth.h1_answer(self._secret, nonce, self.call, self._peer_ip()), 'h1'
        elif self.code_without_challenge:
            answer, kind = ftp_auth.hotp(self._secret, ftp_auth.step_of(self._clock())), 'code'
        else:
            raise FtpError(0, NO_CHALLENGE)     # no PASS at all: nothing of the secret leaves
        self._want(f'PASS {answer}', 230)
        self.login_kind = kind
        return kind

    def _password_login(self) -> str:
        """ F9: never over radio - refused before anything is sent """
        if not self.password_allowed:
            raise FtpError(0, PLAIN_RADIO)
        user = self._user or self.call
        if not user or len(self._password) > 128:
            raise FtpError(0, 'ftp_bad_login')
        code, text = self.cmd(f'USER {user}')
        if code == 331:
            self._want(f'PASS {self._password}', 230)
        elif code != 230:
            raise FtpError(code, text)
        self.login_kind = 'password'
        return self.login_kind

    def _peer_ip(self) -> str:
        try:
            return str(self._sock.getpeername()[0])
        except OSError:
            return self.host

    # ------------------------------------------------------------ tree
    def pwd(self) -> str:
        text = self._want('PWD', 257)
        m = re.search(r'"((?:[^"]|"")*)"', text)
        return m.group(1).replace('""', '"') if m else ''

    def cwd(self, path: str) -> str:
        return self._want(f'CWD {path}', 250)

    def size(self, name: str) -> int:
        code, text = self.cmd(f'SIZE {name}')
        if code != 213:
            return -1
        try:
            return int(text.split()[-1])
        except (ValueError, IndexError):
            return -1

    # ------------------------------------------------------------ data
    def _data_port(self) -> int:
        code, text = self.cmd('EPSV')
        if code == 229:
            m = _EPSV_RE.search(text)
            if m:
                return int(m.group(2))
        code, text = self.cmd('PASV')
        if code != 227:
            raise FtpError(code, text)
        m = _PASV_RE.search(text)
        if not m:
            raise FtpError(code, 'PASV answer not readable')
        # only the port: the address named is ignored, the data go to the control connection's peer (RFC 2577)
        return int(m.group(5)) * 256 + int(m.group(6))

    def _transfer_start(self, line: str, rest: int = 0):
        """ the data connection open, REST (right before the command, as RFC 3659 5.3 wants) and the command
            sent: (data socket, 1xx text, the offset the server took - 0 when it refused REST) """
        port = self._data_port()
        data = self._open(port, data=True)
        try:
            if rest:
                code, _text = self.cmd(f'REST {rest}')
                if code != 350:
                    rest = 0
            code, text = self.cmd(line)
        except (OSError, FtpError):
            self._data_close(data)
            raise
        if code not in (125, 150):
            self._data_close(data)
            raise FtpError(code, text)
        return data, text, rest

    def listing(self, path: str = '') -> list:
        with self._busy:
            self._want('TYPE I', 200)
            data, _t, _r = self._transfer_start(f'MLSD {path}'.rstrip())
            raw = self._read_all(data)
            code, text = self._reply()
        if code != 226:
            raise FtpError(code, text)
        out = []
        for line in raw.decode('utf-8', 'replace').splitlines():
            facts, _sp, name = line.partition(' ')
            if not name:
                continue
            f = dict(kv.split('=', 1) for kv in facts.split(';') if '=' in kv)
            kind = f.get('type', '').lower()
            if kind in ('cdir', 'pdir'):
                continue
            size = f.get('size', '0')
            out.append(Entry(name, int(size) if size.isdigit() else 0, f.get('modify', ''), kind == 'dir'))
        return out

    def _read_all(self, data, limit: int = 4 * 1024 * 1024) -> bytes:
        parts, got = [], 0
        try:
            while True:
                block = data.recv(BUF)
                if not block:
                    break
                got += len(block)
                if got > limit:
                    raise FtpError(426, 'listing too long')
                parts.append(block)
        finally:
            self._data_close(data)
        return b''.join(parts)

    def abort(self):
        self._abort.set()

    def retr(self, name: str, folder: str, progress=None, resume: bool = True, min_free: int = 0) -> Result:
        """ name in the current remote folder -> folder/<local name> (see the module text); min_free bytes must stay
            free on the target disk (SECURITY>FILETRANSFER-33 KANN 3) """
        with self._busy:
            self._abort.clear()
            self._want('TYPE I', 200)
            size = self.size(name)
            if self.max_kb and size > self.max_kb * 1024:
                return Result(False, 0, 552, f'bigger than {self.max_kb} KB')
            target = local_name(name)
            part = os.path.join(folder, target + PART)
            if os.path.islink(part):
                os.unlink(part)         # RECHTE>FILETRANSFER-3 SOLL 3: never written through a link: start again
            offset = os.path.getsize(part) if (resume and os.path.isfile(part)) else 0
            if 0 <= size < offset:
                offset = 0              # the remote file is shorter now: start again
            if not disk_room(folder, max(size, 0) - offset + int(min_free or 0)):
                return Result(False, 0, 452, DISK_FULL)
            data, _t, offset = self._transfer_start(f'RETR {name}', offset)
            done = offset
            if not offset and os.path.exists(part):
                os.unlink(part)
            fd = os.open(part, os.O_WRONLY | os.O_CREAT | (os.O_APPEND if offset else os.O_TRUNC)
                         | getattr(os, 'O_NOFOLLOW', 0), 0o600)
            aborted = False
            with os.fdopen(fd, 'ab' if offset else 'wb') as fh:
                try:
                    while True:
                        if self._abort.is_set():
                            aborted = True
                            break
                        block = data.recv(CHUNK)
                        if not block:
                            break
                        fh.write(block)
                        done += len(block)
                        if self.max_kb and done > self.max_kb * 1024:
                            aborted = True
                            break
                        if progress is not None:
                            progress(done, size)
                except OSError as ex:
                    self._data_close(data)
                    return self._after_broken(done, ex, part)
            if aborted:
                return self._abort_transfer(data, done, part)
            self._data_close(data)
            code, text = self._reply()
            if code != 226 or (size >= 0 and done != size):
                return Result(False, done, code, text, part)      # 426 at the budget: the .part stays (REST)
            path = free_target(folder, target)
            os.replace(part, path)
            return Result(True, done, code, text, path)

    def stor(self, local_path: str, name: str, progress=None) -> Result:
        with self._busy:
            self._abort.clear()
            # SECURITY>FILETRANSFER-35 KANN 1: opened once without following a link, then only that open file
            try:
                fd = os.open(local_path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
            except OSError:
                return Result(False, 0, 553, NOT_REGULAR)       # a link, gone or not readable: nothing sent
            fh = os.fdopen(fd, 'rb')
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                fh.close()
                return Result(False, 0, 553, NOT_REGULAR)
            total = st.st_size
            self._want('TYPE I', 200)
            try:
                data, _t, _r = self._transfer_start(f'STOR {name}')
            except BaseException:
                fh.close()
                raise
            done = 0
            with fh:
                try:
                    while True:
                        if self._abort.is_set():
                            return self._abort_transfer(data, done, '')
                        block = fh.read(CHUNK)
                        if not block:
                            break
                        data.sendall(block)
                        done += len(block)
                        if progress is not None:
                            progress(done, total)
                except OSError as ex:
                    self._data_close(data)
                    return self._after_broken(done, ex, '')
            try:
                data.shutdown(socket.SHUT_WR)
            except OSError:
                pass            # the server closed already; its reply says how it went
            self._data_close(data)
            code, text = self._reply()
            return Result(code == 226 and done == total, done, code, text, '')

    def _abort_transfer(self, data, done, path) -> Result:
        """ RFC 959 4.1.3: ABOR. A running transfer gets 426 and 226, one that just ended 226 and 226, none
            only 226 - so a NOOP follows, and the replies are read up to its 200 (the control connection stays in
            step in every case) """
        try:
            self._send('ABOR')
            self._send('NOOP')
        finally:
            self._data_close(data)
        codes, texts = [], []
        for _ in range(4):
            code, text = self._reply()
            if code == 200:
                break
            codes.append(code)
            texts.append(text)
        else:
            raise FtpError(421, 'no answer to ABOR')
        return Result(False, done, codes[0] if codes else 226, '\n'.join(texts), path)

    def _after_broken(self, done, ex, path) -> Result:
        try:
            code, text = self._reply()
        except (OSError, FtpError):
            code, text = 426, f'data connection broken ({type(ex).__name__})'
        return Result(False, done, code, text, path)

    def dele(self, name: str) -> str:
        return self._want(f'DELE {name}', 250)

    # ------------------------------------------------------------ end
    def quit(self):
        try:
            if self._sock is not None:
                self.cmd('QUIT')
        except (OSError, FtpError):
            pass            # gone already: close() does the rest
        finally:
            self.close()

    def close(self):
        for fh in (self._file, self._sock):
            if fh is not None:
                try:
                    fh.close()
                except OSError:
                    pass    # closed already
        self._file = self._sock = None
        self._release_data()
        held, self._held = self._held, []
        for h in held:
            try:
                h.release()
            except Exception:   # noqa: BLE001  a reservation of the core: never stops the close
                pass        # the core drops it with the socket anyway
