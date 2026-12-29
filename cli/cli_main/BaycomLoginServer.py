import hmac
import logging
import threading
import time
from collections import OrderedDict

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cli.cli_main.login_pw import baycom_challenge, baycom_check, format_baycom_challenge
from cli.cli_modulBase import CliModulBase
from core import qso_secret
from core.security import get_security, report_conn
from core.security.remote_lock import is_remote_locked, refused as remote_lock_refused
from core.security.rules import SYS_FAIL_SERIES

# Per remote base call (an SSID starts no new count), over all connections (a reconnect must not reset
# anything); only a successful login resets it. Bounded LRU. Value: [series, checked, wait_until]
#   series      answers without match in a row (the > SYS_FAIL_SERIES log line, user decision 2026-12-19)
#   checked     of them really compared with the password: they raise the brake
#   wait_until  monotonic time before which no answer is compared at all (review HAERTE R40 MUSS-1)
_FAIL_SERIES = OrderedDict()
_FAIL_SERIES_LOCK = threading.Lock()
_FAIL_SERIES_MAX_CALLS = 1000
# Challenges without success per connection; then SYS is refused until the next connect (TNN l7utils.c)
MAX_SYS_FAILS_PER_CONN = 5
# Brake (HAERTE R40 MUSS-1): from the SYS_BRAKE_FREE-th compared miss of a call on, the next answers are not
# compared for SYS_BRAKE_BASE_S, doubling per further compared miss, at most SYS_BRAKE_MAX_S. Silent: the
# station still gets its challenge and sees no difference (fake answers stay possible, nothing is shown or
# reported). Always on: it does not depend on the security system (B-0318).
SYS_BRAKE_FREE = 5
SYS_BRAKE_BASE_S = 30.0
SYS_BRAKE_MAX_S = 3600.0
TEXT_INPUT_MAX = 256        # answer buffer without a line end (only the first 80 characters count)
_clock = time.monotonic


def _base_call(call) -> str:
    return str(call or '').split('-')[0].strip().upper()


def _braked(call: str) -> bool:
    """ The answers of this call are not compared now """
    with _FAIL_SERIES_LOCK:
        ent = _FAIL_SERIES.get(_base_call(call))
        return bool(ent) and _clock() < ent[2]


def login_braked(call):
    """ Public query (R72 PRIO 109/110, SECURITY>FILETRANSFER-25 KANN 1): True while the SYS answers of this call
        (base call) are not compared - the login brake is on; False if not; None if it cannot be told (an error).
        For features that need a fresh proof of the call and refuse during the brake (FS PRIVAT/, FS PACSAT): treat
        anything but False as braked (fail closed). Never raises, changes nothing. """
    try:
        return _braked(call)
    except Exception as ex:     # noqa: BLE001 - a query for others: unknown instead of an error in their path
        logger.warning(f"Auth: login brake of a call not readable ({type(ex).__name__})")
        return None


def _series_fail(call: str, checked: bool) -> int:
    """ one more answer without match; checked: it was compared (raises the brake). Returns the series. """
    key = _base_call(call)
    with _FAIL_SERIES_LOCK:
        ent = _FAIL_SERIES.pop(key, None) or [0, 0, 0.0]
        ent[0] += 1
        if checked:
            ent[1] += 1
            if ent[1] >= SYS_BRAKE_FREE:
                # exponent capped: 2 ** ~1030 does not fit a float (OverflowError, SECURITY>CLI-11 NIT)
                step = min(ent[1] - SYS_BRAKE_FREE, 16)
                ent[2] = _clock() + min(SYS_BRAKE_MAX_S, SYS_BRAKE_BASE_S * 2 ** step)
        _FAIL_SERIES[key] = ent
        while len(_FAIL_SERIES) > _FAIL_SERIES_MAX_CALLS:
            _FAIL_SERIES.popitem(last=False)
        return ent[0]


def _series_reset(call: str):
    with _FAIL_SERIES_LOCK:
        _FAIL_SERIES.pop(_base_call(call), None)


def telnet_ip(conn) -> str:
    """ IP of a Telnet user (the session with this call, only if exactly one), '' otherwise """
    port = getattr(conn, 'own_port', None)
    if getattr(port, 'port_kind', '') != 'TELNET':
        return ''
    call = str(getattr(conn, 'to_call_str', '') or '')
    try:
        ips = {str(sess.get('ip') or '') for sess in port.get_telnet_sessions() if sess.get('call') == call}
    except Exception:
        return ''
    return ips.pop() if len(ips) == 1 else ''


class BaycomLoginServer(CliModulBase):
    def __init__(self, cli_main):
        super().__init__(cli_main=cli_main)
        self._password = self._read_password()
        self._login_password = None     # R43 C4: the password the SYS login was made with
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
        # Remote lock (KOORDINATION>SECURITY-43 point 5): while it is on, a SYS login of this connection ends
        # for good (also when the lock is lifted later: log in again)
        if self._is_auth and is_remote_locked():
            self._is_auth = False
            logger.warning(f"Auth[{self._my_call_str}]: {self._to_call_str} SYS ended - remote control is locked")
        if self._is_auth and getattr(self, '_login_password', None) is not None and not self._same_password():
            # R43 C4 (rights hunt R42): the password was changed or removed since the login - the old one must
            # not keep an open session in (fail closed: unreadable counts as changed)
            self._is_auth = False
            self._login_password = None
            logger.warning(f"Auth[{self._my_call_str}]: {self._to_call_str} SYS ended - password changed")
        return self._is_auth

    def _read_password(self) -> str:
        """ the stored SYS password of the call, read now (R43 C4); '' if none or unreadable """
        try:
            return str(self._cliMain.rights_manager.get_auth_password(self._to_call_str) or '')
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('sys_password_read', type(ex).__name__),
                          f"Auth[{self._my_call_str}]: password not readable ({type(ex).__name__})")
            return ''

    def _same_password(self) -> bool:
        current = self._read_password()
        return bool(current) and hmac.compare_digest(current.encode(), str(self._login_password).encode())

    # ========================================
    # CLI CMD API
    def cmd_baycomSrv_login(self):
        """Sendet eine Challenge an den Client, z.B. 'Enter password chars> 2 5 1 4 3'"""
        self._password = self._read_password()          # R43 C4: fresh for every challenge
        if not self._password or self._fails >= MAX_SYS_FAILS_PER_CONN or self._call_unproven():
            # a Telnet guest only claims its call: no SYS for it (HAERTE R40 MUSS-1)
            return "\r # Error: Login not allowed!\r\r"
        if is_remote_locked():
            # remote lock: no challenge at all (nothing to guess, no failure counted); the real sysop learns why
            remote_lock_refused('SYS login', self._to_call_str)
            return "\r # Error: Remote control is locked at this station!\r\r"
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
        # KOORDINATION>CORE-202: the answer tells characters of the sysop password - '***' in the QSO
        qso_secret.arm_line(getattr(self, '_connection', None))
        return f"Enter password chars> {challenge}\r"

    def _call_unproven(self) -> bool:
        """ cliMain.call_unproven (fail closed: an error counts as unproven) """
        check = getattr(self._cliMain, 'call_unproven', None)
        if not callable(check):
            return False
        try:
            return check() is not False
        except Exception:
            return True

    def _report(self, kind: str, **detail):
        """ like core.security.report_conn, with the IP of a Telnet user (conn_ip has none for Telnet) """
        ip = telnet_ip(self._connection)
        if not ip:
            report_conn(self._connection, 'sys_login', kind, **detail)
            return
        try:
            port_id = int(getattr(self._connection, 'port_id', -1))
        except (TypeError, ValueError):
            port_id = -1
        get_security().report('sys_login', ip, kind, port_id=port_id, call=str(self._to_call_str or ''),
                              **detail)

    def cmd_baycomSrv_logout(self):
        if not self._is_auth:
            return ''
        self._attempt_count = 0
        self._is_auth = False
        self._login_password = None
        logger.info(f"Auth[{self._my_call_str}]: {self._to_call_str} Logout.")
        return f"\r # Successfully logged out \r\r"

    # ========================================
    def _check_response(self):
        """Prüft die Antwort des Clients"""
        self._attempt_count += 1
        old_auth_state = bool(self._is_auth)
        # Only the first 80 characters of the answer count (TNN l7utils.c, OpenBCM). While the call is braked
        # the answer is not compared at all (silent, MUSS-1): the right one does not get in either.
        braked = not self._is_auth and _braked(self._to_call_str)
        if is_remote_locked():                  # switched on while the challenge was open: not compared
            braked = True
        if not braked:
            self._is_auth = bool(self._is_auth or baycom_check(self._password, self._positions, self._text_input))
        self._positions = None                  # one answer per challenge
        if not self._is_auth:
            self._fails += 1
        # ==== Logging
        if not old_auth_state and self._is_auth:
            self._login_password = self._password
            logger.info(f"Auth[{self._my_call_str}]: {self._to_call_str} has granted SYS Privileges on this Station.")
            self._report('login_ok')
            _series_reset(self._to_call_str)
        elif not old_auth_state and not self._is_auth:
            # Deliberately silent (user decision 2026-12-19): with the Baycom procedure sysops send fake
            # answers to hide the real login string. Like TNN, PoPT accepts them without notice: no
            # warning, no error text, no security report (login_fail / fail2ban). Do not "fix" this.
            # Never log the answer itself.
            series = _series_fail(self._to_call_str, checked=not braked)
            logger.debug(f"Auth[{self._my_call_str}]: {self._to_call_str} SYS answer without match "
                         f"(attempt {self._attempt_count}, {series} in a row)")
            if series == SYS_FAIL_SERIES + 1:
                # Only a long series is noticed (user decision 2026-12-19): one line, once per series,
                # never the answers. The station sees no difference.
                logger.warning(f"Auth[{self._my_call_str}]: {self._to_call_str} more than {SYS_FAIL_SERIES} "
                               f"failed SYS answers in a row")
                self._report('login_fail_series', count=series)

        self._text_input = ''

    # ==================================
    # CLI State
    def cli_state_baycom_auth_response(self):
        if not self._raw_input:
            qso_secret.disarm_line(getattr(self, '_connection', None))
            self._cliMain.change_cli_state(self._old_cli_statt)
            return self._get_ts_prompt()

        raw_text: str = self._raw_input.decode(self._get_encoding()[0], 'ignore')
        self._text_input += raw_text
        if not raw_text.endswith('\r') and not raw_text.endswith('\n'):
            # no line end yet: keep the beginning only (the first 80 characters count), never grow without end
            self._text_input = self._text_input[:TEXT_INPUT_MAX]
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


