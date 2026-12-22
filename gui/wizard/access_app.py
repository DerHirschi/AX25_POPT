"""
Access wizard window (DEV-Wizard W5): 'Settings > Access & passwords assistant ...' in the main window.

PRP admin password and Telnet access of the sysop's own call, stored through the UserDB rights manager (the
same functions as the UserDB window and the console tool). Only one access wizard at a time.
"""
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from core.wizard import access_wizard
from core.wizard.model import WizardRun
from gui.wizard.tk_wizard import WizardWindow

_OPEN = {}


def open_access_wizard(main_gui):
    """ main_gui: gui.guiMain.guiMain.PoPT_GUI_Main (main_win). """
    win = _OPEN.get('win')
    if win is not None and not win._closed:
        try:
            win.win.lift()
            win.win.focus_force()
        except Exception as ex:
            # the window is closing right now: nothing to bring to the front
            logger.debug(f'Access wizard: lift failed: {ex!r}')
        return win
    from UserDB.UserDBmain import USER_DB
    lang = POPT_CFG.get_guiCFG_language()
    wizard = access_wizard.build(POPT_CFG.get_stat_CFGs(), USER_DB)
    run = WizardRun(wizard, ctx={'user_db': USER_DB, 'lang': lang})

    def on_close(_run):
        _OPEN.pop('win', None)

    try:
        win = WizardWindow(run, master=main_gui.main_win, lang_key='', lang=lang, on_close=on_close)
    except Exception as ex:
        logger.error(f'Access wizard: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
