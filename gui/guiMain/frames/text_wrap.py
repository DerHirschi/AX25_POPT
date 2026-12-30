"""PRIO 184 (rest a, idea.txt lines 44/46, sketch DEV-GUI/SKIZZE_P184_REST.md): line wrap of the QSO and the monitor
window, each one switch (menu View and Settings > General > Display), both on from the factory (as before):

  QSO      on: a line breaks after PARAM_MAX_MON_WIDTH (100) characters, as before; off: no hard break, the text
           widget wraps at the window width
  monitor  on: the text widget wraps at the window width, as before; off: no wrap, a horizontal scroll bar under
           the monitor text (KOORDINATION 30.12.: a scroll bar for the content of the text field, not a frame)

The core's own breaks of hex and NET/ROM lines (marked with the arrow) stay: they are part of the monitor line every
client and every capture gets. Values of this GUI: the window of the station keeps them in its GUI config
(gui_parm_qso_wrap / gui_parm_mon_wrap), a remote GUI in remote_gui.json (gui/remote_connect/connect_model.SETTINGS)
- never in the remote core's config.

    load(main)              read both values (at the start and after the settings were saved)
    is_on(key) -> bool      the value as loaded (on when never loaded)
    width() -> int          the QSO break: 100, 0 = none (also for the background channels,
                            fnc.gui_fnc.limit_ch_vars_output)
    hard_wrap(text, eol)    the QSO text with the 100 character break, or as it is
    set_on(main, key, on)   the menu switch: keep, store, apply
    apply(main)             the monitor widget takes its value
"""
import logging

from cfg.constant import PARAM_MAX_MON_WIDTH
from fnc.str_fnc import zeilenumbruch_lines

logger = logging.getLogger('PoPT')

QSO_KEY = 'gui_parm_qso_wrap'
MON_KEY = 'gui_parm_mon_wrap'
KEYS = (QSO_KEY, MON_KEY)
REMOTE_NAMES = {QSO_KEY: 'qso_wrap', MON_KEY: 'mon_wrap'}       # their names in remote_gui.json

_values = {}


AREA = 'gui_main_parm'          # the GUI's own config area of both switches (never sent to the core)


def _is_remote(main) -> bool:
    try:
        from gui.guiMain import ui_access
        client = ui_access.client_of(main)
    except Exception:       # noqa: BLE001 - no client known: the window of the station
        return False
    return client is not None and getattr(client, 'origin', 'local') != 'local'


def _store():
    from gui.remote_connect.connect_model import ProfileStore
    store = ProfileStore()
    store.load()
    return store


def _read(main) -> dict:
    if _is_remote(main):
        store = _store()
        return {key: store.setting(name) for key, name in REMOTE_NAMES.items()}
    from gui.guiMain.ui_access import mirror_of
    cfg = mirror_of(main).get_CFG_by_key(AREA) or {}      # the GUI's own area, over the mirror (S2 guard)
    return {key: cfg.get(key) is not False for key in KEYS}


def load(main):
    try:
        _values.update(_read(main))
    except Exception as ex:     # noqa: BLE001 - unreadable: on, as before
        logger.warning(f'GUI: line wrap setting not read ({type(ex).__name__})')
        _values.update({key: True for key in KEYS})


def is_on(key) -> bool:
    return _values.get(key, True) is not False


def width() -> int:
    """ the QSO line break: PARAM_MAX_MON_WIDTH, 0 = none """
    return PARAM_MAX_MON_WIDTH if is_on(QSO_KEY) else 0


def hard_wrap(text: str, eol: str) -> str:
    """ the QSO text broken after PARAM_MAX_MON_WIDTH characters (switch on), else as it is """
    if not is_on(QSO_KEY):
        return text
    return zeilenumbruch_lines(text, PARAM_MAX_MON_WIDTH, eol)


def set_on(main, key, on: bool) -> bool:
    """ the menu switch: the value at once, then stored; False when it could not be stored (it stays for this run) """
    on = bool(on)
    _values[key] = on
    apply(main)
    try:
        if _is_remote(main):
            store = _store()
            store.set_setting(REMOTE_NAMES[key], on)
            store.save()
        else:
            from gui.guiMain.ui_access import mirror_of
            mirror = mirror_of(main)
            current = dict(mirror.get_CFG_by_key(AREA) or {})      # a copy; an older area gets the key
            current[key] = on
            mirror.set_gui(AREA, current)
    except Exception as ex:     # noqa: BLE001 - kept for this run only
        logger.warning(f'GUI: line wrap setting not stored ({type(ex).__name__})')
        return False
    return True


def apply(main):
    mon = getattr(main, 'monFrame', None)
    if mon is not None and hasattr(mon, 'set_wrap'):
        mon.set_wrap(is_on(MON_KEY))
