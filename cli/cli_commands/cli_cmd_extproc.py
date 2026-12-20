"""
External programs command of the PoPT node CLI (DEV-Direwolf S5, P-11, CLI>DIREWOLF-1).
Sysop only (SYS login), every sub command including the list:

    EXTPROC                       all managed programs (state, PID, uptime, restarts)
    EXTPROC <name>                one program
    EXTPROC START|STOP|RESTART <name>

Only start/stop/restart by name: paths, arguments and settings are never shown nor
changed here. The action runs in a worker thread (core/ext_process/remote.py), the
answer comes at once, the result shows in the next status.
"""
from cli.cli_modulBase import CliModulBase
from cli.cli_help.registry import CliCmd, ACCESS_SYSOP, DENY_ALL
from core.ext_process.remote import (format_status_lines, get_remote, RESULT_BUSY, RESULT_NO_MGR,
                                     RESULT_STARTED)

_ACTION_WORDS = {
    'START': ('start', 'Starting'),
    'STOP': ('stop', 'Stopping'),
    'RESTART': ('restart', 'Restarting'),
}


def remote_of(popt_handler):
    get = getattr(popt_handler, 'get_ext_process', None)
    try:
        manager = get() if callable(get) else None
    except Exception:
        manager = None
    return get_remote(manager)


class CliCmdExtProc(CliModulBase):
    # EXTPROC is in no right level: NodeCLI.get_allowed_cmds() adds it after the SYS login (DEV-CLI).
    CLI_CMDS = (
        CliCmd('EXTPROC', 4, 'cmd_extproc', short='External programs (Sysop) [START|STOP|RESTART <name>]',
               area='sysop', access=ACCESS_SYSOP, log_args='none', deny=(DENY_ALL,)),
    )

    def _args(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).replace('\r', '').split()
        return words

    def cmd_extproc(self):
        if not getattr(self._cliMain, 'is_sysop_login', False):
            return '\r # Sysop login (SYS) required\r'
        rem = remote_of(self._popt_handler)
        if not rem.available:
            return '\r # No external programs\r'
        words = self._args()
        if not words:
            return self._lines(format_status_lines(rem.list_status(), width=78))
        act = _ACTION_WORDS.get(words[0].upper())
        if act is None:
            if len(words) > 1:
                return '\r # EXTPROC [START|STOP|RESTART] <name>\r'
            name = rem.resolve_name(words[0])
            if name is None:
                return '\r # Unknown program\r'
            return self._lines(format_status_lines([rem.status(name)], width=78))
        if len(words) != 2:
            return f'\r # EXTPROC {words[0].upper()} <name>\r'
        name = rem.resolve_name(words[1])
        if name is None:
            return '\r # Unknown program\r'
        action, verb = act
        res = rem.control(action, name)
        if res == RESULT_STARTED:
            return f'\r # {verb} {name} ...\r'
        if res == RESULT_BUSY:
            return f'\r # {name}: an action is still running, try again later\r'
        if res == RESULT_NO_MGR:
            return '\r # No external programs\r'
        return '\r # Unknown program\r'

    @staticmethod
    def _lines(lines) -> str:
        return '\r' + '\r'.join(' ' + ln for ln in lines) + '\r'
