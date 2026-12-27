"""
CLI adapter of the file area (DEV-FileTransfer S5, ax25/ax25_ft/share_area.py).

    FS                 file surf mode (OpenBCM style): the commands below without 'FS', prompt 'FS:/dir>'
    FS <cmd> [arg]     one command without the mode

Commands (names as OpenBCM filesurf, PLAN_DATEI Anhang A6):
    DIR [dir] / LS     list the current (or a listed sub) directory
    CD <dir> | .. | /  change directory (one listed name per step)
    GET <file>         send the file: DIDADIT if the peer announces 'D', else AutoBIN
    BGET / RPRG <file> AutoBIN       YGET / RYAPP <file> YAPP       DGET <file> DIDADIT
    INFO <file>        name, size, date
    NEW [days]         files changed in the last days (default 7)
    PUT [name]         upload one file (any protocol; YPUT/WYAPP, BPUT/WPRG, DPUT name it) - SYS login only
    UPL                own uploads waiting in the quarantine (file sysop: all)
    RELEASE <call> <file>  file sysop: move an upload into the current directory of the area
    RELEASE <call> <file> TO <target>  file sysop: move an upload into the private folder of the target call
    UDEL <file> / UDEL <call> <file>  delete an own upload / (file sysop) any upload
    UDEL PRIVAT/<file> / UDEL PRIVAT <call> <file>  delete an own private file / (file sysop) any private file
    PACSAT <file> | PRIVAT/<file> | UPL/<file>   R72 PRIO 110: put a listed file into the PACSAT broadcast (right
                       pacsat_tx, explicit_only; SYS login, proven call; pb_tx on; limits pb_user.py)
    PACSAT [LIST] / PACSAT DEL <name>   own broadcasts / withdraw one (file sysop: any user broadcast)
    HELP / ?           this help
    QUIT / EXIT / Q    leave the mode;  //<cmd> runs a normal CLI command

Uploads (S5b, share_upload.py): only with ft_cfg share_upload_enabled and after the SYS login; the file goes to
the quarantine data/ft_share_upload/<CALL>/, never straight into the area. Releasing and deleting uploads of
others needs the SYS login and the right 'file_sysop' (RIGHT_FILE_SYSOP; level admin: 'all').
Rights: the CLI right 'FS'. It is in the levels basic and
extended, not in the guest list: unknown stations (N54 guest) cannot use FS unless the sysop grants it
(decision DEV-Koordination, review R19e FT-S8).
Private files (PRIO 109, share_private.py, ft_cfg share_private_enabled, off by default): the folder of the own
base call shows up as PRIVAT/ in DIR, CD, GET, INFO, NEW and UDEL - only for private_call() (SYS login, proven
call, no remote lock, no login brake; SECURITY>FILETRANSFER-23), never over YAPP RI. Foreign folders are never
visible; for such a station a public folder called PRIVAT in the root is hidden. Private is not confidential.
YAPP RI (serve_yapp_ri, ft_cfg share_yapp_ri, off by default): a YAPP terminal asks for a file by its path from
the root without FS; same checks as YGET (right 'FS', limits), answered with the YAPP TX or NR.
Files are opened without following links and must be the listed ones (share_area.ShareOpener), read up to
share_max_file_kb (at most SHARE_MAX_KB).
"""
import time
from datetime import datetime

from cfg.logger_config import logger
from cfg.log_helpers import safe_text
from cli.cli_help.registry import CliCmd
from cli.cli_modulBase import CliModulBase
from ax25.ax25_ft.share_area import ShareArea, ShareOpener, rel_text
from ax25.ax25_ft import share_upload, share_private
from ax25.ax25_ft.share_private import PRIVATE_DIR
from cfg.ft_cfg import SHARE_MAX_KB

PROTO_AUTOBIN, PROTO_YAPP, PROTO_DIDADIT = 'AutoBin', 'Yapp', 'DIDADIT'
GET_CMDS = {
    'GET': None,
    'BGET': PROTO_AUTOBIN, 'RPRG': PROTO_AUTOBIN,
    'YGET': PROTO_YAPP, 'RYAPP': PROTO_YAPP,
    'DGET': PROTO_DIDADIT,
}
PUT_CMDS = {
    'PUT': '', 'UPLOAD': '',
    'BPUT': PROTO_AUTOBIN, 'WPRG': PROTO_AUTOBIN,
    'YPUT': PROTO_YAPP, 'WYAPP': PROTO_YAPP,
    'DPUT': PROTO_DIDADIT,
}
PROTO_TEXT = {PROTO_AUTOBIN: 'AutoBIN', PROTO_YAPP: 'YAPP', PROTO_DIDADIT: 'DIDADIT'}
RIGHT_FILE_SYSOP = 'file_sysop'     # user right: release / delete uploads (with the SYS login)
RIGHT_PACSAT_TX = 'pacsat_tx'       # R72 PRIO 110: FS PACSAT, explicit_only (only given to one call, never by 'all')
UPLOAD_PREFIX = 'UPL'               # FS PACSAT UPL/<file>: a complete upload of the own quarantine
LEAVE_CMDS = ('QUIT', 'EXIT', 'Q')
NEW_LIMIT = 30
_gets = {}          # base call -> [time of each GET] (all connections, rate limit)


def private_call(cli_main, conn) -> str:
    """ PRIO 109: the base call whose private folder this connection may see, '' if none: ft_cfg share_enabled and
        share_private_enabled, then proven_call. The folder comes from that call only, never from an input. """
    try:
        cfg = _load_cfg()
        if not cfg.get('share_enabled') or not cfg.get('share_private_enabled'):
            return ''
    except Exception as ex:
        logger.warning(f"FT-SHARE: private files refused, config not readable: {type(ex).__name__}")
        return ''
    return proven_call(cli_main, conn)


def proven_call(cli_main, conn) -> str:
    """
    PRIO 109/110 (SECURITY>FILETRANSFER-23 SOLL 1/2, -24): the proven base call of this connection, '' if none. All
    of: the SYS login of this connection (BaycomAuth, which itself ends with the remote lock and a changed
    password); the call proven by the common rule (core.routing.local_link.call_unproven and the CLI's
    call_unproven both False: no alias or reconnect claim, no Telnet guest); no remote lock; no SYS login brake on
    the call. Fail closed: an error gives ''.
    """
    try:
        auth = getattr(cli_main, '_BaycomAuth_srv', None)
        if getattr(auth, 'is_auth', False) is not True:
            return ''
        from core.routing.local_link import call_unproven
        if call_unproven(conn) is not False:
            return ''
        check = getattr(cli_main, 'call_unproven', None)
        if not callable(check) or check() is not False:
            return ''
        from UserDB.rights_manager import remote_control_locked
        if remote_control_locked() is not False:
            return ''
        call = str(getattr(conn, 'to_call_str', '') or '')
        from cli.cli_main import BaycomLoginServer
        if BaycomLoginServer.login_braked(call) is not False:     # the login brake of the call is on (or unknown)
            return ''
        return share_upload.call_dir_name(call)
    except Exception as ex:
        logger.warning(f"FT-SHARE: private files refused, proof check failed: {type(ex).__name__}")
        return ''


def _private_name(name: str):
    """ (True, file name) for 'PRIVAT/<file>' (also '/PRIVAT/<file>', any case), else (False, name) """
    text = (name or '').strip().replace('\\', '/').lstrip('/')
    head, sep, rest = text.partition('/')
    if sep and head.upper() == PRIVATE_DIR:
        return True, rest.strip()
    return False, name


def _is_private_dir(arg: str) -> bool:
    return (arg or '').strip().replace('\\', '/').strip('/').upper() == PRIVATE_DIR


def _base(call: str) -> str:
    return (call or '').upper().split('-')[0]


def _fmt_size(n: int) -> str:
    if n < 10 * 1024:
        return f"{n}"
    if n < 10 * 1024 * 1024:
        return f"{n // 1024}K"
    return f"{n // (1024 * 1024)}M"


def _fmt_date(ts: float) -> str:
    try:
        return datetime.fromtimestamp(ts).strftime('%d.%m.%y %H:%M')
    except (OverflowError, OSError, ValueError):
        return '--.--.-- --:--'


def _load_cfg() -> dict:
    from ax25.ax25_ft.ft_rx_guard import load_ft_cfg
    return load_ft_cfg()


def send_entry(area, rel, e, proto: str, conn, to_call: str):
    """
    queue the TX of the listed file `e` (FS GET and YAPP RI): size limit, rate limit per call, one transfer
    at a time. (FileTransport, '') or (None, reason). The caller checked that a transfer may start now.
    """
    cfg = _load_cfg()
    max_kb = min(cfg.get('share_max_file_kb') or SHARE_MAX_KB, SHARE_MAX_KB)
    if e.size > max_kb * 1024:
        return None, f"File too large (limit {max_kb} KB)"
    if not e.size:
        return None, 'File is empty'
    if not hasattr(conn, 'ft_queue'):
        return None, 'No file transfer on this connection'
    if conn.ft_queue:
        return None, 'A transfer is running, try again later'
    call = _base(to_call)
    now = time.time()
    for other in [c for c, ts in _gets.items() if not ts or now - ts[-1] >= 3600]:
        del _gets[other]            # older than an hour: forgotten (the dict does not grow)
    hist = [t for t in _gets.get(call, []) if now - t < 3600]
    if len(hist) >= cfg.get('share_gets_per_hour', 10):
        _gets[call] = hist
        return None, 'Limit reached, try again later'
    from ax25.ax25_ft.ax25FileTransfer import FileTransport
    ft = FileTransport(filename=e.path, protocol=proto, connection=conn, tx_wait=0, direction='TX',
                       opener=ShareOpener(area, rel, e), read_limit=max_kb * 1024)
    if ft.e:
        return None, 'File cannot be read'
    ft.ft_init()
    hist.append(now)
    _gets[call] = hist
    conn.ft_queue.append(ft)
    logger.info(f"FT-SHARE: {to_call} fetches {rel_text(tuple(rel) + (e.name,))!r} ({e.size} bytes, {proto})")
    return ft, ''


def _ri_entry(area, spec: str):
    """ (rel, Entry) of a YAPP RI filespec 'dir/sub/file' (or '\\'), listed names only; (None, reason) """
    if any(c in spec for c in '*?'):
        return None, 'Wildcards not supported'
    parts = [p.strip() for p in spec.replace('\\', '/').split('/') if p.strip()]
    if parts and len(parts[0]) == 2 and parts[0][1] == ':':
        parts = parts[1:]                       # 'C:' of a DOS path
    if not parts:
        return None, 'File name missing'
    rel = ()
    for part in parts[:-1]:
        if part in ('.', '..'):
            return None, 'No such file'
        rel = area.cd(rel, part)
        if rel is None:
            return None, 'No such file'
    e = area.find_file(rel, parts[-1])
    if e is None:
        return None, 'No such file'
    return (rel, e), ''


def serve_yapp_ri(conn, spec: str, area=None):
    """
    YAPP RI (receive init, 05 02 len filespec): the peer asks for a file of the area. Same rules as FS YGET:
    ft_cfg share_enabled and share_yapp_ri, the CLI right 'FS' of the connection (guests: no), the GET
    limits. The path counts from the root of the area. (FileTransport queued on conn, '') or (None, reason
    for the NR packet).
    """
    cfg = _load_cfg()
    if not cfg.get('share_enabled') or not cfg.get('share_yapp_ri'):
        return None, 'No server'
    cli = getattr(conn, 'cli', None)
    allowed = getattr(cli, 'get_allowed_cmds', None)
    try:
        if not callable(allowed) or 'FS' not in allowed():
            return None, 'Not allowed'
    except Exception as ex:
        logger.warning(f"FT-SHARE: rights check for YAPP RI failed: {ex!r}")
        return None, 'Not allowed'
    area = area or ShareArea()
    if not area.available():
        return None, 'No server'
    found, problem = _ri_entry(area, safe_text(spec).strip())
    if found is None:
        return None, problem
    rel, e = found
    return send_entry(area, rel, e, PROTO_YAPP, conn, getattr(conn, 'to_call_str', ''))


class CliCmdShare(CliModulBase):
    CLI_CMDS = (
        CliCmd('FS', 2, 'cmd_fs', short='File area: list and fetch files', area='info',
               deny=('BOX', 'MCAST')),
    )

    STATE_ID = 30

    HELP = (' DIR [dir]     list           CD <dir>|..|/  change directory\r'
            ' GET <file>    send (DIDADIT or AutoBIN)\r'
            ' BGET <file>   AutoBIN        YGET <file>  YAPP        DGET <file>  DIDADIT\r'
            ' INFO <file>   size and date  NEW [days]   new files\r'
            ' PUT [name]    upload (after SYS login)    UPL          own uploads\r'
            ' PRIVAT/       own private files (after SYS login, if offered)\r'
            ' PACSAT <file> into the PACSAT broadcast (right pacsat_tx)  PACSAT [LIST] / DEL <name>\r'
            ' QUIT          leave          //<cmd>      CLI command\r')

    def __init__(self, cli_main, area=None):
        super().__init__(cli_main=cli_main)
        self._own_state_id = self.STATE_ID
        self._area = area or ShareArea()
        self._rel = ()
        self._priv = False          # in the own private folder (PRIVAT/), self._rel is () then
        self._prev_state = 1

    # ---------------------------------------------------------------- helpers
    def _prompt(self) -> str:
        if self._priv:
            return f"\rFS:/{PRIVATE_DIR}>"
        return f"\rFS:{rel_text(self._rel)}>"

    def _mine(self) -> str:
        """ the proven base call of private files, '' if none (private_call) """
        return private_call(self._cliMain, self._connection)

    def _private_shown(self, call: str) -> bool:
        """ PRIVAT/ is listed and can be entered: proven call and at least one file in its folder """
        return bool(call) and bool(share_private.files(call))

    def _in_private(self) -> str:
        """ in PRIVAT/: the proven call; '' and back to / when the proof is gone (logout, remote lock ...) """
        call = self._mine()
        if not call:
            self._priv = False
            self._rel = ()
        return call

    def _resolve(self, name: str):
        """ (area, rel, Entry) of a file name (PRIVAT/<file> or in PRIVAT/: the own private folder), or None """
        private, rest = _private_name(name)
        if private or self._priv:
            call = self._in_private() if self._priv else self._mine()
            if not call:
                return None
            area = share_private.area(call)
            e = area.find_file((), rest if private else name)
            return (area, (), e) if e is not None else None
        e = self._area.find_file(self._rel, name)
        return (self._area, self._rel, e) if e is not None else None

    def _enabled(self):
        """ '' or the reason why the area cannot be used """
        if not _load_cfg().get('share_enabled'):
            return ' # File area not enabled\r'
        if not self._area.available():
            return ' # File area not available\r'
        return ''

    def _logged_in(self) -> bool:
        """ SYS login on this connection (BaycomAuth), like cli_cmd_security """
        auth = getattr(self._cliMain, '_BaycomAuth_srv', None)
        return bool(getattr(auth, 'is_auth', False))

    def _file_sysop(self) -> bool:
        """ release / delete uploads of others: SYS login and the right 'file_sysop' ('all' included) """
        if not self._logged_in():
            return False
        check = getattr(getattr(self._cliMain, 'rights_manager', None), 'is_cli_right', None)
        if not callable(check):
            return False
        try:
            return bool(check(self._connection.to_call_str, RIGHT_FILE_SYSOP, True))
        except Exception as ex:
            logger.warning(f"FT-SHARE: rights check failed: {ex}")
            return False

    def _args(self):
        self._decode_param()
        return [str(a).strip() for a in self._parameter if str(a).strip()]

    def _rest(self, parts):
        """ the file/dir name: the rest of the line (names may contain blanks) """
        return ' '.join(parts).strip()

    # --------------------------------------------------------------- commands
    def cmd_fs(self):
        problem = self._enabled()
        if problem:
            return '\r' + problem
        args = self._args()
        if not args:
            self._enter()
            return '\r # File area, HELP for commands\r' + self._prompt()
        return '\r' + self._do(args[0], args[1:])

    def _enter(self):
        self._prev_state = self._cliMain.state_index
        if self._prev_state == self._own_state_id:
            self._prev_state = 1
        self._cliMain.change_cli_state(self._own_state_id)

    def _leave(self):
        if self._cliMain.state_index == self._own_state_id:
            self._cliMain.change_cli_state(1)

    def _do(self, cmd: str, parts) -> str:
        cmd = cmd.upper()
        if cmd in ('DIR', 'LS', 'D', 'L'):
            return self._dir(self._rest(parts))
        if cmd == 'CD':
            return self._cd(self._rest(parts))
        if cmd in GET_CMDS:
            return self._get(self._rest(parts), GET_CMDS[cmd])
        if cmd in ('INFO', 'I'):
            return self._info(self._rest(parts))
        if cmd in ('NEW', 'N'):
            return self._new(parts[0] if parts else '')
        if cmd in PUT_CMDS:
            return self._put(self._rest(parts), PUT_CMDS[cmd])
        if cmd in ('UPL', 'UPLOADS'):
            return self._uploads(parts[0] if parts else '')
        if cmd in ('RELEASE', 'REL'):
            return self._release(parts)
        if cmd == 'UDEL':
            return self._udel(parts)
        if cmd == 'PACSAT':
            return self._pacsat(parts)
        if cmd in ('HELP', 'H', '?'):
            return self._cliMain.help_page('FS') or self.HELP
        return f" # Unknown command {safe_text(cmd)[:12]!r}, HELP for help\r"

    def _dir(self, sub: str) -> str:
        if self._priv:
            call = self._in_private()
            if not call:
                return ' # Directory gone, back to /\r'
            if sub and sub.strip() not in ('.', '/' + PRIVATE_DIR):
                return ' # No such directory\r'
            return self._list(f"/{PRIVATE_DIR}", share_private.files(call))
        call = self._mine()
        if call and not self._rel and _is_private_dir(sub):
            return self._list(f"/{PRIVATE_DIR}", share_private.files(call))
        rel = self._rel
        if sub:
            rel = self._area.cd(rel, sub)
            if rel is None or (call and rel and _is_private_dir(rel[0])):
                return ' # No such directory\r'
        entries = self._area.listdir(rel)
        if entries is None:
            self._rel = ()
            return ' # Directory gone, back to /\r'
        if call and not rel:
            # PRIO 109: a public folder called PRIVAT is hidden for a station with private files on
            entries = [e for e in entries if not (e.is_dir and _is_private_dir(e.name))]
            mine = share_private.files(call)
            if mine:
                from ax25.ax25_ft.share_area import Entry
                entries = [Entry(PRIVATE_DIR, True, 0, max(e.mtime for e in mine), '', 0, 0)] + entries
        return self._list(rel_text(rel), entries)

    def _list(self, where: str, entries) -> str:
        if not entries:
            return f" {where}: empty\r"
        lines = [f" {where}:"]
        for e in entries:
            name = e.name if len(e.name) <= 40 else e.name[:39] + '~'
            size = '<DIR>' if e.is_dir else _fmt_size(e.size)
            lines.append(f" {name:<40} {size:>7}  {_fmt_date(e.mtime)}")
        lines.append(f" {len(entries)} entries")
        return '\r'.join(lines) + '\r'

    def _cd(self, arg: str) -> str:
        if self._priv:
            if (arg or '').strip() in ('..', '/', '\\', ''):
                self._priv = False
                self._rel = ()
                return ' /\r'
            return ' # No such directory\r'
        call = self._mine()
        if call and (not self._rel or (arg or '').strip().startswith('/')) and _is_private_dir(arg):
            if not self._private_shown(call):
                return ' # No such directory\r'
            self._priv = True
            self._rel = ()
            return f" /{PRIVATE_DIR}\r"
        rel = self._area.cd(self._rel, arg)
        if rel is None or (call and rel and _is_private_dir(rel[0])):
            return ' # No such directory\r'
        self._rel = rel
        return f" {rel_text(rel)}\r"

    def _info(self, name: str) -> str:
        found = self._resolve(name) if name else None
        if found is None:
            return ' # No such file\r'
        e = found[2]
        return f" {e.name}\r Size: {e.size} bytes\r Date: {_fmt_date(e.mtime)}\r"

    def _new(self, days: str) -> str:
        try:
            d = max(1, min(365, int(days))) if days else 7
        except ValueError:
            d = 7
        call = self._mine()
        found = [(rel_text(rel).rstrip('/'), e) for rel, e in self._area.new_files(d, NEW_LIMIT)
                 if not (call and rel and _is_private_dir(rel[0]))]
        if call:
            since = time.time() - d * 86400
            found += [(f"/{PRIVATE_DIR}", e) for e in share_private.files(call) if e.mtime >= since]
            found.sort(key=lambda x: -x[1].mtime)
            found = found[:NEW_LIMIT]
        if not found:
            return f" # No new files in the last {d} days\r"
        lines = [f" New in the last {d} days:"]
        for where, e in found:
            lines.append(f" {(where + '/' + e.name)[:50]:<50} {_fmt_size(e.size):>7}  "
                         f"{_fmt_date(e.mtime)}")
        return '\r'.join(lines) + '\r'

    def _get(self, name: str, proto) -> str:
        if not name:
            return ' # File name missing\r'
        found = self._resolve(name)
        if found is None:
            return ' # No such file\r'
        area, rel, e = found
        conn = self._connection
        if getattr(conn, 'ft_obj', None) is not None:
            return ' # A transfer is running, try again later\r'
        if proto is None:
            proto = PROTO_DIDADIT if getattr(self._stat_identifier, 'didadit', False) else PROTO_AUTOBIN
        ft, problem = send_entry(area, rel, e, proto, conn, self._to_call_str)
        if ft is None:
            return f" # {problem}\r"
        return f" # Sending {e.name} ({e.size} bytes) with {proto}\r"

    # ---------------------------------------------------------------- uploads
    def _put(self, name: str, proto: str) -> str:
        cfg = _load_cfg()
        if not cfg.get('share_upload_enabled'):
            return ' # Uploads are not enabled\r'
        if not self._logged_in():
            return ' # Upload only after the login (SYS)\r'
        conn = self._connection
        if not hasattr(conn, 'ft_queue'):
            return ' # No file transfer on this connection\r'
        if getattr(conn, 'ft_obj', None) is not None or conn.ft_queue:
            return ' # A transfer is running, try again later\r'
        if name:
            from ax25.ax25_ft.ft_rx_guard import sanitize_filename
            if not sanitize_filename(name):
                return ' # Bad file name\r'
        grant, reason = share_upload.grant_upload(conn, self._to_call_str, cfg, name, proto)
        if grant is None:
            return f" # {reason}\r"
        how = PROTO_TEXT.get(proto, 'YAPP, AutoBIN or DIDADIT')
        logger.info(f"FT-SHARE: {self._to_call_str} may upload one file ({grant.max_bytes} bytes, "
                    f"{proto or 'any protocol'})")
        return (f" # Ready: send the file with {how} within {share_upload.GRANT_WAIT_S} s "
                f"(at most {grant.max_bytes // 1024} KB).\r"
                f" # It waits in the quarantine until the sysop releases it.\r")

    def _uploads(self, call: str) -> str:
        if self._file_sysop():
            found = share_upload.list_uploads(call or None)
        else:
            found = share_upload.list_uploads(self._to_call_str)
        if not found:
            return ' # No uploads waiting\r'
        lines = [' Uploads in the quarantine:']
        for folder, e in found[:100]:
            lines.append(f" {(folder + '/' + e.name)[:50]:<50} {_fmt_size(e.size):>7}  {_fmt_date(e.mtime)}")
        return '\r'.join(lines) + '\r'

    def _release(self, parts) -> str:
        if not self._file_sysop():
            return ' # Only for the file sysop (SYS login)\r'
        if len(parts) < 2:
            return ' # RELEASE <call> <file> [TO <call>]\r'
        if len(parts) >= 4 and parts[-2].upper() == 'TO':
            if not _load_cfg().get('share_private_enabled'):
                return ' # Private files are not enabled\r'
            target = share_upload.call_dir_name(parts[-1])
            ok, text = share_private.release_to(parts[0], self._rest(parts[1:-2]), target,
                                                    by=str(self._to_call_str or ''))
            if not ok:
                return f" # {text}\r"
            return f" # Released for {target} as {PRIVATE_DIR}/{text}\r"
        ok, text = share_upload.release(parts[0], self._rest(parts[1:]), self._area, self._rel)
        if not ok:
            return f" # {text}\r"
        return f" # Released as {rel_text(self._rel + (text,))}\r"

    def _udel(self, parts) -> str:
        if not parts:
            return ' # UDEL <file>\r'
        private, rest = _private_name(self._rest(parts))
        if private or self._priv or (len(parts) >= 3 and parts[0].upper() == PRIVATE_DIR):
            return self._udel_private(parts, rest if private else '')
        if self._file_sysop() and len(parts) >= 2 and share_upload.call_dir_name(parts[0]) \
                and share_upload.list_uploads(parts[0]):
            call, name = parts[0], self._rest(parts[1:])
        elif self._logged_in():
            call, name = self._to_call_str, self._rest(parts)
        else:
            return ' # Only after the login (SYS)\r'
        ok, text = share_upload.discard(call, name)
        return ' # Deleted\r' if ok else f" # {text}\r"

    def _udel_private(self, parts, name: str) -> str:
        """ UDEL PRIVAT/<file> (or UDEL <file> in PRIVAT/): own private file; UDEL PRIVAT <call> <file>: file sysop """
        if not name and not self._priv and parts[0].upper() == PRIVATE_DIR:
            if not self._file_sysop() or not _load_cfg().get('share_private_enabled'):
                return ' # Only for the file sysop (SYS login)\r'
            call, name = share_upload.call_dir_name(parts[1]), self._rest(parts[2:])
            if not call:
                return ' # UDEL PRIVAT <call> <file>\r'
        else:
            call = self._in_private() if self._priv else self._mine()
            if not call:
                return ' # No such file\r'
            name = name or self._rest(parts)
        ok, _text = share_private.discard(call, name, by=str(self._to_call_str or ''))
        return ' # Deleted\r' if ok else ' # No such file\r'

    # ------------------------------------------------------- PACSAT (PRIO 110)
    def _pacsat_call(self) -> str:
        """ the proven base call with the right pacsat_tx (explicit_only, after the login), '' otherwise """
        call = proven_call(self._cliMain, self._connection)
        if not call:
            return ''
        check = getattr(getattr(self._cliMain, 'rights_manager', None), 'is_cli_right', None)
        try:
            return call if callable(check) and check(self._connection.to_call_str, RIGHT_PACSAT_TX, True) is True \
                else ''
        except Exception as ex:
            logger.warning(f"FT-SHARE: rights check pacsat_tx failed: {type(ex).__name__}")
            return ''

    def _pacsat(self, parts) -> str:
        """ PACSAT <file> | PRIVAT/<file> | UPL/<file>: into the broadcast; PACSAT [LIST]; PACSAT DEL <name> """
        from ax25.ax25_ft.pacsat import pb_user
        sub = parts[0].upper() if parts else 'LIST'
        if sub == 'DEL' and len(parts) >= 2 and self._file_sysop():
            ok, text = pb_user.withdraw(self._to_call_str, self._rest(parts[1:]), sysop=True)
            return ' # Withdrawn\r' if ok else f" # {text}\r"
        call = self._pacsat_call()
        if not call:
            return ' # PACSAT: only with the right pacsat_tx after the login (SYS)\r'
        cfg = _load_cfg()
        if not cfg.get('pb_tx_enabled') or not cfg.get('pb_tx_ports'):
            return ' # PACSAT broadcast is not enabled\r'
        if sub in ('LIST', 'L') and len(parts) <= 1:
            mine = pb_user.files_of(call)
            if not mine:
                return ' # No broadcasts of yours\r'
            lines = [' Your PACSAT broadcasts:']
            for f in mine:
                lines.append(f" {f['name'][:50]:<50} {_fmt_size(f['size']):>7}  {_fmt_date(f['time'])}")
            return '\r'.join(lines) + '\r'
        if sub == 'DEL':
            if len(parts) < 2:
                return ' # PACSAT DEL <name>\r'
            ok, text = pb_user.withdraw(call, self._rest(parts[1:]))
            return ' # Withdrawn\r' if ok else f" # {text}\r"
        found = self._pacsat_source(call, self._rest(parts))
        if found is None:
            return ' # No such file\r'
        area, rel, e, origin = found
        limit = min(int(cfg.get('pb_tx_user_max_kb', 256)), int(cfg.get('pb_tx_max_size_kb', 2048))) * 1024
        if e.size > limit:
            return f" # File too large (limit {limit // 1024} KB)\r"
        try:
            with ShareOpener(area, rel, e).open() as fh:
                data = fh.read(limit + 1)
        except OSError as ex:
            logger.warning(f"FT-SHARE: PACSAT source not readable: {type(ex).__name__}")
            return ' # File cannot be read\r'
        ok, text = pb_user.put(call, e.name, data, cfg, origin)
        if not ok:
            return f" # {text}\r"
        return f" # In the PACSAT broadcast as {text} (withdraw: PACSAT DEL {text})\r"

    def _pacsat_source(self, call: str, name: str):
        """ (area, rel, Entry, origin) of a listed file: the area (current folder), PRIVAT/<file> or UPL/<file> (a
            complete upload of the own quarantine: listings never show partial files); None otherwise """
        text = (name or '').strip().replace('\\', '/')
        head, sep, rest = text.lstrip('/').partition('/')
        if sep and head.upper() == UPLOAD_PREFIX:
            qarea, e = share_upload._find(call, rest.strip())
            if e is None:
                return None
            return qarea, (share_upload.call_dir_name(call),), e, 'UPL'
        found = self._resolve(name)
        if found is None:
            return None
        area, rel, e = found
        where = f"/{PRIVATE_DIR}" if area is not self._area else rel_text(rel)
        return area, rel, e, f"FS:{where}"

    # ----------------------------------------------------------- CLI state 30
    def share_state(self):
        """ CLI state: input lines in file surf mode """
        if not self._raw_input:
            return ''
        text = self._raw_input.decode(self._get_encoding()[0], 'ignore')
        out = ''
        for line in text.replace('\n', '\r').split('\r'):
            line = line.strip()
            if not line:
                continue
            if line.startswith('//'):
                self._cliMain.set_input(line.encode(self._get_encoding()[0], 'ignore') + b'\r')
                ret = self._cliMain.exec_cmd()
                if ret:
                    out += ret
                if self._cliMain.state_index != self._own_state_id:
                    return out          # the command left the mode (C, CONV, QUIT ...)
                continue
            parts = line.split()
            if parts[0].upper() in LEAVE_CMDS:
                self._leave()
                return out + '\r # File area left\r' + self._cliMain.get_ts_prompt()
            problem = self._enabled()
            if problem:
                self._leave()
                return out + '\r' + problem + self._cliMain.get_ts_prompt()
            out += '\r' + self._do(parts[0], parts[1:])
        return out + self._prompt()

    def cleanup(self):
        self._rel = ()
        self._priv = False
        if self._connection is not None:
            share_upload.cancel_grant(self._connection)
        self._leave()
