"""
NET/ROM link wizard window (DEV-Wizard W6): 'Settings > NET/ROM link assistant ...' in the main window.

Builds the run from POPT_CFG (routing, ports, stations) and shows it in a WizardWindow over the main window.
Finish stores the link through the RoutingAdmin of the running routing engine (same path as the link
dialog of the routing window); the link and routing itself only go on when ticked in the preview.
Only one NET/ROM link wizard at a time.
"""
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
import core.wizard.netrom_wizard as netrom_wizard
from core.wizard.model import WizardRun
from gui.wizard.core_link import build_args, link, open_route_audit, ui_client
from gui.wizard.tk_wizard import WizardWindow

_OPEN = {}


def open_netrom_wizard(main_gui):
    """ main_gui: gui.guiMain.guiMain.PoPT_GUI_Main (main_win, get_ui_client). """
    win = _OPEN.get('win')
    if win is not None and not win._closed:
        try:
            win.win.lift()
            win.win.focus_force()
        except Exception:
            pass
        return win
    lang = POPT_CFG.get_guiCFG_language()
    client = ui_client(main_gui)
    if client is None:
        logger.error('NET/ROM link wizard: no UI client of the core, the wizard can not save')
        return None
    parts = build_args(client, 'netrom')
    if parts is None:
        return None
    wizard = netrom_wizard.build(parts['routing'], parts['ports'], parts['stations'])
    run = WizardRun(wizard, ctx=link(wizard, 'netrom', client, lang))      # the save runs in the core

    def on_close(_run):
        _OPEN.pop('win', None)

    try:
        win = WizardWindow(run, master=main_gui.main_win, lang_key='', lang=lang, on_close=on_close,
                           followups=[('wz_next_route_audit', lambda: open_route_audit(main_gui))])
    except Exception as ex:
        logger.error(f'NET/ROM link wizard: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
