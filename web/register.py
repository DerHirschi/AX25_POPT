"""
BBS-Web account by radio confirmation (DEV-Web W2, PLAN_WEB §3.4 variant b, Q4/Q5).

Flow:
 1. Browser: call + self chosen password + "I hold this call" -> start() hashes the password
    (PBKDF2, web iterations) and returns a code (8 characters without look-alikes, 30 min).
    Nothing is written to the user DB yet; open registrations live in memory only.
 2. Radio: the station connects to the BBS and types  WEBCODE <code>  -> confirm() with the source
    call of the connection. Call = registered call, code fits, not expired -> account set.
    No secret ever goes over the radio: the code alone only confirms an account whose password
    the radio listener does not know (variant c, code from the BBS, is rejected in the plan).
 3. New accounts are 'limited' until the sysop approves them (Q5, default on, switch approve);
    a confirmation for an existing account (password forgotten) keeps its state.
 4. The owner gets a PN "web access for <call> activated" (notify hook, DEV-BBS), so a
    confirmation by a stranger with a forged call stands out.

Hardening (PLAN_WEB §3.4):
 * Open registrations per call, one per client (IPv6 /64); a new start of the same client replaces its own,
   a start from a further client never replaces another one (SECURITY>WEB-23/-24 W3: a stranger's start never
   keeps the owner from his own code - the radio connection decides which one counts). The global start rate
   bounds them (PER_CALL).
 * A call on the block list or an account the sysop switched off ('off') is never confirmed.
 * Has the station a BBS password (DEV-BBS block I), WEBCODE <code> counts only after the BBS login
   (login_required/logged_in from the BOX).
 * Wrong codes: MAX_CODE_TRIES per (call, way) free, then the call waits on that way (60 s doubling,
   CODE_WAIT_MAX 5 min) - the open registrations stay (W3: wrong codes never throw the owner's registration
   away). O-9 (2) / hunt O-2 (Sec-24: yes): wrong codes over one way (port 2, l4, telnet) never lock the
   owner out on his own radio port, and nowhere longer than 5 min. A code typed by another
   call drops that one registration (the code leaked) and is audited.
 * Registration starts per IP are limited (LoginBackoff), the PBKDF2 shares the slots of the login.
 * Audit (DEV-Security A5): web_register, web_confirm, web_confirm_fail, web_pw_change, sysop actions.

Target 'telnet' (PRIO 175, SKIZZE_P175_TELPW §3/§8/§9): "telnet password forgotten" uses the same codes, tries,
waits and WEBCODE; the entry carries the telnet hash (UserDB.rights_manager.hash_telnet_password, the clear text
never leaves this module) and confirm() hands it to rights_manager.set_telnet_hash_confirmed. Never for a sysop /
admin call, a blocked one or telnet access 'off' (telnet_reset_allowed at start and again at confirm, MUSS 2);
confirmed only by a radio session logged in with the BBS password (MUSS 1) - else the code is used up. The web
account is never touched by it, and a web code never sets the telnet password.
"""
import hmac
import math
import secrets
import threading
import time
from collections import deque
from datetime import datetime

from cfg.logger_config import logger

from web.session import ip_group, net_group
from web.auth import (LoginBackoff, STATE_FULL, STATE_LIMITED, STATE_OFF, base_call, check_web_password,
                      hash_web_password, verify_web_password)

CODE_ALPHABET = 'ACDEFHJKMNPRTUVWXY3479'       # without look-alikes: 0 O Q 1 I L 2 Z 5 S 8 B 6 G
CODE_LEN = 8
BOX_COMMAND = 'WEBCODE'     # the page shows  WEBCODE <code>  (CLI>WEB-1)
CODE_TTL = 30 * 60.0
MAX_CODE_TRIES = 5
MAX_OPEN = 1000
START_FREE = 3              # registrations per IP without wait, then 60 s, 120 s, ... (LoginBackoff)
START_BASE = 60.0
START_MAX = 60 * 60.0
CODE_WAIT_BASE = 60.0       # wrong WEBCODEs past MAX_CODE_TRIES: the call waits 60 s, doubled ...
CODE_WAIT_MAX = 5 * 60.0    # ... up to 5 min (O-9 2; was the lifetime of a code, 30 min)
START_GLOBAL = 30           # registration starts of all clients per START_GLOBAL_S (each one a PBKDF2 hash):
START_GLOBAL_S = 10 * 60.0  # many /64 or addresses must not keep the hash slots of the login busy (W-23 W2)
START_NET = START_GLOBAL // 3   # share of one network (IPv4 /24, IPv6 /48) in it: one /48 holds many /64
#                                 with free starts each, it must not use up the quota of all (SECURITY>WEB-24 S2)
# open registrations of one call, one per client. A stranger's start never pushes another client's out
# (SECURITY>WEB-24 W3: with 4 /64 an attacker pushed the owner's out unnoticed): the bound is what the global
# start rate lets open within a code lifetime, so in practice no call reaches it; at the bound a start waits.
PER_CALL = START_GLOBAL * (int(math.ceil(CODE_TTL / START_GLOBAL_S)) + 1)

# start() results
REG_OK = 'ok'
REG_OFF = 'off'             # radio registration switched off by the sysop
REG_BAD_CALL = 'bad_call'
REG_OWNER = 'owner'         # "I hold this call" not ticked
REG_WAIT = 'wait'           # too many registrations from this IP
REG_BUSY = 'busy'           # no free hash slot
REG_PENDING = 'pending'     # no longer given since SECURITY>WEB-23 W3 (was: open from another IP, R21c)
# confirm() results (the BOX shows a text per key; never tells whether the call has an account)
CONF_OK = 'ok'
CONF_NO = 'no_code'         # no open registration for this call, or wrong code
CONF_EXPIRED = 'expired'
CONF_LOCKED = 'locked'      # call blocked or web account switched off
CONF_LOGIN = 'need_login'   # BBS password set, BBS login missing
CONF_ERROR = 'error'        # user DB not writable
CONF_OFF = 'off'
CONF_TELNET_OK = 'telnet_ok'    # target 'telnet': the telnet password is set (other keys: rights_manager's)

TARGET_WEB = 'web'
TARGET_TELNET = 'telnet'
TARGETS = (TARGET_WEB, TARGET_TELNET)
REG_BAD_TARGET = 'bad_target'
TELNET_REFUSED = 'telnet_reset_sysop'   # the one answer of a refused telnet start (SECURITY>WEB-98)


def new_code() -> str:
    return ''.join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))


def clean_code(raw) -> str:
    """ What the user typed -> code form (case, blanks and dashes ignored); '' if it cannot be one. """
    if not isinstance(raw, str) or len(raw) > 32:
        return ''
    code = raw.upper().replace(' ', '').replace('-', '')
    if len(code) != CODE_LEN or any(c not in CODE_ALPHABET for c in code):
        return ''
    return code


class _Open:
    __slots__ = ('call', 'pw_hash', 'code', 'expires', 'ip', 'tries', 'target')

    def __init__(self, call: str, pw_hash: str, code: str, expires: float, ip: str, target: str = TARGET_WEB):
        self.target = target
        self.call = call
        self.pw_hash = pw_hash
        self.code = code
        self.expires = expires
        self.ip = ip
        self.tries = 0


class TelnetRights:
    """ target 'telnet': the user DB side (DEV-UserDB, UserDB.rights_manager), imported when first used.
        user_db / own_calls: None = the running station's (tests give their own) """

    def __init__(self, user_db=None, own_calls=None):
        self.user_db = user_db
        self.own_calls = own_calls

    @staticmethod
    def _rm():
        from UserDB import rights_manager
        return rights_manager

    def password_error(self, call: str, password: str) -> str:
        return self._rm().telnet_password_error(call, password)

    def hash(self, password: str) -> str:
        return self._rm().hash_telnet_password(password)

    def reset_allowed(self, call: str) -> str:
        return self._rm().telnet_reset_allowed(call, user_db=self.user_db, own_calls=self.own_calls)

    def set_confirmed(self, call: str, pw_hash: str, *, bbs_login_proven, ip: str, via: str, notify) -> str:
        return self._rm().set_telnet_hash_confirmed(call, pw_hash, bbs_login_proven=bbs_login_proven, ip=ip,
                                                    via=via, user_db=self.user_db, notify=notify,
                                                    own_calls=self.own_calls)


class Registrations:
    """ Open registrations of BBS-Web and the account changes that follow from them.

        accounts:   object with state(call) -> (web_state, blocked) | None and
                    write(call, add_new=False, **fields) -> bool (UserDBAccounts)
        security:   WebSecurity of the BBS listener (audit, login_fail)
        notify:     callable(call, event, info: dict) -> None, PN to the owner (DEV-BBS); may be None
        slots:      semaphore shared with WebAuth (PBKDF2 slots), None = own
        on_change:  callable(call) after a password/state change (ends the web sessions of the call)
        on_change_failed: callable(call) if on_change raised (listener.recheck_user, B10)
        telnet:     TelnetRights (target 'telnet'); None = the user DB's
    """

    def __init__(self, accounts, security, notify=None, slots=None, on_change=None, on_change_failed=None,
                 clock=time.time,
                 enabled: bool = True, approve: bool = True, wait_slot: float = 5.0, telnet=None):
        self.accounts = accounts
        self.telnet = telnet if telnet is not None else TelnetRights()
        self.security = security
        self.notify = notify
        self.on_change = on_change
        self.on_change_failed = on_change_failed
        self.enabled = bool(enabled)
        self.approve = bool(approve)
        self._clock = clock
        self._slots = slots if slots is not None else threading.BoundedSemaphore(2)
        self._wait_slot = float(wait_slot)
        self._lock = threading.Lock()
        self._open = {}         # call -> [_Open] (oldest first, at most PER_CALL)
        self.ip_limit = LoginBackoff(free=START_FREE, base=START_BASE, maximum=START_MAX, clock=clock)
        # wrong old passwords of a password change, per session: who holds a stolen session cannot guess the
        # password at PBKDF2 speed (hunt R42 W-H12). Per session, not per call (SECURITY>WEB-24 W1): the change
        # is the owner's way to throw the thief out, the thief must not make him wait. Without the password the
        # thief gets no new sessions, so the guessing stays capped. Own counter, never the login of the owner.
        self.pw_backoff = LoginBackoff(clock=clock)
        self._starts = deque()          # (time, network) of the last registration starts of all clients (W2, S2)
        self._full_logged = {}          # 'all' / 'net' -> time of the last 'quota full' line (once per window)
        self.code_wait = LoginBackoff(free=MAX_CODE_TRIES, base=CODE_WAIT_BASE, maximum=CODE_WAIT_MAX, clock=clock)

    # ------------------------------------------------------------------ browser side
    def start(self, call_raw, password, owner_ok, ip: str, target: str = TARGET_WEB):
        """ -> (result, error key or '', code or '', seconds valid). target: 'web' (the BBS-Web account) or
        'telnet' (telnet password forgotten, PRIO 175) """
        if not self.enabled:
            return REG_OFF, '', '', 0
        if target not in TARGETS:
            return REG_BAD_TARGET, REG_BAD_TARGET, '', 0
        telnet = target == TARGET_TELNET
        call = base_call(call_raw)
        if not call:
            return REG_BAD_CALL, '', '', 0
        if owner_ok is not True:
            return REG_OWNER, '', '', 0
        password = password if isinstance(password, str) else ''
        err = self._telnet_rule(call, password) if telnet else check_web_password(call, password)
        if err:
            return err, err, '', 0
        group = ip_group(ip)            # IPv6 per /64 (SECURITY>WEB-23 W2)
        started = self._global_start(net_group(ip)) if self.ip_limit.wait(group) <= 0 else None
        if started is None:
            self.security.login_fail(ip, call, 'register_wait')
            return REG_WAIT, '', '', 0
        if telnet:
            # MUSS 2 at the start: after the rate checks, so asking which calls may is as slow as starting
            why = self._telnet_allowed(call)
            if why:
                self.ip_limit.fail(group)       # counts per IP (a probe), but used no hash slot of all clients
                self._global_refund(started)
                self.security.audit('web_register_fail', call, ip, target=target, why=why)
                # SECURITY>WEB-98 SOLL 1: one text for sysop, off, blocked and no entry - an anonymous browser
                # learns nothing about the call's state; the audit keeps the reason
                return TELNET_REFUSED, TELNET_REFUSED, '', 0
        if not self._slots.acquire(timeout=self._wait_slot):
            self._global_refund(started)    # busy is no start (W-24 S2)
            return REG_BUSY, '', '', 0
        try:
            pw_hash = self._telnet_hash(password) if telnet else hash_web_password(password)
        finally:
            self._slots.release()
        if not pw_hash:
            self._global_refund(started)
            return REG_BUSY, '', '', 0
        self.ip_limit.fail(group)       # every start counts; the wait only begins after START_FREE
        code = new_code()
        now = self._clock()
        with self._lock:
            self._expire(now)
            # own one of this target: replaced (SOLL 2 of SECURITY>USERDB-50), the other target's stays
            regs = [r for r in self._open.get(call, []) if ip_group(r.ip) != group or r.target != target]
            full = len(regs) >= PER_CALL    # never push a stranger's (or the owner's) registration out (W3)
            if not full:
                regs.append(_Open(call, pw_hash, code, now + CODE_TTL, ip, target))
                self._open.pop(call, None)
                # MAX_OPEN > PER_CALL: the global start rate keeps all open ones below it (test), last guard
                while self._open and sum(len(x) for x in self._open.values()) + len(regs) > MAX_OPEN:
                    self._open.pop(next(iter(self._open)))
                self._open[call] = regs
        if full:
            self.security.login_fail(ip, call, 'register_full')
            return REG_WAIT, '', '', 0
        self.security.audit('web_register', call, ip, open=len(regs), target=target)
        return REG_OK, '', code, int(CODE_TTL)

    def _telnet_rule(self, call: str, password: str) -> str:
        try:
            return self.telnet.password_error(call, password)
        except Exception as ex:     # noqa: BLE001 - the user DB side broken: no start (fail closed)
            logger.error(f'Web: telnet password rules not readable ({ex.__class__.__name__})')
            return REG_BUSY

    def _telnet_allowed(self, call: str) -> str:
        try:
            return str(self.telnet.reset_allowed(call) or '')
        except Exception as ex:     # noqa: BLE001 - fail closed
            logger.error(f'Web: telnet reset check failed ({ex.__class__.__name__})')
            return 'telnet_reset_sysop'

    def _telnet_hash(self, password: str) -> str:
        try:
            return str(self.telnet.hash(password) or '')
        except Exception as ex:     # noqa: BLE001
            logger.error(f'Web: telnet password not hashed ({ex.__class__.__name__})')
            return ''

    def _global_start(self, net: str):
        """ One more start allowed - of all clients (START_GLOBAL) and of this network (START_NET)? Counts it if
        so (sliding window START_GLOBAL_S) and returns its entry (for _global_refund), else None. A full quota is
        logged once per window. """
        now = self._clock()
        with self._lock:
            starts = self._starts
            while starts and now - starts[0][0] > START_GLOBAL_S:
                starts.popleft()
            full = 'all' if len(starts) >= START_GLOBAL else ''
            if not full and sum(1 for _t, n in starts if n == net) >= START_NET:
                full = 'net'
            if full:
                if now - self._full_logged.get(full, -START_GLOBAL_S - 1) > START_GLOBAL_S:
                    self._full_logged[full] = now
                    logger.warning(f'Web: registration starts full ({"all clients" if full == "all" else net}'
                                   f' within {int(START_GLOBAL_S // 60)} min) - further starts wait')
                    self.security.audit('web_register_quota', '', '', scope=full)
                return None
            entry = [now, net]          # a list: its own identity, also next to an equal start of the same net
            starts.append(entry)
            return entry

    def _global_refund(self, entry):
        """ Takes exactly this start back - not the last one, which may be another network's (W-26 NIT) """
        with self._lock:
            for i, other in enumerate(self._starts):
                if other is entry:
                    del self._starts[i]
                    return

    def cancel(self, call_raw) -> bool:
        """ The sysop drops the open registrations of a call; this also ends its wait for wrong codes (W-24 NIT:
        else the sysop had no way to unlock it) """
        call = base_call(call_raw)
        self._code_wait_end(call)
        with self._lock:
            return self._open.pop(call, None) is not None

    def _code_wait_end(self, call: str):
        """ The wait for wrong codes of call ends on every way """
        self.code_wait.ok_all(lambda key: key[0] == call)

    def is_open(self, call_raw) -> bool:
        now = self._clock()
        with self._lock:
            self._expire(now)
            return base_call(call_raw) in self._open

    def list_open(self) -> list:
        """ For the sysop: open registrations [{'call', 'minutes', 'ip'}], never the code. """
        now = self._clock()
        with self._lock:
            self._expire(now)
            return [{'call': r.call, 'minutes': int(math.ceil((r.expires - now) / 60)), 'ip': r.ip, 'target': r.target}
                    for call in sorted(self._open) for r in self._open[call]]

    def _expire(self, now: float) -> set:
        """ under _lock; -> calls that lost a registration by age """
        gone = set()
        for call in list(self._open):
            regs = [r for r in self._open[call] if r.expires >= now]
            if len(regs) != len(self._open[call]):
                gone.add(call)
            if regs:
                self._open[call] = regs
            else:
                del self._open[call]
        return gone

    # ------------------------------------------------------------------ radio side (BOX command WEBCODE <code>)
    def confirm(self, call_raw, code_raw, login_required: bool = False, logged_in: bool = False,
                channel: str = '') -> str:
        """ call_raw: source call of the BBS connection (never typed by the user).
        channel: where it came from, for the audit ('radio port 1', 'telnet', ...). """
        if not self.enabled:
            return CONF_OFF
        call = base_call(call_raw)
        code = clean_code(code_raw)
        if not call:
            return CONF_NO
        if login_required and logged_in is not True:
            self.security.audit('web_confirm_fail', call, '', why='need_login', via=channel)
            return CONF_LOGIN
        wait_key = (call, str(channel or '')[:16])
        if self.code_wait.wait(wait_key) > 0:
            self.security.audit('web_confirm_fail', call, '', why='wait', via=channel)
            return CONF_NO
        now = self._clock()
        with self._lock:
            expired = call in self._expire(now) and call not in self._open
            regs = self._open.get(call, [])
            reg = None
            for r in regs:                  # every code compared (no early end: same time for each)
                if code and hmac.compare_digest(code, r.code) and reg is None:
                    reg = r
            other = None
            if reg is not None:
                # confirmed: the other open ones of this call and target end too (a code confirms its own target)
                rest = [r for r in regs if r.target != reg.target]
                if rest:
                    self._open[call] = rest
                else:
                    del self._open[call]
                reg_failed = False
            elif regs:
                reg, reg_failed = regs[-1], True
            else:
                other = self._find_code(code) if code else None
                if other is not None:       # the code of another call: it leaked, drop that registration
                    rest = [r for r in self._open[other.call] if r is not other]
                    if rest:
                        self._open[other.call] = rest
                    else:
                        del self._open[other.call]
        if reg is None:
            self.code_wait.fail(wait_key)   # guessing without an own open registration counts too (W-24 NIT)
            if other is not None:
                self.security.audit('web_confirm_fail', call, '', why='code_of_other_call', other=other.call,
                                    via=channel)
                return CONF_NO
            self.security.audit('web_confirm_fail', call, '', why='expired' if expired else 'no_open', via=channel)
            return CONF_EXPIRED if expired else CONF_NO
        if reg_failed:
            self.code_wait.fail(wait_key)   # the registrations stay (W3)
            self.security.audit('web_confirm_fail', call, '', why='wrong_code', via=channel)
            return CONF_NO
        self._code_wait_end(call)           # the owner answered: no way waits any more
        if reg.target == TARGET_TELNET:
            return self._confirm_telnet(call, reg, login_required, logged_in, channel)
        state = self.accounts.state(call)
        old_state, blocked = state if state is not None else ('', False)
        if blocked or old_state == STATE_OFF:
            self.security.audit('web_confirm_fail', call, reg.ip, why='locked', via=channel)
            return CONF_LOCKED
        if old_state in (STATE_LIMITED, STATE_FULL):
            new_state = old_state                   # password forgotten: state stays
        else:
            new_state = STATE_LIMITED if self.approve else STATE_FULL
        if not self.accounts.write(call, add_new=True, web_pw_hash=reg.pw_hash, web_state=new_state,
                                   web_pw_set=_today(now)):
            return CONF_ERROR
        self._changed(call)
        new = old_state not in (STATE_LIMITED, STATE_FULL)
        self.security.audit('web_confirm', call, reg.ip, new=new, state=new_state, via=channel)
        self._notify(call, 'web_activated' if new else 'web_pw_reset', ip=reg.ip, time=_stamp(now), via=channel)
        return CONF_OK

    def _confirm_telnet(self, call: str, reg, login_required, logged_in, channel: str) -> str:
        """ target 'telnet': the code is used up here, set or not (§8). MUSS 1: only after the BBS login of this
        radio session - without a BBS password there is none, the sysop sets it then. """
        proven = login_required is True and logged_in is True
        try:
            why = self.telnet.set_confirmed(call, reg.pw_hash, bbs_login_proven=proven, ip=reg.ip, via=channel,
                                            notify=self.notify)
        except Exception as ex:     # noqa: BLE001 - not set: the owner starts again
            logger.error(f'Web: telnet password of {call} not set ({ex.__class__.__name__})')
            why = CONF_ERROR
        if why:
            self.security.audit('web_confirm_fail', call, reg.ip, why=str(why), target=TARGET_TELNET, via=channel)
            return str(why)
        self.security.audit('web_confirm', call, reg.ip, target=TARGET_TELNET, via=channel)
        return CONF_TELNET_OK

    def _find_code(self, code: str):
        for regs in self._open.values():
            for reg in regs:
                if hmac.compare_digest(code, reg.code):
                    return reg
        return None

    # ------------------------------------------------------------------ logged-in user
    def change_password(self, call_raw, old_password, new_password, ip: str, session: str = '') -> str:
        """ -> '' ok | error key ('web_pw_old', password rule keys, 'busy', 'error').
        session: the sid_hash of the asking session - the wait for wrong old passwords counts per session """
        call = base_call(call_raw)
        key = f'{call}|{session}'
        account = self.accounts.lookup(call) if call else None
        err = check_web_password(call, new_password if isinstance(new_password, str) else '')
        if err:
            return err
        if call and self.pw_backoff.wait(key) > 0:
            self.security.login_fail(ip, call, 'pw_change_wait')
            return 'web_pw_wait'
        if not self._slots.acquire(timeout=self._wait_slot):
            return 'busy'
        try:
            ok = verify_web_password(old_password, account.pw_hash if account is not None else '')
            new_hash = hash_web_password(new_password) if ok else ''
        finally:
            self._slots.release()
        if not ok or account is None or not account.can_login:
            if call:
                self.pw_backoff.fail(key)
            self.security.login_fail(ip, call, 'pw_change_old')
            return 'web_pw_old'
        self.pw_backoff.ok(key)
        if not self.accounts.write(call, web_pw_hash=new_hash, web_pw_set=_today(self._clock())):
            logger.error(f'Web: password change of {call} not stored (user DB not writable)')
            return 'error'
        self._changed(call)
        self.security.audit('web_pw_change', call, ip)
        self._notify(call, 'web_pw_changed', ip=ip, time=_stamp(self._clock()))
        return ''

    # ------------------------------------------------------------------ sysop (CLI WEBUSER / Tk-GUI, later W7)
    def sysop_set_state(self, call_raw, state: str, by: str = 'sysop') -> bool:
        """ approve (full), limit, switch off. Never creates an account without a password. """
        call = base_call(call_raw)
        if not call or state not in (STATE_LIMITED, STATE_FULL, STATE_OFF):
            return False
        cur = self.accounts.state(call)
        if cur is None or not cur[0]:
            return False
        if not self.accounts.write(call, web_state=state):
            return False
        if state == STATE_OFF:
            self._changed(call)
        self.security.audit('web_sysop_state', call, '', state=state, by=by)
        return True

    def sysop_create(self, call_raw, password, state: str = STATE_FULL, by: str = 'sysop') -> str:
        """ Gap audit A3: the local sysop sets up a BBS web account, or a new password, without the radio
        confirmation (the only way when 'registration by radio' is off). Local only (GUI web tab), never
        remote. -> '' | 'bad_call' | 'bad_state' | password rule key | 'locked' (block list) | 'busy' | 'error' """
        call = base_call(call_raw)
        if not call:
            return 'bad_call'
        if state not in (STATE_LIMITED, STATE_FULL):
            return 'bad_state'
        err = check_web_password(call, password if isinstance(password, str) else '')
        if err:
            return err
        cur = self.accounts.state(call)
        old_state, blocked = cur if cur is not None else ('', False)
        if blocked:
            return 'locked'
        if not self._slots.acquire(timeout=self._wait_slot):
            return 'busy'
        try:
            pw_hash = hash_web_password(password)
        finally:
            self._slots.release()
        now = self._clock()
        if not self.accounts.write(call, add_new=True, web_pw_hash=pw_hash, web_state=state,
                                   web_pw_set=_today(now)):
            return 'error'
        self.cancel(call)                       # an open radio registration is no longer needed
        self._changed(call)
        new = old_state not in (STATE_LIMITED, STATE_FULL)
        self.security.audit('web_sysop_create', call, '', state=state, new=new, by=by)
        self._notify(call, 'web_activated' if new else 'web_pw_reset', ip='', time=_stamp(now), via=by)
        return ''

    def sysop_reset(self, call_raw, by: str = 'sysop') -> bool:
        """ Password removed, account gone ('' = no web account); the owner registers again by radio. """
        call = base_call(call_raw)
        if not call or self.accounts.state(call) is None:
            return False
        if not self.accounts.write(call, web_pw_hash=None, web_state='', web_pw_set=''):
            return False
        self.cancel(call)
        self._changed(call)
        self.security.audit('web_sysop_reset', call, '', by=by)
        return True

    # ------------------------------------------------------------------ helpers
    def _changed(self, call: str):
        """ Account changed: end every web session of the call (on_change). If that fails, the change itself
        stays done and old sessions would live on (after a password change even for good). Fail closed
        (CLEANUP>WEB-2 B10): one ERROR line, and on_change_failed makes every following request of the call
        recheck the account at once (api_bbs._account_ok compares password fingerprint and state of the
        session): the old sessions end at their next request, the new one of a password change lives. """
        if self.on_change is None:
            return
        try:
            self.on_change(call)
        except Exception as ex:
            logger.error(f'Web: sessions of {call} not ended after an account change ({ex.__class__.__name__})'
                         f' - every request of the call now rechecks the account')
            if self.on_change_failed is not None:
                try:
                    self.on_change_failed(call)
                except Exception as ex2:
                    logger.error(f'Web: recheck of {call} not switched on ({ex2.__class__.__name__})')

    def _notify(self, call: str, event: str, **info):
        if self.notify is None:
            return
        try:
            self.notify(call, event, info)
        except Exception:
            pass        # the account change stands; the missing PN shows in the BBS log


def _today(now: float) -> str:
    return datetime.fromtimestamp(now).strftime('%Y-%m-%d')


def _stamp(now: float) -> str:
    return datetime.fromtimestamp(now).strftime('%Y-%m-%d %H:%M')


# ---------------------------------------------------------------------- BOX command  WEBCODE <code>
# Name/short form agreed with DEV-CLI (CLI>WEB-1: WEBCODE, WEBC; WEB stays the user DB command;
# log_args=False, the code must not reach the command log). DEV-BBS builds the command in cliBOX and
# only calls confirm_code(call, code) with the source call of the connection, then sends the text.
# Only one BBS-Web runs per PoPT, so there is one active set of registrations.
_ACTIVE = None
_ACTIVE_LOCK = threading.Lock()

BOX_TEXT = {
    'de': {
        CONF_OK: 'Web-Zugang bestaetigt.',
        CONF_NO: 'Code unbekannt. Bitte im Browser neu anmelden.',
        CONF_EXPIRED: 'Code abgelaufen. Bitte im Browser neu anmelden.',
        CONF_LOCKED: 'Web-Zugang gesperrt. Bitte an den Sysop wenden.',
        CONF_LOGIN: 'Bitte zuerst mit dem BBS-Passwort anmelden.',
        CONF_ERROR: 'Fehler beim Speichern. Bitte spaeter noch einmal.',
        CONF_OFF: 'Web-Anmeldung per Funk ist abgeschaltet.',
        CONF_TELNET_OK: 'Telnet-Passwort gesetzt.',
        'tn_err_call': 'Fuer dieses Rufzeichen nicht moeglich. Bitte an den Sysop wenden.',
        'telnet_reset_off': 'Telnet-Zugang ist abgeschaltet. Bitte an den Sysop wenden.',
        'telnet_reset_sysop': 'Fuer dieses Rufzeichen setzt der Sysop das Telnet-Passwort.',
        'telnet_reset_invalid': 'Code ungueltig. Bitte im Browser neu anfordern.',
        'telnet_reset_login': 'Erst mit dem BBS-Passwort anmelden; ohne BBS-Passwort setzt es der Sysop. '
                              'Code verbraucht.',
        'usage': 'Aufruf: WEBCODE <Code>  (Code von der Web-Anmeldung)',
    },
    'en': {
        CONF_OK: 'Web access confirmed.',
        CONF_NO: 'Unknown code. Please register again in the browser.',
        CONF_EXPIRED: 'Code expired. Please register again in the browser.',
        CONF_LOCKED: 'Web access locked. Please contact the sysop.',
        CONF_LOGIN: 'Please log in with your BBS password first.',
        CONF_ERROR: 'Could not save. Please try again later.',
        CONF_OFF: 'Web registration by radio is switched off.',
        CONF_TELNET_OK: 'Telnet password set.',
        'tn_err_call': 'Not possible for this call. Please contact the sysop.',
        'telnet_reset_off': 'Telnet access is switched off. Please contact the sysop.',
        'telnet_reset_sysop': 'For this call the sysop sets the telnet password.',
        'telnet_reset_invalid': 'Invalid code. Please request a new one in the browser.',
        'telnet_reset_login': 'Log in with your BBS password first; without one the sysop sets it. Code used up.',
        'usage': 'Usage: WEBCODE <code>  (code from the web registration)',
    },
    'nl': {
        CONF_OK: 'Webtoegang bevestigd.',
        CONF_NO: 'Onbekende code. Meld je opnieuw aan in de browser.',
        CONF_EXPIRED: 'Code verlopen. Meld je opnieuw aan in de browser.',
        CONF_LOCKED: 'Webtoegang geblokkeerd. Neem contact op met de sysop.',
        CONF_LOGIN: 'Log eerst in met je BBS-wachtwoord.',
        CONF_ERROR: 'Opslaan mislukt. Probeer het later opnieuw.',
        CONF_OFF: 'Webregistratie via de radio is uitgeschakeld.',
        CONF_TELNET_OK: 'Telnetwachtwoord ingesteld.',
        'tn_err_call': 'Niet mogelijk voor deze roepnaam. Neem contact op met de sysop.',
        'telnet_reset_off': 'Telnettoegang is uitgeschakeld. Neem contact op met de sysop.',
        'telnet_reset_sysop': 'Voor deze roepnaam stelt de sysop het telnetwachtwoord in.',
        'telnet_reset_invalid': 'Ongeldige code. Vraag in de browser een nieuwe aan.',
        'telnet_reset_login': 'Log eerst in met je BBS-wachtwoord; zonder stelt de sysop het in. Code verbruikt.',
        'usage': 'Gebruik: WEBCODE <code>  (code van de webregistratie)',
    },
}


def set_active(registrations):
    global _ACTIVE
    with _ACTIVE_LOCK:
        _ACTIVE = registrations


def get_active():
    with _ACTIVE_LOCK:
        return _ACTIVE


def box_web(call, args, login_required: bool = False, logged_in: bool = False, channel: str = '') -> str:
    """ BOX command WEBCODE <code>. call: source call of the connection. -> key for box_text().
    Without a running BBS-Web the answer is CONF_OFF. """
    if not isinstance(args, str) or not args.strip():
        return 'usage'
    reg = get_active()
    if reg is None:
        return CONF_OFF
    return reg.confirm(call, args.strip(), login_required=login_required, logged_in=logged_in, channel=channel)


def box_text(key: str, lang: str = 'de') -> str:
    table = BOX_TEXT.get(str(lang or 'de').lower()[:2], BOX_TEXT['en'])
    return table.get(key, table[CONF_NO])


def confirm_code(call, code, login_required: bool = False, logged_in: bool = False, channel: str = '',
                 lang: str = 'de'):
    """ For the BOX command (DEV-BBS): -> (ok, text to send). call: source call of the connection
    (SSID is ignored), never a call the user typed. login_required/logged_in: BBS password (block I)
    set / BBS login done. channel: for the audit, e.g. 'port 1' or 'telnet'. """
    key = box_web(call, code, login_required=login_required, logged_in=logged_in, channel=channel)
    return key in (CONF_OK, CONF_TELNET_OK), box_text(key, lang)
