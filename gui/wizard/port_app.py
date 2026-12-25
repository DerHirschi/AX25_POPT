"""
Port wizard window (DEV-Wizard W2): 'Settings > Port assistant ...' in the main window.

Builds the run from POPT_CFG (ports, stations) and shows it in a WizardWindow over the main window.
Finish sends wizard.apply through the UI client (Fern-GUI S2): the core runs core.wizard.port_wizard.apply with
the running port manager, so the new port starts at once (AXIP/Telnet) or when the user ticked 'start now' (radio ports, radio rule).
Only one port wizard at a time.
"""
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
import core.wizard.port_wizard as port_wizard
from core.wizard.model import WizardRun
from gui.wizard.core_link import build_args, link, ui_client
from gui.wizard.tk_wizard import WizardWindow

_OPEN = {}


def station_types(stations: dict) -> dict:
    """ {call: cli type} of the own stations (multicast pseudo stations left out). """
    ret = {}
    for call, cfg in (stations or {}).items():
        typ = (cfg or {}).get('stat_parm_cli', '')
        if typ == 'MCAST':
            continue
        ret[str(call)] = typ
    return ret


def open_port_wizard(main_gui):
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
        logger.error('Port wizard: no UI client of the core, the wizard can not save')
        return None
    parts = build_args(client, 'port')
    if parts is None:
        return None
    wizard = port_wizard.build(parts['ports'], station_types(parts['stations']))
    # the save and the 'port runs' answer run in the core (wizard.apply, wizard.apply_poll)
    run = WizardRun(wizard, ctx=link(wizard, 'port', client, lang))

    def on_close(_run):
        _OPEN.pop('win', None)

    try:
        win = WizardWindow(run, master=main_gui.main_win, lang_key='', lang=lang, on_close=on_close)
    except Exception as ex:
        logger.error(f'Port wizard: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
