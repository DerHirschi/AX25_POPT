"""
PRIO 104 K1b: PoPT.py --prp-shell on|off [--yes] [--dry-run] - the console switch on the command line (spec D.2),
for a station without a GUI. PoPT must not run (console tool). 'on' shows the warning and asks (or --yes);
without a terminal and without --yes nothing changes. One audit line prp_shell (audit_offline). Tk-free.
"""
import sys

from cfg.logger_config import logger
from prp.prp_shell import host, switch

EXIT_OK = 0
EXIT_ERROR = 2
ON_OFF = {'on': True, 'off': False}
SAVE_WAIT_S = 10                # as core/console_cfg (only PoPT.py imports the console tool modules)
NOT_CONFIRMED = 'not confirmed, nothing changed'


def _console_user() -> str:
    try:
        import getpass
        return getpass.getuser()[:32]
    except Exception:       # noqa: no user database (container): the audit keeps 'console'
        return ''


def confirm(question: str, yes=False, out=print, stdin=None, ask=input) -> bool:
    """ True with --yes or a 'y' at the terminal; without a terminal and without --yes: False (scripts stop) """
    if yes:
        return True
    stream = stdin or sys.stdin
    if not (hasattr(stream, 'isatty') and stream.isatty()):
        out("this opens access: without a terminal it needs --yes")
        return False
    try:
        answer = ask(question + ' [y/N] ')
    except (EOFError, KeyboardInterrupt):
        answer = ''
    return str(answer).strip().lower() in ('y', 'yes', 'j', 'ja')


def _audit(detail) -> bool:
    try:
        from core.security.audit_file import audit_offline
        return bool(audit_offline('prp', 'prp_shell', call=_console_user(), by='console', **detail))
    except Exception as ex:     # noqa: the audit never undoes the change; reported below
        logger.warning(f"PRP shell: console audit line not written ({type(ex).__name__})")
        return False


def run_prp_shell(cfg, on_off, yes=False, dry_run=False, out=print, stdin=None, ask=input) -> int:
    from core.console_files import FileWatch, check_writable
    on_off = str(on_off or '').strip().lower()
    if on_off not in ON_OFF:
        out("--prp-shell on|off")
        return EXIT_ERROR
    on = ON_OFF[on_off]
    old = cfg.get_CFG_by_key('prp_cfg') or {}
    if (old.get('admin_shell') is True) == on:
        out(f"PRP console is {on_off} already")
        return EXIT_OK
    new = switch.changed(old, on=on)
    if on:
        out(f"WARNING: {switch.WARNING_EN}")
        for key, arg in host.privilege_warnings(check_sudo=True):
            out(f"WARNING: {key}{(' ' + arg) if arg else ''}")
        if not new.get('admin_shell_calls'):
            out("WARNING: no admin call in prp_cfg.admin_shell_calls - nobody can open the console yet")
        if host.is_macos():
            out("Note: macOS is allowed but untested")
    if dry_run:
        out(f"Dry run: PRP console would be switched {on_off}. Nothing changed.")
        return EXIT_OK
    if on and not confirm("Switch the PRP console ON?", yes, out, stdin, ask):
        out(f"PRP console not changed: {NOT_CONFIRMED}")
        return EXIT_ERROR
    error = check_writable()
    if error:
        out(f"PRP console not changed: {error}")
        return EXIT_ERROR
    from cfg.constant import CFG_MAIN_data_file, CFG_data_path
    watch = FileWatch([CFG_data_path + CFG_MAIN_data_file])
    try:
        cfg.set_CFG_by_key('prp_cfg', new)
        cfg.save_MAIN_CFG_to_file()
    except (ValueError, OSError, KeyError, TypeError) as ex:
        out(f"PRP console not stored: {type(ex).__name__}")
        logger.error(f"PRP shell: --prp-shell {on_off} not stored ({type(ex).__name__})")
        return EXIT_ERROR
    flushed = cfg.flush_saves(SAVE_WAIT_S) if hasattr(cfg, 'flush_saves') else True
    if watch.not_written() or not flushed:
        out("PRP console not written (see log)")
        logger.error(f"PRP shell: --prp-shell {on_off} not written")
        return EXIT_ERROR
    audited = _audit(switch.audit_detail(new))
    out(f"PRP console switched {on_off.upper()} - takes effect with the next PoPT start"
        + ('' if audited else ' (audit line not written, see log)'))
    logger.warning(f"PRP shell: console switched {on_off} on the command line")
    return EXIT_OK
