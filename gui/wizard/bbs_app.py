"""
Mailbox setup wizard window (DEV-Wizard W9): 'Settings > Mailbox assistant ...' in the main window.

Builds the run from POPT_CFG (BBS config, ports, stations) and shows it in a WizardWindow over the main window.
Finish stores the BOX station and the port assignment, then the BBS config through BBS.apply_cfg of the
running BBS (same path as the BBS settings), without a running BBS through bbs_cfg_check.apply_offline.
Forward connects are never switched on here. The done page offers the forward partner wizard (W7) and the BBS
settings.
Only one mailbox wizard at a time.
"""
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from core.wizard import bbs_wizard
from core.wizard.model import WizardRun
from gui.wizard.beacon_app import _settings_open_fnc
from gui.wizard.tk_wizard import WizardWindow

_OPEN = {}


def running_bbs(main_gui):
    """ The BBS of the running core, None without one (DB init failed: then the wizard only saves). """
    try:
        return main_gui.get_PH_mainGUI().get_bbs()
    except Exception:
        return None                             # no core (tests, start): the wizard saves without a running BBS


def open_bbs_settings(main_gui):
    manager = getattr(main_gui, 'toplevel_manager', None)
    if manager is None:
        return None
    return manager.open_settings_window('pms_all_sett')


def _open_fwd(main_gui):
    from gui.wizard.fwd_app import open_fwd_wizard       # late: fwd_app imports this module
    return open_fwd_wizard(main_gui)


def open_bbs_wizard(main_gui):
    """ main_gui: gui.guiMain.guiMain.PoPT_GUI_Main (main_win, get_PH_mainGUI). """
    win = _OPEN.get('win')
    if win is not None and not win._closed:
        try:
            win.win.lift()
            win.win.focus_force()
        except Exception as ex:
            # the window is closing right now: nothing to bring to the front
            logger.debug(f'BBS wizard: lift failed: {ex!r}')
        return win
    lang = POPT_CFG.get_guiCFG_language()
    wizard = bbs_wizard.build(POPT_CFG.get_BBS_cfg(), POPT_CFG.get_port_CFGs(), POPT_CFG.get_stat_CFGs(),
                              settings_open=_settings_open_fnc(main_gui))
    run = WizardRun(wizard, ctx={'bbs': running_bbs(main_gui), 'lang': lang})

    def on_close(_run):
        _OPEN.pop('win', None)

    try:
        win = WizardWindow(run, master=main_gui.main_win, lang_key='', lang=lang, on_close=on_close,
                           followups=[('wz_bb_next_partner', lambda: _open_fwd(main_gui)),
                                      ('wz_fw_next_settings', lambda: open_bbs_settings(main_gui))])
    except Exception as ex:
        logger.error(f'BBS wizard: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
