from core.popt_core import PoPTCore

from cfg.cfg_fnc import init_dir_struct
from cfg.constant import VER, POPT_BANNER, CONSOLE_LOG
from cfg.logger_config import logger, LOG_BOOK
from cfg.popt_config import POPT_CFG
from fnc.os_fnc import is_windows, is_macos

GUI = True
#############################################
if __name__ == '__main__':
    # ========================================
    # Logging
    # Banner on the console only; the log gets one start line (system info: cfg/logger_config.py)
    if CONSOLE_LOG:
        print('\n'.join(POPT_BANNER.split('\r')[1:-2]))
    if is_macos():
        logger.info(f"PoPT {VER}: starting (MacOS)")
    elif is_windows():
        logger.info(f"PoPT {VER}: starting (Windows)")
    else:
        logger.info(f"PoPT {VER}: starting (Linux)")

    # ========================================
    # Checking/Init Directory's
    first_setup = init_dir_struct()  # Setting up Directory's
    if GUI:
        if first_setup or not POPT_CFG.get_first_setup():
            # ========================================
            # SetupWizard
            from setup_wizard.wguiSetup_app import SetupWizardAPP
            SetupWizardAPP()

    # ========================================
    # Popt Core
    logger.debug("PoPT: starting core")
    popt_core = PoPTCore(gui_app=GUI)
    logger.info(f"PoPT {VER}: core started")
    LOG_BOOK.info(f"PoPT_{VER} erfolgreich gestartet....")

    # ========================================
    # Popt GUI
    from gui.guiMain.guiMain import PoPT_GUI_Main
    logger.info("PoPT: starting GUI")
    PoPT_GUI_Main(popt_core)

    # ========================================
    # Popt Ende
    logger.info(f"PoPT {VER}: stopped")
    LOG_BOOK.info(f"PoPT_{VER} beendet.")
