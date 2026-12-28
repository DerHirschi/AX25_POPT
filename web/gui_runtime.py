"""
Remote GUI "for this start only" (GUI-247 §3, KOORDINATION>CORE-180, SECURITY>KOORDINATION-719 MUSS 1-5).

The local start choice (PoPT.py _start_choice, before the instance lock and the core; gui/ gets the functions
passed) may switch the remote GUI listener on for this process only, when web.gui.enabled is off:
    problem = choose(variant)       variant 'stored' (the saved bind address) or 'loopback' (127.0.0.1)
    choice_problem(variant)         the same checks without switching (for a greyed button and its hint)
    headless_ready()                MUSS 6: may the countdown start without GUI (saved on, no start problem,
                                    admin login, port free) - never with the override

Rules:
- MUSS 1: memory only, a layer of its own. The override is never mixed into web_cfg: POPT_CFG.get_web_cfg/save,
  cfg.get/set/patch keep seeing the saved value. Only the web service (web/service.py) reads the effective
  section, through effective_web_cfg(), when it starts or restarts its listeners.
- MUSS 2: only 'enabled' is overlaid; host only in the loopback variant (127.0.0.1). Port, TLS, step_up,
  remote_system, secrets_plain stay as saved; allow_plain/behind_proxy stay forced off (clean_area_cfg).
  start_problem() runs on the effective section before switching; a reason -> not switched.
- MUSS 3: only before the core starts: seal() (web/service.start_web) ends every later choose(). No ui_port
  command, no network way. The override ends with the process; core.restart starts a new process without it.
- MUSS 4: one audit line when switched on: service gui, action enabled_runtime, by start_choice, port, tls,
  variant; the host only when it is not the saved one (loopback variant). No password, no path.
- MUSS 5: only with at least one usable remote GUI login with role admin (own password, not blocked).
- SOLL 1 (SECURITY>KOORDINATION-722): the gui section saved at choose() is kept; once the saved section differs
  (a save of the remote GUI settings, also from the remote GUI), the override ends for good: audit runtime_ended,
  from then on the saved value counts.
Tk-free, standard library only.
"""
import socket
import threading

from cfg.logger_config import logger

GUI_AREA = 'gui'                    # = cfg.web_cfg.GUI_AREA
STORED = 'stored'
LOOPBACK = 'loopback'
VARIANTS = (STORED, LOOPBACK)
LOOPBACK_HOST = '127.0.0.1'
AUDIT_SERVICE = 'gui'               # = core.console_web.SERVICE['gui']
AUDIT_ACTION = 'enabled_runtime'
AUDIT_BY = 'start_choice'
AUDIT_ENDED = 'runtime_ended'

ALREADY_ON = 'the remote GUI is already switched on in the settings'
SEALED = 'only before the core starts (local start choice)'
NO_ADMIN = 'no remote GUI login with role admin (Settings > Remote GUI > Accounts)'
BAD_VARIANT = 'variant stored or loopback'
NOT_ON = 'the remote GUI is off in the settings'
PORT_BUSY = 'port {port} is in use'

_LOCK = threading.Lock()
_STATE = {'variant': None, 'sealed': False, 'saved': None}     # saved: the gui section at choose()


def _saved_web_cfg() -> dict:
    from cfg.popt_config import POPT_CFG
    return POPT_CFG.get_web_cfg() or {}


def _saved_area(web: dict) -> dict:
    raw = web.get(GUI_AREA) if isinstance(web, dict) else None
    return raw if isinstance(raw, dict) else {}


def effective_area(saved_area: dict, variant: str) -> dict:
    """ the gui section as the listener takes it with the override: the saved values (or the defaults when the
        section was never saved), enabled True, host 127.0.0.1 in the loopback variant """
    from web.web_cfg import clean_area_cfg
    area = clean_area_cfg(GUI_AREA, dict(saved_area or {}))
    area['enabled'] = True
    if variant == LOOPBACK:
        area['host'] = LOOPBACK_HOST
    return area


def admin_login_exists(user_db=None) -> bool:
    """ MUSS 5: a call whose remote GUI role is admin (own gui password, not blocked - rights_manager.gui_role_of).
        An unreadable user DB counts as none (fail closed) """
    try:
        from UserDB import rights_manager
        if user_db is None:
            from UserDB.UserDBmain import USER_DB
            user_db = USER_DB
        return any(rights_manager.gui_role_of(str(key), user_db=user_db) == 'admin'
                   for key, entry in list(user_db.get_database().items())
                   if getattr(entry, 'gui_role', '') == 'admin' and getattr(entry, 'gui_pw_hash', None))
    except Exception as ex:     # noqa: BLE001 - fail closed: no override without a known admin login
        logger.warning(f"Remote GUI: user DB not checked for an admin login ({type(ex).__name__})")
        return False


def choice_problem(variant: str, web: dict = None, user_db=None, admin_ok=None) -> str:
    """ '' if choose(variant) would switch the remote GUI on, else the reason (English, for the log; the start
        choice shows its own text). web: the saved section web (None = POPT_CFG); admin_ok: tests """
    if variant not in VARIANTS:
        return BAD_VARIANT
    with _LOCK:
        if _STATE['sealed']:
            return SEALED
    if web is None:
        web = _saved_web_cfg()
    saved = _saved_area(web)
    if saved.get('enabled') is True:
        return ALREADY_ON
    from web.web_cfg import start_problem
    problem = start_problem(GUI_AREA, effective_area(saved, variant), False, True, True)
    if problem:
        return problem
    if not (admin_login_exists(user_db) if admin_ok is None else admin_ok):
        return NO_ADMIN
    return ''


def _port_in_use(host, port) -> bool:
    """ something already listens there (as core.console_web.port_in_use - that module is PoPT.py's alone) """
    host = LOOPBACK_HOST if host in ('', '0.0.0.0', '::') else host
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def headless_ready(web: dict = None, user_db=None, admin_ok=None, in_use=None) -> str:
    """ MUSS 6 (countdown 'without GUI'): '' if PoPT may start without GUI unattended - the remote GUI saved on,
        start_problem() empty, an admin login (MUSS 5), its port free; else the reason. Never uses the override.
        in_use(host, port): tests """
    if web is None:
        web = _saved_web_cfg()
    saved = _saved_area(web)
    if saved.get('enabled') is not True:
        return NOT_ON
    from web.web_cfg import clean_area_cfg, start_problem
    area = clean_area_cfg(GUI_AREA, dict(saved))
    problem = start_problem(GUI_AREA, area, False, True, True)
    if problem:
        return problem
    if not (admin_login_exists(user_db) if admin_ok is None else admin_ok):
        return NO_ADMIN
    try:
        busy = (in_use or _port_in_use)(area.get('host'), area.get('port'))
    except Exception as ex:     # noqa: BLE001 - fail closed: unknown counts as in use
        logger.warning(f"Remote GUI: port not checked ({type(ex).__name__})")
        busy = True
    if busy:
        return PORT_BUSY.format(port=area.get('port'))
    return ''


def _audit(area: dict, variant: str, saved_host) -> bool:
    """ MUSS 4; never raises. The core's security system does not run yet: audit_offline """
    from web.web_cfg import uses_tls
    extra = {'port': area.get('port'), 'tls': 'on' if uses_tls(area) else 'off', 'variant': variant}
    if area.get('host') != saved_host:
        extra['host'] = area.get('host')
    try:
        from core.security.audit_file import audit_offline
        return bool(audit_offline(AUDIT_SERVICE, AUDIT_ACTION, by=AUDIT_BY, **extra))
    except Exception as ex:     # noqa: BLE001 - the audit never stops the start; one ERROR line
        logger.error(f"Remote GUI: audit line for this start not written ({type(ex).__name__})")
        return False


def choose(variant: str, web: dict = None, user_db=None, admin_ok=None) -> str:
    """ Switch the remote GUI on for this process (local start choice only, before the core starts).
        -> '' switched on (audited), else the reason and nothing changed """
    problem = choice_problem(variant, web, user_db, admin_ok)
    if problem:
        logger.warning(f"Remote GUI: not switched on for this start: {problem}")
        return problem
    if web is None:
        web = _saved_web_cfg()
    saved = _saved_area(web)
    with _LOCK:
        if _STATE['sealed']:
            return SEALED
        _STATE['variant'] = variant
        _STATE['saved'] = _stored_form(saved)
    area = effective_area(saved, variant)
    if not _audit(area, variant, saved.get('host', LOOPBACK_HOST)):
        logger.error('Remote GUI: switched on for this start, audit line missing (see log)')
    logger.warning(f"Remote GUI: switched on for this start only (not saved), {variant}, port {area.get('port')}")
    return ''


def seal():
    """ web/service.start_web: from here on no choose() (MUSS 3); the chosen override stays for the process """
    with _LOCK:
        _STATE['sealed'] = True


def current() -> str:
    """ the variant switched on for this start, '' = none """
    with _LOCK:
        return _STATE['variant'] or ''


def _stored_form(saved_area: dict) -> dict:
    from web.web_cfg import clean_area_cfg
    return clean_area_cfg(GUI_AREA, dict(saved_area or {}))


def _audit_ended(variant: str):
    """ SOLL 1 of SECURITY-722; never raises. The core's security system runs by now, else audit_offline """
    try:
        from core.security import get_security
        get_security().audit(AUDIT_SERVICE, AUDIT_ENDED, variant=variant, reason='saved_changed')
        return
    except Exception as ex:     # noqa: BLE001 - no engine: the offline line below
        logger.info(f"Remote GUI: audit engine not used ({type(ex).__name__})")
    try:
        from core.security.audit_file import audit_offline
        if audit_offline(AUDIT_SERVICE, AUDIT_ENDED, by='core', variant=variant, reason='saved_changed'):
            return
    except Exception as ex:     # noqa: BLE001 - the end holds anyway; one ERROR line
        logger.error(f"Remote GUI: audit line {AUDIT_ENDED} not written ({type(ex).__name__})")
        return
    logger.error(f"Remote GUI: audit line {AUDIT_ENDED} not written (see log)")


def _ended_by_save(web: dict) -> str:
    """ SOLL 1 (SECURITY>KOORDINATION-722): the saved gui section differs from the one at choose() - the sysop
        saved the remote GUI anew, from now on that counts: the override ends. -> the variant that ended, '' """
    now = _stored_form(_saved_area(web))
    with _LOCK:
        variant, saved = _STATE['variant'], _STATE['saved']
        if not variant or saved is None or now == saved:
            return ''
        _STATE['variant'], _STATE['saved'] = None, None
    return variant


def effective_web_cfg(web: dict) -> dict:
    """ the section web as the listeners take it: unchanged without override; with it a copy whose gui section
        is effective_area() - the saved dict itself is never changed (MUSS 1). A saved change of the gui section
        since choose() ends the override for good (SOLL 1 of 722): the saved value counts """
    if not isinstance(web, dict) or not current():
        return web
    ended = _ended_by_save(web)
    if ended:
        logger.warning(f"Remote GUI: 'for this start' ({ended}) ended - the saved remote GUI settings changed, "
                       f"they count from now on")
        _audit_ended(ended)
        return web
    variant = current()
    if not variant:
        return web
    out = dict(web)
    out[GUI_AREA] = effective_area(_saved_area(web), variant)
    return out


def reset_for_tests():
    with _LOCK:
        _STATE['variant'] = None
        _STATE['sealed'] = False
        _STATE['saved'] = None
