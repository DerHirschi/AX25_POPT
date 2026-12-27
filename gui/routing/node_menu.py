"""Right-click menu of a destination (Netz › Netzübersicht: list and schema). PRIO 67 stage 2: the list uses the
table menu (RowMenu, with copy cell / row(s)), the schema the object menu (ObjectMenu, also macOS buttons).
Entries: check the route (one NRR), follow it in the route trace, connect to it (L4) from an own station (these
three were there before), only this node in the frame monitor, station monitor, copy the call. Opening the menu
does not change the selection."""
from gui.gui_classes.row_menu_model import call_from_shown


def _lagebild(window, call):
    """ 'im Lagebild zeigen' (PRIO 101 R71 B1, GUI-2): the route audit on the Lagebild; never raises """
    try:
        from gui.netmap.open import show_in_lagebild
        show_in_lagebild(window, call)
    except Exception:       # noqa: BLE001 - no helper or no window: the entry does nothing
        pass


def _lagebild_ok(_values=None) -> bool:
    try:
        from gui.netmap.open import lagebild_available
        return bool(lagebild_available())
    except Exception:       # noqa: BLE001 - greyed
        return False


def l4_stations(window) -> list:
    return list(window.own_station_calls())


def row_entries(window, s, column: str = 'call', routable=None) -> list:
    """SortableTree.row_menu entries; the row id is the node call (the window is asked when chosen). routable(values) -> bool: route check, trace
    and connect for this row (not for the own node); default all."""
    routable = routable or (lambda _values: True)
    own = l4_stations(window)
    l4 = [('action', f"{s('rt_btn_l4_connect')} ({station})" if len(own) > 1 else 'rt_btn_l4_connect',
           lambda call, c=station: window.l4_connect(c, call), routable) for station in own]
    if not own:
        l4 = [('action', 'rt_btn_l4_connect', lambda _call: None, lambda _v: False)]
    return ([('action', 'rt_btn_check_route', lambda call: window.check_route(call), routable),
             ('action', 'rt_btn_trace', lambda call: window.show('network', 'trace', select=call), routable)] + l4 +
            [('sep',), ('action', 'rt_rm_monitor_node', lambda call: window.monitor_node(call)),
             ('action', 'sm_menu', lambda call: window.station_monitor(call)),
             ('action', 'rm_show_lagebild', lambda call: _lagebild(window, call), _lagebild_ok),
             ('sep',), ('copy', 'rm_copy_call', column, call_from_shown)])


def object_entries(window, call: str) -> list:
    """ObjectMenu entries for a node of the schema"""
    if not call:
        return []
    own = l4_stations(window)
    if len(own) > 1:
        l4 = ('cascade', 'rt_btn_l4_connect',
              [('action', station, lambda c=station: window.l4_connect(c, call)) for station in own])
    else:
        l4 = ('action', 'rt_btn_l4_connect', (lambda: window.l4_connect(own[0], call)) if own else None)
    return [('action', 'rt_btn_check_route', lambda: window.check_route(call)),
            ('action', 'rt_btn_trace', lambda: window.show('network', 'trace', select=call)), l4,
            ('sep',), ('action', 'rt_rm_monitor_node', lambda: window.monitor_node(call)),
            ('action', 'sm_menu', lambda: window.station_monitor(call)),
            ('action', 'rm_show_lagebild', (lambda: _lagebild(window, call)) if _lagebild_ok() else None),
            ('sep',), ('copy', 'rm_copy_call', call)]
