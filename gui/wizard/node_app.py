"""
Node setup wizard window (DEV-Wizard W10): 'Settings > Node assistant ...' in the main window.

Builds the run from POPT_CFG (routing, ports, stations) and shows it in a WizardWindow over the main window.
Finish stores the NODE station and the port assignment, then the routing config through the RoutingAdmin
of the running routing engine (same path as the routing window). Routing only goes on when ticked in the
preview. The done page offers the NET/ROM link wizard (W6). Only one node wizard at a time.
"""
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
import core.wizard.node_wizard as node_wizard
from core.wizard.model import WizardRun
from gui.wizard.beacon_app import _settings_open_fnc
from gui.wizard.core_link import build_args, link, open_route_audit, ui_client
from gui.wizard.netrom_app import open_netrom_wizard
from gui.wizard.tk_wizard import WizardWindow

_OPEN = {}

def open_node_wizard(main_gui):
    """ main_gui: gui.guiMain.guiMain.PoPT_GUI_Main (main_win, get_ui_client). """
    win = _OPEN.get('win')
    if win is not None and not win._closed:
        try:
            win.win.lift()
            win.win.focus_force()
        except Exception as ex:
            # the window is closing right now: nothing to bring to the front
            logger.debug(f'Node wizard: lift failed: {ex!r}')
        return win
    lang = POPT_CFG.get_guiCFG_language()
    client = ui_client(main_gui)
    if client is None:
        logger.error('Node wizard: no UI client of the core, the wizard can not save')
        return None
    parts = build_args(client, 'node')
    if parts is None:
        return None
    wizard = node_wizard.build(parts['routing'], parts['ports'], parts['stations'],
                               settings_open=_settings_open_fnc(main_gui))
    run = WizardRun(wizard, ctx=link(wizard, 'node', client, lang))      # the save runs in the core

    def on_close(_run):
        _OPEN.pop('win', None)

    try:
        win = WizardWindow(run, master=main_gui.main_win, lang_key='', lang=lang, on_close=on_close,
                           followups=[('wz_rn_next_link', lambda: open_netrom_wizard(main_gui)),
                                      ('wz_next_route_audit', lambda: open_route_audit(main_gui))])
    except Exception as ex:
        logger.error(f'Node wizard: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
