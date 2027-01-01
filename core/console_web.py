"""
Web listeners on and off without GUI (H1, gap audit R42 part 4: System-Web and BBS-Web could not be switched on
headless).

    python3 PoPT.py --web sys on                  # System-Web (stage A: this computer only)
    python3 PoPT.py --web sys on --web-tls /etc/popt/cert.pem,/etc/popt/key.pem   # ... with TLS (PRIO 100 W3-1)
    python3 PoPT.py --web bbs on --web-port 10094  # BBS-Web, other port
    python3 PoPT.py --web bbs off
    python3 PoPT.py --web bbs on --web-host 0.0.0.0 --web-tls /etc/popt/cert.pem,/etc/popt/key.pem
    python3 PoPT.py --web bbs on --web-tls off     # TLS files removed from the settings (not from the disk)
    python3 PoPT.py --web gui on                  # remote GUI listener (S3.1), this computer only
    python3 PoPT.py --web gui on --web-host 0.0.0.0 --web-tls /etc/popt/cert.pem,/etc/popt/key.pem
    python3 PoPT.py --web gui on --web-step-up on  # S4: the password again before a remote admin sees secrets
    python3 PoPT.py --web gui on --web-remote-system off   # S4 core_only: no programs/files for a remote admin

--web-host / --web-tls (V3, PLAN-HEADLESS, agreed with DEV-Web WEB>PLAN-HEADLESS-2): bind address and TLS files
of the area. Stored through POPT_CFG.set_web_cfg only after web_cfg.start_problem() says the listener could start
(otherwise rc 2, nothing changed); allow_plain, behind_proxy and allowed_hosts stay as they are (GUI only).
System-Web stage A (web.service.SYS_STAGE_A) runs on this computer only: --web-host only a loopback address;
--web-tls as for the other areas (PRIO 100 W3-1: stage A keeps TLS, the listener refuses a key others can read).
Old tls_cert/tls_key values were cleared once by a stage A start before W3-1 - give them again.
Remote GUI listener 'gui' (gap audit R67, the page Settings > Remote GUI has no headless way otherwise): the same
rule as the page and the listener start - web.web_cfg.start_problem on the area as cfg.web_cfg normalizes it
(GUI_FORCED: never allow_plain, never behind_proxy): another address than this computer only with certificate
and key (SECURITY>GUI-29 c). Checked on every 'on', also without --web-host/--web-tls (a stored host outside
loopback without TLS is refused, not switched on). The role of a login is that of its call (--set-password
--for web --role ...), there is no role setting of the listener. A missing area stays missing for 'off'.
--web-step-up on|off (S4 secret_read, R69, KOORDINATION): web.gui.step_up, only with --web gui; audited as
step_up=on|off. As the page, only here at the core's computer (the section web is local only).
--web-remote-system on|off (S4 core_only, R70, SKIZZE_FERN_ADMIN_TRANSPORT 2.2): web.gui.remote_system - shell,
programs, files and paths of this computer for a remote admin. The same rules as --web-step-up; 'on' prints the
warning of the page (REMOTE_SYSTEM_ON), audited as remote_system=on|off.
--web-secrets-plain on|off (N201, R78 audit A6: the only way was the Tk page): web.gui.secrets_plain - a remote
admin sees secrets also through a listener without TLS. The same rules as --web-remote-system; 'on' prints the
warning of the page (SECRETS_PLAIN_ON), audited as secrets_plain=on|off.

Interface of the console options (CORE>WEB-7): runs instead of PoPT under the instance lock, local only (this
module is imported by PoPT.py alone), stored only through POPT_CFG.set_web_listener (DEV-Config 3b9b4a4b), which
leaves host, TLS, allow_plain and allowed_hosts as they are. No secret is read or written here. Audit line
web_sys|web_bbs enabled|disabled through core.security.audit_file.audit_offline (by 'console').

Switching on only stores the switch: the listener starts with the next PoPT start and then still checks host,
TLS and the security system (web/service.py). A port in use or a System-Web without a login only gives a note.
No Tk dependency, stdlib only (Python >= 3.8).
"""
import ipaddress
import os
import socket
import stat

from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.logger_config import logger
from core.console_files import check_writable, FileWatch

EXIT_OK    = 0
EXIT_ERROR = 2

AREAS    = ('sys', 'bbs', 'gui')  # = cfg.web_cfg.ALL_AREAS (test)
GUI_AREA = 'gui'                  # = cfg.web_cfg.GUI_AREA (test)
SWITCHES = ('on', 'off')
SERVICE  = {'sys': 'web_sys', 'bbs': 'web_bbs', 'gui': 'gui'}      # gui: the service name of core.security
NAMES    = {'sys': 'System-Web', 'bbs': 'BBS-Web', 'gui': 'Remote GUI'}
SAVE_WAIT_S = 10
PORT_MIN, PORT_MAX = 1, 65535   # = cfg.web_cfg.RANGES['port'] (test)

AUDIT_NOT_WRITTEN = 'note: audit line not written (see log)'
NO_SYS_LOGIN = "note: no System-Web login yet - set one with --set-password CALL --for web --role admin"
# N199 (SECURITY>KOORDINATION-594 SOLL A): outside loopback without TLS the remote GUI starts with a warning;
# KOORDINATION>WEB-68 (user 29.12.): public sources get in too (audit gui_plain_public) - no "home network only" here
GUI_PLAIN = ("warning: without TLS the password and all contents go through the network in clear text, also from "
             "and to public addresses - only on a protected path (VPN, SSH tunnel) or in a network you trust; give "
             "the remote GUI a password of its own (--web-tls CERT,KEY for TLS)")
NO_GUI_LOGIN = ("note: no remote GUI login yet - a login takes the role of its call: --set-password CALL --for web "
                "--role admin")
STEP_UP_ON = "step-up on: a remote admin enters the password again before secrets are shown (10 minutes per login)"
STEP_UP_OFF = "step-up off: a remote admin sees secrets without entering the password again (audit stays)"
REMOTE_SYSTEM_ON = ("remote system on: a remote admin can start programs on this computer and read and write its "
                    "files, with the rights of the PoPT process, also the files with password hashes and keys - "
                    "switch it on only when needed")
REMOTE_SYSTEM_OFF = "remote system off: programs, files and paths of this computer only here, not for a remote admin"
SECRETS_PLAIN_ON = ("warning: secrets without TLS on - without TLS the station's passwords and tokens go through the "
                    "network unencrypted, anyone listening can read them; only in a network you trust")
SECRETS_PLAIN_OFF = "secrets without TLS off: a remote admin sees secrets only through TLS or on this computer"
SYS_NOT_LOCAL = ("note: System-Web stage A runs on this computer only (127.0.0.1); with host {host} it will not "
                 "start")


def _audit_fnc():
    """ DEV-Security's core.security.audit_file.audit_offline; None if missing """
    try:
        from core.security import audit_file
    except ImportError:
        return None
    return getattr(audit_file, 'audit_offline', None)


def host_now(area_cfg) -> str:
    return str(area_cfg.get('host', ''))


def _audit(area: str, enabled: bool, port: int, out, host=None, tls=None, step_up=None, remote_system=None,
           secrets_plain=None) -> bool:
    """ Never raises, never stops the change; False -> one note on the console.
        host/tls only when changed (V3): the bind address and TLS on/off, no file paths. """
    fnc = _audit_fnc()
    ok = False
    extra = {}
    if host:
        extra['host'] = host
    if tls is not None:
        extra['tls'] = tls
    if step_up is not None:
        extra['step_up'] = 'on' if step_up else 'off'
    if remote_system is not None:
        extra['remote_system'] = 'on' if remote_system else 'off'
    if secrets_plain is not None:
        extra['secrets_plain'] = 'on' if secrets_plain else 'off'
    try:
        if fnc is not None:
            ok = bool(fnc(SERVICE[area], 'enabled' if enabled else 'disabled', by='console', port=port, **extra))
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


def _is_loopback_ip(host) -> bool:
    """ a loopback IP address ('127.0.0.1', '::1', '[::1]'), never a name """
    try:
        return ipaddress.ip_address(str(host or '').strip().strip('[]').split('%', 1)[0]).is_loopback
    except ValueError:
        return False


def _sys_stage_a() -> bool:
    try:
        from web.service import SYS_STAGE_A
    except ImportError:         # no web server in this build: treat as stage A (the stricter rule)
        return True
    return bool(SYS_STAGE_A)


def canonical_host(host) -> str:
    """ the form a socket binds to: '[::1]' -> '::1', 'LOCALHOST' -> 'localhost' (review DEV-Web MUSS: the web
        server binds cfg['host'] as it is, and '[::1]' is no name the resolver knows) """
    host = str(host or '').strip()
    if host.lower() == 'localhost':
        return 'localhost'
    return str(ipaddress.ip_address(host.strip('[]')))


def check_host(host) -> str:
    """ '' or why HOST is no bind address: an IPv4/IPv6 address or 'localhost' (no names: they resolve later) """
    host = str(host or '').strip()
    if host.lower() == 'localhost':
        return ''
    try:
        ipaddress.ip_address(host.strip('[]'))
    except ValueError:
        return f"--web-host: '{host}' is no IP address (e.g. 127.0.0.1, 0.0.0.0, ::)"
    return ''


def parse_tls(text):
    """ 'CERT,KEY' -> (cert, key) as absolute paths of readable files; 'off' -> ('', '').
        Raises ValueError with the reason. """
    text = str(text or '').strip()
    if text.lower() == 'off':
        return '', ''
    parts = [part.strip() for part in text.split(',')]
    if len(parts) != 2 or not all(parts):
        raise ValueError("--web-tls: give CERT,KEY (two PEM files) or off")
    paths = []
    for name, part in zip(('certificate', 'key'), parts):
        path = os.path.abspath(os.path.expanduser(part))
        if not os.path.isfile(path):
            raise ValueError(f"--web-tls: {name} file not found: {path}")
        if not os.access(path, os.R_OK):
            raise ValueError(f"--web-tls: {name} file not readable: {path}")
        paths.append(path)
    return paths[0], paths[1]


def _key_note(key: str) -> str:
    try:
        if key and os.stat(key).st_mode & 0o077:
            return f"note: the key file {key} can be read by other users (chmod 600)"
    except OSError:
        pass                    # checked readable just before; a vanished file is found by the web start
    return ''


def _key_refusal(which: str, area: dict) -> str:
    """ E11.04 (handbook: stored only if the listener could start so): the remote GUI and the System-Web do not
        start with a TLS key that group/others may read (gui_listener.start, web.server) - refused here the same
        way; the BBS web only warns at its start (the note below). A key that cannot be read: start_problem's. """
    if which not in (GUI_AREA, 'sys'):
        return ''
    from web.web_cfg import uses_tls
    if not uses_tls(area):
        return ''
    from web.server import key_open_to_others
    try:
        if key_open_to_others(area.get('tls_key', '')):
            return 'TLS key file is readable for group/others (chmod 600)'
    except OSError as ex:
        return f'TLS key file: {type(ex).__name__}'
    return ''


def tls_folder_notes(paths, name: str = os.name) -> list:
    """ a folder of a TLS file anyone may write to without the sticky bit: the file could be swapped (review
        DEV-Security NIT, like direwolf.exe_write_risk). The link and its target are both checked. POSIX only. """
    if name == 'nt':
        return []
    folders = []
    for path in paths:
        if not path:
            continue
        for one in (path, os.path.realpath(path)):
            folder = os.path.dirname(os.path.abspath(one))
            if folder not in folders:
                folders.append(folder)
    notes = []
    seen = set()
    for folder in folders:
        try:
            st = os.stat(folder)
        except OSError:
            continue            # the file was found readable just before; the web start reports what is missing
        if (st.st_dev, st.st_ino) in seen:
            continue            # one folder by two names (macOS /var -> /private/var): one note
        seen.add((st.st_dev, st.st_ino))
        mode = st.st_mode
        if mode & stat.S_IWOTH and not mode & stat.S_ISVTX:
            notes.append(f"note: anyone may write to {folder} (no sticky bit): the TLS file there could be swapped")
    return notes


def _new_area(cfg, which, enabled, port, host, tls, step_up=None, remote_system=None, secrets_plain=None):
    """ the web section with the change of the area applied (nothing stored) """
    web = cfg.get_web_cfg()
    if which == GUI_AREA:
        # S3.1: the area may be missing (off with the defaults); normalize_web_area_cfg forces GUI_FORCED
        from cfg.web_cfg import normalize_web_area_cfg
        area = normalize_web_area_cfg(GUI_AREA, web.get(GUI_AREA) or {})
    else:
        area = dict(web[which])
    area['enabled'] = enabled
    if port is not None:
        area['port'] = port
    if host is not None:
        area['host'] = canonical_host(host)
    if tls is not None:
        area['tls_cert'], area['tls_key'] = tls
    if step_up is not None:
        area['step_up'] = bool(step_up)
    if remote_system is not None:
        area['remote_system'] = bool(remote_system)
    if secrets_plain is not None:
        area['secrets_plain'] = bool(secrets_plain)
    web[which] = area
    try:
        from cfg.web_cfg import normalize_web_cfg
    except ImportError:         # older cfg module: the setter normalizes anyway
        return web
    return normalize_web_cfg(web)


def run_web(cfg, which: str, switch: str, port=None, out=print, login_exists=sys_login_exists,
            in_use=port_in_use, host=None, tls=None, step_up=None, remote_system=None, secrets_plain=None) -> int:
    """ --web sys|bbs|gui on|off [--web-port N] [--web-host HOST] [--web-tls CERT,KEY|off]
        [--web-step-up on|off] [--web-remote-system on|off] [--web-secrets-plain on|off] (the last three gui
        only): 0 ok, 2 error (nothing changed) """
    if which not in AREAS:
        out(f"--web: unknown area '{which}' ({'/'.join(AREAS)})")
        return EXIT_ERROR
    if switch not in SWITCHES:
        out(f"--web {which}: unknown switch '{switch}' ({'/'.join(SWITCHES)})")
        return EXIT_ERROR
    enabled = switch == 'on'
    switches = {}
    for option, value in (('--web-step-up', step_up), ('--web-remote-system', remote_system),
                          ('--web-secrets-plain', secrets_plain)):
        if value is None:
            switches[option] = None
            continue
        if which != GUI_AREA:
            out(f"{option}: only with --web {GUI_AREA}, nothing changed")
            return EXIT_ERROR
        if value not in SWITCHES:
            out(f"{option}: on or off, nothing changed")
            return EXIT_ERROR
        switches[option] = value == 'on'
    step_up, remote_system = switches['--web-step-up'], switches['--web-remote-system']
    secrets_plain = switches['--web-secrets-plain']
    if port is not None and (isinstance(port, bool) or not isinstance(port, int) or not PORT_MIN <= port <= PORT_MAX):
        out(f'--web-port: must be {PORT_MIN}-{PORT_MAX}, nothing changed')
        return EXIT_ERROR
    if host is not None:
        error = check_host(host)
        if error:
            out(error + ', nothing changed')
            return EXIT_ERROR
    if which == 'sys' and _sys_stage_a():
        # only a loopback IP literal, like web.service at the start: 'localhost' resolves through the hosts file,
        # the service refuses it - stored here, System-Web would then not start (bug hunt 22.12.)
        if host is not None and not _is_loopback_ip(host):
            out("--web-host: System-Web stage A runs on this computer only: give a loopback address "
                "(127.0.0.1, ::1), nothing changed")
            return EXIT_ERROR
    host_given = host is not None
    tls_paths = None
    if tls is not None:
        try:
            tls_paths = parse_tls(tls)
        except ValueError as ex:
            out(f'{ex}, nothing changed')
            return EXIT_ERROR
    new_web = None
    later_note = ''
    if host is not None or tls_paths is not None or which == GUI_AREA:
        # gui: always this way (set_web_listener knows sys and bbs only) and always checked when on
        new_web = _new_area(cfg, which, enabled, port, host, tls_paths, step_up, remote_system, secrets_plain)
        if enabled:
            from web.web_cfg import gui_plain, start_problem
            problem = start_problem(which, new_web[which], proxy_support=True) or _key_refusal(which, new_web[which])
            if problem:
                out(f"--web {which}: the listener would not start ({problem}), nothing changed")
                return EXIT_ERROR
            if which == GUI_AREA and gui_plain(new_web[which]):
                later_note = GUI_PLAIN
            if new_web[which].get('behind_proxy'):
                out("note: behind_proxy is on: the start also needs an entry in security trusted_proxies "
                    "(not checked here)")
        elif which == GUI_AREA:
            # off: stored as given; the next 'on', the page and the start check it again (SECURITY>GUI-2-18 KANN 2)
            from web.web_cfg import gui_plain
            if gui_plain(new_web[which]):
                later_note = GUI_PLAIN
    elif enabled:
        # E11.89: --web sys|bbs on [--web-port N] alone (set_web_listener) was not checked - a port browsers block
        # (10080, 6667 ...) was stored and only the start said 'not started'; the area as it would be stored.
        # Only port and key: a stored System-Web host outside loopback keeps its note below (SYS_NOT_LOCAL)
        from web.web_cfg import BROWSER_BLOCKED_PORTS
        would_be = _new_area(cfg, which, enabled, port, None, None)[which]
        problem = _key_refusal(which, would_be)
        if would_be.get('port') in BROWSER_BLOCKED_PORTS:
            problem = f"port {would_be.get('port')} is blocked by browsers"
        if problem:
            out(f"--web {which}: the listener would not start ({problem}), nothing changed")
            return EXIT_ERROR
    if which == GUI_AREA and not enabled and GUI_AREA not in cfg.get_web_cfg() and port is None \
            and host is None and tls_paths is None and step_up is None and remote_system is None \
            and secrets_plain is None:
        out(f"{NAMES[which]} off: not set up - nothing changed")
        return EXIT_OK
    error = check_writable()
    if error:
        out(f'--web: {error}')
        return EXIT_ERROR
    main_file = CFG_data_path + CFG_MAIN_data_file
    watch = FileWatch([main_file])
    if new_web is not None:
        cfg.set_web_cfg(new_web)
    elif not cfg.set_web_listener(which, enabled=enabled, port=port):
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
    _audit(which, enabled, port_now, out, host=host_now(area_cfg) if host_given else None,
           tls=None if tls_paths is None else bool(tls_paths[0]), step_up=step_up, remote_system=remote_system,
           secrets_plain=secrets_plain)
    out(f"{NAMES[which]} {'on' if enabled else 'off'}: {host}:{port_now} - takes effect with the next PoPT start")
    if step_up is not None:
        out(STEP_UP_ON if step_up else STEP_UP_OFF)
    if remote_system is not None:
        out(REMOTE_SYSTEM_ON if remote_system else REMOTE_SYSTEM_OFF)
    if secrets_plain is not None:
        out(SECRETS_PLAIN_ON if secrets_plain else SECRETS_PLAIN_OFF)
    if tls_paths and tls_paths[1]:
        note = _key_note(tls_paths[1])
        if note:
            out(note)
        for note in tls_folder_notes(tls_paths):
            out(note)
    if later_note:
        out(later_note)
    if enabled:
        if in_use(host, port_now):
            out(f'note: port {port_now} is in use by another program')
        if which == 'sys':
            if not _is_loopback(host):
                out(SYS_NOT_LOCAL.format(host=host))
            if not login_exists():
                out(NO_SYS_LOGIN)
        if which == GUI_AREA and not login_exists():
            out(NO_GUI_LOGIN)
    return EXIT_OK
