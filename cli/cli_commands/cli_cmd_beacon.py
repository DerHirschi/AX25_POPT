"""
CLI command BEACON like TNN (PRIO 9 E3, SKIZZE_PRIO9_CLI.md §4, decision DEV-Koordination), on the Tk-free
beacon API of DEV-Scheduler (schedule/beacon_api.py):

    BEACON                              all beacons: nr, port, destination, via, interval, on/off, text (cut)
    BEACON <nr>                         one beacon with its whole text
    BEACON <port> <min> <dest> [via..]  new text beacon; the CLI then asks for the text (one line)
    BEACON <nr> TEXT <text>             new text        BEACON <nr> ON|OFF    switch on / off
    BEACON <nr> DEL [J|Y]               delete (without J/Y only the question)

Short form BE like TNN (BELL is BEL). Reading is for everybody (TNN); file and MH beacons show as (File) / (MH),
never with a file name. Writing needs the SYS login, or the function right beacon_sysop (DEV-Rechte, ex works
nobody) for a proven call (call_unproven() is False), fail closed. The sender of a new beacon is the first
station call of its port (beacon_api.own_call_of_port, like TNN); the text is at most TEXT_MAX characters of
7-bit text (the $ variables of the beacon settings work as there). Every write: beacon_api (read-modify-write
under its lock, B1/B3), then beacon_api.apply(core) and a log line with the call.
Limits of the CLI (SECURITY>CLI-16 S1, decision DEV-Koordination KOORDINATION>CLI-65; the GUI stays free): the
interval of a new beacon is whole minutes INTERVAL_MIN..INTERVAL_MAX, and at most CLI_PER_PORT beacons made in
the CLI per port, all callers together (origin 'cli:<CALL>'; beacon_api counts and creates in one step with
origin_prefix/origin_max); constants, never lower from the CLI.
"""
import logging

from cfg.log_helpers import log_throttled
from cli.cli_call_ok import call_ok
from cli.cli_help.registry import CliCmd
from cli.cli_modulBase import CliModulBase

logger = logging.getLogger(__name__)

RIGHT_WRITE = 'beacon_sysop'
TEXT_MAX = 79               # characters of a beacon text entered in the CLI
BEACON_TEXT_STATE = 12      # CLI state: the next line is the text of the new beacon (11 = TALK)
YES = ('J', 'Y')
CHANGE_WORDS = ('TEXT', 'ON', 'OFF', 'AN', 'AUS', 'DEL', 'DELETE', 'LOESCHEN')
CMD_STATE = 1
INTERVAL_MIN = 10           # minutes: a new beacon from the CLI at most every 10 min
INTERVAL_MAX = 1440         # minutes: once a day
CLI_PER_PORT = 3            # beacons made in the CLI per port
ORIGIN_PREFIX = 'cli:'      # beacon_api origin of a beacon made in the CLI: 'cli:<CALL>'; the limit counts the prefix


def _clean(text) -> str:
    """ one output line: control characters become blanks """
    return ''.join(ch if ch >= ' ' and ch != '\x7f' else ' ' for ch in str(text or ''))


def _cut(text, width: int) -> str:
    text = ' '.join(_clean(text).split())
    return text if len(text) <= width else text[:max(0, width - 1)] + '~'


def text_ok(text: str) -> bool:
    return 0 < len(text) <= TEXT_MAX and all(' ' <= ch <= '~' for ch in text)


def _api():
    from schedule import beacon_api       # late: beacon_api -> BeaconTask -> cli.StringVARS (import cycle)
    return beacon_api


class CliCmdBeacon(CliModulBase):
    CLI_CMDS = (
        CliCmd('BEACON', 2, 'cmd_beacon', short='Beacons like TNN: list, show; sysop: new, text, on/off, delete',
               area='node', deny=('BOX', 'MCAST')),        # 2: 'BE' is BEACON like TNN (PRIO 9 E3), BELL is BEL
    )

    def __init__(self, cli_main):
        super().__init__(cli_main)
        self._own_state_id = BEACON_TEXT_STATE
        self._pending = None            # arguments of a new beacon waiting for its text
        self._del_seen = {}             # nr -> fingerprint of the beacon shown at 'DEL' (NIT 3)

    # ------------------------------------------------------------ helpers
    def _t(self, key: str, *values) -> str:
        text = self._getTabStr_CLI(key)
        return text.format(*values) if values else text

    def _msg(self, key: str, *values) -> str:
        return '\r # ' + self._t(key, *values) + '\r'

    def _words(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).split()
        return words

    def _call(self) -> str:
        return str(self._to_call_str or '').strip().upper()

    def _is_sys(self) -> bool:
        """ The station sysop (SYS on the level admin, E12.08) - SYS on guest, basic or extended
            is no sysop: those need beacon_sysop like without SYS. Fail closed. """
        try:
            return self._cliMain.is_sysop_login is True
        except Exception:
            return False

    def _write_ok(self) -> bool:
        """ SYS, or beacon_sysop for a proven call (RECHTE>CLI-6, like SCHED T/S/R). Fail closed. """
        try:
            if self._is_sys():
                return True
            if self._cliMain.sysop_right(RIGHT_WRITE) is not True:
                return False
            return self._cliMain.call_unproven() is False
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('beacon_right', type(ex).__name__),
                          f'{self._logTag}BEACON right not readable ({type(ex).__name__}), refused')
            return False

    def _port_ids(self) -> list:
        try:
            return list(self._popt_handler.get_all_port_ids())
        except Exception:
            return []

    def _apply(self):
        try:
            _api().apply(self._popt_handler)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('beacon_apply', type(ex).__name__),
                          f'{self._logTag}BEACON apply: {type(ex).__name__}')

    @staticmethod
    def _cli_count(port: int) -> int:
        return _api().count_origin(port_id=port, prefix=ORIGIN_PREFIX)

    def _errors(self, errs) -> str:
        texts = _api().ERRORS
        return self._msg('cli_bc_refused', '; '.join(texts.get(e, e) for e in errs))

    def _usage(self) -> str:
        return self._msg('cli_bc_usage')

    def _log(self, what: str):
        logger.info(f'{self._logTag}BEACON {what} by {self._call() or "?"}')

    # ------------------------------------------------------------ reading
    def _row(self, b: dict) -> str:
        api = _api()
        via = ','.join(b.get('via_calls') or []) or '-'
        on = self._t('cli_bc_on') if b.get('is_enabled') else self._t('cli_bc_off')
        typ = b.get('typ')
        text = '(File)' if typ == 'File' else '(MH)' if typ == 'MH' else b.get('text')
        try:
            interval = f'{float(api.repeat_min(b)):g}'
        except (TypeError, ValueError):
            interval = '?'
        return (f"{b.get('nr', 0):>3} {_cut(b.get('port_id'), 4):>4} {_cut(b.get('dest_call'), 9):<9} "
                f"{_cut(via, 18):<18} {_cut(interval, 5):>5} {_cut(on, 4):<4} {_cut(text, 30)}")

    def _head(self) -> str:
        return '  ' + _cut(self._t('cli_bc_cols'), 76)

    def _list(self) -> str:
        beacons = _api().list_beacons()
        if not beacons:
            return self._msg('cli_bc_none')
        return '\r' + ''.join(line + '\r' for line in [self._head()] + [self._row(b) for b in beacons])

    def _show(self, nr: int) -> str:
        b = _api().get(nr)
        if b is None:
            return self._msg('cli_bc_nr', nr)
        lines = [self._head(), self._row(b), f"  {self._t('cli_bc_from')}: {_cut(b.get('own_call'), 12)}"]
        if b.get('typ') == 'Text':
            text = ' '.join(_clean(b.get('text')).split())
            while text:
                lines.append('  ' + text[:76])
                text = text[76:]
        return '\r' + ''.join(line + '\r' for line in lines)

    # ------------------------------------------------------------ command
    def cmd_beacon(self):
        words = self._words()
        if not words:
            return self._list()
        nr = int(words[0]) if words[0].isdigit() and words[0].isascii() and len(words[0]) <= 3 else None
        if nr is None:
            return self._usage()
        if len(words) == 1:
            return self._show(nr)
        if not self._write_ok():
            log_throttled(logger, logging.WARNING, ('beacon_denied', self._call()),
                          f'{self._logTag}BEACON change refused for {self._call() or "?"}: no {RIGHT_WRITE}')
            return self._msg('cli_sched_right', RIGHT_WRITE)
        sub = words[1].upper()
        if sub in CHANGE_WORDS and not self._may_change(nr):
            return self._msg('cli_bc_gui_only', nr)
        if sub == 'TEXT' and len(words) >= 3:
            return self._set_text(nr, ' '.join(words[2:]))
        if sub in ('ON', 'OFF', 'AN', 'AUS') and len(words) == 2:
            return self._set_enabled(nr, sub in ('ON', 'AN'))
        if sub in ('DEL', 'DELETE', 'LOESCHEN') and len(words) in (2, 3):
            return self._delete(nr, words[2].upper() if len(words) == 3 else '')
        if len(words) >= 3:
            return self._new(nr, words[1], words[2], words[3:])
        return self._usage()

    def _set_text(self, nr: int, text: str) -> str:
        if not text_ok(text):
            return self._msg('cli_bc_text_bad', TEXT_MAX)
        ok, errs = _api().update(nr, text=text)
        if not ok:
            return self._errors(errs) if errs != ['nr'] else self._msg('cli_bc_nr', nr)
        self._log(f'{nr} TEXT')
        self._apply()
        return self._msg('cli_bc_changed', nr)

    def _may_change(self, nr: int) -> bool:
        """ SECURITY>CLI-19 SOLL 2: without SYS only beacons made in the CLI (origin 'cli:...'); the beacons
            of the GUI stay the sysop's. A number without a beacon passes (the command answers 'no beacon'). """
        if self._is_sys():
            return True
        b = _api().get(nr)
        return b is None or str(b.get('origin') or '').startswith(ORIGIN_PREFIX)

    def _set_enabled(self, nr: int, on: bool) -> str:
        if on:              # SOLL 2: ON never starts a beacon faster than the CLI may set (GUI draft 0.05 min)
            b = _api().get(nr)
            rep = _api().repeat_min(b) if b is not None else INTERVAL_MIN
            if not isinstance(rep, (int, float)) or not INTERVAL_MIN <= rep:
                return self._msg('cli_bc_interval', INTERVAL_MIN, INTERVAL_MAX)
        ok, errs = _api().set_enabled(nr, on)
        if not ok:
            return self._msg('cli_bc_nr', nr)
        self._log(f'{nr} {"ON" if on else "OFF"}')
        self._apply()
        return self._msg('cli_bc_changed', nr)

    @staticmethod
    def _fingerprint(b: dict) -> tuple:
        return (b.get('port_id'), str(b.get('typ') or ''), str(b.get('own_call') or ''), str(b.get('dest_call') or ''),
                tuple(b.get('via_calls') or ()), str(b.get('text') or ''), str(b.get('text_filename') or ''),
                str(b.get('origin') or ''))

    def _delete(self, nr: int, confirm: str) -> str:
        api = _api()
        with api.LOCK:      # NIT 3: the beacon shown is the one deleted, even if an earlier one went meanwhile
            b = api.get(nr)
            if b is None:
                return self._msg('cli_bc_nr', nr)
            seen = self._del_seen.pop(nr, None)
            if confirm not in YES or (seen is not None and seen != self._fingerprint(b)):
                self._del_seen[nr] = self._fingerprint(b)
                return '\r' + self._row(b) + '\r' + self._msg('cli_bc_confirm', nr)[1:]
            ok, _errs = api.delete(nr)
        if not ok:
            return self._msg('cli_bc_nr', nr)
        self._log(f'{nr} DEL')
        self._apply()
        return self._msg('cli_bc_deleted', nr)

    # ------------------------------------------------------------ new beacon: arguments, then the text line
    def _new(self, port: int, minutes: str, dest: str, vias: list) -> str:
        api = _api()
        bad = next((call for call in [dest] + list(vias) if not call_ok(str(call).upper())), None)
        if bad is not None:         # SOLL 1: ASCII calls only (MD1ÄB, MD1², fullwidth never reach the API)
            return self._msg('cli_bc_bad_call', _cut(bad, 12))
        interval = int(minutes) if minutes.isdigit() and minutes.isascii() and len(minutes) <= 4 else 0
        if not INTERVAL_MIN <= interval <= INTERVAL_MAX:        # no 0.05, nan, inf (SECURITY>CLI-16 S1)
            return self._msg('cli_bc_interval', INTERVAL_MIN, INTERVAL_MAX)
        if self._cli_count(port) >= CLI_PER_PORT:
            return self._msg('cli_bc_too_many', CLI_PER_PORT, port)
        try:
            from cfg.popt_config import POPT_CFG
            own = api.own_call_of_port(POPT_CFG.get_port_CFG_fm_id(port))
        except Exception:
            own = 'NOCALL'
        draft = dict(port_id=port, repeat_min=interval, dest_call=dest, via_calls=list(vias), own_call=own)
        beacon = dict(port_id=port, dest_call=dest, via_calls=list(vias), own_call=own, typ='Text', text='x',
                      scheduler_cfg=dict(repeat_min=interval))
        errs = api.check(beacon, self._port_ids())
        if errs:
            return self._errors(errs)
        self._pending = draft
        cli = self._cliMain
        cli._StateManager.add_state(BEACON_TEXT_STATE, self.text_state)
        cli.change_cli_state(BEACON_TEXT_STATE)
        return self._msg('cli_bc_text_ask', TEXT_MAX)

    def text_state(self):
        """ CLI state after BEACON <port> <min> <dest>: this line is the text; empty = cancel """
        draft, self._pending = self._pending, None
        self._cliMain.change_cli_state(CMD_STATE)
        line = (self._raw_input or b'').decode(self._get_encoding()[0], 'ignore')
        text = line.replace('\n', '\r').split('\r')[0].strip()
        if draft is None or not text:
            return self._msg('cli_bc_cancel') + self._get_ts_prompt()
        if not text_ok(text):
            return self._msg('cli_bc_text_bad', TEXT_MAX) + self._get_ts_prompt()
        if not self._write_ok():                        # the right may have gone meanwhile
            return self._msg('cli_sched_right', RIGHT_WRITE) + self._get_ts_prompt()
        ok, res = _api().create(text=text, port_ids=self._port_ids(), origin=ORIGIN_PREFIX + self._call(),
                                origin_prefix=ORIGIN_PREFIX, origin_max=CLI_PER_PORT, **draft)
        if not ok and 'origin_max' in res:          # counted and refused in one step under the beacon_api lock
            return self._msg('cli_bc_too_many', CLI_PER_PORT, draft['port_id']) + self._get_ts_prompt()
        if not ok:
            return self._errors(res) + self._get_ts_prompt()
        self._log(f'{res} NEW port {draft["port_id"]} to {draft["dest_call"]}')
        self._apply()
        return self._msg('cli_bc_created', res) + self._get_ts_prompt()
