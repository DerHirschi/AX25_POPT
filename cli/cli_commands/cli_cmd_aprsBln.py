"""
APRS bulletins at the node and BBS prompt (N128, doc/protokolle/aprs_bulletins.md 6):

    ABLN                    the board, newest first, at most 20 lines
    ABLN <n>                more lines (1..100)
    ABLN G <group>          only group bulletins of <group>
    ABLN A                  only announcements
    ABLN <call>             only lines of <call> (base call, any SSID)
    ABLN MY                 own lines of the caller (proven call)
    ABTX                    own lines with state, ports, time left
    ABTX <id>[<group>] <text> [/H<hours>]   start, or change the text of an own active line
    ABTX STOP <id>[<group>] / ABTX DEL <id>[<group>]

Reading never changes a read mark and shows every text from the air through safe_text. Sending goes only through
the core (AprsStation.bln, ax25aprs/aprs_bln_core.py), which checks 6.3 and 6.4 itself; this module only reads
the connection (proven call, user_may_send) and formats the answers (at most 79 characters a row).
"""
import time

from cfg.log_helpers import safe_text
from cli.cli_help.registry import CliCmd
from cli.cli_modulBase import CliModulBase

ROW_MAX = 79
LIST_DEFAULT = 20
LIST_MAX = 100
# GCV-95 (blackbox E10.38): reason of the core -> key of the string table (cfg/string_tab_aprs.py), the answer
# comes in the language of the station
_REASONS = {
    'off': 'abln_r_off',
    'locked': 'abln_r_locked',
    'unproven': 'abln_r_unproven',
    'call': 'abln_r_call',
    'own call': 'abln_r_own_call',
    'blocked': 'abln_r_blocked',
    'not allowed': 'abln_r_blocked',
    'no port': 'abln_r_no_port',
    'limit user': 'abln_r_limit_user',
    'limit day': 'abln_r_limit_day',
    'limit changes': 'abln_r_limit_changes',
    'limit station': 'abln_r_limit_station',
    'no line': 'abln_r_no_line',
    'active': 'abln_r_active',
    # parse_id (A9): a wrong id names the rule, not only 'refused'
    'invalid id': 'abln_r_invalid_id',
    'group only after a digit id': 'abln_r_group_digit',
    'group needs a letter': 'abln_r_group_letter',
}


def _user_may_send(conn, port_id) -> bool:
    # late import: cli <-> ax25 ports import cycle (as ACHAT)
    from ax25.ax25_ports.telnet.config import user_may_send
    return user_may_send(conn, port_id)


def _reason(text: str, tab=None) -> str:
    """ the core's reason in the station's language; tab(key) = the CLI's string table (English without one) """
    if tab is None:
        from fnc.str_fnc import get_strTab
        tab = lambda key: get_strTab(key, 1)      # noqa: E731
    text = str(text)
    if text.startswith('text: '):
        return tab('abln_r_text').format(text[6:])
    return tab(_REASONS.get(text, 'abln_r_refused'))


def _when(stamp, now=None) -> str:
    """ HH:MM of today, else dd.mm. """
    if hasattr(stamp, 'timestamp'):
        try:
            stamp = stamp.timestamp()
        except (OverflowError, OSError, ValueError):
            return '--:--'
    if not isinstance(stamp, (int, float)) or isinstance(stamp, bool):
        return '--:--'
    now = time.time() if now is None else now
    if time.localtime(stamp)[:3] == time.localtime(now)[:3]:
        return time.strftime('%H:%M', time.localtime(stamp))
    return time.strftime('%d.%m', time.localtime(stamp))


def wrap_row(head: str, text: str, width: int = ROW_MAX) -> list:
    """ one board row: head + text, a longer text goes on indented rows; a word longer than a row is broken
    over rows, never cut (spec 6.1, A3) """
    pad = ' ' * len(head)
    room = max(1, width - len(pad))
    words = []
    for word in text.split(' '):
        words += [word[i:i + room] for i in range(0, len(word), room)] or ['']
    rows, line = [], head
    for word in words:
        if len(line) + len(word) + (0 if line in (head, pad) else 1) > width and line not in (head, pad):
            rows.append(line.rstrip())
            line = pad
        line += ('' if line in (head, pad) else ' ') + word
    rows.append(line.rstrip())
    return rows


def board_rows(lines, now=None) -> list:
    out = []
    for pack in lines:
        bln = safe_text(pack.get('bln_id') or '', 11)
        head = f"{_when(pack.get('last_rx') or pack.get('rx_time'), now):5} {safe_text(pack.get('from', ''), 9):9} {bln:10} "
        out += wrap_row(head, safe_text(pack.get('message_text', ''), 67))
    return out


def _ascii_num(word: str) -> bool:
    """ only 0-9: str.isdigit() also takes Unicode digits like '\u00b2', int() then raises (Security N128 SOLL 1) """
    return bool(word) and word.isascii() and word.isdigit()


def board_filter(lines, words, groups=frozenset(), wanted=None) -> tuple:
    """ ABLN arguments -> (selected lines newest first, count, error) """
    count, group, ann, call = LIST_DEFAULT, None, False, None
    rest = [w.upper() for w in words]
    if rest and _ascii_num(rest[0]):
        count = int(rest.pop(0))
        if not 1 <= count <= LIST_MAX:
            return [], 0, f'ABLN <n>: 1..{LIST_MAX}'
    if rest:
        if rest[0] == 'G' and len(rest) == 2:
            group = rest[1]
        elif rest == ['A']:
            ann = True
        elif len(rest) == 1:
            call = rest[0].split('-')[0]
        else:
            return [], 0, 'Syntax: ABLN [n] [G <group> | A | <call> | MY]'
    picked = []
    for pack in lines:
        bln = str(pack.get('bln_id') or '').upper()
        if group is not None:
            if bln[4:] != group or not _ascii_num(bln[3:4]):
                continue
        else:
            if ann and pack.get('format') != 'announcement':
                continue
            if call is not None and str(pack.get('from', '')).upper().split('-')[0] != call:
                continue
            if wanted is not None and not wanted(pack, groups):     # spec 6.1: only G shows any group (A11)
                continue
        picked.append(pack)
    picked.sort(key=lambda p: _epoch(p.get('last_rx') or p.get('rx_time')), reverse=True)
    return picked[:count], count, ''


def _epoch(value) -> float:
    if hasattr(value, 'timestamp'):
        try:
            return float(value.timestamp())
        except (OverflowError, OSError, ValueError):
            return 0.0
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


class CliCmdAprsBln(CliModulBase):
    CLI_CMDS = (
        CliCmd('ABLN', 4, 'cmd_abln', short_key='cmd_help_abln', area='aprs', deny=('USER', 'MCAST')),
        CliCmd('ABTX', 4, 'cmd_abtx', short_key='cmd_help_abtx', area='aprs', deny=('USER', 'MCAST')),
    )

    def __init__(self, cli_main):
        super().__init__(cli_main=cli_main)

    # ---- helpers ---------------------------------------------------------
    def _words(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).replace('\r', ' ').split()
        return words

    def _aprs(self):
        getter = getattr(self._popt_handler, 'get_aprs_ais', None)
        return getter() if callable(getter) else None

    def _proven(self) -> bool:
        try:
            return self._cliMain.call_unproven() is False
        except Exception:       # noqa: BLE001 - unknown: not proven (fail closed)
            return False

    def _conn_typ(self) -> str:
        return str(getattr(self._connection, 'cli_type', '') or self._cliMain.cli_name)[:12]

    @staticmethod
    def _out(rows) -> str:
        return '\r' + '\r'.join(rows) + '\r\r'

    # ---- ABLN ------------------------------------------------------------
    def cmd_abln(self):
        words = self._words()
        aprs = self._aprs()
        if aprs is None or not hasattr(aprs, 'aprs_sms'):
            return self._out([' # ' + self._getTabStr_CLI('abln_not_running')])
        if [w.upper() for w in words] == ['MY']:
            return self._my_lines(aprs)
        from ax25aprs.aprs_msg_store import bln_groups, bulletin_wanted
        lines = list(aprs.aprs_sms.aprs_msg_pool.get('bulletin', []) or [])
        picked, _count, error = board_filter(lines, words, bln_groups(), bulletin_wanted)
        if error:
            return self._out([' # ' + error])
        if not picked:
            return self._out([' # ' + self._getTabStr_CLI('abln_no_bulletins')])
        return self._out(board_rows(picked))

    def _my_lines(self, aprs):
        if not self._proven():
            return self._out([' # ' + self._getTabStr_CLI('abln_r_unproven')])
        service = getattr(aprs, 'bln', None)
        if service is None:
            return self._out([' # ' + self._getTabStr_CLI('abln_not_available')])
        rows = []
        now = time.time()
        for line in service.user_list(self._to_call_str):
            left = max(0, int(line['started'] + line['duration_min'] * 60 - now)) if line['active'] else 0
            state = (self._getTabStr_CLI('abtx_left').format(left // 3600, (left % 3600) // 60) if line['active']
                     else self._getTabStr_CLI('abtx_line_stopped'))
            head = f"BLN{line['id']}{line['group']:5} {state:12} port {','.join(str(p) for p in line['ports']):6} "
            rows += wrap_row(head, line['text'])
        return self._out(rows or [' # ' + self._getTabStr_CLI('abln_no_own')])

    # ---- ABTX ------------------------------------------------------------
    def cmd_abtx(self):
        from ax25aprs.aprs_bln_tx import BlnError, parse_id
        words = self._words()
        aprs = self._aprs()
        service = getattr(aprs, 'bln', None) if aprs is not None else None
        if service is None:
            return self._out([' # ' + self._getTabStr_CLI('abln_not_available')])
        if not words:
            return self._my_lines(aprs)
        head = words[0].upper()
        try:
            if head in ('STOP', 'DEL') and len(words) == 2:
                bid, group = parse_id(words[1])
                if head == 'STOP':
                    service.user_stop(self._to_call_str, bid, group, self._proven(), self._conn_typ())
                    return self._out([' ' + self._getTabStr_CLI('abtx_stopped').format(f'{bid}{group}')])
                service.user_delete(self._to_call_str, bid, group, self._proven(), self._conn_typ())
                return self._out([' ' + self._getTabStr_CLI('abtx_deleted').format(f'{bid}{group}')])
            if len(words) < 2:
                return self._out([' # Syntax: ABTX <id>[<group>] <text> | STOP <id> | DEL <id>'])
            bid, group = parse_id(words[0])
            text_words, hours = words[1:], None
            last = text_words[-1].upper()
            if len(text_words) > 1 and last.startswith('/H') and _ascii_num(last[2:]):
                hours, text_words = int(last[2:]), text_words[:-1]
            status, line = service.user_start(
                self._to_call_str, bid, group, ' '.join(text_words), self._proven(),
                lambda port: _user_may_send(self._connection, port), self._my_call_str, hours, self._conn_typ())
        except BlnError as ex:
            return self._out([' # ' + _reason(ex, self._getTabStr_CLI)])
        ports = ','.join(str(p) for p in line['ports'])
        until = time.strftime('%H:%M', time.localtime(line['started'] + line['duration_min'] * 60))
        head = self._getTabStr_CLI('abtx_changed' if status == 'changed' else 'abtx_started')
        return self._out([' ' + head.format(f"{line['id']}{line['group']}", line['call'], ports),
                          ' ' + self._getTabStr_CLI('abtx_first_frame').format(
                              self._first_frame(service), line['interval_min'], until)])

    @staticmethod
    def _first_frame(service) -> str:
        """ HH:MM of the first frame (spec 6.2, 10.1; A10); '--:--' if the core cannot tell """
        try:
            return time.strftime('%H:%M', time.localtime(float(service.first_frame_at())))
        except Exception:       # noqa: BLE001 - an older core or no clock: the answer stays, without the time
            return '--:--'
