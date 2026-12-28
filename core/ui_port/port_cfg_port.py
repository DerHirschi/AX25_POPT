"""
S2 (Fern-GUI), settings windows of the ports (KOORDINATION>CORE-65, CONFIG>KOORDINATION-140 A1-A5):

    command port.apply_cfg(port_id, reinit=True)   the saved config of a port -> the running port (live when it can,
                                                   else a restart of this port only when reinit); its result
                                                   {result, connections} also as job_done.result to the caller
                                                   (R56: the port settings page says a restart disconnected)
    command port.reinit(port_id)                   restart a port with its saved config (also: start a new one)
    command port.delete(port_id)                   disconnect, close, remove config and port file, release its
                                                   Dire Wolf instance and GPIO inputs (slow: closing waits for
                                                   the device)
    event   port_cfg_applied(port_id, result, connections, effect, keys)
            result: 'none' | 'live' | 'reinit' (restart started) | 'reinit_needed' (reinit=False) | 'deleted';
            connections: the port's connections before (a restart disconnects them);
            effect (PRIO 157, port.apply_cfg only, else ''): 'none' | 'live' | 'new_conn' (some keys only for new
            connections, running links keep their values) | 'restart'; keys: {class: [changed keys]}

port.* is local only (S6) and needs the role admin. job_done says ok/failed; the result comes as the event,
before job_done. Tk-free (Python >= 3.8).
"""
from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed

APPLIED_LIVE, APPLIED_NONE, APPLIED_REINIT = 'live', 'none', 'reinit'


def _cfg():
    from cfg.popt_config import POPT_CFG
    return POPT_CFG


def _connections(port) -> int:
    conns = getattr(port, 'connections', None)
    try:
        return len(conns) if conns else 0
    except TypeError:
        return 0


def _report(core, port_id) -> dict:
    """ PRIO 157: effect and keys by class of the last apply_port_cfg ({} for reinit/delete without one) """
    try:
        rep = core.port_manager.apply_report(port_id)
    except Exception:       # noqa: BLE001 - a port manager without the report (tests, older stand-ins)
        return {}
    return rep if isinstance(rep, dict) else {}


def _announce(core, port_id, result, connections, report=None):
    events = getattr(core, 'ui_events', None)
    if events is not None:
        report = report or {}
        events.publish('port_cfg_applied', port_id=int(port_id), result=str(result), connections=int(connections),
                       effect=str(report.get('effect', '')), keys=dict(report.get('keys') or {}))
    snaps = getattr(core, 'ui_snapshots', None)
    if snaps is not None:
        snaps.mark_dirty('ports')


def _saved(port_id) -> dict:
    cfg = _cfg().get_port_CFG_fm_id(port_id)
    if not cfg:
        raise JobFailed(f'port {port_id}: no saved config')
    return cfg


@command('port.apply_cfg', role='admin', args={'port_id': int, 'reinit': (bool, True)}, result=True)
def _port_apply_cfg(core, port_id, reinit):
    """ the saved config of a port to the running port: live when the port can take it, else (reinit) a restart
        of this port only (its connections are disconnected). Result: event port_cfg_applied """
    _saved(port_id)
    pm = core.port_manager
    connections = _connections(pm.ax25_ports.get(port_id))
    result = pm.apply_port_cfg(port_id)
    report = _report(core, port_id)
    if result == APPLIED_REINIT:
        if reinit:
            pm.reinit_port(port_id)
        else:
            result = 'reinit_needed'
    _announce(core, port_id, result, connections, report)
    return {'result': str(result), 'connections': int(connections), 'effect': str(report.get('effect', '')),
            'keys': dict(report.get('keys') or {})}


@command('port.reinit', role='admin', args={'port_id': int})
def _port_reinit(core, port_id):
    """ restarts a port with its saved config (starts it, when it does not run yet; e.g. a new INTERN pair) """
    _saved(port_id)
    pm = core.port_manager
    connections = _connections(pm.ax25_ports.get(port_id))
    pm.reinit_port(port_id)
    _announce(core, port_id, APPLIED_REINIT, connections)


@command('port.delete', role='admin', slow=True, args={'port_id': int})
def _port_delete(core, port_id):
    """ deletes a port: disconnect its stations, close it, remove its config and port file, release its Dire Wolf
        instance when no other port names it """
    from cfg.cfg_fnc import del_port_data
    cfg = _cfg()
    saved = _saved(port_id)
    dw_name = saved.get('parm_ext_instance') or ''
    pm = core.port_manager
    connections = _connections(pm.ax25_ports.get(port_id))
    core.connection_manager.disco_conn_fm_port(port_id)
    pm.close_port(port_id)
    try:        # KOORDINATION>DIREWOLF-37: free its GPIO DCD / PTT inputs now, not at the next PoPT start
        from poptGPIO.edge_service import release_port_inputs
        release_port_inputs(port_id)
    except Exception as ex:
        logger.error(f'UI port.delete: GPIO inputs of port {port_id} not released: {ex!r}')
    if not cfg.del_port_CFG_fm_id(port_id):
        raise JobFailed(f'port {port_id}: config not deleted (see the log)')
    try:
        del_port_data(port_id)
    except OSError as ex:
        logger.warning(f'UI port.delete: port file of port {port_id} not removed: {ex!r}')
    if dw_name:
        from core.ext_process.direwolf_setup import release_port_instance
        get = getattr(core, 'get_ext_process', None)
        release_port_instance(cfg, dw_name, get() if callable(get) else None, background=False)
    cfg.request_save()
    _announce(core, port_id, 'deleted', connections)
