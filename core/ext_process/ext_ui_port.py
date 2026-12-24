"""
S2 facade of the external programs (Dire Wolf instances, core/ext_process; core/ui_port/REGISTRIEREN.md).
For the Dire Wolf tab of the port settings (gui/settings/port_settings/direwolf_views.py) and the port delete
(gui/settings/guiPortSettings.py, U8), so they need no live ExtProcessManager (CONFIG>KOORDINATION-140 B 6/7).

    ext.instance   query, admin: state of one instance (ExtProcessInstance.snapshot()) and its last log lines
    ext.release    command, admin, slow: the instance goes when no port names it any more (release_port_instance)

admin: the program's output and its state name ports and addresses. Everything local_only (S3: DEV-Security).
Tk-free, Python >= 3.8.
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

LOG_LINES_MAX = 1000        # lines of one answer at most (the ring of an instance holds 500)


def _cfg():
    from cfg.popt_config import POPT_CFG      # late: as core/ui_port/cfg_port.py
    return POPT_CFG


def _manager(core):
    get = getattr(core, 'get_ext_process', None)
    return get() if callable(get) else None


@query('ext.instance', role='admin', args={'name': str, 'lines': (int, 200)}, local_only=True)
def _instance(core, name, lines):
    """ one external program by its instance name: {found, state, log}; state is the manager's snapshot of it
        (state, own, ready, pid, uptime, last_rc, last_error, restarts, ...) or None, log its last lines """
    if not 0 <= lines <= LOG_LINES_MAX:
        raise ValueError(f'lines: 0..{LOG_LINES_MAX}')
    mgr = _manager(core)
    inst = mgr.get_instance(name) if (mgr is not None and name) else None
    if inst is None:
        return {'found': False, 'state': None, 'log': []}
    return {'found': True, 'state': dict(inst.snapshot()), 'log': [str(line) for line in inst.get_log(lines)]}


@command('ext.release', role='admin', slow=True, local_only=True, args={'name': str}, key='name')
def _release(core, name):
    """ the port of the instance was deleted or is no Dire Wolf port any more: when no port names it, the
        instance leaves the config ('ext_process') and the process manager, which stops an own program first
        (a foreign one is never touched). Slow: the stop waits for the program. """
    from core.ext_process.direwolf_setup import instance_in_use, release_port_instance
    cfg = _cfg()
    if not name:
        raise ValueError('name: empty')
    if instance_in_use(cfg, name):
        raise JobFailed(f'instance {name} is still used by a port')
    mgr = _manager(core)
    known = any(isinstance(i, dict) and i.get('name') == name for i in (cfg.get_ext_process_cfg() or []))
    if not known and (mgr is None or mgr.get_instance(name) is None):
        raise JobFailed(f'no instance {name}')
    release_port_instance(cfg, name, mgr, background=False)
