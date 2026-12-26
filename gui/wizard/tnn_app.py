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
import core.wizard.tnn_wizard as tnn_wizard
from core.wizard.model import WizardRun
from gui.wizard.beacon_app import _settings_open_fnc
from gui.wizard.core_link import build_args, link, open_route_audit, ui_client
from gui.wizard.tk_wizard import WizardWindow

_OPEN = {}


def open_tnn_wizard(main_gui):
    """ main_gui: gui.guiMain.guiMain.PoPT_GUI_Main (main_win, get_ui_client). """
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
    client = ui_client(main_gui)
    if client is None:
        logger.error('TNN wizard: no UI client of the core, the wizard can not save')
        return None
    parts = build_args(client, 'tnn')
    if parts is None:
        return None
    wizard = tnn_wizard.build(parts['routing'], parts['ports'], parts['stations'], parts['converse'],
                              settings_open=_settings_open_fnc(main_gui))
    run = WizardRun(wizard, ctx=link(wizard, 'tnn', client, lang))      # the save runs in the core

    def on_close(_run):
        _OPEN.pop('win', None)

    try:
        win = WizardWindow(run, master=main_gui.main_win, lang_key='', lang=lang, on_close=on_close,
                           followups=[('wz_next_route_audit', lambda: open_route_audit(main_gui))])
    except Exception as ex:
        logger.error(f'TNN wizard: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
