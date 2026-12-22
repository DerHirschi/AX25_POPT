"""
Sysop commands DEBUG, DUMP and AUDIT of the PoPT CLI (PRIO 65 D3c / D2a, for evaluating live tests; sketches
DEV-Logs/berichte/SKIZZE_PRIO65_D3_STATIONSDEBUG.md and SKIZZE_PRIO65_STATIONSDUMP.md; AUDIT: U8, DEV-Statistik):

    DEBUG                      stations with the station debug on, and their minutes left
    DEBUG <call> ON [<min>]    station debug of call (at most 4 stations, at most 60 min, then off by itself)
    DEBUG <call> OFF
    DUMP                       snapshot of all ports and connections (numbers and states only)
    DUMP <call>                the connections of that call (without SSID: every SSID)
    AUDIT [n] [ALL|LOG|EV] [text]  the last n (20, at most 200) entries of the event list and the cleaned
                               log ring (core/statistics/audit_export.recent_lines): alarm and warn by
                               default, ALL with info, LOG only the log ring, EV only events; text filters

The work is done by the core of DEV-Logs (core/diag/station_debug.py, core/diag/station_dump.py): the
debug lines go to data/logs/station_debug.log only, never into the CLI, the main log or the log ring.

Only after the SYS login (CLI_SYSOP_ONLY_CMDS, no right instead of it); the handlers check again with
sysop_right() (fail closed). DUMP and AUDIT run in a helper thread (DUMP reads buffer lengths under their
locks, never in the port thread, sketch D2; AUDIT asks every statistics provider, some read files): they
answer at once, cron() sends the result when it is ready and the CLI is in the command state. One job at a
time per connection.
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
AUDIT_DEFAULT = 20
AUDIT_MAX = 200         # = audit_export.LINES_MAX
AUDIT_TEXT_MAX = 40     # characters of the search text


class CliCmdDiag(CliModulBase):
    # in no right level: DefaultCLI.get_allowed_cmds() adds them after the SYS login (CLI_SYSOP_ONLY_CMDS)
    CLI_CMDS = (
        CliCmd('DEBUG', 3, 'cmd_debug', short='Station debug (Sysop) [<call> ON [min]|OFF]',
               area='sysop', access=ACCESS_SYSOP, deny=(DENY_ALL,)),
        CliCmd('DUMP',  3, 'cmd_dump',  short='Station dump (Sysop) [<call>]',
               area='sysop', access=ACCESS_SYSOP, deny=(DENY_ALL,)),
        CliCmd('AUDIT', 2, 'cmd_audit', short='Events and log ring (Sysop) [n] [ALL|LOG|EV] [text]',
               area='sysop', access=ACCESS_SYSOP, deny=(DENY_ALL,)),
    )

    def __init__(self, cli_main):
        super().__init__(cli_main)
        self._lock = threading.Lock()
        self._job_thread = None         # DUMP / AUDIT helper thread
        self._job_text = None           # its ready text, sent by cron()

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
            lines.append(f' #   {call:<10} {(max(0, int(left)) + 59) // 60:>2} min left')    # rounded up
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
        if not self._start_job(self._dump_run, (call,), 'PoPT-CLI-Dump'):
            return self._out([' # DUMP: the last DUMP/AUDIT is still running'])
        logger.info(f'{self._logTag}DUMP {call or "all"} by {self._to_call_str}')
        return self._out([' # DUMP: taking the snapshot, the table follows'])

    def _start_job(self, target, args, name) -> bool:
        """ one DUMP/AUDIT helper thread per connection; False: the last one is not sent yet """
        with self._lock:
            running = self._job_thread is not None and self._job_thread.is_alive()
            if running or self._job_text is not None:
                return False
            self._job_thread = threading.Thread(target=target, args=args, name=name, daemon=True)
            self._job_thread.start()
        return True

    def _done(self, text: str):
        with self._lock:
            self._job_text = text

    def _dump_run(self, call: str):
        """ helper thread: the snapshot and its table (never raises) """
        try:
            from core.diag.station_dump import snapshot_all, format_text
            text = format_text(snapshot_all(self._popt_handler, call))
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('diag_cli_dump', type(ex).__name__),
                          f'CLI DUMP failed: {type(ex).__name__}', throttle=DIAG_CLI_LOG_THROTTLE)
            text = f' # DUMP failed ({type(ex).__name__})'
        self._done(text)

    # ---------------------------------------------------------------- AUDIT (U8, DEV-Statistik)
    AUDIT_SYNTAX = ' # Syntax: AUDIT [<1-200>] [ALL|LOG|EV] [<text>]'

    def cmd_audit(self):
        if not self._allowed():
            return self._out([' # AUDIT: SYS login first'])
        words = self._args()
        n, mode = AUDIT_DEFAULT, ''
        if words and words[0] and all('0' <= ch <= '9' for ch in words[0]):     # ASCII only, no '²'
            if not (len(words[0]) <= 3 and 0 < int(words[0]) <= AUDIT_MAX):
                return self._out([self.AUDIT_SYNTAX])
            n, words = int(words[0]), words[1:]
        if words and words[0].upper() in ('ALL', 'LOG', 'EV'):
            mode, words = words[0].upper(), words[1:]
        text = ''.join(ch for ch in ' '.join(words) if ch.isprintable())[:AUDIT_TEXT_MAX]
        if not self._start_job(self._audit_run, (n, mode, text), 'PoPT-CLI-Audit'):
            return self._out([' # AUDIT: the last DUMP/AUDIT is still running'])
        logger.info(f'{self._logTag}AUDIT {n} {mode or "-"} by {self._to_call_str}')
        return self._out([' # AUDIT: collecting, the list follows'])

    def _audit_run(self, n: int, mode: str, text: str):
        """ helper thread: recent_lines of DEV-Statistik (never raises) """
        try:
            from core.statistics import audit_export
            hub = getattr(self._popt_handler, 'get_statistics', lambda: None)()
            lines = []
            if hub is not None:
                kw = {'n': n, 'text': text}
                if mode == 'ALL':
                    kw['severities'] = ('alarm', 'warn', 'info')
                elif mode == 'LOG':
                    kw['area_ids'] = [audit_export.LOG_AREA]
                elif mode == 'EV':
                    kw['with_log'] = False
                lines = audit_export.recent_lines(hub, self._getTabStr_CLI, **kw)
            out = '\n'.join(lines) if lines else ' # ' + self._getTabStr_CLI('cli_no_data')
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('diag_cli_audit', type(ex).__name__),
                          f'CLI AUDIT failed: {type(ex).__name__}', throttle=DIAG_CLI_LOG_THROTTLE)
            out = f' # AUDIT failed ({type(ex).__name__})'
        self._done(out)

    def cron(self):
        """ from cliMain.cli_cron (the connection's thread): send a ready DUMP/AUDIT in the command state """
        if self._job_text is None:
            return
        if getattr(self._cliMain, 'state_index', None) != CMD_STATE:
            return
        with self._lock:
            text, self._job_text = self._job_text, None
        if text is None:
            return
        out = '\r' + str(text).replace('\r', '').replace('\n', '\r') + '\r'
        if getattr(self._cliMain, 'cli_name', '') != CLI_TYP_SYSOP:
            out += self._cliMain.get_ts_prompt()
        self._cliMain.send_output(out, env_vars=False)       # no $variables in station data

    def cleanup(self):
        """ connection gone: a DUMP/AUDIT still running is just not sent """
        with self._lock:
            self._job_text = None
