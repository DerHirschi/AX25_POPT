"""
Forward partner wizard window (DEV-Wizard W7): 'Settings > Forward partner assistant ...' in the main window and
the follow-up button on the done page of the mailbox wizard (W9).

Builds the run from the config the core gives (cfg.get: BBS config, ports, stations) and shows it in a
WizardWindow over the main window. The window reaches the core only through the UI client (Fern-GUI S2): Finish
sends wizard.apply (core/wizard/wizard_ui_port.py), which runs fwd_wizard.apply in the core as before - the partner
goes into the BBS config through BBS.apply_cfg of the running BBS (same path as the BBS settings), without a running
BBS through bbs_cfg_check.apply_offline. The partner is only called out with the tick in the
preview. The done page offers the BBS settings (schedule, routing lists). Only one forward wizard at a time.
"""
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from core.wizard import fwd_wizard
from core.wizard.model import WizardRun
from core.wizard.remote import remote_apply
from gui.wizard.bbs_app import bbs_cfg_areas, open_bbs_settings, ui_client
from gui.wizard.beacon_app import _settings_open_fnc
from gui.wizard.tk_wizard import WizardWindow

_OPEN = {}


def open_fwd_wizard(main_gui):
    """ main_gui: gui.guiMain.guiMain.PoPT_GUI_Main (main_win, get_ui_client). """
    win = _OPEN.get('win')
    if win is not None and not win._closed:
        try:
            win.win.lift()
            win.win.focus_force()
        except Exception as ex:
            # the window is closing right now: nothing to bring to the front
            logger.debug(f'Forward wizard: lift failed: {ex!r}')
        return win
    lang = POPT_CFG.get_guiCFG_language()
    client = ui_client(main_gui)
    if client is None:
        logger.error('Forward wizard: no UI client of the core, the wizard can not save')
        return None
    wizard = fwd_wizard.build(*bbs_cfg_areas(client), settings_open=_settings_open_fnc(main_gui))
    wizard.apply = remote_apply('fwd')          # the save runs in the core (wizard.apply)
    run = WizardRun(wizard, ctx={'client': client, 'lang': lang})

    def on_close(_run):
        _OPEN.pop('win', None)

    try:
        win = WizardWindow(run, master=main_gui.main_win, lang_key='', lang=lang, on_close=on_close,
                           followups=[('wz_fw_next_settings', lambda: open_bbs_settings(main_gui))])
    except Exception as ex:
        logger.error(f'Forward wizard: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
