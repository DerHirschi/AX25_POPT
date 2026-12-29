"""
S2 facade of the security system (core/ui_port/REGISTRIEREN.md; KOORDINATION>SECURITY-117): the security lines of
the system schema for schema.state and every user interface, without language - keys, states and numbers only.
The window builds its sentences from them (gui/security/model.line_sentence).

    query security.lines()      {'lines': [row of core.security.lines.line_rows, without the local address],
                                 'system': core.security.lines.system_facts}
    snapshot security.icon      {'active', 'level', 'notices_open', 'incoming' ('allow' | 'ignore' | 'reject' |
                                'unknown'), 'remote_lock'} for the status icon
                                of the main window, asked every second (KOORDINATION>SECURITY-124, GUI>KOORDINATION-326
                                B3); incoming and remote_lock since R62b (KOORDINATION>SECURITY-146)
    command security.incoming_set(mode)   admin: the global incoming mode (sec.set_incoming_mode, audited with the
                                old and the new mode) -> {ok, errors: [[path, reason]]}; an unknown mode is refused
                                with its reason, no exception
    command security.remote_lock_set(on)  admin: the remote lock (remote_lock.set_remote_locked, audited with the old
                                and the new state) -> {ok, stored, error}

R80 (SECURITY>KOORDINATION-770, N172/N173: switch, warning, audit instead of a lock): both local_only - open to a
remote admin (S4 net_admin; incoming_set in STEP_UP, remote_lock_set its ARG_RULES).
Locking from afar is the emergency switch: it ends the remote sessions too (net/api._validate 'remote_off'), the
caller's own included - unlocking is then only possible at the core computer (the window warns before). Unlocking
from afar never meets a lock: a locked station has no remote session. Audit who: 'GUI' / 'NET <call>'.

Role operator, local_only (a remote admin reads it, through net_mask.mask; a remote operator not). No address,
no call, no
rule detail beyond id and mode: the counts per line and the configured modes. Read only, from the published
snapshot of the engine (it builds that itself, no lock taken here). Tk-free.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.security import net_mask
from core.security.lines import line_rows, system_facts
from core.security.net_mask import net_answer
from core.security_modes import MODES
from core.ui_port.commands import command
from core.ui_port.queries import query, snapshot

ICON_LEVELS = ('off', 'ok', 'warn', 'alarm')


def _security_cfg(security) -> dict:
    """ the configuration the engine runs with (rule modes, whitelist switches); {} without a running engine """
    cfg = getattr(getattr(security, 'engine', None), 'cfg', None)
    return dict(cfg) if isinstance(cfg, dict) else {}


@query('security.lines', role='operator', local_only=True, with_client=True)
@net_answer
def _lines(core):
    """ the security lines of the system schema and its centre node: {'lines': [{service, port_id, proto, group,
        level, alarm, reason, num, events_1h, alerts_1h, bans, last_event, rules, whitelist}], 'system': {state,
        running, enabled, incoming, load_failed, events_1h, alerts_1h, bans, last_ban, notices_open}}; without a
        running security system every line is 'empty' with reason sec_line_down and the state is 'down' """
    get = getattr(core, 'get_security', None)
    security = get() if callable(get) else None
    snap = security.snapshot() if security is not None else {}
    snap = snap if isinstance(snap, dict) else {}
    cfg = _security_cfg(security)
    return {'lines': line_rows(snap, cfg), 'system': system_facts(snap)}


def _security(core):
    get = getattr(core, 'get_security', None)
    return get() if callable(get) else None


def _count(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


@snapshot('security.icon', role='operator', local_only=True)
def _icon(core):
    """ the status icon of the main window: {'active': running and switched on, 'level': off|ok|warn|alarm,
        'notices_open': open notices}. Cheap (engine.state() and the published status, no list copies).
        No security system, not running or an unknown level: 'off' - never 'ok' for what cannot be read """
    security = _security(core)
    if security is None:
        return {'active': False, 'level': 'off', 'notices_open': 0, 'incoming': _incoming(None),
                'remote_lock': _remote_lock()}
    state = security.state() if callable(getattr(security, 'state', None)) else {}
    state = state if isinstance(state, dict) else {}
    snap = security.snapshot() if callable(getattr(security, 'snapshot', None)) else {}
    status = snap.get('status') if isinstance(snap, dict) else None
    status = status if isinstance(status, dict) else {}
    active = bool(status) and bool(status.get('running', False)) and bool(status.get('enabled', False))
    level = str(state.get('level', 'off'))
    if level not in ICON_LEVELS or not active:
        level = 'off'
    return {'active': active, 'level': level, 'notices_open': _count(state.get('notices_open')),
            'incoming': _incoming(security), 'remote_lock': _remote_lock()}


# == R62b (KOORDINATION>SECURITY-146): incoming mode and remote lock for the GUI without core.security ===========
BY = 'gui'              # who switched, in the audit and the lock state (as the GUI did before)
BY_TEXT_MAX = 40        # remote_lock.BY_MAX


def _by(core, client) -> str:
    """ 'gui' locally (as before), 'NET <call>' for a remote admin (R80) """
    return net_mask.who(core, client) if net_mask.is_remote(core, client) else BY
ERROR_TEXT_MAX = 80


INCOMING_UNKNOWN = 'unknown'    # the facade could not read the mode (RECHTE>KOORDINATION-80 SOLL 1)


def _incoming(security) -> str:
    """ the incoming mode, cheap (a dict read of the engine, no lock): 'allow' | 'ignore' | 'reject' as the
        security system tells it (it gives 'ignore' itself when its config is unreadable - the ports then take that
        too). No security system, an error here or a value that is no mode -> INCOMING_UNKNOWN: the display must
        never look safer than the station is (without a security system the ports are open), so neither 'ignore'
        nor 'allow' for what this facade cannot read (RECHTE>KOORDINATION-80 SOLL 1) """
    try:
        if security is None:
            return INCOMING_UNKNOWN
        mode = security.incoming_mode()
        return mode if isinstance(mode, str) and mode in MODES else INCOMING_UNKNOWN
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('sec_ui_incoming', type(ex).__name__),
                      f"Security facade: incoming mode unreadable ({type(ex).__name__}) - shown as "
                      f"'{INCOMING_UNKNOWN}'")
        return INCOMING_UNKNOWN


def _remote_lock() -> dict:
    """ {locked, by, since, error} of core.security.remote_lock.lock_state(): no lock for readers (one tuple read),
        never raises; any error -> locked (fail closed) """
    try:
        from core.security.remote_lock import lock_state
        state = lock_state()
        state = state if isinstance(state, dict) else {}
        try:
            since = float(state.get('since') or 0.0)
        except (TypeError, ValueError):
            since = 0.0
        return {'locked': state.get('locked') is not False, 'by': str(state.get('by') or '')[:BY_TEXT_MAX],
                'since': since, 'error': str(state.get('error') or '')[:ERROR_TEXT_MAX]}
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('sec_ui_remote_lock', type(ex).__name__),
                      f'Security facade: remote lock state not readable ({type(ex).__name__}) - LOCKED')
        return {'locked': True, 'by': '', 'since': 0.0, 'error': type(ex).__name__}


@command('security.incoming_set', role='admin', slow=True, local_only=True, with_client=True, key='',
         result=True, args={'mode': str})
def _incoming_set(core, mode, client=None):
    """ the global incoming mode for all ports: allow / ignore / reject. Closing is saved before the answer
        (sec.set_incoming_mode); audited with old and new. {ok, errors: [[path, reason]]} - never an exception """
    if mode not in MODES:
        return {'ok': False, 'errors': [['incoming_mode', f"one of {', '.join(MODES)}"]]}
    security = _security(core)
    if security is None:
        return {'ok': False, 'errors': [['incoming_mode', 'security system not running']]}
    try:
        errors = security.set_incoming_mode(mode, who=_by(core, client))
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('sec_ui_incoming_set', type(ex).__name__),
                      f'Security facade: incoming mode {mode} not set ({type(ex).__name__})')
        return {'ok': False, 'errors': [['incoming_mode', type(ex).__name__]]}
    rows = [[str(p)[:80], str(r)[:200]] for p, r in list(errors or ())[:20]]
    return {'ok': not rows, 'errors': rows}


@command('security.remote_lock_set', role='admin', slow=True, local_only=True, with_client=True, key='',
         result=True, args={'on': bool})
def _remote_lock_set(core, on, client=None):
    """ switches the remote lock of all connections (stored at once, audited with old and new).
        {ok, stored, error}: ok - it applies now; stored False - not on disk (it holds until the next start) """
    if not isinstance(on, bool):        # second floor: check_args already refuses a non-bool (1 is no bool there)
        return {'ok': False, 'stored': False, 'error': 'on: true or false'}
    try:
        from core.security.remote_lock import set_remote_locked
        stored = bool(set_remote_locked(on, by=_by(core, client)))
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('sec_ui_remote_lock_set', type(ex).__name__),
                      f'Security facade: remote lock {"on" if on else "off"} failed ({type(ex).__name__})')
        return {'ok': False, 'stored': False, 'error': type(ex).__name__}
    return {'ok': True, 'stored': stored, 'error': '' if stored else _remote_lock()['error'] or 'not saved'}
