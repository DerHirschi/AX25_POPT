"""
NET/ROM link wizard window (DEV-Wizard W6): 'Settings > NET/ROM link assistant ...' in the main window.

Builds the run from POPT_CFG (routing, ports, stations) and shows it in a WizardWindow over the main window.
Finish stores the link through the RoutingAdmin of the running routing engine (same path as the link
dialog of the routing window); the link and routing itself only go on when ticked in the preview.
Only one NET/ROM link wizard at a time.
"""
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from core.wizard import netrom_wizard
from core.wizard.model import WizardRun
from gui.wizard.tk_wizard import WizardWindow

_OPEN = {}


def routing_admin(main_gui):
    """ RoutingAdmin of the running engine, None without one (then the wizard writes the config directly). """
    try:
        engine = main_gui.get_PH_mainGUI().get_routing_engine()
        return getattr(engine, 'admin', None)
    except Exception:
        return None


def open_netrom_wizard(main_gui):
    """ main_gui: gui.guiMain.guiMain.PoPT_GUI_Main (main_win, get_PH_mainGUI). """
    win = _OPEN.get('win')
    if win is not None and not win._closed:
        try:
            win.win.lift()
            win.win.focus_force()
        except Exception:
            pass
        return win
    lang = POPT_CFG.get_guiCFG_language()
    wizard = netrom_wizard.build(POPT_CFG.get_routing_cfg(), POPT_CFG.get_port_CFGs(), POPT_CFG.get_stat_CFGs())
    run = WizardRun(wizard, ctx={'admin': routing_admin(main_gui), 'node': wizard.node, 'lang': lang})

    def on_close(_run):
        _OPEN.pop('win', None)

    try:
        win = WizardWindow(run, master=main_gui.main_win, lang_key='', lang=lang, on_close=on_close)
    except Exception as ex:
        logger.error(f'NET/ROM link wizard: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
