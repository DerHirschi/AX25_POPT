"""
S2 facade of the security system (core/ui_port/REGISTRIEREN.md; KOORDINATION>SECURITY-117): the security lines of
the system schema for schema.state and every user interface, without language - keys, states and numbers only.
The window builds its sentences from them (gui/security/model.line_sentence).

    query security.lines()      {'lines': [row of core.security.lines.line_rows, without the local address],
                                 'system': core.security.lines.system_facts}
    snapshot security.icon      {'active', 'level', 'notices_open'} for the status icon of the main window, asked
                                every second (KOORDINATION>SECURITY-124, GUI>KOORDINATION-326 B3)

Role operator, local only (the whole area security.* stays local, LOCAL_ONLY_PREFIXES). No address, no call, no
rule detail beyond id and mode: the counts per line and the configured modes. Read only, from the published
snapshot of the engine (it builds that itself, no lock taken here). Tk-free.
"""
from core.security.lines import line_rows, system_facts
from core.ui_port.queries import query, snapshot

ICON_LEVELS = ('off', 'ok', 'warn', 'alarm')


def _security_cfg(security) -> dict:
    """ the configuration the engine runs with (rule modes, whitelist switches); {} without a running engine """
    cfg = getattr(getattr(security, 'engine', None), 'cfg', None)
    return dict(cfg) if isinstance(cfg, dict) else {}


@query('security.lines', role='operator', local_only=True)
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
        return {'active': False, 'level': 'off', 'notices_open': 0}
    state = security.state() if callable(getattr(security, 'state', None)) else {}
    state = state if isinstance(state, dict) else {}
    snap = security.snapshot() if callable(getattr(security, 'snapshot', None)) else {}
    status = snap.get('status') if isinstance(snap, dict) else None
    status = status if isinstance(status, dict) else {}
    active = bool(status) and bool(status.get('running', False)) and bool(status.get('enabled', False))
    level = str(state.get('level', 'off'))
    if level not in ICON_LEVELS or not active:
        level = 'off'
    return {'active': active, 'level': level, 'notices_open': _count(state.get('notices_open'))}
