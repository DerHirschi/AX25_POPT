"""
Web listeners on and off without GUI (H1, gap audit R42 part 4: System-Web and BBS-Web could not be switched on
headless).

    python3 PoPT.py --web sys on                  # System-Web (stage A: this computer only, read only)
    python3 PoPT.py --web bbs on --web-port 10094  # BBS-Web, other port
    python3 PoPT.py --web bbs off

Interface of the console options (CORE>WEB-7): runs instead of PoPT under the instance lock, local only (this
module is imported by PoPT.py alone), stored only through POPT_CFG.set_web_listener (DEV-Config 3b9b4a4b), which
leaves host, TLS, allow_plain and allowed_hosts as they are. No secret is read or written here. Audit line
web_sys|web_bbs enabled|disabled through core.security.audit_file.audit_offline (by 'console').

Switching on only stores the switch: the listener starts with the next PoPT start and then still checks host,
TLS and the security system (web/service.py). A port in use or a System-Web without a login only gives a note.
No Tk dependency, stdlib only (Python >= 3.8).
"""
import socket

from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.logger_config import logger
from core.console_files import check_writable, FileWatch

EXIT_OK    = 0
EXIT_ERROR = 2

AREAS    = ('sys', 'bbs')         # = cfg.web_cfg.AREAS (test)
SWITCHES = ('on', 'off')
SERVICE  = {'sys': 'web_sys', 'bbs': 'web_bbs'}
NAMES    = {'sys': 'System-Web', 'bbs': 'BBS-Web'}
SAVE_WAIT_S = 10
PORT_MIN, PORT_MAX = 1, 65535   # = cfg.web_cfg.RANGES['port'] (test)

AUDIT_NOT_WRITTEN = 'note: audit line not written (see log)'
NO_SYS_LOGIN = "note: no System-Web login yet - set one with --set-password CALL --for web --role admin"
SYS_NOT_LOCAL = ("note: System-Web stage A runs on this computer only (127.0.0.1); with host {host} it will not "
                 "start")


def _audit_fnc():
    """ DEV-Security's core.security.audit_file.audit_offline; None if missing """
    try:
        from core.security import audit_file
    except ImportError:
        return None
    return getattr(audit_file, 'audit_offline', None)


def _audit(area: str, enabled: bool, port: int, out) -> bool:
    """ Never raises, never stops the change; False -> one note on the console """
    fnc = _audit_fnc()
    ok = False
    try:
        if fnc is not None:
            ok = bool(fnc(SERVICE[area], 'enabled' if enabled else 'disabled', by='console', port=port))
    except Exception as ex:     # noqa: the audit never stops the change
        logger.warning(f"Console-Web: audit line not written ({type(ex).__name__})")
    if not ok:
        if fnc is None:
            logger.error(f"Console-Web: no audit archive (core.security.audit_file missing): {SERVICE[area]}")
        out(AUDIT_NOT_WRITTEN)
    return ok


def port_in_use(host: str, port: int) -> bool:
    """ Best effort: something already listens there (another program; PoPT itself is not running) """
    try:
        with socket.create_connection((host or '127.0.0.1', port), timeout=0.5):
            return True
    except OSError:
        return False


def sys_login_exists(user_db=None) -> bool:
    """ Any call with a System-Web role and its own password (rights_manager.gui_role_of: not blocked) """
    try:
        from UserDB import rights_manager
        if user_db is None:
            from UserDB.UserDBmain import USER_DB
            user_db = USER_DB
        return any(rights_manager.gui_role_of(str(key), user_db=user_db)
                   for key, entry in user_db.get_database().items()
                   if getattr(entry, 'gui_role', '') and getattr(entry, 'gui_pw_hash', None))
    except Exception as ex:     # noqa: only decides whether a note is shown
        logger.warning(f"Console-Web: user DB not checked ({type(ex).__name__})")
        return True


def _is_loopback(host: str) -> bool:
    try:
        from web.web_cfg import is_loopback
    except ImportError:
        return host in ('127.0.0.1', '::1', 'localhost')
    return is_loopback(host)


def run_web(cfg, which: str, switch: str, port=None, out=print, login_exists=sys_login_exists,
            in_use=port_in_use) -> int:
    """ --web sys|bbs on|off [--web-port N]: 0 ok, 2 error (nothing changed) """
    if which not in AREAS:
        out(f"--web: unknown area '{which}' ({'/'.join(AREAS)})")
        return EXIT_ERROR
    if switch not in SWITCHES:
        out(f"--web {which}: unknown switch '{switch}' ({'/'.join(SWITCHES)})")
        return EXIT_ERROR
    enabled = switch == 'on'
    if port is not None and (isinstance(port, bool) or not isinstance(port, int) or not PORT_MIN <= port <= PORT_MAX):
        out(f'--web-port: must be {PORT_MIN}-{PORT_MAX}, nothing changed')
        return EXIT_ERROR
    error = check_writable()
    if error:
        out(f'--web: {error}')
        return EXIT_ERROR
    main_file = CFG_data_path + CFG_MAIN_data_file
    watch = FileWatch([main_file])
    if not cfg.set_web_listener(which, enabled=enabled, port=port):
        out(f'--web {which}: not stored (web settings refused, see log), nothing changed')
        return EXIT_ERROR
    cfg.save_MAIN_CFG_to_file()
    flushed = cfg.flush_saves(SAVE_WAIT_S)
    if not flushed or watch.not_written():
        out(f'--web: {main_file} not written (see log)')
        return EXIT_ERROR
    area_cfg = cfg.get_web_cfg()[which]
    host, port_now = area_cfg.get('host', ''), area_cfg.get('port')
    logger.info(f"Console-Web: {NAMES[which]} {'on' if enabled else 'off'} (port {port_now})")
    _audit(which, enabled, port_now, out)
    out(f"{NAMES[which]} {'on' if enabled else 'off'}: {host}:{port_now} - takes effect with the next PoPT start")
    if enabled:
        if in_use(host, port_now):
            out(f'note: port {port_now} is in use by another program')
        if which == 'sys':
            if not _is_loopback(host):
                out(SYS_NOT_LOCAL.format(host=host))
            if not login_exists():
                out(NO_SYS_LOGIN)
    return EXIT_OK
