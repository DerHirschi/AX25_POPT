import threading
from collections import OrderedDict

from cfg.logger_config import logger
from cli.cli_main.login_pw import baycom_challenge, baycom_check, format_baycom_challenge
from cli.cli_modulBase import CliModulBase
from core.security import report_conn
from core.security.rules import SYS_FAIL_SERIES

# Failed SYS answers in a row per remote call, over all connections (a reconnect must not reset the
# series); only a successful login resets it. Bounded LRU.
_FAIL_SERIES = OrderedDict()
_FAIL_SERIES_LOCK = threading.Lock()
_FAIL_SERIES_MAX_CALLS = 1000
# Challenges without success per connection; then SYS is refused until the next connect (TNN l7utils.c)
MAX_SYS_FAILS_PER_CONN = 5


def _series_fail(call: str) -> int:
    with _FAIL_SERIES_LOCK:
        count = _FAIL_SERIES.pop(call, 0) + 1
        _FAIL_SERIES[call] = count
        while len(_FAIL_SERIES) > _FAIL_SERIES_MAX_CALLS:
            _FAIL_SERIES.popitem(last=False)
        return count


def _series_reset(call: str):
    with _FAIL_SERIES_LOCK:
        _FAIL_SERIES.pop(call, None)


class BaycomLoginServer(CliModulBase):
    def __init__(self, cli_main):
        super().__init__(cli_main=cli_main)
        self._password = self._cliMain.rights_manager.get_auth_password(self._to_call_str)
        self._attempt_count = 0
        self._positions = None
        self._fails     = 0
        self._is_auth   = False
        self._text_input = ''
        # ==========================
        self._old_cli_statt = 0
        self._own_state_id  = 50

    @property
    def is_auth(self):
        return self._is_auth

    # ========================================
    # CLI CMD API
    def cmd_baycomSrv_login(self):
        """Sendet eine Challenge an den Client, z.B. 'Enter password chars> 2 5 1 4 3'"""
        if not self._password or self._fails >= MAX_SYS_FAILS_PER_CONN:
            return "\r # Error: Login not allowed!\r\r"
        self._text_input = ''

        # 5 different positions, never a blank (TNN/OpenBCM); repeats only for very short passwords
        positions = baycom_challenge(self._password)
        if not positions:
            return "\r # Error: Login not allowed!\r\r"
        challenge = format_baycom_challenge(positions)
        self._positions = positions
        self._old_cli_statt = int(self._cliMain.state_index)
        self._cliMain.skip_prompt = True
        self._cliMain.change_cli_state(self._own_state_id)
        return f"Enter password chars> {challenge}\r"

    def cmd_baycomSrv_logout(self):
        if not self._is_auth:
            return ''
        self._attempt_count = 0
        self._is_auth = False
        logger.info(f"Auth[{self._my_call_str}]: {self._to_call_str} Logout.")
        return f"\r # Successfully logged out \r\r"

    # ========================================
    def _check_response(self):
        """Prüft die Antwort des Clients"""
        self._attempt_count += 1
        old_auth_state = bool(self._is_auth)
        # Only the first 80 characters of the answer count (TNN l7utils.c, OpenBCM)
        self._is_auth  = bool(self._is_auth or baycom_check(self._password, self._positions, self._text_input))
        self._positions = None                  # one answer per challenge
        if not self._is_auth:
            self._fails += 1
        # ==== Logging
        if not old_auth_state and self._is_auth:
            logger.info(f"Auth[{self._my_call_str}]: {self._to_call_str} has granted SYS Privileges on this Station.")
            report_conn(self._connection, 'sys_login', 'login_ok')
            _series_reset(self._to_call_str)
        elif not old_auth_state and not self._is_auth:
            # Deliberately silent (user decision 2026-12-19): with the Baycom procedure sysops send fake
            # answers to hide the real login string. Like TNN, PoPT accepts them without notice: no
            # warning, no error text, no security report (login_fail / fail2ban). Do not "fix" this.
            # Never log the answer itself.
            series = _series_fail(self._to_call_str)
            logger.debug(f"Auth[{self._my_call_str}]: {self._to_call_str} SYS answer without match "
                         f"(attempt {self._attempt_count}, {series} in a row)")
            if series == SYS_FAIL_SERIES + 1:
                # Only a long series is noticed (user decision 2026-12-19): one line, once per series,
                # never the answers. The station sees no difference.
                logger.warning(f"Auth[{self._my_call_str}]: {self._to_call_str} more than {SYS_FAIL_SERIES} "
                               f"failed SYS answers in a row")
                report_conn(self._connection, 'sys_login', 'login_fail_series', count=series)

        self._text_input = ''

    # ==================================
    # CLI State
    def cli_state_baycom_auth_response(self):
        if not self._raw_input:
            self._cliMain.change_cli_state(self._old_cli_statt)
            return self._get_ts_prompt()

        raw_text: str = self._raw_input.decode(self._get_encoding()[0], 'ignore')
        self._text_input += raw_text
        if not raw_text.endswith('\r') and not raw_text.endswith('\n'):
            return ''

        self._text_input = self._text_input.replace('\n', '\r')
        inp_lines        = self._text_input.split('\r')
        self._text_input = inp_lines[0]

        self._check_response()

        self._cliMain.change_cli_state(self._old_cli_statt)

        rest_input = '\r'.join(inp_lines[1:]).encode(self._get_encoding()[0], 'ignore')
        if rest_input:
            self._cliMain.set_input(rest_input)
            return self._cliMain.exec_cmd()
        return self._get_ts_prompt()


