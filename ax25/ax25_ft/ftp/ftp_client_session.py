"""
The one FTP client session of the core (PRIO 148, doc/protokolle/ftp_ipoax25.md §13.5): what the window drives through
the facade (ftp_client_ui_port.py). One session at a time, one job at a time, the work in its own thread; the window
reads state() once a second.

    SESSION.connect(name, password='')   a peer of the key ring (ftp_peers); the password only on the LAN way (F9)
    SESSION.cwd(path) / get(name, resume) / put_name(name) / put_path(path) / delete(name)
    SESSION.abort() / close() / state()

- Downloads go into the FT receive folder (rx_root), at most rx_max_size_kb, and leave rx_min_free_mb free
  (SECURITY>FILETRANSFER-33 KANN 3). Uploads from the remote GUI only out of the FT send folder (F11): send_dir().
- state() has no address of the core and no secret; remote names and server texts are shown cleaned (display_name).
- Errors are keys (ft_ftpc_err_<key>) or the server's code and cleaned text.
"""
import logging
import os
import threading

from cfg.constant import CFG_data_path
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

from ax25.ax25_ft.ftp import ftp_client, ftp_peers

SEND_DIR = os.path.join(CFG_data_path, 'ft_send')
ENTRIES_MAX = 2000
TEXT_MAX = 200
SEND_FILES_MAX = 500
PHASES = ('off', 'connecting', 'ready', 'busy')


class SessionError(ValueError):
    """ the text is an error key (ft_ftpc_err_<key>) """


def send_dir() -> str:
    """ the FT send folder of the core (F11), created 0700 when missing; '' when it cannot be used """
    try:
        os.makedirs(SEND_DIR, mode=0o700, exist_ok=True)
    except OSError as ex:
        log_throttled(logger, logging.WARNING, ('ftp_send_dir',), f'FTP client: send folder not usable: {ex}')
        return ''
    return SEND_DIR if os.path.isdir(SEND_DIR) and not os.path.islink(SEND_DIR) else ''


def send_files() -> list:
    """ [{name, size}] of the regular files of the send folder (no links, no dot files) """
    folder, out = send_dir(), []
    if not folder:
        return out
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for name in names:
        if name.startswith('.') or len(out) >= SEND_FILES_MAX:
            continue
        path = os.path.join(folder, name)
        try:
            st = os.lstat(path)
        except OSError:
            continue
        import stat
        if stat.S_ISREG(st.st_mode):
            out.append(dict(name=name, size=st.st_size))
    return out


def _kernel_ip() -> str:
    """ the host side of popt0: the client's source address on a radio way ('' unknown) """
    try:
        from cfg.popt_config import POPT_CFG
        from core.routing.ip.ip_config import normalize_ip_cfg
        cfg = normalize_ip_cfg(((POPT_CFG.get_CFG_by_key('routing') or {}).get('ip')) or {})
        return str(cfg['kernel']['ip'] or '') if cfg['kernel']['enabled'] else ''
    except Exception as ex:     # noqa: BLE001  not known: no source bind (the host routes it)
        log_throttled(logger, logging.WARNING, ('ftp_client_kernel',), f'FTP client: kernel address not read: {ex!r}')
        return ''


def _ft_limits() -> tuple:
    """ (receive folder, max KiB (0 none), min free bytes) of the FT config """
    from ax25.ax25_ft.ft_rx_guard import load_ft_cfg, rx_root
    cfg = load_ft_cfg()
    return rx_root(cfg), int(cfg.get('rx_max_size_kb') or 0), int(cfg.get('rx_min_free_mb') or 0) * 1024 * 1024


def _clean(text) -> str:
    return ftp_client.display_name(str(text or '').replace('\n', ' '), TEXT_MAX)


class Session:
    def __init__(self, client_cls=None, peers_path=None, limits=None, kernel_ip=None):
        self._cls = client_cls or ftp_client.FtpClient
        self._peers_path = peers_path
        self._limits = limits or _ft_limits
        self._kernel_ip = kernel_ip or _kernel_ip
        self._lock = threading.RLock()
        self._client = None
        self._thread = None
        self._reset()

    def _reset(self):
        self._peer, self._way, self._phase, self._login, self._cwd = '', '', 'off', '', ''
        self._entries, self._op, self._done, self._size = [], '', 0, -1
        self._result, self._note = {}, ''

    # ------------------------------------------------------------ jobs
    def _run(self, op: str, fnc, *args, phase_after='ready'):
        """ fnc(*args) in the worker; one job at a time """
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise SessionError('busy')
            self._op, self._done, self._size, self._result = op, 0, -1, {}
            self._phase = 'connecting' if op == 'connect' else 'busy'
            self._thread = threading.Thread(target=self._job, args=(op, fnc, args, phase_after),
                                            name=f'FTP-client-{op}', daemon=True)
            self._thread.start()

    def _job(self, op, fnc, args, phase_after):
        result = dict(op=op, ok=False, code=0, text='', key='')
        try:
            got = fnc(*args)
            if isinstance(got, ftp_client.Result):
                result.update(ok=bool(got.ok), code=got.code, done=got.done,
                              text='' if got.text in _KEYS else _clean(got.text),
                              key=got.text if got.text in _KEYS else '',
                              file=os.path.basename(got.path) if got.ok and got.path else '')
            else:
                result['ok'] = True
            if result['ok'] and op in ('connect', 'cwd', 'put', 'delete'):
                self._refresh_list(result)      # still in the job: no other command between
        except ftp_client.FtpError as ex:
            key = ex.text if ex.text in _KEYS else ''
            result.update(code=ex.code, text='' if key else _clean(ex.text), key=key)
        except SessionError as ex:
            result['key'] = str(ex)
        except OSError as ex:
            result.update(key='net', text=_clean(ex.strerror or ex))
        except Exception as ex:     # noqa: BLE001  a job never takes the core down
            logger.error(f'FTP client: {op} failed: {ex!r}', exc_info=True)
            result['key'] = 'failed'
        with self._lock:
            self._result = result
            broken = result['key'] == 'net' or result['code'] == 421
            alive = self._client is not None and (op != 'connect' or result['ok']) and not broken
            if not alive:
                self._drop_client()
            self._phase = phase_after if alive else 'off'
            self._op = ''

    def _refresh_list(self, result: dict):
        client = self._client
        if client is None:
            return
        try:
            cwd = client.pwd()
            entries = client.listing()
        except ftp_client.FtpError as ex:
            result['list_error'] = _clean(ex.text)
            if ex.code == 421:
                raise
            return
        rows = [dict(name=e.name, display=ftp_client.display_name(e.name), size=e.size, mtime=_clean(e.mtime),
                     dir=bool(e.is_dir)) for e in entries[:ENTRIES_MAX]]
        rows.sort(key=lambda r: (not r['dir'], r['display'].lower()))
        with self._lock:
            self._cwd, self._entries = _clean(cwd), rows

    def _drop_client(self):
        client, self._client = self._client, None
        if client is not None:
            try:
                client.close()
            except Exception as ex:     # noqa: BLE001  a gone connection
                logger.debug(f'FTP client: close: {ex!r}')

    def _progress(self, done, size):
        with self._lock:
            self._done, self._size = int(done), int(size)

    def _need(self):
        with self._lock:
            if self._client is None:
                raise SessionError('not_connected')
            return self._client

    # ------------------------------------------------------------ commands
    def connect(self, name, password: str = ''):
        peer = ftp_peers.get(ftp_peers.check_name(name), self._peers_path)
        if peer is None:
            raise SessionError('unknown')
        way = ftp_peers.way(peer.host)
        password = str(password or '')
        if password and way != ftp_peers.WAY_LAN:
            raise SessionError('plain_radio')      # F9: refused before a socket is opened
        if password and peer.secret:
            raise SessionError('both')
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise SessionError('busy')
            self._drop_client()
            self._reset()
            radio = way == ftp_peers.WAY_RADIO
            client = self._cls(peer.host, peer.port, call=peer.call, secret=peer.secret or None,
                               source_ip=self._kernel_ip() if radio else '',
                               client_port=None if radio else False,
                               code_without_challenge=peer.code_without_challenge, user=peer.call,
                               password=password, password_allowed=not radio)
            self._client, self._peer, self._way = client, peer.name, way

        def do():
            client.connect()
            kind = client.login()
            with self._lock:
                self._login, self._note = kind, client.port_note
        self._run('connect', do)

    def cwd(self, path: str):
        client = self._need()
        path = str(path or '')
        if not path or len(path) > 500 or any(c in path for c in '\r\n\x00'):
            raise SessionError('path')
        self._run('cwd', client.cwd, path)

    def get(self, name: str, resume: bool = True):
        client = self._need()
        name = self._remote_name(name)
        folder, max_kb, min_free = self._limits()
        if not folder:
            raise SessionError('no_folder')
        client.max_kb = max_kb
        self._run('get', client.retr, name, folder, self._progress, resume is True, min_free)

    def put_name(self, name: str):
        """ F11: a file of the send folder, by its name only """
        name = str(name or '')
        if not name or name != os.path.basename(name) or name.startswith('.') or name not in \
                {f['name'] for f in send_files()}:
            raise SessionError('not_in_send')
        folder = send_dir()
        path = os.path.join(folder, name)
        if os.path.dirname(os.path.realpath(path)) != os.path.realpath(folder):
            raise SessionError('not_in_send')       # swapped for a link meanwhile (KANN 1); stor opens O_NOFOLLOW
        self._put(path)

    def put_path(self, path: str):
        """ the local GUI of the core: any regular file of this computer """
        path = os.path.realpath(str(path or ''))
        if not os.path.isfile(path):
            raise SessionError('no_file')
        self._put(path)

    def _put(self, path: str):
        client = self._need()
        self._run('put', client.stor, path, ftp_client.local_name(os.path.basename(path)), self._progress)

    def delete(self, name: str):
        client = self._need()
        self._run('delete', client.dele, self._remote_name(name))

    def abort(self):
        client = self._client
        if client is not None:
            client.abort()

    def close(self):
        with self._lock:
            client, busy = self._client, self._thread is not None and self._thread.is_alive()
        if client is None:
            return
        if busy:
            client.abort()

        def do():
            try:
                client.quit()
            finally:
                with self._lock:
                    self._drop_client()
        try:
            self._run('close', do, phase_after='off')
        except SessionError:
            with self._lock:            # still busy after the abort: closed hard
                self._drop_client()
                self._phase = 'off'

    @staticmethod
    def _remote_name(name) -> str:
        name = str(name or '')
        if not name or len(name) > 255 or name in ('.', '..') or any(c in name for c in '\r\n\x00/\\'):
            raise SessionError('name')          # RECHTE>FILETRANSFER-3 SOLL 2: a base name only
        return name

    def state(self) -> dict:
        with self._lock:
            return dict(peer=self._peer, way=self._way, phase=self._phase, login=self._login, cwd=self._cwd,
                        entries=[dict(e) for e in self._entries], op=self._op, done=self._done, size=self._size,
                        result=dict(self._result), note=self._note)


_KEYS = frozenset((ftp_client.NO_CHALLENGE, ftp_client.PLAIN_RADIO, ftp_client.DISK_FULL, ftp_client.NOT_REGULAR,
                   'ftp_bad_login'))

SESSION = Session()


def _reset_for_tests(session=None):
    global SESSION
    if SESSION is not None:
        SESSION.close()
    SESSION = session or Session()
    return SESSION
