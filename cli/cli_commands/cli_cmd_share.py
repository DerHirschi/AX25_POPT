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
    HELP / ?           this help
    QUIT / EXIT / Q    leave the mode;  //<cmd> runs a normal CLI command

Read only; uploads come later (S5b, login only). Rights: the CLI right 'FS'. It is in the levels basic and
extended, not in the guest list: unknown stations (N54 guest) cannot use FS unless the sysop grants it
(decision DEV-Koordination, review R19e FT-S8).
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
from cfg.ft_cfg import SHARE_MAX_KB

PROTO_AUTOBIN, PROTO_YAPP, PROTO_DIDADIT = 'AutoBin', 'Yapp', 'DIDADIT'
GET_CMDS = {
    'GET': None,
    'BGET': PROTO_AUTOBIN, 'RPRG': PROTO_AUTOBIN,
    'YGET': PROTO_YAPP, 'RYAPP': PROTO_YAPP,
    'DGET': PROTO_DIDADIT,
}
LEAVE_CMDS = ('QUIT', 'EXIT', 'Q')
NEW_LIMIT = 30
_gets = {}          # base call -> [time of each GET] (all connections, rate limit)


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
            ' QUIT          leave          //<cmd>      CLI command\r')

    def __init__(self, cli_main, area=None):
        super().__init__(cli_main=cli_main)
        self._own_state_id = self.STATE_ID
        self._area = area or ShareArea()
        self._rel = ()
        self._prev_state = 1

    # ---------------------------------------------------------------- helpers
    def _prompt(self) -> str:
        return f"\rFS:{rel_text(self._rel)}>"

    def _enabled(self):
        """ '' or the reason why the area cannot be used """
        if not _load_cfg().get('share_enabled'):
            return ' # File area not enabled\r'
        if not self._area.available():
            return ' # File area not available\r'
        return ''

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
        if cmd in ('HELP', 'H', '?'):
            return self._cliMain.help_page('FS') or self.HELP
        return f" # Unknown command {safe_text(cmd)[:12]!r}, HELP for help\r"

    def _dir(self, sub: str) -> str:
        rel = self._rel
        if sub:
            rel = self._area.cd(rel, sub)
            if rel is None:
                return ' # No such directory\r'
        entries = self._area.listdir(rel)
        if entries is None:
            self._rel = ()
            return ' # Directory gone, back to /\r'
        if not entries:
            return f" {rel_text(rel)}: empty\r"
        lines = [f" {rel_text(rel)}:"]
        for e in entries:
            name = e.name if len(e.name) <= 40 else e.name[:39] + '~'
            size = '<DIR>' if e.is_dir else _fmt_size(e.size)
            lines.append(f" {name:<40} {size:>7}  {_fmt_date(e.mtime)}")
        lines.append(f" {len(entries)} entries")
        return '\r'.join(lines) + '\r'

    def _cd(self, arg: str) -> str:
        rel = self._area.cd(self._rel, arg)
        if rel is None:
            return ' # No such directory\r'
        self._rel = rel
        return f" {rel_text(rel)}\r"

    def _info(self, name: str) -> str:
        e = self._area.find_file(self._rel, name) if name else None
        if e is None:
            return ' # No such file\r'
        return f" {e.name}\r Size: {e.size} bytes\r Date: {_fmt_date(e.mtime)}\r"

    def _new(self, days: str) -> str:
        try:
            d = max(1, min(365, int(days))) if days else 7
        except ValueError:
            d = 7
        found = self._area.new_files(d, NEW_LIMIT)
        if not found:
            return f" # No new files in the last {d} days\r"
        lines = [f" New in the last {d} days:"]
        for rel, e in found:
            lines.append(f" {(rel_text(rel).rstrip('/') + '/' + e.name)[:50]:<50} {_fmt_size(e.size):>7}  "
                         f"{_fmt_date(e.mtime)}")
        return '\r'.join(lines) + '\r'

    def _get(self, name: str, proto) -> str:
        if not name:
            return ' # File name missing\r'
        e = self._area.find_file(self._rel, name)
        if e is None:
            return ' # No such file\r'
        cfg = _load_cfg()
        max_kb = min(cfg.get('share_max_file_kb') or SHARE_MAX_KB, SHARE_MAX_KB)
        if e.size > max_kb * 1024:
            return f" # File too large (limit {max_kb} KB)\r"
        if not e.size:
            return ' # File is empty\r'
        conn = self._connection
        if not hasattr(conn, 'ft_queue'):
            return ' # No file transfer on this connection\r'
        if getattr(conn, 'ft_obj', None) is not None or conn.ft_queue:
            return ' # A transfer is running, try again later\r'
        call = _base(self._to_call_str)
        now = time.time()
        for other in [c for c, ts in _gets.items() if not ts or now - ts[-1] >= 3600]:
            del _gets[other]            # older than an hour: forgotten (the dict does not grow)
        hist = [t for t in _gets.get(call, []) if now - t < 3600]
        if len(hist) >= cfg.get('share_gets_per_hour', 10):
            _gets[call] = hist
            return ' # Limit reached, try again later\r'
        if proto is None:
            proto = PROTO_DIDADIT if getattr(self._stat_identifier, 'didadit', False) else PROTO_AUTOBIN
        from ax25.ax25_ft.ax25FileTransfer import FileTransport
        ft = FileTransport(filename=e.path, protocol=proto, connection=conn, tx_wait=0, direction='TX',
                           opener=ShareOpener(self._area, self._rel, e), read_limit=max_kb * 1024)
        if ft.e:
            return ' # File cannot be read\r'
        ft.ft_init()
        hist.append(now)
        _gets[call] = hist
        conn.ft_queue.append(ft)
        logger.info(f"FT-SHARE: {self._to_call_str} fetches {rel_text(self._rel + (e.name,))!r} "
                    f"({e.size} bytes, {proto})")
        return f" # Sending {e.name} ({e.size} bytes) with {proto}\r"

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
        self._leave()
