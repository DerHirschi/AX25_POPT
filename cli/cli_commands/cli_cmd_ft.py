"""
Sysop command FT of the PoPT CLI: file transfers without the GUI (DEV-FileTransfer F5.3, SKIZZE_FT_CLI.md):

    FT / FT L          all transfers of all channels, numbered (Nr = line of this list)
    FT I <nr>          details of a transfer of the last FT L list
    FT P <nr>          pause / resume (toggle)
    FT A <nr> [J|N]    abort: without J only the question, J does it, N keeps it
    FT W <nr> <s>      send pause in seconds (TX only, 0 ... 360 like the FT manager)
    FT Q               open accept questions, numbered
    FT J <nr> [M]      accept question nr of the last FT Q list; M: allow the call for good
    FT N <nr> [M]      refuse it; M: block the call for good (M only on a direct connection, like the AskBar)
    FT H [n]           the last n (default 10) history entries

Who may: SYS login AND the right 'file_sysop' (decision E1 b). FT is in no right level
(CLI_SYSOP_ONLY_CMDS: shown after the SYS login), the handler checks again with
sysop_right(file_sysop, login_too=True): any error -> nothing shown, nothing changed (fail closed, B-0318).
A number refers to the last list of this connection; the transfer is looked up again by its key, a
finished one answers 'no longer active' (R22c NIT-1). Accept questions are only answered while they are
open: FT does not make ft_ask.available() true (decision E2 a), the deadline and rx_policy_headless stay.
P, A and W go to the FileTransport like the buttons of the FT manager (request_*: applied in the port thread).
No sending from the CLI (decision E4 a).
Output: plain text, at most 79 characters a line (ax25/ax25_ft/ft_text.py), peer text cleaned.
"""
import logging

from ax25.ax25_ft import ft_ask, ft_history, ft_status, ft_text
from cfg.log_helpers import Throttle, log_throttled, safe_text
from cfg.logger_config import logger
from cli.cli_help.registry import CliCmd, ACCESS_SYSOP, DENY_ALL
from cli.cli_modulBase import CliModulBase
from cli.cli_commands.cli_cmd_share import RIGHT_FILE_SYSOP

FT_CLI_LOG_THROTTLE = Throttle()        # errors of the rights check / connection list, per kind
HIST_DEFAULT = 10
HIST_MAX = 30
WAIT_MAX = 360              # like the spin box of the FT manager
NUM_DIGITS = 6              # a number of the CLI: at most this many ASCII digits
ANSWERS = {('J', False): 'accept', ('J', True): 'always', ('N', False): 'deny', ('N', True): 'never'}


def number(word: str):
    """ int of a short ASCII digit string, else None (no '²', no endless digit strings from the peer) """
    word = str(word)
    if not word or len(word) > NUM_DIGITS or not all('0' <= ch <= '9' for ch in word):
        return None
    return int(word)


class CliCmdFt(CliModulBase):
    # Not in the right levels: DefaultCLI.get_allowed_cmds() adds it after the SYS login (CLI_SYSOP_ONLY_CMDS)
    CLI_CMDS = (
        CliCmd('FT', 2, 'cmd_ft', short='File transfers (Sysop) [L|I|P|A|W|Q|J|N|H]', area='sysop',
               access=ACCESS_SYSOP, deny=(DENY_ALL,)),
    )

    def __init__(self, cli_main):
        super().__init__(cli_main)
        self._list_keys = []        # keys (id of the FileTransport) of the last FT L list, Nr - 1 = index
        self._ask_ids = []          # ask_id of the last FT Q list, Nr - 1 = index

    # ---------------------------------------------------------------- helpers
    def _allowed(self) -> bool:
        check = getattr(self._cliMain, 'sysop_right', None)
        if not callable(check):
            return False
        try:
            return check(RIGHT_FILE_SYSOP, login_too=True) is True
        except Exception as ex:     # fail closed; sysop_right logs only the errors it catches itself
            log_throttled(logger, logging.ERROR, ('ft_cli_right', type(ex).__name__),
                          f'CLI FT: rights check failed: {type(ex).__name__}: {ex}', throttle=FT_CLI_LOG_THROTTLE)
            return False

    def _get(self, key: str) -> str:
        return self._getTabStr_CLI(key)

    def _args(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).replace('\r', ' ').replace('\n', ' ').split()
        return words

    def _connections(self) -> dict:
        try:
            return dict(self._popt_handler.get_all_connections())
        except Exception as ex:     # no port handler (yet): an empty list, nothing to control
            log_throttled(logger, logging.ERROR, ('ft_cli_conns', type(ex).__name__),
                          f'CLI FT: connections not readable: {type(ex).__name__}: {ex}', throttle=FT_CLI_LOG_THROTTLE)
            return {}

    @staticmethod
    def _out(lines) -> str:
        return '\r' + '\r'.join(lines) + '\r'

    def _msg(self, key: str, *values) -> str:
        text = self._get(key)
        return self._out([ft_text.clean(text.format(*values) if values else text, ft_text.WIDTH)])

    @staticmethod
    def _nr(words, pos: int):
        """ the list number at words[pos] (1 ...) or None """
        nr = number(words[pos]) if len(words) > pos else None
        return nr if nr else None

    def _row(self, nr):
        """ (row, error text): the transfer of number nr of the last FT L list, looked up now """
        if nr is None or nr > len(self._list_keys):
            return None, self._msg('ft_cli_nr', 'FT L')
        key = self._list_keys[nr - 1]
        for row in ft_status.active_rows(self._connections()):
            if row['key'] == key:
                return row, ''
        return None, self._msg('ft_cli_gone', nr)

    # ---------------------------------------------------------------- command
    def cmd_ft(self):
        if not self._allowed():
            return self._msg('ft_cli_denied')
        words = self._args()
        sub = words[0].upper() if words else 'L'
        if sub == 'L' and len(words) <= 1:
            return self._list()
        if sub == 'I' and len(words) == 2:
            return self._info(self._nr(words, 1))
        if sub == 'P' and len(words) == 2:
            return self._pause(self._nr(words, 1))
        if sub == 'A' and len(words) in (2, 3):
            confirm = words[2].upper() if len(words) == 3 else ''
            if confirm in ('', 'J', 'N'):
                return self._abort(self._nr(words, 1), confirm)
        if sub == 'W' and len(words) == 3:
            return self._wait(self._nr(words, 1), words[2])
        if sub == 'Q' and len(words) == 1:
            return self._asks()
        if sub in ('J', 'N') and len(words) in (2, 3):
            if len(words) == 2 or words[2].upper() == 'M':
                return self._answer(self._nr(words, 1), ANSWERS[(sub, len(words) == 3)])
        if sub == 'H' and len(words) <= 2:
            n = number(words[1]) if len(words) == 2 else HIST_DEFAULT
            if n is None:
                return self._msg('ft_cli_usage')
            return self._history(n)
        return self._msg('ft_cli_usage')

    def _list(self) -> str:
        rows = ft_status.active_rows(self._connections())
        self._list_keys = [row['key'] for row in rows]
        if not rows:
            return self._msg('ft_cli_none')
        return self._out(ft_text.list_lines(rows, self._get))

    def _info(self, nr) -> str:
        row, err = self._row(nr)
        if row is None:
            return err
        return self._out(ft_text.detail_lines(nr, row, self._get))

    def _live(self, nr, can: str = ''):
        """ (FileTransport, error text) for a command on number nr; can: row flag that must be true """
        row, err = self._row(nr)
        if row is None:
            return None, err
        if can and not row.get(can):
            return None, self._msg('ft_cli_cannot', nr)
        ft = ft_status.find_ft(self._connections(), row['key'])
        if ft is None:
            return None, self._msg('ft_cli_gone', nr)
        return ft, ''

    def _pause(self, nr) -> str:
        ft, err = self._live(nr, 'can_pause')
        if ft is None:
            return err
        ft.request_pause()
        return self._msg('ft_cli_pause', nr)

    def _abort(self, nr, confirm: str) -> str:
        ft, err = self._live(nr, 'can_abort')
        if ft is None:
            return err
        if confirm == 'J':
            ft.request_abort()
            row = self._row(nr)[0] or {}
            logger.info(f"FT: CLI {safe_text(self._to_call_str)} aborted {safe_text(row.get('dir', ''))} "
                        f"{safe_text(row.get('name', ''))!r} (ch {row.get('ch', '')})")
            return self._msg('ft_cli_abort', nr)
        if confirm == 'N':
            return self._msg('ft_cli_kept', nr)
        row, _err = self._row(nr)
        lines = ft_text.detail_lines(nr, row, self._get)[:1] if row is not None else []
        return self._out(lines + [ft_text.clean(self._get('ft_cli_abort_q').format(nr, nr), ft_text.WIDTH)])

    def _wait(self, nr, value: str) -> str:
        seconds = number(value)
        if seconds is None or seconds > WAIT_MAX:
            return self._msg('ft_cli_wait_range', WAIT_MAX)
        row, err = self._row(nr)
        if row is None:
            return err
        if row.get('dir') != 'TX':
            return self._msg('ft_cli_tx_only', nr)
        ft, err = self._live(nr)
        if ft is None:
            return err
        ft.request_wait(seconds)
        return self._msg('ft_cli_wait', nr, seconds)

    def _answer(self, nr, choice: str) -> str:
        if nr is None or nr > len(self._ask_ids):
            return self._msg('ft_cli_nr', 'FT Q')
        ask_id = self._ask_ids[nr - 1]
        ask = next((a for a in ft_ask.pending() if a.get('ask_id') == ask_id), None)
        if ask is None:
            return self._msg('ft_cli_ask_gone', nr)
        if choice in ('always', 'never') and not ask.get('direct'):
            return self._msg('ft_cli_ask_m')       # nothing answered: the sysop decides again without M
        if not ft_status.answer(ask_id, choice):
            return self._msg('ft_cli_ask_gone', nr)
        if choice in ('always', 'never'):
            what = 'accept, call allowed' if choice == 'always' else 'refuse, call blocked'
            logger.info(f"FT: CLI {safe_text(self._to_call_str)} answered {safe_text(ask.get('name', ''))!r} "
                        f"of {safe_text(ask.get('call', ''))}: {what}")
        return self._msg('ft_cli_' + choice, nr)

    def _asks(self) -> str:
        asks = ft_ask.pending()
        self._ask_ids = [ask['ask_id'] for ask in asks]
        if not asks:
            return self._msg('ft_cli_no_asks')
        return self._out(ft_text.ask_lines(asks, self._get))

    def _history(self, n: int) -> str:
        rows = ft_status.history_rows(ft_history.entries())
        lines = ft_text.history_lines(rows, self._get, min(max(1, n), HIST_MAX))
        if not lines:
            return self._msg('ft_hist_empty')
        return self._out(lines)
