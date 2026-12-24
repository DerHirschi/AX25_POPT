"""
S2 (Fern-GUI), port groups (KOORDINATION>CORE-78 i/j/k, GUI-2>CORE-5; gui/portgroup/window.py):

    command portgroup.apply()                 the running ports take over the saved 'portGroup_cfg'
                                              (PortManager.set_portGroup_fm_cfg); the window sends it after the
                                              job_done of cfg.set. JobFailed names the configured groups that are
                                              not active (invalid, or not enough of their ports running; the log
                                              says why) - the window shows 'saved, not taken over'
    query   portgroup.state(port_id)          the running group of the configured primary port_id (cfg_primary):
                                              None or {'snapshot': PortGroup.snapshot(), 'stations':
                                              PortGroup.station_rows()}; the window reads it every 2 s
    command portgroup.reset_counters(port_id) member counters and station table of that group from zero

The groups live in the ports (DEV-AX25), the regrouping in core/port_manager.py; this module only calls them.
apply admin, state and reset_counters operator; all local only (S3: Security). Tk-free (Python >= 3.8).
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query


def _manager(core):
    manager = getattr(core, 'port_manager', None)
    if manager is None:
        raise JobFailed('no port manager')
    return manager


def _group(core, port_id):
    """ the active group whose configured primary is port_id (a member may stand in for it) """
    get_groups = getattr(_manager(core), 'get_port_groups', None)
    groups = get_groups() if callable(get_groups) else {}
    for group in list(dict(groups or {}).values()):
        if getattr(group, 'cfg_primary', getattr(group, 'primary', None)) == port_id:
            return group
    return None


def _plain(value):
    """ the rows of PortGroup are plain already; tuples/sets of a future field as lists, other objects as text """
    if isinstance(value, dict):
        return {(k if isinstance(k, (str, int)) and not isinstance(k, bool) else str(k)): _plain(v)
                for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_plain(v) for v in value]
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def _configured() -> list:
    """ the configured primary ports of 'portGroup_cfg' (as validate_groups reads them) """
    from ax25.ax25_ports.port_group import normalize_group_cfg
    from cfg.popt_config import POPT_CFG
    out = []
    for cfg in dict(POPT_CFG.get_portGroup_CFG() or {}).values():
        try:
            prim = normalize_group_cfg(cfg)['primary']
        except Exception:       # noqa: an entry validate_groups refuses as well - it is not active then
            continue
        if isinstance(prim, int) and prim >= 0:
            out.append(prim)
    return out


@command('portgroup.apply', role='admin', local_only=True, args={})
def _apply(core):
    """ the running ports take over the saved port groups; JobFailed: configured groups that are not active """
    manager = _manager(core)
    active = manager.set_portGroup_fm_cfg() or {}
    missing = sorted(set(_configured()) - set(active))
    snaps = getattr(core, 'ui_snapshots', None)
    if snaps is not None:
        snaps.mark_dirty('ports')
    if missing:
        raise JobFailed(f"port groups not active: {', '.join(map(str, missing))} (see the log)")


@query('portgroup.state', role='operator', local_only=True, args={'port_id': int})
def _state(core, port_id):
    """ None or {'snapshot': group state, 'stations': one row per station heard by the group} """
    group = _group(core, port_id)
    if group is None:
        return None
    return {'snapshot': _plain(group.snapshot()), 'stations': _plain(group.station_rows())}


@command('portgroup.reset_counters', role='operator', local_only=True, args={'port_id': int})
def _reset_counters(core, port_id):
    """ member counters and station table of the group from zero; TX lock and filters stay """
    group = _group(core, port_id)
    if group is None:
        raise JobFailed(f'port {port_id}: no active port group')
    group.reset_counters()
