"""
S2 facade of the security system (core/ui_port/REGISTRIEREN.md; KOORDINATION>SECURITY-117): the security lines of
the system schema for schema.state and every user interface, without language - keys, states and numbers only.
The window builds its sentences from them (gui/security/model.line_sentence).

    query security.lines()      {'lines': [row of core.security.lines.line_rows, without the local address],
                                 'system': core.security.lines.system_facts}

Role operator, local only (the whole area security.* stays local, LOCAL_ONLY_PREFIXES). No address, no call, no
rule detail beyond id and mode: the counts per line and the configured modes. Read only, from the published
snapshot of the engine (it builds that itself, no lock taken here). Tk-free.
"""
from core.security.lines import line_rows, system_facts
from core.ui_port.queries import query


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
