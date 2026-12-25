"""
Access wizard window (DEV-Wizard W5): 'Settings > Access & passwords assistant ...' in the main window.

PRP admin password and Telnet access of the sysop's own call, stored through the UserDB rights manager (the
same functions as the UserDB window and the console tool). Only one access wizard at a time.
"""
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
import core.wizard.access_wizard as access_wizard
from core.wizard.model import WizardRun
from gui.wizard.core_link import ask, build_args, link, ui_client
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
    lang = POPT_CFG.get_guiCFG_language()
    client = ui_client(main_gui)
    if client is None:
        logger.error('Access wizard: no UI client of the core, the wizard can not save')
        return None
    empty = access_wizard.access_info(None, '')     # what the wizard shows for a call without an entry

    def info_of(call):
        # the current access state of the call, from the core's UserDB (wizard.access_info)
        return ask(client, 'wizard.access_info', empty, call=str(call or '')) if call else dict(empty)
    parts = build_args(client, 'access')
    if parts is None:
        return None
    wizard = access_wizard.build(parts['stations'], info_of=info_of)
    run = WizardRun(wizard, ctx=link(wizard, 'access', client, lang))      # the save runs in the core

    def on_close(_run):
        _OPEN.pop('win', None)

    try:
        win = WizardWindow(run, master=main_gui.main_win, lang_key='', lang=lang, on_close=on_close)
    except Exception as ex:
        logger.error(f'Access wizard: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
