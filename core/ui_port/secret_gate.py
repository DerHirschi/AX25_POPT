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

READS_PER_HOUR = 30         # SKIZZE §5: an account that reads every password stands out
WINDOW_S = 3600.0
STEP_UP_S = 600.0           # SKIZZE §5: a step-up holds 10 minutes per login
ACCOUNTS_MAX = 256          # accounts whose reveal times are kept (idle ones are forgotten first)
TARGET_ARGS = ('area', 'call', 'name', 'port_id', 'ch_id')     # named in the audit line (no values of secrets)
STEP_UP_REQUIRED = 'StepUpRequired'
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
    """ the login proved its password again within STEP_UP_S (rec.step_up_at: monotonic, set by the listener's
    step-up; DEV-Web). None or missing: no step-up """
    at = getattr(rec, 'step_up_at', None)
    if not isinstance(at, (int, float)) or isinstance(at, bool):
        return False
    now = time.monotonic() if now is None else now
    return 0 <= now - at <= STEP_UP_S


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
        return value

    def audit(self, paths):
        """ never raises: a lost line is logged (the answer is built; SECURITY>CORE-64 KANN 2 for later) """
        try:
            from core.security import get_security
            from core.ui_port.actor import who_of
            shown = _fields(paths)
            account = str(getattr(self.rec, 'account', '') or '')
            get_security().audit('gui', 'secret_read', call=account, by=who_of('net', self.role, account),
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
