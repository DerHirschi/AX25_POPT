"""
Sysop commands DEBUG and DUMP of the PoPT CLI (PRIO 65 D3c / D2a, for evaluating live tests; sketches
DEV-Logs/berichte/SKIZZE_PRIO65_D3_STATIONSDEBUG.md and SKIZZE_PRIO65_STATIONSDUMP.md):

    DEBUG                      stations with the station debug on, and their minutes left
    DEBUG <call> ON [<min>]    station debug of call (at most 4 stations, at most 60 min, then off by itself)
    DEBUG <call> OFF
    DUMP                       snapshot of all ports and connections (numbers and states only)
    DUMP <call>                the connections of that call (without SSID: every SSID)

The work is done by the core of DEV-Logs (core/diag/station_debug.py, core/diag/station_dump.py): the
debug lines go to data/logs/station_debug.log only, never into the CLI, the main log or the log ring.

Only after the SYS login (CLI_SYSOP_ONLY_CMDS, no right instead of it); the handlers check again with
sysop_right() (fail closed). DUMP takes its snapshot in a helper thread (it reads buffer lengths under
their locks, never in the port thread, sketch D2): it answers at once, cron() sends the table when it is
ready and the CLI is in the command state. One DUMP at a time per connection.
"""
import logging
import threading

from cfg.constant import CLI_TYP_SYSOP
from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger
from cli.cli_help.registry import ACCESS_SYSOP, DENY_ALL, CliCmd
from cli.cli_modulBase import CliModulBase

DIAG_CLI_LOG_THROTTLE = Throttle()
CMD_STATE = 1           # CLI command state: only there the ready dump is sent
MIN_DIGITS = 2          # DEBUG <call> ON <min>: 1 ... 60 (the core clamps)


class CliCmdDiag(CliModulBase):
    # in no right level: DefaultCLI.get_allowed_cmds() adds them after the SYS login (CLI_SYSOP_ONLY_CMDS)
    CLI_CMDS = (
        CliCmd('DEBUG', 3, 'cmd_debug', short='Station debug (Sysop) [<call> ON [min]|OFF]',
               area='sysop', access=ACCESS_SYSOP, deny=(DENY_ALL,)),
        CliCmd('DUMP',  3, 'cmd_dump',  short='Station dump (Sysop) [<call>]',
               area='sysop', access=ACCESS_SYSOP, deny=(DENY_ALL,)),
    )

    def __init__(self, cli_main):
        super().__init__(cli_main)
        self._lock = threading.Lock()
        self._dump_thread = None
        self._dump_text = None          # ready table, sent by cron()

    # ---------------------------------------------------------------- helpers
    def _allowed(self) -> bool:
        check = getattr(self._cliMain, 'sysop_right', None)
        if not callable(check):
            return False
        try:
            return check() is True          # SYS login only
        except Exception as ex:             # fail closed
            log_throttled(logger, logging.ERROR, ('diag_cli_right', type(ex).__name__),
                          f'CLI DEBUG/DUMP: rights check failed: {type(ex).__name__}', throttle=DIAG_CLI_LOG_THROTTLE)
            return False

    def _args(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).replace('\r', ' ').replace('\n', ' ').split()
        return words

    @staticmethod
    def _out(lines) -> str:
        return '\r' + '\r'.join(lines) + '\r'

    # ---------------------------------------------------------------- DEBUG (D3c)
    DEBUG_SYNTAX = ' # Syntax: DEBUG [<call> ON [<1-60 min>] | <call> OFF]'

    def cmd_debug(self):
        if not self._allowed():
            return self._out([' # DEBUG: SYS login first'])
        from core.diag.station_debug import STATION_DEBUG, MAX_MINUTES, clean_call
        words = self._args()
        if not words or (len(words) == 1 and words[0].upper() == 'LIST'):
            return self._debug_list(STATION_DEBUG.active())
        if len(words) not in (2, 3):
            return self._out([self.DEBUG_SYNTAX])
        call, what = clean_call(words[0]), words[1].upper()
        if not call or call != words[0].upper() or what not in ('ON', 'OFF') or (what == 'OFF' and len(words) == 3):
            return self._out([self.DEBUG_SYNTAX])
        if what == 'OFF':
            done = STATION_DEBUG.off(call, self._popt_handler)
            logger.info(f'{self._logTag}DEBUG {call} OFF by {self._to_call_str}')
            return self._out([f' # Station debug {call}: ' + ('off' if done else 'was not on')])
        minutes = MAX_MINUTES
        if len(words) == 3:
            word = words[2]
            if not (0 < len(word) <= MIN_DIGITS and all('0' <= ch <= '9' for ch in word)) or int(word) < 1:
                return self._out([self.DEBUG_SYNTAX])
            minutes = min(int(word), MAX_MINUTES)
        ok, text = STATION_DEBUG.on(call, self._popt_handler, minutes=minutes)
        logger.info(f'{self._logTag}DEBUG {call} ON {minutes} by {self._to_call_str}: {"ok" if ok else "refused"}')
        if not ok:
            return self._out([f' # Station debug {call} not switched on: {text}'])
        return self._out([f' # Station debug: {text}', ' # File: data/logs/station_debug.log (sysop only)'])

    @staticmethod
    def _debug_list(active: dict) -> str:
        if not active:
            return '\r # Station debug: off for all stations\r'
        lines = [' # Station debug on:']
        for call, left in sorted(active.items()):
            lines.append(f' #   {call:<10} {max(0, int(left)) // 60:>2} min left')
        return '\r' + '\r'.join(lines) + '\r'

    # ---------------------------------------------------------------- DUMP (D2a)
    def cmd_dump(self):
        if not self._allowed():
            return self._out([' # DUMP: SYS login first'])
        from core.diag.station_debug import clean_call
        words = self._args()
        if len(words) > 1:
            return self._out([' # Syntax: DUMP [<call>]'])
        call = ''
        if words:
            call = clean_call(words[0])
            if not call or call != words[0].upper():
                return self._out([' # Syntax: DUMP [<call>]'])
        with self._lock:
            running = self._dump_thread is not None and self._dump_thread.is_alive()
            if running or self._dump_text is not None:
                return self._out([' # DUMP: the last one is still running'])
            self._dump_thread = threading.Thread(target=self._dump_run, args=(call,), name='PoPT-CLI-Dump',
                                                 daemon=True)
            self._dump_thread.start()
        logger.info(f'{self._logTag}DUMP {call or "all"} by {self._to_call_str}')
        return self._out([' # DUMP: taking the snapshot, the table follows'])

    def _dump_run(self, call: str):
        """ helper thread: the snapshot and its table (never raises) """
        try:
            from core.diag.station_dump import snapshot_all, format_text
            text = format_text(snapshot_all(self._popt_handler, call))
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('diag_cli_dump', type(ex).__name__),
                          f'CLI DUMP failed: {type(ex).__name__}', throttle=DIAG_CLI_LOG_THROTTLE)
            text = f' # DUMP failed ({type(ex).__name__})'
        with self._lock:
            self._dump_text = text

    def cron(self):
        """ from cliMain.cli_cron (the connection's thread): send a ready dump in the command state """
        if self._dump_text is None:
            return
        if getattr(self._cliMain, 'state_index', None) != CMD_STATE:
            return
        with self._lock:
            text, self._dump_text = self._dump_text, None
        if text is None:
            return
        out = '\r' + str(text).replace('\r', '').replace('\n', '\r') + '\r'
        if getattr(self._cliMain, 'cli_name', '') != CLI_TYP_SYSOP:
            out += self._cliMain.get_ts_prompt()
        self._cliMain.send_output(out, env_vars=False)       # no $variables in station data

    def cleanup(self):
        """ connection gone: a dump still running is just not sent """
        with self._lock:
            self._dump_text = None
