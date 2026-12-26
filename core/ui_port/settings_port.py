"""
S2 (Fern-GUI), the rest of the settings windows that act on running parts (KOORDINATION>CORE-66 part 3,
CONFIG>KOORDINATION-140 H17/K23, -141 points 25/26). All admin and local only:

    command core.autosave_reinit      the autosave interval of the main config (gui param_autosave) takes effect
    command stat.delete(call)         an own station: its config, digi and pipe entries and its user data (slow:
                                      saves at once); cfg.set refuses to remove records
    command web.apply                 after saving the web settings: changed web areas restart (slow)
    command dx.set_cfg(changes)       DX mode settings (keys of cfg/dx_mode_cfg); a running mode keeps going

Tk-free (Python >= 3.8).
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query


def _cfg():
    from cfg.popt_config import POPT_CFG
    return POPT_CFG


@command('core.autosave_reinit', role='admin', local_only=True, args={})
def _core_autosave_reinit(core):
    """ the autosave interval of the saved GUI parameters (param_autosave) takes effect now """
    core.api.set_autosave_param()


@command('stat.delete', role='admin', slow=True, local_only=True, args={'call': str})
def _stat_delete(core, call):
    """ deletes an own station: config, digi and pipe entries, user data; the main config is saved at once """
    if not call:
        raise ValueError('call needed')
    if not _cfg().del_stat_CFG_fm_call(call):
        raise JobFailed(f'{call}: no such station')


@command('web.apply', role='admin', slow=True, local_only=True, args={})
def _web_apply(core):
    """ after saving the web settings: the changed web areas restart, without a PoPT restart """
    from web.service import apply_web
    if apply_web('ui') is None:
        raise JobFailed('the web service is not running or could not apply the settings (see the log)')


@query('web.status', role='admin', local_only=True)
def _web_status(core):
    """ GUI>CORE-18: the state of the web areas (web/service.WebService.status(): bbs, sys and, once configured, gui
    with running, address, sessions, problem, tls, loopback, proxy); None when the web service does not run """
    from web.service import get_web_service
    service = get_web_service()
    return service.status() if service is not None else None


@command('dx.set_cfg', role='admin', local_only=True, args={'changes': dict})
def _dx_set_cfg(core, changes):
    """ changes of the DX mode settings (keys of cfg/dx_mode_cfg; unknown ones are ignored, values normalized);
        saved with the main config (writer thread) """
    from automation.dx_mode_view import get_dx
    if not changes:
        raise ValueError('no changes')
    dx = get_dx(core)
    cfg = _cfg()
    if dx is not None and callable(getattr(dx, 'set_cfg', None)):
        dx.set_cfg(changes, by='ui', save=False)
    else:
        cfg.set_dx_mode_cfg(dict(cfg.get_dx_mode_cfg(), **changes))
    cfg.request_save()
