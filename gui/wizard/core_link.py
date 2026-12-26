"""
Fern-GUI S2: the way of the wizard windows to the core - only the UI client of the main window
(get_ui_client, core/ui_port). The save of a wizard runs in the core (core/wizard/wizard_ui_port.py, wizard.apply);
link(wizard, wizard_id, main_gui, lang) sets that up for a window's run. Tk-free.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.wizard.remote import remote_apply

_STATE = {'no_core': False}         # the last build_args: the core did not answer (setup center says so)


def reset_core_state():
    """ before a tile or fix opens something: only a wizard that asks the core sets the state again (GUI-2 NIT,
    R67: a module hint or a fix without a wizard must not show 'core not connected') """
    _STATE['no_core'] = False


def core_missing() -> bool:
    """ did the last wizard find no core (no config from it)? """
    return bool(_STATE['no_core'])


def ui_client(main_gui):
    """ The UI client of the main window (S2), None without one (then a wizard can not save). """
    getter = getattr(main_gui, 'get_ui_client', None)
    return getter() if callable(getter) else None


def ask(client, name: str, default, **args):
    """ a query to the core (cfg.get: the value of the area), default when it can not be answered """
    if client is None:
        return default
    try:
        got = client.query(name, **args)
    except Exception as ex:     # noqa: refused or core busy - the wizard starts with empty values
        logger.warning(f'Wizard: {name} {args} not read: {ex!r}')
        return default
    return got['value'] if name == 'cfg.get' else got


def build_args(client, wizard_id: str):
    """ the config parts the window builds its wizard from (wizard.build_args, R63); None if the core does not
    answer (the window then does not open) """
    got = ask(client, 'wizard.build_args', None, wizard=wizard_id)
    if not isinstance(got, dict):
        # GUI-2 NIT (R67): a closed core is no program error; once a minute, the setup center shows it
        _STATE['no_core'] = True
        log_throttled(logger, logging.WARNING, ('wizard_no_core',),
                      f'Wizard {wizard_id}: no config from the core, the wizard does not open')
        return None
    _STATE['no_core'] = False
    return got


def link(wizard, wizard_id: str, client, lang: int) -> dict:
    """ the save of the run goes through the core: returns the run's ctx """
    wizard.apply = remote_apply(wizard_id)
    return {'client': client, 'lang': lang}


def open_route_audit(main_gui):
    """ R66 gap list 6: the route audit window (reads only, sends nothing) """
    manager = getattr(main_gui, 'toplevel_manager', None)
    return manager.open_window('route_audit') if manager is not None else None


def open_settings_page(main_gui, win_key: str, tab: str):
    """ a settings window on one page -> the window that shows it, else None. open_settings_window returns the
    window since R66 (633c12d3f); older managers returned None: then the open settings windows are asked """
    manager = getattr(main_gui, 'toplevel_manager', None)
    if manager is None:
        return None
    win = manager.open_settings_window(win_key)
    try:
        for cand in ([win] if win is not None else []) + list(manager.get_settings_windows() or []):
            show = getattr(cand, 'show_tab', None)
            if callable(show) and show(tab):
                return cand
    except Exception as ex:            # a window closing right now (TclError): the page is not shown
        logger.debug(f'Wizard: settings page {tab!r}: {ex!r}')
    return None
