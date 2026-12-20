"""
Port wizard window (DEV-Wizard W2): 'Settings > Port assistant ...' in the main window.

Builds the run from POPT_CFG (ports, stations) and shows it in a WizardWindow over the main window.
Finish calls core.wizard.port_wizard.apply with the running port manager, so the new port starts
at once (AXIP/Telnet) or when the user ticked 'start now' (radio ports, radio rule).
Only one port wizard at a time.
"""
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from core.wizard import port_wizard
from core.wizard.model import WizardRun
from gui.wizard.tk_wizard import WizardWindow

_OPEN = {}


def station_types() -> dict:
    """ {call: cli type} of the own stations (multicast pseudo stations left out). """
    ret = {}
    for call, cfg in POPT_CFG.get_stat_CFGs().items():
        typ = (cfg or {}).get('stat_parm_cli', '')
        if typ == 'MCAST':
            continue
        ret[str(call)] = typ
    return ret


def open_port_wizard(main_gui):
    """ main_gui: gui.guiMain.guiMain.PoPT_GUI_Main (main_win, get_PH_mainGUI). """
    win = _OPEN.get('win')
    if win is not None and not win._closed:
        try:
            win.win.lift()
            win.win.focus_force()
        except Exception:
            pass
        return win
    popt_handler = main_gui.get_PH_mainGUI()
    port_manager = getattr(popt_handler, 'port_manager', None)
    wizard = port_wizard.build(POPT_CFG.get_port_CFGs(), station_types())
    run = WizardRun(wizard, ctx={'port_manager': port_manager})

    def on_close(_run):
        _OPEN.pop('win', None)

    try:
        win = WizardWindow(run, master=main_gui.main_win, lang_key='', lang=POPT_CFG.get_guiCFG_language(),
                           on_close=on_close)
    except Exception as ex:
        logger.error(f'Port wizard: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
