"""
APRS wizard window (DEV-Wizard W4): 'Settings > APRS assistant ...' in the main window.

Builds the run from POPT_CFG (APRS config, I-Gate config, ports, stations, own locator) and shows it in a
WizardWindow over the main window. Finish sends wizard.apply through the UI client (Fern-GUI S2): the core runs
core.wizard.aprs_wizard.apply with the running APRS station, which saves its runtime first and reloads
afterwards (like the APRS settings window). APRS beacon and I-Gate only go on when ticked in the preview (radio rule).
Only one APRS wizard at a time.
"""
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from gui.guiMain import ui_access
import core.wizard.aprs_wizard as aprs_wizard
from core.wizard.model import WizardRun
from gui.wizard.core_link import build_args, link, ui_client
from gui.wizard.tk_wizard import WizardWindow

_OPEN = {}


def _aprs_settings_open_fnc(main_gui):
    """ fnc() -> True while the APRS settings window is open (its 'save' rewrites the APRS config). """
    manager = getattr(main_gui, 'toplevel_manager', None)

    def is_open():
        win = (getattr(manager, '_settings_wins', None) or {}).get('aprs_sett')
        try:
            return bool(win is not None and win.winfo_exists())
        except Exception:
            return False
    return is_open


APRS_SETTINGS_WIN = 'aprs_sett'
APRS_BLN_TAB = 'aprs_bln_tx_settings'   # N128 'Bulletins (send)' (629e63299); received ones: 'aprs_msg_settings'


def open_aprs_bulletins(main_gui):
    """ R66 gap list 1: the APRS settings on the page 'Bulletins (send)' (N128); opens only, switches nothing on
    (its own master switch is off from the factory) """
    from gui.wizard.core_link import open_settings_page
    return open_settings_page(main_gui, APRS_SETTINGS_WIN, APRS_BLN_TAB)


def open_aprs_wizard(main_gui):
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
        logger.error('APRS wizard: no UI client of the core, the wizard can not save')
        return None
    parts = build_args(client, 'aprs')
    if parts is None:
        return None
    own_loc = ui_access.mirror_of(main_gui).get_guiCFG_locator()     # P172 S5: the station's, not POPT_CFG
    wizard = aprs_wizard.build(parts['aprs_ais'], parts['aprs_igate'], parts['ports'], parts['station_keys'],
                               own_loc, settings_open=_aprs_settings_open_fnc(main_gui))
    run = WizardRun(wizard, ctx=link(wizard, 'aprs', client, lang))      # the save runs in the core

    def on_close(_run):
        _OPEN.pop('win', None)

    try:
        win = WizardWindow(run, master=main_gui.main_win, lang_key='', lang=lang, on_close=on_close,
                           followups=[('wz_next_aprs_bln', lambda: open_aprs_bulletins(main_gui))])
    except Exception as ex:
        logger.error(f'APRS wizard: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
