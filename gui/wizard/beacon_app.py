"""
Beacon wizard window (DEV-Wizard W3): 'Settings > Beacon assistant ...' in the main window.

Builds the run from POPT_CFG (ports, stations, beacons) and shows it in a WizardWindow over the main window.
Finish sends wizard.apply through the UI client (Fern-GUI S2): the core runs core.wizard.beacon_wizard.apply
with itself, which rebuilds its beacon tasks.
The beacon is saved switched off unless the user ticks 'switch on now' in the preview (radio rule).
Only one beacon wizard at a time.
"""
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from gui.guiMain import ui_access
import core.wizard.beacon_wizard as beacon_wizard
from core.wizard.model import WizardRun
from gui.wizard.core_link import build_args, link, ui_client
from gui.wizard.tk_wizard import WizardWindow

_OPEN = {}


def _settings_open_fnc(main_gui):
    """ fnc() -> True while a settings window of the main window is open (its 'save' rewrites all beacons). """
    manager = getattr(main_gui, 'toplevel_manager', None)

    def is_open():
        wins = getattr(manager, '_settings_wins', None) or {}
        for win in list(wins.values()):
            try:
                if win.winfo_exists():
                    return True
            except Exception:
                continue
        return False
    return is_open


def beacon_switch(main_gui) -> bool:
    """ Global beacon switch: the main window's check box if there is one, else the config. """
    var = getattr(main_gui, 'setting_bake', None)
    try:
        if var is not None:
            return bool(var.get())
    except Exception:
        pass
    # P172 S5 point 6: a station key - over the mirror (a remote GUI: the station's value)
    return bool(ui_access.mirror_of(main_gui).get_guiPARM_main_param_by_key('gui_cfg_beacon'))


def open_beacon_wizard(main_gui):
    """ main_gui: gui.guiMain.guiMain.PoPT_GUI_Main (main_win, get_ui_client). """
    win = _OPEN.get('win')
    if win is not None and not win._closed:
        try:
            win.win.lift()
            win.win.focus_force()
        except Exception:
            pass
        return win
    client = ui_client(main_gui)
    if client is None:
        logger.error('Beacon wizard: no UI client of the core, the wizard can not save')
        return None
    lang = POPT_CFG.get_guiCFG_language()
    parts = build_args(client, 'beacon')
    if parts is None:
        return None
    wizard = beacon_wizard.build(parts['ports'], parts['station_keys'], parts['beacon_tasks'], beacon_switch(main_gui),
                                 settings_open=_settings_open_fnc(main_gui))
    run = WizardRun(wizard, ctx=link(wizard, 'beacon', client, lang))      # the save runs in the core

    def on_close(_run):
        _OPEN.pop('win', None)

    try:
        win = WizardWindow(run, master=main_gui.main_win, lang_key='', lang=lang, on_close=on_close)
    except Exception as ex:
        logger.error(f'Beacon wizard: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
