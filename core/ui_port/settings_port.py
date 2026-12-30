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


QSO_COLORS_MAX = 64        # GUI-315: at most this many stations in stat.qso_colors
_QSO_COLOR_FIELDS = (('tx', 'stat_parm_qso_col_text_tx'), ('rx', 'stat_parm_qso_col_text_rx'),
                     ('bg', 'stat_parm_qso_col_bg'))


def _qso_color(value, default: str) -> str:
    """ a colour of the station config as '#rrggbb' (also '#rgb'); anything else: the factory colour """
    import re
    text = value if isinstance(value, str) else ''
    return text.lower() if re.fullmatch(r'#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})', text) else default


@query('stat.qso_colors', role='viewer', local_only=False)
def _stat_qso_colors(core):
    """ GUI-315 (user bug: no QSO colours in the remote GUI below admin - cfg.get is admin): the QSO window
    colours of the own stations, {call: {'tx', 'rx', 'bg'}} - nothing else of the station config (no password,
    CLI, ports, texts). The call through safe_text, each colour checked ('#rrggbb', else the factory colour),
    at most QSO_COLORS_MAX stations. Cheap: config only, no job """
    from cfg.constant import DEF_STAT_QSO_BG_COL, DEF_STAT_QSO_RX_COL, DEF_STAT_QSO_TX_COL
    from cfg.log_helpers import safe_text
    from cfg.popt_config import POPT_CFG
    defaults = {'tx': DEF_STAT_QSO_TX_COL, 'rx': DEF_STAT_QSO_RX_COL, 'bg': DEF_STAT_QSO_BG_COL}
    out = {}
    for call, cfg in sorted((POPT_CFG.get_stat_CFGs() or {}).items())[:QSO_COLORS_MAX]:
        if not isinstance(call, str) or not call.strip() or not isinstance(cfg, dict):
            continue
        out[safe_text(call.strip().upper(), 10)] = {
            key: _qso_color(cfg.get(field), defaults[key]) for key, field in _QSO_COLOR_FIELDS}
    return out


RGUI_STATUS_MAX = 16       # GUI-287: at most this many login rows (the listener allows a few: max_gui)


@query('rgui.status', role='viewer', local_only=False, with_client=True)
def _rgui_status(core, client=None):
    """ GUI-287 (KOORDINATION, SECURITY): the remote GUI icon of the main window - {'listener': 'on'|'off',
    'count': n} and, only for an admin who asks (the local GUI is one), 'logins': [{'call', 'role', 'since'}].
    Built anew from the login record: no address, token, fingerprint, session or client id, origin or user agent;
    the call through safe_text, the role from ROLES only, since the login's start in whole minutes (epoch). Cheap:
    no job, no wait """
    import time
    from cfg.log_helpers import safe_text
    from core.ui_port.clients import registry
    from core.ui_port.roles import ROLES, rank
    rec = registry(core).get(client) if client else None
    role_of = getattr(rec, 'role', '') if rec is not None else ''
    admin = role_of in ROLES and rank(role_of) >= rank('admin')    # SECURITY KANN 1: holds above admin too
    logins, running = _rgui_logins()
    out = {'listener': 'on' if running else 'off', 'count': len(logins)}
    if admin:
        now_wall, now_mono = time.time(), time.monotonic()
        rows = []
        for login in logins[:RGUI_STATUS_MAX]:
            created = getattr(login, 'created', None)
            since = None
            if isinstance(created, (int, float)) and not isinstance(created, bool):
                since = int((now_wall - max(0.0, now_mono - created)) // 60 * 60)
            role = getattr(login, 'role', '')
            rows.append({'call': safe_text(str(getattr(login, 'call', '') or ''), 12),
                         'role': role if role in ROLES else '', 'since': since})
        out['logins'] = rows
    return out


def _rgui_logins() -> tuple:
    """ (the live logins of the remote GUI listener, it runs); ((), False) without the web service or listener """
    try:
        from web.service import GUI_AREA, get_web_service
        service = get_web_service()
        listener = service.listeners.get(GUI_AREA) if service is not None else None
        if listener is None:
            return [], False
        store = getattr(getattr(listener, '_api', None), 'store', None)
        logins = store.logins() if store is not None else []
        return [lg for lg in logins if not getattr(lg, 'ended', '')], True
    except Exception as ex:     # noqa: BLE001 - the icon shows 'off' rather than nothing
        from cfg.logger_config import logger
        logger.debug(f'rgui.status: listener not read ({type(ex).__name__})')
        return [], False


@query('sd.status', role='admin', local_only=True)
def _sd_status(core):
    """ PRIO 164 S2: the SD protection mode of this start - {'mode': 'auto'|'on'|'off', 'active': bool, 'reason'}
    (reason e.g. 'auto: Raspberry Pi', 'auto: mmcblk0', 'on', 'off'), for the settings line and the status """
    from cfg import sd_mode
    return sd_mode.state()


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
