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
    setup = parser.add_argument_group('first setup without GUI')
    setup.add_argument('--setup', action='store_true', help="run the console setup (also if done before)")
    setup.add_argument('--call', help="sysop call")
    setup.add_argument('--name', help="sysop name")
    setup.add_argument('--locator', help="locator")
    setup.add_argument('--qth', help="QTH")
    setup.add_argument('--lang', help="language, e.g. DE or EN")
    return parser.parse_args(argv)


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
        run_core(popt_core, shutdown)

    # ========================================
    # Popt Ende
    logger.info(f"PoPT {VER}: stopped")
    LOG_BOOK.info(f"PoPT_{VER} beendet.")
    return 0


#############################################
if __name__ == '__main__':
    sys.exit(main())
