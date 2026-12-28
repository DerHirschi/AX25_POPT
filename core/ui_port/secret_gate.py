"""
S4 secret_read (SKIZZE_FERN_ADMIN_TRANSPORT §3-§5, N172/N173, KOORDINATION 26.12.): a remote admin reads a secret
or an address as the local GUI does - only when the client asks for it (reveal=True on query / call, the user chose
"show"), never by default. Without reveal every answer to the network stays redacted (leaks.redact_result) and an
entry with secret_result is refused before it runs (commands.refuse_secret, SECURITY>KOORDINATION-421).

    gate = secret_gate.open_gate(rec, origin, role, entry, args)    # before the entry runs; None: no reveal
    value = gate.out(value)                                         # the answer: plain, NEVER_READ still '***'

open_gate refuses (CommandRefused, before anything runs):
  * reveal from a role below admin;
  * StepUpRequired while the switch gui.step_up is on and the login has no step-up of the last STEP_UP_S
    (fern_gui.md O9; a read error of the switch counts as on - fail-closed, SKIZZE 2.2);
  * more than READS_PER_HOUR reveals of one account in the last hour (brake, SKIZZE §5); the first refusal of an
    hour raises a notice (warn) at the core's computer.
gate.out writes one audit line (service gui, action secret_read): who (net:<call> (admin)), the login, the entry,
its target argument and the field paths that go out unmasked - never a value. Hashes and key material
(leaks.NEVER_READ) stay '***' also then.
Local clients: no gate, no audit (the local GUI sees everything, as before).

Tk-free, standard library only (Python >= 3.8).
"""
import collections
import logging
import threading
import time

from cfg.log_helpers import log_throttled, safe_text
from cfg.logger_config import logger
from core.ui_port import leaks
from core.ui_port.clients import STEP_UP_S  # noqa: F401  (re-exported: secret_gate.STEP_UP_S)

READS_PER_HOUR = 30         # SKIZZE §5: an account that reads every password stands out
WINDOW_S = 3600.0
ACCOUNTS_MAX = 256          # accounts whose reveal times are kept (idle ones are forgotten first)
TARGET_ARGS = ('area', 'call', 'name', 'port_id', 'ch_id')     # named in the audit line (no values of secrets)
# STEP_UP_REQUIRED, LIMIT_TEXT and commands.SECRET_REFUSED: the listener maps them to HTTP 403 / 429 (DEV-Web,
# core/ui_port/net/api.py) - change them only together with it
STEP_UP_REQUIRED = 'StepUpRequired'
# entries whose granted reveal also raises a notice (warn) at the core's computer, every time (SECURITY>CORE-67:
# a new udbsync key made from the net replaces the partner's - the sysop at the core shall see it)
NOTICE_ENTRIES = {'udbsync.key_new': 'secret_read_key_new'}
LIMIT_TEXT = f'secret_read: at most {READS_PER_HOUR} per hour'

_lock = threading.Lock()
_reads = collections.OrderedDict()      # account -> deque of monotonic times (the last hour)
_noticed = {}                           # account -> monotonic time of the last limit notice


class Refused(Exception):
    """ the reveal was refused; the text is for the caller (no secret, no path) """


def step_up_on() -> bool:
    """ the switch gui.step_up (web config, area gui; DEV-Web). Off by default; a read error counts as on """
    try:
        from cfg.popt_config import POPT_CFG
        gui = (POPT_CFG.get_web_cfg() or {}).get('gui') or {}
        return bool(gui.get('step_up', False)) if isinstance(gui, dict) else True
    except Exception as ex:     # noqa: BLE001  fail-closed (SKIZZE 2.2): an unreadable switch is on
        log_throttled(logger, logging.WARNING, ('secret_gate_step_up',), f'secret_read: gui.step_up not read: {ex!r}')
        return True


def step_up_ok(rec, now: float = None) -> bool:
    """ the login proved its password again within STEP_UP_S (ClientRecord.mark_step_up, called by the listener's
    step-up; DEV-Web). A record without it: no step-up """
    check = getattr(rec, 'step_up_ok', None)
    try:
        return bool(check(now)) if callable(check) else False
    except Exception as ex:     # noqa: BLE001  fail-closed: an error in the check is no step-up
        log_throttled(logger, logging.WARNING, ('secret_gate_step_up_ok',), f'secret_read: step-up check: {ex!r}')
        return False


def _account(rec) -> str:
    return str(getattr(rec, 'account', '') or getattr(rec, 'id', '') or '?')


def _take(account: str, now: float) -> bool:
    """ one reveal of account; False when READS_PER_HOUR are used up in the last hour """
    with _lock:
        times = _reads.get(account)
        if times is None:
            times = _reads[account] = collections.deque()
            while len(_reads) > ACCOUNTS_MAX:
                _reads.popitem(last=False)
        _reads.move_to_end(account)
        while times and now - times[0] >= WINDOW_S:
            times.popleft()
        if len(times) >= READS_PER_HOUR:
            return False
        times.append(now)
        return True


def _limit_notice(account: str, now: float):
    with _lock:
        last = _noticed.get(account)
        if last is not None and now - last < WINDOW_S:
            return
        _noticed[account] = now
        while len(_noticed) > ACCOUNTS_MAX:
            _noticed.pop(next(iter(_noticed)))
    try:
        from core.security import get_security
        get_security().notice('gui', 'secret_read_limit',
                              text=f'Remote GUI: account {safe_text(account, 12)} asked for more than '
                                   f'{READS_PER_HOUR} secrets within an hour - refused',
                              severity='warn', key=f'secret_read_limit:{account}')
    except Exception as ex:     # noqa: BLE001  the reveal is refused anyway; a lost notice is logged
        log_throttled(logger, logging.WARNING, ('secret_gate_notice',), f'secret_read: notice lost: {ex!r}')


def open_gate(rec, origin: str, role: str, entry, args=None, reveal: bool = False, now: float = None):
    """ the gate of one reveal (None: no reveal asked or a local client). Refused before the entry runs """
    if not reveal or origin == 'local':
        return None
    from core.ui_port.roles import rank
    name = getattr(entry, 'name', '?')
    if rank(role) < rank('admin'):
        raise Refused(f"{name}: reveal needs role 'admin'")
    now = time.monotonic() if now is None else now
    if step_up_on() and not step_up_ok(rec, now):
        raise Refused(f'{STEP_UP_REQUIRED}: {name}: enter the password again')
    account = _account(rec)
    if not _take(account, now):
        _limit_notice(account, now)
        raise Refused(f'{name}: {LIMIT_TEXT}')
    return Reveal(rec, role, name, args)


class Standing:
    """ PRIO 137 (user decision, first live test 28.12.): a remote admin whose transport may carry secrets (TLS,
    loopback, or N201 'secrets without TLS' on: ClientRecord.plain, set by the listener) gets every answer as the
    local GUI sees it - streams and snapshots too (monitor addresses, the schema's host, the routing IP area), without
    asking for each. Hashes and key material (leaks.NEVER_READ) stay '***'. An entry with secret_result still needs
    the explicit reveal (open_gate: audit per read, brake). No audit line per answer: the listener writes one per
    login (secret_plain_session) - a stream each second would flood the audit """
    secret = True           # job_done carries secret=True: not redacted again on its way, never cached by the client

    @staticmethod
    def out(value):
        return leaks.reveal(value)[0]


STANDING = Standing()


class Masked(Standing):
    """ WEB>CORE-20: Standing for an entry with secret_result='redact' (cfg.get) - the addresses plain, the secrets
    and key material '***' (leaks.redact_secrets); the secrets only with an explicit reveal (open_gate) """
    @staticmethod
    def out(value):
        return leaks.redact_secrets(leaks.reveal(value)[0])


MASKED = Masked()


def standing(rec, origin: str, role: str):
    """ PRIO 137: the gate of a plain answer without reveal (Standing), or None: local (nothing is masked there),
    below admin, or a login whose transport may not carry secrets. SECURITY>GUI-2-20 SOLL 1: while the switch
    gui.step_up is on only with a valid step-up of the login (its window running) - else redacted as before, and
    again at once when the window ends. Fail-closed: any error counts as None """
    if origin == 'local' or rec is None:
        return None
    try:
        from core.ui_port.roles import rank
        if rank(role) < rank('admin') or rank(getattr(rec, 'role', '')) < rank('admin'):
            return None
        plain = getattr(rec, 'plain', None)
        ok = plain() if callable(plain) else plain
        if ok is True and step_up_on() and not step_up_ok(rec):
            return None
    except Exception:       # noqa: BLE001  fail-closed: redacted
        return None
    return STANDING if ok is True else None


class Reveal:
    """ one granted reveal: out(value) gives the answer and writes its audit line """
    secret = True

    def __init__(self, rec, role, name, args):
        self.rec, self.role, self.name = rec, role, name
        args = args if isinstance(args, dict) else {}
        self.target = {k: safe_text(str(args[k]), 40) for k in TARGET_ARGS if k in args}

    def out(self, value):
        value, paths = leaks.reveal(value)
        self.audit(paths)
        if self.name in NOTICE_ENTRIES:
            self.notice()
        return value

    def notice(self):
        """ SECURITY>CORE-67: one notice (warn) per granted reveal of a NOTICE_ENTRIES entry; never a value """
        try:
            from core.security import get_security
            account = safe_text(str(getattr(self.rec, 'account', '') or '?'), 12)
            target = ' '.join(f'{k}={v}' for k, v in self.target.items())
            get_security().notice('gui', NOTICE_ENTRIES[self.name],
                                  text=f'Remote GUI: {self.name} by {account} from the network ({target})',
                                  severity='warn')
        except Exception as ex:     # noqa: BLE001  the answer goes out; a lost notice is logged, never raised
            log_throttled(logger, logging.WARNING, ('secret_gate_notice', self.name),
                          f'secret_read: notice of {self.name} lost: {ex!r}')

    def audit(self, paths):
        """ never raises: a lost line is logged (the answer is built; SECURITY>CORE-64 KANN 2 for later) """
        try:
            from core.security import get_security
            from core.ui_port.actor import who_of
            shown = _fields(paths)
            account = str(getattr(self.rec, 'account', '') or '')
            get_security().audit('gui', 'secret_read', call=account, ip=str(getattr(self.rec, 'peer', '') or ''),
                                 by=who_of('net', self.role, account),
                                 login=str(getattr(self.rec, 'id', '')), entry=self.name, fields=shown,
                                 target=' '.join(f'{k}={v}' for k, v in self.target.items()))
        except Exception as ex:     # noqa: BLE001  the answer goes out; a lost audit line is logged, never raised
            log_throttled(logger, logging.WARNING, ('secret_gate_audit', self.name),
                          f'secret_read: audit of {self.name} lost: {ex!r}')


FIELDS_MAX_CHARS = 190     # the audit cuts a value at 200 characters: the count of the rest must stay in


def _fields(paths) -> str:
    """ 'db_cfg.password,ports.3.axip_add' for the audit line, '+N' for the paths that do not fit; '*' when the
    answer is the secret itself (secret_result: no key names it) """
    shown, size = [], 0
    for i, path in enumerate(paths):
        text = safe_text(path, 60)
        rest = f',+{len(paths) - i}'
        if size + len(text) + 1 + len(rest) > FIELDS_MAX_CHARS:
            return ','.join(shown) + rest if shown else rest[1:]
        shown.append(text)
        size += len(text) + 1
    return ','.join(shown) or '*'


def _reset():
    """ tests """
    with _lock:
        _reads.clear()
        _noticed.clear()
