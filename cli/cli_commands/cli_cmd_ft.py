"""
Sysop command FT of the PoPT CLI: file transfers without the GUI (DEV-FileTransfer F5.3, SKIZZE_FT_CLI.md):

    FT / FT L          all transfers of all channels, numbered (Nr = line of this list)
    FT I <nr>          details of a transfer of the last FT L list
    FT Q               open accept questions, numbered
    FT H [n]           the last n (default 10) history entries

Who may: SYS login AND the right 'file_sysop' (decision E1 b). FT is in no right level
(CLI_SYSOP_ONLY_CMDS: shown after the SYS login), the handler checks again with
sysop_right(file_sysop, login_too=True): any error -> nothing shown, nothing changed (fail closed, B-0318).
A number refers to the last list of this connection; the transfer is looked up again by its key, a
finished one answers 'no longer active' (R22c NIT-1). Accept questions are only answered while they are
open: FT does not make ft_ask.available() true (decision E2 a), the deadline and rx_policy_headless stay.
Output: plain text, at most 79 characters a line (ax25/ax25_ft/ft_text.py), peer text cleaned.
"""
from ax25.ax25_ft import ft_ask, ft_history, ft_status, ft_text
from cli.cli_help.registry import CliCmd, ACCESS_SYSOP, DENY_ALL
from cli.cli_modulBase import CliModulBase
from cli.cli_commands.cli_cmd_share import RIGHT_FILE_SYSOP

HIST_DEFAULT = 10
HIST_MAX = 30


class CliCmdFt(CliModulBase):
    # Not in the right levels: DefaultCLI.get_allowed_cmds() adds it after the SYS login (CLI_SYSOP_ONLY_CMDS)
    CLI_CMDS = (
        CliCmd('FT', 2, 'cmd_ft', short='File transfers (Sysop) [L | I nr | Q | H [n]]', area='sysop',
               access=ACCESS_SYSOP, deny=(DENY_ALL,)),
    )

    def __init__(self, cli_main):
        super().__init__(cli_main)
        self._list_keys = []        # keys (id of the FileTransport) of the last FT L list, Nr - 1 = index
        self._ask_ids = []          # ask_id of the last FT Q list

    # ---------------------------------------------------------------- helpers
    def _allowed(self) -> bool:
        check = getattr(self._cliMain, 'sysop_right', None)
        if not callable(check):
            return False
        try:
            return check(RIGHT_FILE_SYSOP, login_too=True) is True
        except Exception:
            return False            # fail closed; sysop_right logs its own errors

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
        except Exception:
            return {}               # no port handler (yet): an empty list, nothing to control

    @staticmethod
    def _out(lines) -> str:
        return '\r' + '\r'.join(lines) + '\r'

    def _msg(self, key: str, *values) -> str:
        text = self._get(key)
        return self._out([ft_text.clean(text.format(*values) if values else text, ft_text.WIDTH)])

    @staticmethod
    def _nr(words, pos: int):
        """ the list number at words[pos] (1 ...) or None """
        if len(words) <= pos or not words[pos].isdigit():
            return None
        nr = int(words[pos])
        return nr if nr > 0 else None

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
        if sub == 'Q' and len(words) == 1:
            return self._asks()
        if sub == 'H' and len(words) <= 2:
            if len(words) == 2 and not words[1].isdigit():
                return self._msg('ft_cli_usage')
            return self._history(int(words[1]) if len(words) == 2 else HIST_DEFAULT)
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
