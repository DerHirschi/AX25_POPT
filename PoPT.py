import argparse
import os
import sys

from cfg.cfg_fnc import init_dir_struct
from cfg.constant import VER, POPT_BANNER_LINES, CONSOLE_LOG
from cfg.logger_config import logger, LOG_BOOK
from cfg.popt_config import POPT_CFG
from fnc.os_fnc import is_windows, is_macos

# Default for PoPT.py: start with GUI. Without GUI: --nogui or environment POPT_NOGUI=1
GUI = True
ENV_NOGUI = 'POPT_NOGUI'


def parse_args(argv=None, nogui_default=None):
    if nogui_default is None:
        nogui_default = os.environ.get(ENV_NOGUI, '').strip().lower() in ('1', 'true', 'yes', 'on')
    parser = argparse.ArgumentParser(prog='PoPT', description=f"PoPT {VER} - AX.25 packet radio terminal/node")
    parser.add_argument('--nogui', action='store_true', default=nogui_default,
                        help=f"run the core without GUI (server). Also: environment {ENV_NOGUI}=1")
    parser.add_argument('--start-blocked', action='store_true',
                        help="without GUI: keep incoming connections blocked after the start")
    parser.add_argument('--heartbeat', type=int, default=None, metavar='MIN',
                        help="without GUI: status line in the log every MIN minutes (default 15, 0 = off)")
    setup = parser.add_argument_group('first setup without GUI')
    setup.add_argument('--setup', action='store_true', help="run the console setup (also if done before)")
    setup.add_argument('--call', help="sysop call")
    setup.add_argument('--name', help="sysop name")
    setup.add_argument('--locator', help="locator")
    setup.add_argument('--qth', help="QTH")
    setup.add_argument('--lang', help="language, e.g. DE or EN")
    tools = parser.add_argument_group('console tools (run instead of PoPT and exit; stop PoPT first)')
    tools.add_argument('--export-cfg', metavar='FILE', help="export the configuration (JSON, without secrets)")
    tools.add_argument('--import-cfg', metavar='FILE', help="import a configuration export (backup first)")
    tools.add_argument('--sections', metavar='A,B', help="export/import only these sections, e.g. stations,ports")
    tools.add_argument('--replace', action='store_true', help="import: replace the sections instead of merging")
    tools.add_argument('--dry-run', action='store_true', help="import: only show what would change")
    tools.add_argument('--with-secrets', action='store_true', help="export: include passwords/tokens")
    tools.add_argument('--set-password', metavar='CALL', help="set the login password of CALL (asks, no echo)")
    tools.add_argument('--for', dest='pw_for', choices=('prp', 'telnet'), default='prp',
                       help="--set-password: PRP-Admin login (default) or Telnet port login")
    tools.add_argument('--password-stdin', action='store_true',
                       help="--set-password: read the password from the first line of stdin")
    tools.add_argument('--add-port', nargs='?', const='', default=None, metavar='TYPE,P1,P2[,NAME]',
                       help="add a port: AXIP,0.0.0.0,10093 | KISSTCP,127.0.0.1,8001 | "
                            "KISSSER,/dev/ttyUSB0,9600 (without value: asks)")
    return parser.parse_args(argv)


def has_console_tool(args):
    return bool(args.export_cfg or args.import_cfg or args.set_password or args.add_port is not None)


def run_console_tools(args):
    """ Console tools instead of the start. Returns the exit code or None (no tool chosen) """
    if args.export_cfg or args.import_cfg:
        from core.console_cfg import export_cfg, import_cfg
        if args.import_cfg:
            return import_cfg(POPT_CFG, args.import_cfg, sections=args.sections, replace=args.replace,
                              dry_run=args.dry_run)
        return export_cfg(POPT_CFG, args.export_cfg, sections=args.sections, with_secrets=args.with_secrets)
    if args.set_password:
        from core.console_access import run_set_password
        return run_set_password(args.set_password, args.pw_for, from_stdin=args.password_stdin)
    if args.add_port is not None:
        from core.console_port import run_add_port
        return run_add_port(POPT_CFG, args.add_port)
    return None


def _log_start():
    # Banner: console here, the main log file gets it from cfg/logger_config.write_log_banner()
    if CONSOLE_LOG:
        print('\n'.join(POPT_BANNER_LINES))
    if is_macos():
        os_name = 'MacOS'
    elif is_windows():
        os_name = 'Windows'
    else:
        os_name = 'Linux'
    logger.info(f"PoPT {VER}: starting ({os_name})")


def _mark_old_install(new_dirs: bool) -> bool:
    """
    Installations from before the 'first_setup' flag (afbfe37d) have stations or ports but no flag.
    They are set up already: set the flag quietly instead of showing the setup on every start
    (the old setup window set it on cancel; review R17b M1). True if the flag was set here.
    """
    if new_dirs or POPT_CFG.get_first_setup():
        return False
    if not (POPT_CFG.get_stat_CFG_keys() or POPT_CFG.get_port_CFGs()):
        return False
    POPT_CFG.set_first_setup(True)
    POPT_CFG.save_MAIN_CFG_to_file()
    logger.info("PoPT: existing stations/ports found, first setup marked as done (no setup wizard)")
    return True


def _first_start_wizard():
    """ New first start wizard; if it fails to open, the old one keeps PoPT usable. """
    try:
        from gui.wizard.first_start_app import run_first_start
        if run_first_start():
            logger.info("PoPT: first setup saved")
        else:
            logger.info("PoPT: first setup not saved (cancelled or failed), asked again on the next start")
    except Exception as ex:
        logger.error(f"First start wizard failed ({ex!r}), using the old setup window", exc_info=True)
        from setup_wizard.wguiSetup_app import SetupWizardAPP
        SetupWizardAPP()


def main(argv=None, nogui=None):
    """ Returns the exit code """
    args = parse_args(argv, nogui_default=nogui)
    gui  = GUI and not args.nogui
    _log_start()
    if not gui:
        logger.info("PoPT: no GUI (--nogui)")

    # ========================================
    # Checking/Init Directory's
    first_setup = init_dir_struct()  # Setting up Directory's
    from core.instance_lock import InstanceLock
    instance_lock = InstanceLock()
    if has_console_tool(args):
        # console tools run instead of PoPT; never while a PoPT runs on the same data (it would write back)
        if not instance_lock.acquire():
            pid = instance_lock.holder_pid()
            print(f"PoPT is running on this data directory{f' (PID {pid})' if pid else ''}: stop it first")
            logger.error("PoPT: console tool refused, PoPT is running on this data directory")
            return 2
        try:
            # with --setup the station is set up first (e.g. before --add-port)
            if args.setup:
                from core.console_setup import run_console_setup
                if not run_console_setup(args):
                    logger.error("PoPT: setup not done, stopping")
                    return 2
            return run_console_tools(args)
        finally:
            instance_lock.release()
    _mark_old_install(first_setup)
    need_setup  = first_setup or not POPT_CFG.get_first_setup()
    if gui:
        if need_setup:
            # ========================================
            # First start wizard (DEV-Wizard W1). Cancel saves nothing, it is asked again next start.
            _first_start_wizard()
    elif need_setup or args.setup:
        from core.console_setup import run_console_setup
        if not run_console_setup(args):
            logger.error("PoPT: setup not done, stopping")
            return 2

    # ========================================
    # Popt Core
    if not instance_lock.acquire():
        # only a warning: the start itself is not refused (behaviour unchanged)
        pid = instance_lock.holder_pid()
        logger.warning(f"PoPT: another PoPT seems to run on this data directory{f' (PID {pid})' if pid else ''}")
    from core.popt_core import PoPTCore
    shutdown = None
    if not gui:
        # Signals before the core starts its threads: a stop during the init is seen, too
        from core.headless import ShutdownRequest
        shutdown = ShutdownRequest()
        shutdown.install()
    logger.debug("PoPT: starting core")
    popt_core = PoPTCore(gui_app=gui, start_blocked=args.start_blocked)
    logger.info(f"PoPT {VER}: core started")
    LOG_BOOK.info(f"PoPT_{VER} erfolgreich gestartet....")

    if gui:
        # ========================================
        # Popt GUI
        from gui.guiMain.guiMain import PoPT_GUI_Main
        logger.info("PoPT: starting GUI")
        PoPT_GUI_Main(popt_core)
    else:
        from core.headless import run_core
        from core.headless_status import Heartbeat, HEARTBEAT_DEFAULT_MIN
        hb_min = HEARTBEAT_DEFAULT_MIN if args.heartbeat is None else args.heartbeat
        run_core(popt_core, shutdown, heartbeat=Heartbeat(hb_min))

    # ========================================
    # Popt Ende
    logger.info(f"PoPT {VER}: stopped")
    LOG_BOOK.info(f"PoPT_{VER} beendet.")
    instance_lock.release()
    return 0


#############################################
if __name__ == '__main__':
    sys.exit(main())
