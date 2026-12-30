"""
S3.1 (fern_gui.md §3-§7): the seven ways of gui/1 without any socket. The listener (web/gui_listener.py) hands
over the parsed body, the token from the Authorization header, its connection key and the peer address; it gets
back (status, dict) and sends that in the wire form.

    api = GuiApi(core)
    status, answer = api.login(body, conn_key, ip)
    status, answer = api.request('query', token, body, conn_key, ip)

Login (§4.1, SECURITY>CORE-41/42):
  1. protocol version (no common one: ProtocolMismatch, no token, nothing counted);
  2. Security: login_wait('gui', call) and login_wait_ip('gui', ip) - over 0 or raising: refused (the password is
     still checked with the same cost, the answer is the same);
  3. check_gui_login(call, password) in the calling (HTTP) thread, never in the core round;
  4. report login_fail / login_ok with the call; audit 'gui' with a why from a fixed list, made after the check
     from cheap lookups (unknown, no_role, off, bad_pw, waiting) - the answer is always the same AuthFailed;
  5. a NetSession (origin 'net', role from the user DB), its event stream, token and ticket.
Every check that raises refuses (MUSS 4). The password is never kept, never logged.

S4 secret_read (fern_gui.md 4.5, 5.1, 5.2; core: core/ui_port/secret_gate.py, DEV-Core):
  * 'reveal': true on query / call (a bool, else WireError) asks the core for the unredacted answer; the core's
    gate refuses below admin, without a fresh step-up while gui.step_up is on (error StepUpRequired), and over
    the brake. A granted synchronous answer (job query, snapshot) carries 'secret': true here; job_done carries
    it from the core (slow, async, call).
  * 'step_up' {password}: the admin of the login enters the password again. Checked like a login
    (check_gui_login for the login's call, same role), braked and counted like one (login_wait, login_fail); ok
    calls ClientRecord.mark_step_up (valid clients.STEP_UP_S). Audit step_up / step_up_fail.
  * the login's peer address goes to ClientRecord.peer: the core's secret_read audit line names it (SKIZZE §3).
N199 (SECURITY>KOORDINATION-594): web/gui_listener builds the api with tls (does the listener use TLS) and
clear_net (outside loopback without TLS: the home network case).
TB-FG-2 (SECURITY>WEB-81, fern_gui.md §4.2a): the login answer carries a resume secret ('resume', 'resume_s'); after
a stall the client takes its login over on a new connection with resume(body) - no password. The new connection's
rules count (TLS, address group, N199 at accept, P137 at each answer), the step-up is dropped, the event stream is
new (the answer says resync), the account is checked again (a changed one ends the login). An unknown secret counts
into the login brake like login_fail; the answer is always the same. Audit resume_ok (ip_changed: a notice too) and
resume_fail with tls. The audit of login and step-up names tls (SOLL A,
C). With clear_net a reveal is refused before the core is asked (SOLL D: secrets never in clear text through the
network; loopback without TLS stays as it is) - unless secrets_plain (N201, the local switch gui.secrets_plain
"show secrets without TLS", off by default, read at each reveal): then as with TLS, each reveal audited
'secret_plain' with tls=False.
"""
import hashlib
import logging
import re
import threading
import time

from cfg.log_helpers import Throttle, log_throttled, mask_host, safe_text
from cfg.logger_config import logger
from core.ui_port import commands, net_admin, queries, wire
from core.ui_port.client import NetSession
from core.ui_port.commands import CommandRefused
from core.ui_port.jobs import JobFailed
from core.ui_port.net import MAX_GUI, PROTO, PROTOS
from core.ui_port.net.errors import (LOGIN_FAILED, AuthFailed, Busy, GuiError, ProtocolMismatch, Refused,
                                     Unavailable, WireError)
from core.ui_port.net import size_guard, transfers
from core.ui_port.net.stream import Collector, EventStream
from core.ui_port.net.tokens import TokenStore
from core.ui_port.queries import QueryRefused, QueryTimeout

CALL_RE = re.compile(r'^[A-Z0-9]{1,6}(-[0-9]{1,2})?\Z')
MAX_PASSWORD = 256
MAX_NAME = 64
WHY = ('unknown', 'bad_pw', 'no_role', 'off', 'waiting')     # audit of login_fail (SECURITY>CORE-41 KANN 1)
WAYS = ('ticket', 'events/attach', 'events', 'query', 'call', 'logout', 'step_up', 'part', 'parts')
PARTS_WANT_S = 10.0     # PRIO 168: a login changes its part size (POST parts, a resume with want) once in this time
PART_RETRY_S = 0.5      # PRIO 168 SOLL 1: retry_s of a part over the client's rate
BUSY_RETRY_S = 2.0      # PRIO 168 SOLL 3: retry_s of a large answer when the transfers of all logins are full
SECRET_NO_TLS = 'secrets are shown only over TLS: this remote GUI listener runs without TLS (home network)'
RESUME_FAILED = 'resume not possible, log in again'     # TB-FG-2: the one answer to every failed resume
RESUME_WHY = ('unknown', 'ended', 'reused', 'tls', 'ip', 'bound', 'waiting', 'idle', 'max_age', 'account_changed',
              'remote_off', 'check_failed', 'connection_closed')
STEP_UP_ERROR = 'StepUpRequired'    # error class of a reveal that needs the password again (O9; secret_gate)


def _own_version() -> str:
    try:
        from cfg.constant import VER
        return str(VER)
    except Exception:       # noqa: BLE001 - without a version no popt_version warning, nothing else
        return ''


def _get_security():
    from core.security import get_security
    return get_security()


def account_state(call: str):
    """ (why it cannot log in or '', fingerprint) from the user DB without a password check; the fingerprint
    changes with gui_role, gui_pw_hash and the block state (a change ends the login, §4.2) """
    from UserDB import rights_manager as rm
    db = rm._default_db()
    base = rm._base_call_of(call)
    entry = db.get_entry(base, add_new=False) if call else None
    if not entry:
        return 'unknown', None
    if rm.blocked_reason(call, db):
        return 'off', ('off',)
    role = getattr(entry, 'gui_role', '') or ''
    pw = getattr(entry, 'gui_pw_hash', None)
    if role not in rm.GUI_ROLES or not pw:
        return 'no_role', ('no_role',)
    return '', (role, hashlib.sha256(repr(pw).encode('utf-8', 'replace')).hexdigest())


def _remote_lock():
    from core.security import remote_lock
    return remote_lock


try:
    from core.ui_port.secret_gate import LIMIT_TEXT as _SECRET_LIMIT     # S4 brake: 429 like the other limits
except ImportError:                     # noqa - without the gate no brake text
    _SECRET_LIMIT = '\x00no gate'


# why a login ended, as the events answer may name it (R71 NetClient, WEB>GUI-9 d); anything else: 'ended'
ENDED_WHY = ('logout', 'replaced', 'idle', 'max_age', 'account_changed', 'password_changed', 'remote_off',
             'connection_closed', 'check_failed', 'listener_stop', 'resume_misuse')


def _remote_system() -> bool:
    """ gui.remote_system for the login answer and each events answer (KOORDINATION>WEB-32); False on an error """
    try:
        return net_admin.remote_system_on() is True
    except Exception:       # noqa: BLE001 - the core reads it as off then too
        return False


def _query_names(role: str) -> list:
    """ the queries this login may ask (core/ui_port/queries.names_for): the remote GUI enables its menu entries
    with them (gui/guiMain/ui_access.has_query); [] if the table cannot be read (fail-closed: has_query is then
    False for every name; the core checks each query by itself anyway) """
    try:
        from core.ui_port.queries import names_for
        return names_for('net', role)
    except Exception as ex:     # noqa: BLE001 - a login never fails on the list; the GUI then greys all (fail-closed)
        logger.warning(f'GUI listener: query list not built ({ex!r})')
        return []


def _slow_names(names) -> list:
    """ KOORDINATION>GUI-2-124: the slow ones of the login's queries - the remote GUI does not load the area
    modules, so it cannot tell a slow query by its own table; asked the plain way the core answers with the job id
    (core_query gave that number as the value). [] if the table cannot be read (the GUI then knows its base queries
    only, as before) """
    try:
        from core.ui_port.queries import QUERIES
        return [n for n in names if getattr(QUERIES.get(n), 'slow', False)]
    except Exception as ex:     # noqa: BLE001 - a login never fails on the list
        logger.warning(f'GUI listener: slow query list not built ({ex!r})')
        return []


def _names_of(role: str) -> dict:
    """ the name lists of a login / resume answer """
    queries_ = _query_names(role)
    return {'queries': queries_, 'slow_queries': _slow_names(queries_), 'commands': _command_names(role)}


def _command_names(role: str) -> list:
    """ PRIO 137: the commands this login may send (core/ui_port/commands.names_for): the remote GUI sends no other
    (no clock-driven refusal, no audit line each tick); [] if the table cannot be read (the GUI then takes its own
    base table, the core checks each command by itself anyway) """
    try:
        from core.ui_port.commands import names_for
        return names_for('net', role)
    except Exception as ex:     # noqa: BLE001 - a login never fails on the list
        logger.warning(f'GUI listener: command list not built ({ex!r})')
        return []


def _status_of(ex) -> int:
    if isinstance(ex, GuiError):
        return ex.status
    if isinstance(ex, QueryTimeout):
        return 504
    text = str(ex)
    if 'too many' in text or 'not queued' in text or _SECRET_LIMIT in text:
        return 429
    if commands.SECRET_REFUSED in text:     # 421 / S4: a secret only with reveal - a question of rights
        return 403
    if 'needs role' in text or 'only from the local' in text or 'unknown command' in text \
            or 'unknown query' in text or 'unknown client' in text:
        return 403
    # S4 core_only: what a remote admin may not do, a question of rights (net_admin's stable texts, DEV-Core)
    if net_admin.CORE_ONLY_TEXT in text or net_admin.REMOTE_SYSTEM_TEXT in text or net_admin.LOCAL_TEXT in text:
        return 403
    return 400


def _step_up_needed(ex) -> bool:
    try:
        from core.ui_port.secret_gate import STEP_UP_REQUIRED
    except ImportError:                 # noqa - without the gate there is no step-up
        return False
    return isinstance(ex, CommandRefused) and str(ex).startswith(STEP_UP_REQUIRED)


def error_answer(ex) -> tuple:
    """ (status, {'error', 'msg'}) of a refusal; the text of an unexpected error never travels. A reveal that needs
    a step-up is its own class (O9): 403 StepUpRequired - the client asks for the password and calls step_up """
    if _step_up_needed(ex):
        return 403, {'error': STEP_UP_ERROR, 'msg': safe_text(str(ex), 200)}
    if isinstance(ex, Busy):
        return 429, {'error': ex.error, 'msg': safe_text(str(ex), 200), 'retry_s': round(ex.retry_s, 2)}
    if isinstance(ex, (GuiError, CommandRefused, QueryTimeout, JobFailed)):
        return _status_of(ex), {'error': type(ex).__name__, 'msg': safe_text(str(ex), 200)}
    return 500, {'error': 'RuntimeError', 'msg': 'internal error'}


def _shown_plain(marks) -> bool:
    """ SECURITY>GUI-2-20 KANN 1: did this answer go out plain without reveal - then it is marked secret like a
    revealed one (the client never caches or logs it). R78 (KOORDINATION>CORE-166, GUI-2>KOORDINATION-259): read
    from the gate that decided the answer (queries._mark), never decided a second time; no mark set or anything
    odd counts as secret (fail-closed: a plain answer must never reach the client's query cache unmarked) """
    try:
        return marks.get('secret', True) is not False
    except Exception:       # noqa: BLE001 - fail-closed: marked
        return True


def _secret(answer: dict, reveal: bool) -> dict:
    """ S4: a granted reveal answered without an error is unredacted - the client never caches or logs it.
    SECURITY>WEB-82: the mark is always there (False too) - a client takes an answer without it as secret """
    answer['secret'] = bool(reveal)
    return answer


class GuiApi:
    def __init__(self, core, get_security=None, login_fn=None, account_fn=None, lock=None, max_gui: int = MAX_GUI,
                 idle_s=None, max_s=None, clock=None, collector=None, tls: bool = True, clear_net: bool = False,
                 secrets_plain: bool = False, resume_s=None):
        self.core = core
        self.tls = tls is True                      # N199: for the audit
        self.clear_net = clear_net is not False     # N199: no reveal (fail closed: anything but False counts)
        # N201: True or a callable (read at each reveal, the switch gui.secrets_plain); anything else: off
        self.secrets_plain = secrets_plain if callable(secrets_plain) else secrets_plain is True
        self._get_security = get_security or _get_security
        self._login_fn = login_fn
        self._account_fn = account_fn or account_state
        self._lock_mod = lock
        kw = {}
        if idle_s is not None:
            kw['idle_s'] = idle_s
        if max_s is not None:
            kw['max_s'] = max_s
        if clock is not None:
            kw['clock'] = clock
        if resume_s is not None:
            kw['resume_s'] = resume_s
        self.transfers = transfers.TransferStore(clock=clock)     # §5.3 large results in parts
        # client ids of the logins with caps 'parts' - the owner of their transfers: it stays over a resume
        # (TB-FG-2), the token does not
        self._parts = set()
        self._part_of = {}          # PRIO 168: client id -> its part size (clamp_part_bytes of its want)
        self._want_at = {}          # client id -> monotonic time of its last change of the part size (PARTS_WANT_S)
        self.store = TokenStore(max_gui=max_gui, validate=self._validate, on_end=self._on_end,
                                on_misuse=self._on_misuse, on_drop=self._on_drop, **kw)
        self.drop_conn = None       # TB-FG-2: the listener's drop_conn(conn_key) closes a taken-over connection
        self.collector = collector or Collector()
        self._clock = clock
        self._replaced_throttle = Throttle(self.REPLACED_NOTICE_S, **({'clock': clock} if clock else {}))
        self.popt_ver = _own_version()
        self._closing = False
        self._lock = threading.Lock()
        from core.ui_port.clients import set_password_changed_hook
        set_password_changed_hook(self.password_changed)     # S4 KANN 4: gui.own_password_set ends the others

    # ------------------------------------------------------------------ helpers
    def _sec(self):
        return self._get_security()

    def _report(self, ip, kind, **detail):
        try:
            self._sec().report('gui', ip, kind, **detail)
        except Exception as ex:     # noqa: BLE001 - the request is answered anyway
            log_throttled(logger, logging.ERROR, ('gui_report', kind, ex.__class__.__name__),
                          f'GUI listener: security report {kind} failed ({ex.__class__.__name__})')

    TLS_AUDIT = ('login_ok', 'login_fail', 'step_up', 'step_up_fail', 'secret_refused',      # N199: tls=True/False
                 'secret_plain', 'secret_plain_session', 'resume_ok', 'resume_fail')

    def _audit(self, action, call='', ip='', **detail):
        if action in self.TLS_AUDIT:
            detail.setdefault('tls', self.tls)
        try:
            self._sec().audit('gui', action, call=call, ip=ip, **detail)
        except Exception as ex:     # noqa: BLE001
            log_throttled(logger, logging.ERROR, ('gui_audit', action, ex.__class__.__name__),
                          f'GUI listener: audit {action} failed ({ex.__class__.__name__})')

    REPLACED_NOTICE_S = 600         # at most one notice per call in 10 minutes; the notice key counts repeats

    def _notice_replaced(self, call, ip):
        """ R68 S4: a new login of call replaced its old one - an info notice at the core machine (never on the
        wire: a stranger must not learn whether a call is logged in); throttled per call """
        if not self._replaced_throttle.allow(('gui_replaced', call))[0]:
            return
        try:
            self._sec().notice('gui', 'login_replaced', text=f'remote GUI: a new login of {call} replaced the old',
                               text_key='sec_ntc_gui_replaced', args={'call': call, 'ip': mask_host(ip)},
                               severity='info', key=f'gui|login_replaced|{call}')
        except Exception as ex:     # noqa: BLE001 - the login stands anyway
            log_throttled(logger, logging.ERROR, ('gui_notice', ex.__class__.__name__),
                          f'GUI listener: notice login_replaced failed ({ex.__class__.__name__})')

    def _lock_state(self):
        mod = self._lock_mod or _remote_lock()
        return mod.is_remote_locked(), mod.lock_generation()

    def _check_login(self, call, password) -> str:
        fn = self._login_fn
        if fn is None:
            from UserDB.rights_manager import check_gui_login as fn
        role = fn(call, password)
        return role if role in ('admin', 'operator', 'viewer') else ''

    @staticmethod
    def _dummy(password):
        try:
            from UserDB.rights_manager import dummy_gui_verify    # CORE-262: the cost of a GUI password check
            dummy_gui_verify(password)
        except Exception as ex:     # noqa: BLE001 - only the time; B-0318: logged (SECURITY>KOORDINATION-405 KANN)
            log_throttled(logger, logging.WARNING, ('gui_dummy', ex.__class__.__name__),
                          f'GUI listener: dummy password check failed ({ex.__class__.__name__})')

    # ------------------------------------------------------------------ token life
    def _validate(self, login) -> str:
        locked, gen = self._lock_state()
        if locked:
            return 'remote_off'
        if gen != login.lock_gen:
            return 'remote_off'
        why, fingerprint = self._account_fn(login.call)
        if why or fingerprint != login.fingerprint:
            return 'account_changed'
        return ''

    def _on_end(self, login, why):
        self.transfers.drop_login(login.client_id)         # §5.3: its large results go with it, at once
        self._parts.discard(login.client_id)
        self._part_of.pop(login.client_id, None)
        self._want_at.pop(login.client_id, None)
        stream, login.stream = login.stream, None
        if stream is not None:
            stream.close()
        try:
            login.session.close()
        except Exception as ex:     # noqa: BLE001
            log_throttled(logger, logging.ERROR, ('gui_session_close', ex.__class__.__name__),
                          f'GUI listener: session close failed ({ex.__class__.__name__})')
        self._audit('session_end' if why != 'logout' else 'logout', call=login.call, ip=login.ip,
                    role=login.role, why=str(why))
        logger.info(f'GUI listener: {login.client_id} ({login.role}) ended: {why}')

    def _on_drop(self, conn_key):
        fn = self.drop_conn
        if fn is not None:
            fn(conn_key)

    def _on_misuse(self, kind, login, ip):
        self._report(ip, kind)
        self._audit(kind, call=getattr(login, 'call', '') if login is not None else '', ip=ip)
        log_throttled(logger, logging.WARNING, ('gui_misuse', kind, ip),
                      f'GUI listener: {kind} from {mask_host(ip)}')

    # ------------------------------------------------------------------ login
    def login(self, body, conn_key, ip: str) -> tuple:
        try:
            return 200, self._login(body, conn_key, ip)
        except Exception as ex:     # noqa: BLE001 - every error refuses (MUSS 4)
            if not isinstance(ex, GuiError):
                log_throttled(logger, logging.ERROR, ('gui_login', ex.__class__.__name__),
                              f'GUI listener: login failed ({ex.__class__.__name__}) - refused', exc_info=True)
                ex = AuthFailed(LOGIN_FAILED)
            return error_answer(ex)

    def _login(self, body, conn_key, ip) -> dict:
        if self._closing:
            raise Unavailable('closing')
        if not isinstance(body, dict):
            raise WireError('a JSON object is needed')
        proto = body.get('proto')
        if not isinstance(proto, list) or not any(p in PROTOS for p in proto if isinstance(p, str)):
            raise ProtocolMismatch(f'this core speaks {", ".join(PROTOS)}')
        chosen = next(p for p in proto if isinstance(p, str) and p in PROTOS)
        if self.store.bound(conn_key):
            raise Refused('this connection already belongs to a login')
        locked, gen = self._lock_state()
        if locked:
            raise Unavailable('remote control is off')
        raw_call, password = body.get('call'), body.get('password')
        call = raw_call.strip().upper() if isinstance(raw_call, str) else ''
        if not isinstance(password, str) or len(password) > MAX_PASSWORD:
            password = ''
        well_formed = bool(CALL_RE.match(call))
        brake_call = call if well_formed else safe_text(call, 12)
        sec = self._sec()
        try:
            waiting = sec.login_wait('gui', brake_call) > 0 or sec.login_wait_ip('gui', ip) > 0
        except Exception as ex:     # noqa: BLE001 - a brake that raises refuses (MUSS 4)
            log_throttled(logger, logging.ERROR, ('gui_login_wait', ex.__class__.__name__),
                          f'GUI listener: login brake not readable ({ex.__class__.__name__}) - refused')
            waiting = True
        if waiting:
            self._dummy(password)
            self._audit('login_fail', call=brake_call, ip=ip, why='waiting')
            raise AuthFailed(LOGIN_FAILED)
        role = ''
        if well_formed and password:
            try:
                role = self._check_login(call, password)
            except Exception as ex:     # noqa: BLE001 - refused
                log_throttled(logger, logging.ERROR, ('gui_login_check', ex.__class__.__name__),
                              f'GUI listener: password check failed ({ex.__class__.__name__}) - refused')
                role = ''
        else:
            self._dummy(password)
        fingerprint = None
        why = ''
        try:
            why, fingerprint = self._account_fn(call) if well_formed else ('unknown', None)
        except Exception as ex:     # noqa: BLE001 - no fingerprint: no login (SOLL 3)
            log_throttled(logger, logging.ERROR, ('gui_account', ex.__class__.__name__),
                          f'GUI listener: account state not readable ({ex.__class__.__name__}) - refused')
            why, role = 'unknown', ''
        if not role or why:
            self._report(ip, 'login_fail', call=brake_call)
            self._audit('login_fail', call=brake_call, ip=ip, why=why if why in WHY else 'bad_pw')
            raise AuthFailed(LOGIN_FAILED)
        if not self.store.free(call):
            self._audit('login_fail', call=call, ip=ip, why='full')
            raise Refused('too many remote GUIs logged in')
        session = NetSession(self.core, role, account=call)
        try:
            from core.ui_port.clients import registry
            rec = registry(self.core).get(session.client_id)
            if rec is not None:
                rec.peer = str(ip or '')        # S4: for the core's secret_read audit line (SKIZZE §3)
                if role == 'admin':
                    rec.plain = self._plain_of(call, ip)    # PRIO 137: read at each answer (the switch may change)
                    rec.plain()                             # on at the login: its audit line now
        except Exception as ex:     # noqa: BLE001 - only an audit detail; the login goes on
            log_throttled(logger, logging.WARNING, ('gui_peer', ex.__class__.__name__),
                          f'GUI listener: peer address not handed to the core ({ex.__class__.__name__})')
        try:
            stream = EventStream(self.core, session.client_id, role, self.collector, clock=self._clock)
        except Exception:
            session.close()
            raise
        replaces = any(lg.call == call for lg in self.store.logins())
        try:
            login, token, ticket = self.store.new(call, role, session, conn_key, ip, fingerprint, gen)
        except Exception:
            stream.close()
            session.close()
            raise
        login.stream = stream
        login.tls = self.tls
        resume = self.store.new_resume(login)
        caps = body.get('caps')
        if isinstance(caps, list) and transfers.CAP in caps:
            self._use_parts(login, stream)
            self._set_want(login.client_id, body.get('parts'), brake=False)
        if replaces:
            self._notice_replaced(call, ip)
        self._report(ip, 'login_ok', call=call)
        self._audit('login_ok', call=call, ip=ip, role=role)
        logger.info(f'GUI listener: {session.client_id} logged in ({role}) from {mask_host(ip)}')
        warn = []
        their = body.get('popt_ver')
        if isinstance(their, str) and self.popt_ver and their != self.popt_ver:
            warn.append('popt_version')
        return {'token': token, 'role': role, 'client_id': session.client_id, 'proto': chosen,
                'popt_ver': self.popt_ver, 'warn': warn, 'idle_s': int(self.store.idle_s),
                'max_s': int(self.store.max_s), 'ticket': ticket, 'remote_system': _remote_system(),
                **_names_of(role),
                'resume': resume, 'resume_s': int(self.store.resume_s) if resume else 0, **self._caps_of(login.client_id)}

    # ------------------------------------------------------------------ resume (TB-FG-2)
    def resume(self, body, conn_key, ip: str) -> tuple:
        try:
            return 200, self._resume(body, conn_key, ip)
        except Exception as ex:     # noqa: BLE001 - every error refuses (MUSS 4); always the same answer
            if not isinstance(ex, GuiError):
                log_throttled(logger, logging.ERROR, ('gui_resume', ex.__class__.__name__),
                              f'GUI listener: resume failed ({ex.__class__.__name__}) - refused', exc_info=True)
            if not isinstance(ex, (Unavailable, ProtocolMismatch, WireError)):
                ex = AuthFailed(RESUME_FAILED)
            return error_answer(ex)

    def _resume(self, body, conn_key, ip) -> dict:
        if self._closing:
            raise Unavailable('closing')
        if not isinstance(body, dict):
            raise WireError('a JSON object is needed')
        proto = body.get('proto')
        if not isinstance(proto, list) or not any(p in PROTOS for p in proto if isinstance(p, str)):
            raise ProtocolMismatch(f'this core speaks {", ".join(PROTOS)}')
        chosen = next(p for p in proto if isinstance(p, str) and p in PROTOS)
        if self._lock_state()[0]:
            raise Unavailable('remote control is off')
        sec = self._sec()
        try:
            waiting = sec.login_wait_ip('gui', ip) > 0
        except Exception as ex:     # noqa: BLE001 - a brake that raises refuses (MUSS 4)
            log_throttled(logger, logging.ERROR, ('gui_resume_wait', ex.__class__.__name__),
                          f'GUI listener: login brake not readable ({ex.__class__.__name__}) - resume refused')
            waiting = True
        if waiting:
            self._audit('resume_fail', ip=ip, why='waiting')
            raise AuthFailed(RESUME_FAILED)
        try:
            login, token, ticket, secret, ip_changed = self.store.resume(body.get('resume'), conn_key, ip, self.tls)
        except AuthFailed:
            why = self.store.resume_why() or 'unknown'
            if why == 'unknown':
                self._report(ip, 'login_fail')      # a guessed secret counts into the login brake
            self._audit('resume_fail', ip=ip, why=why if why in RESUME_WHY else 'ended')
            if why in ('reused', 'tls', 'ip'):
                self._notice_resume_misuse(ip, why)     # the login ended: the station's sysop learns it
            raise
        call, role = login.call, login.role
        old_stream, login.stream = login.stream, None
        try:
            login.stream = EventStream(self.core, login.client_id, role, self.collector, clock=self._clock)
        except Exception:
            self.store.end(login, 'check_failed')
            raise
        finally:
            if old_stream is not None:
                old_stream.close()      # SOLL 1: what waited for the old connections is gone: the client resyncs
        if login.client_id in self._parts:
            # §5.3 with TB-FG-2: the client resyncs - its open transfers go (a part asked again: Gone, it asks the
            # query again); the new stream shapes job_done as the old one did
            self.transfers.drop_login(login.client_id)
            self._use_parts(login, login.stream)
            if isinstance(body.get('parts'), dict) and 'want' in body['parts']:
                try:
                    self._set_want(login.client_id, body['parts'])     # counts against the brake (Security)
                except Busy:
                    pass        # within PARTS_WANT_S: the size stays, the resume goes on (the answer names it)
        try:
            from core.ui_port.clients import registry
            rec = registry(self.core).get(login.client_id)
            if rec is None:
                raise Unavailable('the session is gone')
            rec.step_up_until = None        # MUSS 2: the secret is no step-up - the password is needed again
            rec.peer = str(ip or '')
            if role == 'admin':
                rec.plain = self._plain_of(call, ip)    # P137 of the new connection, read at each answer
        except Exception:
            self.store.end(login, 'check_failed')       # fail closed: an old step-up must not survive
            raise
        self._audit('resume_ok', call=call, ip=ip, role=role, ip_changed=bool(ip_changed))
        if ip_changed:
            self._notice_resumed(call, ip)
        logger.info(f'GUI listener: {login.client_id} ({role}) resumed from {mask_host(ip)}')
        return {'token': token, 'role': role, 'client_id': login.client_id, 'proto': chosen, 'ticket': ticket,
                'resume': secret, 'resume_s': int(self.store.resume_s), 'resync': True,
                'idle_s': int(self.store.idle_s), 'max_s': int(self.store.max_s), 'remote_system': _remote_system(),
                **_names_of(role),
                **(self._caps_of(login.client_id) if login.client_id in self._parts else {})}

    def _notice_resume_misuse(self, ip, why):
        """ CORE>WEB-12 SOLL 1, SECURITY>WEB-83 KANN 1: a used secret again, or the right one on the wrong way -
        a copy of it is around; the login ended. A notice at the core machine (never on the wire) """
        try:
            self._sec().notice('gui', 'resume_misuse', text=f'remote GUI: a resume secret was shown again or from '
                                                             f'elsewhere ({why}) - the login ended',
                               text_key='sec_ntc_gui_resume_misuse', args={'why': why, 'ip': mask_host(ip)},
                               severity='warning', key=f'gui|resume_misuse|{why}')
        except Exception as ex:     # noqa: BLE001 - the login ended anyway; the audit line has it
            log_throttled(logger, logging.ERROR, ('gui_notice', ex.__class__.__name__),
                          f'GUI listener: notice resume_misuse failed ({ex.__class__.__name__})')

    def _notice_resumed(self, call, ip):
        """ SECURITY>WEB-81 3): a resume over TLS from another address - a notice at the core machine """
        try:
            self._sec().notice('gui', 'resume_ip_changed', text=f'remote GUI: the login of {call} went on from '
                                                                 f'another address', text_key='sec_ntc_gui_resume_ip',
                               args={'call': call, 'ip': mask_host(ip)}, severity='warning',
                               key=f'gui|resume_ip_changed|{call}')
        except Exception as ex:     # noqa: BLE001 - the resume stands; the audit line has it
            log_throttled(logger, logging.ERROR, ('gui_notice', ex.__class__.__name__),
                          f'GUI listener: notice resume_ip_changed failed ({ex.__class__.__name__})')

    # ------------------------------------------------------------------ the other ways
    def request(self, way: str, token, body, conn_key, ip: str, query: dict = None, still_bound=None) -> tuple:
        try:
            return 200, self._request(way, token, body or {}, conn_key, ip, query or {}, still_bound)
        except Exception as ex:     # noqa: BLE001 - every error refuses (MUSS 4)
            if not isinstance(ex, (GuiError, CommandRefused, QueryTimeout, JobFailed)):
                log_throttled(logger, logging.ERROR, ('gui_request', way, ex.__class__.__name__),
                              f'GUI listener: {way} failed ({ex.__class__.__name__}) - refused', exc_info=True)
            return error_answer(ex)

    def _request(self, way, token, body, conn_key, ip, query, still_bound) -> dict:
        if self._closing:
            raise Unavailable('closing')
        if way not in WAYS:
            raise Refused('unknown way')
        if not isinstance(body, dict):
            raise WireError('a JSON object is needed')
        if way == 'events/attach':
            login = self.store.attach(token, body.get('ticket'), conn_key, ip)
            return {'ok': True, 'seq': login.stream.seq if login.stream is not None else 0}
        try:
            login = self.store.check(token, conn_key, ip, event=way == 'events')
        except AuthFailed:
            why = self.store.ended_why(token) if way == 'events' else ''
            if not why:
                raise
            # R71: the login ended between two event requests - its holder learns why, as in a waiting one
            return {'seq': 0, 'events': [], 'ended': why if why in ENDED_WHY else 'ended'}
        if way == 'events':
            return self._events(login, query, conn_key, still_bound)
        if way == 'ticket':
            return {'ticket': self.store.new_ticket(login)}
        if way == 'logout':
            self.store.end(login, 'logout')
            return {'ok': True}
        if way == 'step_up':
            return self._step_up(login, body, ip)
        if way == 'part':
            return self._part(login, body)
        if way == 'parts':
            if login.client_id not in self._parts:
                raise Refused("no caps 'parts' at the login")
            return {'ok': True, 'part_bytes': self._set_want(login.client_id, body)}
        name, args = body.get('name'), body.get('args', {})
        if not isinstance(name, str) or not name or len(name) > MAX_NAME:
            raise (QueryRefused if way == 'query' else CommandRefused)('a name is needed')
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise (QueryRefused if way == 'query' else CommandRefused)(f'{name}: arguments must be a dict')
        reveal = body.get('reveal', False)
        if not isinstance(reveal, bool):
            raise WireError("'reveal' must be true or false")
        session = login.session
        if reveal and self.clear_net:
            if not self._secrets_plain():
                # N199 SOLL D: no secret through a listener without TLS - before the core's gate (no brake counted)
                self._audit('secret_refused', call=login.call, ip=ip, why='no_tls')
                raise Refused(SECRET_NO_TLS)
            # N201: the local switch is on - as with TLS (the core's gate decides), every reveal audited tls=False.
            # Written before the gate: asked=True - a request, the core's secret_read line says whether it was shown
            # (SECURITY>WEB-76 KANN 1)
            self._audit('secret_plain', call=login.call, ip=ip, name=name, asked=True)
        if way == 'query' and body.get('async', False) is not False:
            if body.get('async') is not True:
                raise QueryRefused("'async' must be true or false")
            marks = {}      # R78 (KOORDINATION>CORE-166): the secret mark from the gate that decided the answer
            kind, value = queries.submit_query(self.core, 'net', session.role, name, args, client=session.client_id,
                                               reveal=reveal, marks=marks)
            if kind == 'value':
                snaps = getattr(self.core, 'ui_snapshots', None)
                version = int(snaps.get(name)[0]) if snaps is not None else 0
                return self._sized_answer(login, name, _secret({'ok': True, 'value': value, 'version': version},
                                                               reveal or _shown_plain(marks)))
            return {'ok': True, 'job_id': value}        # job_done carries secret (core)
        if way == 'query':
            marks = {}
            value = queries.run_query(self.core, 'net', session.role, name, args, client=session.client_id,
                                      reveal=reveal, marks=marks)
            q = queries.QUERIES.get(name)
            if q is not None and q.kind == 'snapshot':
                snaps = getattr(self.core, 'ui_snapshots', None)
                version = int(snaps.get(name)[0]) if snaps is not None else 0
                return self._sized_answer(login, name, _secret({'ok': True, 'value': value, 'version': version},
                                                               reveal or _shown_plain(marks)))
            if q is not None and q.slow:
                return {'ok': True, 'job_id': value}
            return self._sized_answer(login, name, _secret({'ok': True, 'value': value},
                                                           reveal or _shown_plain(marks)))
        job_id = commands.dispatch(self.core, 'net', session.role, name, args, client=session.client_id,
                                   reveal=reveal)
        return {'ok': True, 'job_id': job_id}

    def _plain_of(self, call: str, ip: str):
        """ PRIO 137: ClientRecord.plain of an admin login - _transport_plain read at each answer; every change
        from off to on writes one audit line secret_plain_session (at the login, and N201 switched on during it:
        SECURITY>GUI-2-20 KANN 2), none per answer """
        state = {'on': False}
        lock = threading.Lock()

        def plain() -> bool:
            on = self._transport_plain()
            with lock:
                turned_on = on and not state['on']
                state['on'] = on
            if turned_on:
                self._audit('secret_plain_session', call=call, ip=ip)
            return on
        return plain

    def _transport_plain(self) -> bool:
        """ PRIO 137 (secret_gate.standing): may this listener carry what an admin sees unredacted - TLS or
        loopback (no clear_net), or the local switch N201 'secrets without TLS' on. Never raises """
        return (not self.clear_net) or self._secrets_plain()

    # ------------------------------------------------------------------ §5.3 large results in parts
    def _sized_answer(self, login, name, answer) -> dict:
        """ a query answer whose value is over PART_BYTES in the wire form: a transfer for a login with caps
            'parts' (part 0 in place of value), JobFailed 'too large for this client' for one without when it
            would not fit a wire message; anything else as it is """
        if 'value' not in answer:
            return answer
        try:
            text = wire.dumps(answer['value']).encode('utf-8')
        except (TypeError, ValueError):
            return answer               # the listener answers 'no wire data' as before
        size = len(text)
        if size <= self._threshold(login.client_id):
            return answer
        if login.client_id not in self._parts:
            if size + 4096 <= size_guard.ANSWER_BYTES:
                return answer
            size_guard.note('query', name, size)
            raise JobFailed(transfers.too_large_text(name, size, size_guard.ANSWER_BYTES, for_client=True))
        try:
            meta, part0 = self.transfers.offer(login.client_id, name, text, secret=answer.get('secret') is True,
                                               part_bytes=self._part_size(login.client_id))
        except JobFailed as ex:
            size_guard.note('query', name, size, transfers.result_max())
            if 'busy' in str(ex):       # SOLL 3: room again soon - the client may send it once more (CORE>WEB-18)
                raise Busy(str(ex), retry_s=BUSY_RETRY_S, error='JobFailed') from None   # the name as before
            raise
        out = {k: v for k, v in answer.items() if k != 'value'}
        out['transfer'], out['part'] = meta, {'n': 0, 'data': part0}
        return out

    def delivery_hook(self, way, answer):
        """ §5.3 M2: sent(ok) for an answer that names transfers - a query answer with part 0, a part answer, an
            events answer with a job_done carrying a transfer; their idle clocks start when it is written. None:
            the answer names none """
        with_part, without = [], []
        if isinstance(answer, dict):
            t = answer.get('transfer')
            if isinstance(t, dict) and isinstance(answer.get('part'), dict):
                with_part.append(t.get('id'))               # a query answer: part 0 in it
            elif way == 'part' and isinstance(t, str) and 'data' in answer:
                with_part.append(t)
            for ev in ((answer.get('events') or ()) if way == 'events' else ()):
                f = ev.get('f') if isinstance(ev, dict) else None
                if isinstance(f, dict) and isinstance(f.get('transfer'), dict):
                    without.append(f['transfer'].get('id'))
        if not with_part and not without:
            return None
        store = self.transfers

        def sent(_ok):
            # written or failed: either way the clock runs from here - a failed write leaves a part asked again
            if with_part:
                store.delivered(with_part)
            if without:
                store.delivered(without, sending=False)
        return sent

    def _caps_of(self, owner=None) -> dict:
        """ the login answer's offer of §5.3 (also in a resume answer: the client keeps or drops its caps);
        part_bytes the login's (PRIO 168) """
        return {'caps': [transfers.CAP], 'parts': {'part_bytes': self._part_size(owner),
                                                   'result_max': transfers.result_max()}}

    def _part_size(self, owner) -> int:
        """ PRIO 168: the part size of a login """
        return self._part_of.get(owner, transfers.PART_BYTES)

    def _threshold(self, owner) -> int:
        """ PRIO 168: an answer over it becomes a transfer - the login's part size, at least THRESHOLD_MIN (a
        small answer in parts only costs round trips, WEB>CORE-40) """
        return max(transfers.THRESHOLD_MIN, self._part_size(owner))

    def _set_want(self, owner, parts, brake: bool = True) -> int:
        """ PRIO 168: {'want': bytes} of a login (at the login, a resume, POST parts) -> its part size, clamped
        (transfers.clamp_part_bytes); no dict or no want: PART_BYTES. Busy (429) within PARTS_WANT_S of its last
        change (brake: POST parts and a resume; the login is none). Open transfers keep their own size """
        want = parts.get('want') if isinstance(parts, dict) else None
        size = transfers.clamp_part_bytes(want)
        now = (self._clock or time.monotonic)()
        if brake:
            last = self._want_at.get(owner)
            if last is not None and now - last < PARTS_WANT_S:
                raise Busy('parts: too many changes of the part size', retry_s=PARTS_WANT_S - (now - last))
            self._want_at[owner] = now      # the login's own want is no change: the first POST parts is free
        self._part_of[owner] = size
        return size

    def _use_parts(self, login, stream):
        """ caps 'parts' at the login (and again on the new stream of a resume): answers and job_done over
            PART_BYTES become transfers, slow results may reach result_max (queries._limit_of reads the record) """
        owner = login.client_id
        self._parts.add(owner)
        stream.shape = lambda kind, fields: self._shape_event(owner, kind, fields)
        try:
            from core.ui_port.clients import registry
            rec = registry(self.core).get(login.client_id)
            if rec is not None:
                rec.result_max = transfers.result_max()
        except Exception as ex:     # noqa: BLE001 - slow results then stay at RESULT_MAX_BYTES; the login goes on
            log_throttled(logger, logging.WARNING, ('gui_parts_rec', ex.__class__.__name__),
                          f'GUI listener: result_max not handed to the core ({ex.__class__.__name__})')

    def _shape_event(self, owner, kind, fields):
        """ EventStream.shape of a login with caps 'parts': a job_done whose result is over PART_BYTES carries a
            transfer instead (the client pulls all parts); over result_max or no room: ok False with the reason.
            PRIO 168: the threshold is the part size of the owner's login """
        if kind != 'job_done' or not isinstance(fields, dict) or fields.get('result') is None:
            return kind, fields
        try:
            text = wire.dumps(fields['result']).encode('utf-8')
        except (TypeError, ValueError):
            return kind, fields
        if len(text) <= self._threshold(owner):
            return kind, fields
        out = {k: v for k, v in fields.items() if k != 'result'}
        name = str(fields.get('name') or 'job_done')
        try:
            out['transfer'], _part0 = self.transfers.offer(owner, name, text, secret=fields.get('secret') is True,
                                                        served=False, part_bytes=self._part_size(owner))
        except JobFailed as ex:
            size_guard.note('job_done', name, len(text), transfers.result_max())
            out.update(size_guard.result_lost(fields, str(ex)))
        return kind, out

    @staticmethod
    def _may_name(login, name) -> bool:
        """ before each part (§5.3): the login still there and its role still covering the query or command (a job
            name '<client>:?<query>:<n>' or '<client>:<command>', or a plain query name) """
        if login.ended or not isinstance(name, str):
            return False
        if ':?' in name:
            name = name.split(':?', 1)[1].rsplit(':', 1)[0]
        elif name not in queries.QUERIES and ':' in name:
            name = name.split(':', 2)[1]        # '<client>:<command>[:<target>]' (commands.Command.job_name)
        q = queries.QUERIES.get(name)
        entry = q or commands.COMMANDS.get(name)
        if entry is None:
            return False
        if commands.role_rank(login.role) < commands.role_rank(entry.role):
            return False
        return not (q is not None and queries._net_refused(q, 'net', login.role))

    def _part(self, login, body) -> dict:
        tid = body.get('transfer')
        if body.get('cancel') is True:
            self.transfers.cancel(login.client_id, tid)
            return {'ok': True}
        n = body.get('n')
        self._take_part_rate(login)
        data, of, secret = self.transfers.part(login.client_id, tid, n, may=lambda nm: self._may_name(login, nm))
        out = {'ok': True, 'transfer': tid, 'n': n, 'of': of, 'data': data}
        if secret:
            out['secret'] = True
        return out

    def _take_part_rate(self, login):
        """ PRIO 168 SOLL 1: a part costs the client's rate like a query (clients.RATE_PER_S, no exception for
        parts); over it Busy with retry_s. No record (login ending): the part then answers Gone itself """
        try:
            from core.ui_port.clients import registry
            rec = registry(self.core).get(login.client_id)
            why = rec.take_rate() if rec is not None else ''
        except Exception as ex:     # noqa: BLE001 - fail closed: no part without the brake
            log_throttled(logger, logging.ERROR, ('gui_part_rate', ex.__class__.__name__),
                          f'GUI listener: part rate not readable ({ex.__class__.__name__}) - refused')
            raise Busy('part: too many requests', retry_s=PART_RETRY_S) from None
        if why:
            raise Busy('part: too many requests', retry_s=PART_RETRY_S)

    def _secrets_plain(self) -> bool:
        """ N201: the switch 'show secrets without TLS'; only exactly True counts, an error counts as off """
        try:
            value = self.secrets_plain() if callable(self.secrets_plain) else self.secrets_plain
        except Exception:       # noqa: BLE001 - fail closed: no secret in clear text
            return False
        return value is True

    # ------------------------------------------------------------------ S4 step-up
    def _step_up(self, login, body, ip) -> dict:
        """ the password of the login's account again (fern_gui.md 4.5): braked and counted as a login, never
        kept or logged; ok: ClientRecord.mark_step_up() """
        call, role = login.call, login.role
        if role != 'admin':
            raise Refused('step_up: only for an admin login')
        password = body.get('password')
        if not isinstance(password, str) or not password or len(password) > MAX_PASSWORD:
            password = ''
        sec = self._sec()
        try:
            waiting = sec.login_wait('gui', call) > 0 or sec.login_wait_ip('gui', ip) > 0
        except Exception as ex:     # noqa: BLE001 - a brake that raises refuses (MUSS 4)
            log_throttled(logger, logging.ERROR, ('gui_step_up_wait', ex.__class__.__name__),
                          f'GUI listener: login brake not readable ({ex.__class__.__name__}) - step-up refused')
            waiting = True
        ok = False
        if waiting:
            self._dummy(password)
        elif password:
            try:
                ok = self._check_login(call, password) == role
            except Exception as ex:     # noqa: BLE001 - refused
                log_throttled(logger, logging.ERROR, ('gui_step_up_check', ex.__class__.__name__),
                              f'GUI listener: password check failed ({ex.__class__.__name__}) - step-up refused')
        else:
            self._dummy(password)
        if not ok:
            if not waiting:
                self._report(ip, 'login_fail', call=call)       # counts into the login brake (3/h)
            self._audit('step_up_fail', call=call, ip=ip, role=role, why='waiting' if waiting else 'bad_pw')
            raise Refused('step-up failed')     # 403, not 401: the login itself stays
        from core.ui_port.clients import registry
        rec = registry(self.core).get(login.session.client_id)
        if rec is None:     # the login ended meanwhile (logout race): the right password counts into no brake
            self._audit('step_up_fail', call=call, ip=ip, role=role, why='no_record')    # SECURITY>WEB-46 KANN 1
            raise Refused('step-up failed')
        rec.mark_step_up()
        self._audit('step_up', call=call, ip=ip, role=role, login=login.client_id)
        logger.info(f'GUI listener: {login.client_id} step-up ok')
        from core.ui_port.clients import STEP_UP_S
        return {'ok': True, 'valid_s': int(STEP_UP_S)}

    def _events(self, login, query, conn_key, still_bound) -> dict:
        try:
            seq = int(query.get('seq', 0))
            wait = float(query.get('wait', 25))
        except (TypeError, ValueError):
            raise WireError('seq and wait must be numbers') from None
        if seq < 0:
            raise WireError('seq must not be negative')
        stream = login.stream
        if stream is None:
            raise AuthFailed('not logged in')

        def bound():
            return login.event_conn == conn_key and not login.ended and (still_bound is None or still_bound())
        answer = stream.wait(seq, wait, still_bound=bound)
        if not answer.get('resync'):    # a resync answer stays {'resync', 'seq'} (§6.2)
            answer['remote_system'] = _remote_system()  # KOORDINATION>WEB-32: the switch may change in a session
            size = size_guard.wire_size(answer)
            if size > size_guard.ANSWER_BYTES:
                # TW-P147-1: the stream cut its events already - should the frame still not fit: resync (the client
                # reads again), never an answer the client cannot take
                size_guard.note('events', 'answer', size)
                answer = {'resync': True, 'seq': stream.seq}
        if login.ended:     # the login ended while this request waited: the client learns why (no secret in it)
            answer['ended'] = login.ended if login.ended in ENDED_WHY else 'ended'
        return answer

    # ------------------------------------------------------------------ life
    def tick(self):
        """ about once a second (reaper): ends what is no longer good; "remote off" ends every login """
        self.store.sweep()
        self.transfers.sweep()

    def conn_closed(self, conn_key):
        self.store.conn_closed(conn_key)

    def password_changed(self, account: str, client_id: str):
        """ the hook of gui.own_password_set (core job thread, S4 KANN 4 via DEV-Rechte): the other logins of the
        account (its base call, any SSID) end with 'password_changed'; the caller's own login takes the new
        fingerprint and stays. Raising is harmless: then the fingerprint ends every login at the next check
        (fail-closed), the caller's too """
        base = str(account or '').upper().split('-')[0]
        if not base:
            return
        for login in self.store.logins():
            if login.call.split('-')[0] != base:
                continue
            if login.client_id == client_id and client_id:
                why, fingerprint = self._account_fn(login.call)
                if not why:
                    self.store.set_fingerprint(login, fingerprint)     # under the store's lock (WEB-47 KANN 1)
                continue
            self.store.end(login, 'password_changed')

    def close(self, why: str = 'listener_stop'):
        self._closing = True
        from core.ui_port import clients
        if clients._PW_HOOK[0] == self.password_changed:     # only our own (a newer listener keeps its hook)
            clients.set_password_changed_hook(None)
        self.store.clear(why)
        self.collector.stop()
