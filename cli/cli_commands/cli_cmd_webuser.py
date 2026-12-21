"""
Sysop command WEBUSER of the PoPT node CLI: web accounts of the BBS web (PLAN_WEB W2, B-0230):

    WEBUSER                         web accounts: call, state, password set, blocked
    WEBUSER O                       open registrations (radio confirmation missing)
    WEBUSER <call> FULL|LIMITED|OFF approve, limit (read only) or switch off an account
    WEBUSER <call> RESET            remove the password; the owner registers again by radio

Only after the SYS login (CLI_SYSOP_ONLY_CMDS). The web package (DEV-Web) is imported in the
handler only: without it, or without a running BBS web, the answer is ' # BBS web not active'.
Never shows a password hash or a confirmation code.
"""
from cli.cli_modulBase import CliModulBase
from cli.cli_help.registry import CliCmd, ACCESS_SYSOP, DENY_ALL

NOT_ACTIVE = '\r # BBS web not active\r'
STATE_WORDS = {'FULL': 'full', 'F': 'full', 'LIMITED': 'limited', 'LIMIT': 'limited', 'L': 'limited',
               'OFF': 'off'}
STATE_TEXT = {'pending': 'pending', 'limited': 'limited (read only)', 'full': 'full', 'off': 'off'}


def web_registrations():
    """ The running BBS web registrations object (web.register.get_active()) or None """
    try:
        from web import register
    except ImportError:
        return None
    try:
        return register.get_active()
    except Exception:
        return None


class CliCmdWebUser(CliModulBase):
    # Not in the right levels: DefaultCLI.get_allowed_cmds() adds it after the SYS login only.
    CLI_CMDS = (
        CliCmd('WEBUSER', 4, 'cmd_webuser', short='Web accounts of the BBS web (Sysop)', area='sysop',
               access=ACCESS_SYSOP, deny=(DENY_ALL,)),
    )

    def _args(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).replace('\r', '').split()
        return words

    def _by(self) -> str:
        return f"CLI {getattr(self._cliMain, '_to_call_str', '')}".strip()

    def cmd_webuser(self):
        if not getattr(self._cliMain, 'is_sysop_login', False):          # SYS only
            return '\r # Sysop login (SYS) required\r'
        reg = web_registrations()
        if reg is None:
            return NOT_ACTIVE
        words = self._args()
        try:
            if not words:
                return self._accounts(reg)
            if len(words) == 1 and words[0].upper() in ('O', 'OPEN'):
                return self._open(reg)
            if len(words) == 2:
                call, action = words[0].upper(), words[1].upper()
                if action == 'RESET':
                    if reg.sysop_reset(call, by=self._by()):
                        return f'\r # {call}: web account removed, registers again by radio\r'
                    return f'\r # {call}: no web account\r'
                state = STATE_WORDS.get(action)
                if state:
                    if reg.sysop_set_state(call, state, by=self._by()):
                        return f'\r # {call}: web account {STATE_TEXT[state]}\r'
                    return f'\r # {call}: no confirmed web account\r'
        except Exception as ex:
            self._log_error(ex)
            return '\r # BBS web: error, see log\r'
        return '\r # WEBUSER [O | <call> FULL|LIMITED|OFF|RESET]\r'

    def _log_error(self, ex):
        try:
            from cfg.logger_config import logger
            logger.error(f'CLI WEBUSER failed: {ex!r}')
        except Exception:
            pass

    @staticmethod
    def _accounts(reg) -> str:
        accounts = reg.accounts.list_accounts()
        if not accounts:
            return '\r # No web accounts\r'
        lines = ['', ' Call       State                Password set  Blocked', '']
        for acc in accounts:
            state = STATE_TEXT.get(acc.get('state', ''), str(acc.get('state', ''))[:20])
            lines.append(f" {str(acc.get('call', ''))[:10]:<10} {state:<20} {str(acc.get('pw_set', ''))[:12]:<12}  "
                         f"{'yes' if acc.get('blocked') else ''}")
        return '\r'.join(lines) + '\r'

    @staticmethod
    def _open(reg) -> str:
        rows = reg.list_open()
        if not rows:
            return '\r # No open web registrations\r'
        lines = ['', ' Call       Minutes left  IP', '']
        for row in rows:
            call, ip = str(row.get('call', ''))[:10], str(row.get('ip', ''))[:45]
            lines.append(f" {call:<10} {row.get('minutes', ''):>12}  {ip}")
        return '\r'.join(lines) + '\r'
