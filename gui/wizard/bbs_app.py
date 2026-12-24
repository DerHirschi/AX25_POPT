"""
Mailbox setup wizard window (DEV-Wizard W9): 'Settings > Mailbox assistant ...' in the main window.

Builds the run from the config the core gives (cfg.get: BBS config, ports, stations) and shows it in a
WizardWindow over the main window. The window reaches the core only through the UI client of the main window
(Fern-GUI S2): Finish sends the command wizard.apply (core/wizard/wizard_ui_port.py), which runs bbs_wizard.apply
in the core as before - BOX station and port assignment, then the BBS config through BBS.apply_cfg of the running
BBS (same path as the BBS settings), without a running BBS through bbs_cfg_check.apply_offline.
Forward connects are never switched on here. The done page offers the forward partner wizard (W7) and the BBS
settings.
Only one mailbox wizard at a time.
"""
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from core.wizard import bbs_wizard
from core.wizard.model import WizardRun
from core.wizard.remote import remote_apply
from gui.wizard.beacon_app import _settings_open_fnc
from gui.wizard.tk_wizard import WizardWindow

_OPEN = {}


def ui_client(main_gui):
    """ The UI client of the main window (S2), None without one (then the wizard can not save). """
    getter = getattr(main_gui, 'get_ui_client', None)
    return getter() if callable(getter) else None


def bbs_cfg_areas(client) -> tuple:
    """ (BBS config, port configs, station configs) from the core for the mailbox and forward wizards """
    return (_ask(client, 'cfg.get', None, area='bbs_main'), _ask(client, 'wizard.port_cfgs', {}),
            _ask(client, 'cfg.get', {}, area='stat_cfgs'))


def _ask(client, name: str, default, **args):
    """ a copy from the core (cfg.get: the value of the area), default when it can not be read """
    try:
        got = client.query(name, **args)
    except Exception as ex:     # noqa: refused or core busy - the wizard starts with empty values
        logger.warning(f'BBS wizard: {name} {args} not read: {ex!r}')
        return default
    return got['value'] if name == 'cfg.get' else got


def open_bbs_settings(main_gui):
    manager = getattr(main_gui, 'toplevel_manager', None)
    if manager is None:
        return None
    return manager.open_settings_window('pms_all_sett')


def _open_fwd(main_gui):
    from gui.wizard.fwd_app import open_fwd_wizard       # late: fwd_app imports this module
    return open_fwd_wizard(main_gui)


def open_bbs_wizard(main_gui):
    """ main_gui: gui.guiMain.guiMain.PoPT_GUI_Main (main_win, get_ui_client). """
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
    client = ui_client(main_gui)
    if client is None:
        logger.error('BBS wizard: no UI client of the core, the wizard can not save')
        return None
    wizard = bbs_wizard.build(*bbs_cfg_areas(client), settings_open=_settings_open_fnc(main_gui))
    wizard.apply = remote_apply('bbs')          # the save runs in the core (wizard.apply)
    run = WizardRun(wizard, ctx={'client': client, 'lang': lang})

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
