"""
Converse wizard window (DEV-Wizard W15): 'Settings > Converse assistant ...' in the main window.

Builds the run from POPT_CFG (converse settings, ports, node call) and shows it in a WizardWindow over the
main window. Finish calls core.wizard.converse_wizard.apply with the running converse
(popt_handler.get_loConverse()), which reloads its settings. Host links only go on when ticked in the
preview (radio rule). The optional own converse call (station type CONV) comes from the
station list. Only one converse wizard at a time.
"""
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from core.wizard import converse_wizard
from core.wizard.model import WizardRun
from gui.wizard.beacon_app import _settings_open_fnc
from gui.wizard.tk_wizard import WizardWindow

_OPEN = {}


def local_converse(main_gui):
    """ The running converse (cli/LocalConverse), None without one. """
    try:
        return main_gui.get_PH_mainGUI().get_loConverse()
    except Exception as ex:
        # no port handler yet (start, tests): the wizard saves anyway, converse reads it at the next start
        logger.debug(f'Converse wizard: no running converse: {ex!r}')
        return None


def node_call() -> str:
    """ The node call (automatic converse host name), '' when there is none. """
    try:
        from core.routing.config import resolve_node_call
        return resolve_node_call(POPT_CFG, POPT_CFG.get_routing_cfg())
    except Exception as ex:
        # only the hint text needs it: '?' is shown for the automatic host name
        logger.warning(f'Converse wizard: node call not resolved: {ex!r}')
        return ''


def open_converse_wizard(main_gui):
    """ main_gui: gui.guiMain.guiMain.PoPT_GUI_Main (main_win, get_PH_mainGUI). """
    win = _OPEN.get('win')
    if win is not None and not win._closed:
        try:
            win.win.lift()
            win.win.focus_force()
        except Exception as ex:
            # the window is closing right now: nothing to bring to the front
            logger.debug(f'Converse wizard: lift failed: {ex!r}')
        return win
    lang = POPT_CFG.get_guiCFG_language()
    conv = local_converse(main_gui)

    def l4_available():
        try:
            return bool(conv is not None and conv.l4_available())
        except Exception as ex:
            # treated as 'NET/ROM not available': the wizard shows the hint, the link waits for routing;
            # debug only, it is asked on every redraw
            logger.debug(f'Converse wizard: l4_available failed: {ex!r}')
            return False
    wizard = converse_wizard.build(POPT_CFG.get_converse_cfg(), POPT_CFG.get_port_CFGs(), node_call(),
                                   l4_available, settings_open=_settings_open_fnc(main_gui),
                                   stations=POPT_CFG.get_stat_CFGs())
    run = WizardRun(wizard, ctx={'converse': conv})

    def on_close(_run):
        _OPEN.pop('win', None)

    try:
        win = WizardWindow(run, master=main_gui.main_win, lang_key='', lang=lang, on_close=on_close)
    except Exception as ex:
        logger.error(f'Converse wizard: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
