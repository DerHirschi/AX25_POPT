"""
'Switch from TNN' wizard window (DEV-Wizard W17): 'Settings > Switch from TNN ...' in the main window and a tile
in 'Setup & assistants'.

Builds the run from POPT_CFG (routing, ports, stations, converse) and shows it in a WizardWindow over the main
window. The TNB file is chosen with the file button of the wizard frame; core/wizard/tnn_wizard reads and parses
it. Finish stores the routing through the RoutingAdmin of the running engine (like the NET/ROM link wizard) and
reloads the running converse. Whatever would newly send only goes on when ticked in the preview. Only one at a
time.
"""
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from core.wizard import tnn_wizard
from core.wizard.model import WizardRun
from gui.wizard.beacon_app import _settings_open_fnc
from gui.wizard.converse_app import local_converse
from gui.wizard.netrom_app import routing_admin
from gui.wizard.tk_wizard import WizardWindow

_OPEN = {}


def open_tnn_wizard(main_gui):
    """ main_gui: gui.guiMain.guiMain.PoPT_GUI_Main (main_win, get_PH_mainGUI). """
    win = _OPEN.get('win')
    if win is not None and not win._closed:
        try:
            win.win.lift()
            win.win.focus_force()
        except Exception as ex:
            # the window is closing right now: nothing to bring to the front
            logger.debug(f'TNN wizard: lift failed: {ex!r}')
        return win
    lang = POPT_CFG.get_guiCFG_language()
    wizard = tnn_wizard.build(POPT_CFG.get_routing_cfg(), POPT_CFG.get_port_CFGs(), POPT_CFG.get_stat_CFGs(),
                              POPT_CFG.get_converse_cfg(), settings_open=_settings_open_fnc(main_gui))
    run = WizardRun(wizard, ctx={'admin': routing_admin(main_gui), 'converse': local_converse(main_gui),
                                 'lang': lang})

    def on_close(_run):
        _OPEN.pop('win', None)

    try:
        win = WizardWindow(run, master=main_gui.main_win, lang_key='', lang=lang, on_close=on_close)
    except Exception as ex:
        logger.error(f'TNN wizard: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
