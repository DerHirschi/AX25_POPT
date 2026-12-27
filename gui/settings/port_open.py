"""
PRIO 99 c (DW_EMPFANGSGUETE 7, KOORDINATION): open the Dire Wolf setting of a port - for the hint "station sends
FX.25 / IL2P, own transmit is off" of the station view. It only opens and shows: PoPT never switches FX25TX or
IL2PTX itself (decision 25.12.).

open_port_field(main_gui, port_id, field): the settings window on the page 'port' (gui/wizard/core_link), the tab
of the port to the front (PortSettingsWin.show_port), the field in sight with the focus (PortSetTab.focus_dw_field,
DEV-Direwolf's DirewolfView.focus_field). True when the tab of the port is shown; each step that is missing
(an older window, no Dire Wolf view) is left out, never an error.
"""
from cfg.logger_config import logger

SETTINGS_WIN = 'all_sett'
PORT_PAGE = 'port'


def open_port_field(main_gui, port_id, field: str) -> bool:
    from gui.wizard.core_link import open_settings_page
    try:
        win = open_settings_page(main_gui, SETTINGS_WIN, PORT_PAGE)
        page = win.page(PORT_PAGE) if win is not None and callable(getattr(win, 'page', None)) else None
        show = getattr(page, 'show_port', None)
        tab = show(port_id) if callable(show) else None
        if tab is None:
            return False
        focus = getattr(tab, 'focus_dw_field', None)
        if callable(focus):
            focus(field)
        return True
    except Exception as ex:     # noqa: BLE001 - a window closing right now: the setting is just not shown
        logger.warning(f'port setting {field!r} of port {port_id!r} not shown: {ex!r}')
        return False
