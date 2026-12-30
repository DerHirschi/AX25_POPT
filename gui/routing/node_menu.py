"""Right-click menu of a destination (Netz › Netzübersicht: list and schema). PRIO 67 stage 2: the list uses the
table menu (RowMenu, with copy cell / row(s)), the schema the object menu (ObjectMenu, also macOS buttons).
Entries: check the route (one NRR), follow it in the route trace, connect to it (L4) from an own call (these
three were there before; PRIO 165: a submenu of the own calls, the last chosen or the sysop call first), only
this node in the frame monitor, station monitor, copy the call. Opening the menu does not change the selection.
PRIO 149 stage 2: the call menu (gui/gui_classes/call_menu.py) adds 'connect' (New connection prefilled, nothing
sent) and 'user DB' to both."""
from collections.abc import Mapping

from gui.gui_classes import call_menu
from gui.gui_classes.row_menu_model import call_from_shown

CALL_ACTIONS = ('connect', 'userdb')     # PRIO 149 stage 2: the route of a NET/ROM node is this window itself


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


_LAST_L4 = {'call': ''}       # PRIO 165: the own call chosen last in this GUI (not stored: a restart starts anew)


def remember_l4(call: str):
    """the own call of the last L4 connect (routing_window.l4_connect): the next menus offer it first"""
    _LAST_L4['call'] = str(call or '').strip().upper()


def l4_choice(window) -> tuple:
    """PRIO 165: (calls, info) - the own calls of an L4 connect in menu order: the default first (the call chosen
    last, else the BBS sysop call, else the node call), then the node call, the sysop call and the others sorted.
    info: window.l4_calls() ({'calls', 'node', 'sysop'})."""
    ask = getattr(window, 'l4_calls', None)
    info = ask() if callable(ask) else None
    if not isinstance(info, Mapping):       # a window without the PRIO 165 query (stand-ins): the stations
        info = {'calls': list(window.own_station_calls()), 'node': '', 'sysop': ''}
    info = dict(info)
    calls = sorted({str(c) for c in info.get('calls') or []})
    node, sysop = str(info.get('node') or ''), str(info.get('sysop') or '')
    first = [c for c in (_LAST_L4['call'], sysop, node) if c and c in calls][:1]
    order = first + [c for c in (node, sysop) if c and c in calls and c not in first]
    return order + [c for c in calls if c not in order], info


def l4_label(call: str, info: dict, s) -> str:
    """'MD1ABC (Sysop)', 'MD1ABC-5 (Node)' or the call alone"""
    roles = [s('rt_l4_role_node')] if call == info.get('node') else []
    roles += [s('rt_l4_role_sysop')] if call == info.get('sysop') else []
    return f"{call} ({', '.join(roles)})" if roles else call


def l4_stations(window) -> list:
    return l4_choice(window)[0]


def l4_row_entries(window, s, routable=None) -> list:
    """the L4 entry of a row menu (Betrieb › Ziele, L3-MHeard): row id = node call"""
    return _l4_row(window, s, routable or (lambda _values: True))


def _l4_row(window, s, routable) -> list:
    """the row entry 'Verbinden (NET/ROM L4)': a submenu of the own calls (read each time the menu opens), with
    one own call a plain entry, without any greyed out"""
    calls, info = l4_choice(window)

    def subs():
        order, now = l4_choice(window)
        return [('action', l4_label(c, now, s), lambda call, c=c: window.l4_connect(c, call), routable)
                for c in order]
    if info.get('pending'):
        # PRP-101: the own calls are on their way (asked without waiting) - a submenu read when it opens
        # (greyed while still none)
        return [('cascade', 'rt_btn_l4_connect', subs)]
    if not calls:
        return [('action', 'rt_btn_l4_connect', lambda _call: None, lambda _v: False)]
    if len(calls) == 1:
        return [('action', 'rt_btn_l4_connect', lambda call, c=calls[0]: window.l4_connect(c, call), routable)]
    return [('cascade', 'rt_btn_l4_connect', subs)]


def row_entries(window, s, column: str = 'call', routable=None) -> list:
    """SortableTree.row_menu entries; the row id is the node call (the window is asked when chosen). routable(values) -> bool: route check, trace
    and connect for this row (not for the own node); default all."""
    routable = routable or (lambda _values: True)
    l4 = l4_row_entries(window, s, routable)
    return ([('action', 'rt_btn_check_route', lambda call: window.check_route(call), routable),
             ('action', 'rt_btn_trace', lambda call: window.show('network', 'trace', select=call), routable)] + l4 +
            [('sep',), ('action', 'rt_rm_monitor_node', lambda call: window.monitor_node(call)),
             ('action', 'sm_menu', lambda call: window.station_monitor(call)),
             ('action', 'rm_show_lagebild', lambda call: _lagebild(window, call), _lagebild_ok), ('sep',)] +
            call_menu.tree_entries(window, lambda call: call, column, CALL_ACTIONS) +
            [('sep',), ('copy', 'rm_copy_call', column, call_from_shown)])


def table_calls(window, table, column: str = 'call', port_column: str = '', actions=CALL_ACTIONS) -> list:
    """ PRIO 149 stage 2: the call menu on a SortableTree of the NET/ROM GUI - connect (New connection prefilled,
    nothing sent) and the user DB at the call of the row (column), the port of the row when it has one """
    port_of = (lambda iid: call_menu.port_of_cell(table.tree.set(iid, port_column))) if port_column else None
    return call_menu.tree_entries(window, lambda iid: table.tree.set(iid, column), column, actions, port_of)


def object_entries(window, call: str) -> list:
    """ObjectMenu entries for a node of the schema"""
    if not call:
        return []
    own, info = l4_choice(window)
    if len(own) > 1:
        s = getattr(window, '_getTabStr', None) or (lambda key: key)
        l4 = ('cascade', 'rt_btn_l4_connect',
              [('action', l4_label(station, info, s), lambda c=station: window.l4_connect(c, call))
               for station in own])
    else:
        l4 = ('action', 'rt_btn_l4_connect', (lambda: window.l4_connect(own[0], call)) if own else None)
    return [('action', 'rt_btn_check_route', lambda: window.check_route(call)),
            ('action', 'rt_btn_trace', lambda: window.show('network', 'trace', select=call)), l4,
            ('sep',), ('action', 'rt_rm_monitor_node', lambda: window.monitor_node(call)),
            ('action', 'sm_menu', lambda: window.station_monitor(call)),
            ('action', 'rm_show_lagebild', (lambda: _lagebild(window, call)) if _lagebild_ok() else None),
            ('sep',)] + call_menu.call_items(window, call, CALL_ACTIONS) + [('sep',), ('copy', 'rm_copy_call', call)]
