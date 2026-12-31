"""PRIO 149 (user 28.12., before the release): ONE right-click helper for a call in a table or a widget.

Actions (keys of ACTIONS, in this order in a menu):
    'connect'  "Mit Station verbinden" - the window New connection opens prefilled (call, port if the row has one);
               nothing is sent, the user presses Connect there (N5: a menu never sends)
    'route'    "Route anzeigen" - the route audit opens with the call as search filter of its routes
    'userdb'   "In User-DB öffnen" - the user database at this call (the shared open_userdb of guiCL_row_menu,
               the same entry and text the tables had before: a table never shows it twice)

Remote GUI (fern_gui, PRIO 149 "nach Rolle"): 'connect' only from the role operator up - a viewer may not connect,
the line stays visible greyed so the menu keeps its form; 'route' and 'userdb' only open and filter (any role).

    call_entries(owner, column='call', actions=ACTIONS, port_column='', transform=call_from_shown)
        -> RowMenu entries (gui/gui_classes/row_menu_model.py) for a Treeview: put them in front of the table's own
           entries, e.g. RowMenu(tree, call_entries(win, 'call') + [('sep',), ...], tr)
    tree_entries(owner, call_of, column, actions=ACTIONS, port_of=None)
        -> the same in the form of gui/routing/common.SortableTree.row_menu (callback(iid)), NET/ROM GUI
    call_items(owner, call, actions=ACTIONS, port=-1)
        -> ObjectMenu entries for one call (a canvas node, a selected list line)
    call_menu(widget, get_call, owner, actions=ACTIONS, tr=None) -> ObjectMenu
        the whole menu on a widget without rows (Listbox, Combobox, Label): get_call() -> the call under the mouse
        or selected ('' greys every line)
    has_call_menu(tree_or_widget) -> bool   for the inventory test: the table offers these entries

owner: any widget or window of the main GUI (the main window is found over ui_access.main_of). Every action is
wrapped: a failure is logged (throttled) and never reaches Tk.
"""
import logging

from cfg.log_helpers import log_throttled
from gui.gui_classes.row_menu_model import call_from_shown, shown

logger = logging.getLogger('PoPT')

ACTIONS = ('connect', 'route', 'userdb')
KEYS = {'connect': 'cm_connect', 'route': 'cm_show_route', 'userdb': 'rm_open_userdb'}
_MARK = '_popt_call_menu'
CONNECT_ROLES = ('operator', 'admin')


# ------------------------------------------------------------------ the call and the window
def clean_call(text) -> str:
    """ 'ALIAS:CALL-7 *' / ' md2abc ' -> 'MD2ABC' / 'CALL-7' (first word, no alias, no 'digipeated' star) """
    return call_from_shown(shown(text).strip()).rstrip('*').strip().upper()


def _main(owner):
    try:
        from gui.guiMain.ui_access import main_of
        return main_of(owner) or owner
    except Exception:       # noqa: BLE001 - tests or early start: the owner itself
        return owner


def may_connect(owner) -> bool:
    """ locally always; in a remote GUI from the role operator up (the core refuses a viewer's connect anyway) """
    try:
        from gui.guiMain.ui_access import client_of, remote
        if not remote(owner):
            return True
        return getattr(client_of(owner), 'role', '') in CONNECT_ROLES
    except Exception:       # noqa: BLE001 - unknown: offered greyed
        return False


def _port(value) -> int:
    """ a port column as shown: '3', '3 HF', 3 -> 3; anything else -> -1 (the dialog keeps its port) """
    text = shown(value).strip().split(' ')[0] if shown(value).strip() else ''
    return int(text) if text.isdigit() else -1


def port_of_cell(value) -> int:
    """ a table's port cell as shown -> the port, -1 when it names none (PRIO 149 stage 2: the NET/ROM tables) """
    return _port(value)


# ------------------------------------------------------------------ the actions
def connect_to(owner, call: str, port: int = -1) -> bool:
    """ New connection prefilled - nothing sent """
    call = clean_call(call)
    if not call or not may_connect(owner):
        return False
    try:
        from gui.netmap.open import connect_dialog
        return bool(connect_dialog(_main(owner), call, port))
    except Exception as ex:     # noqa: BLE001 - a menu entry never raises
        log_throttled(logger, logging.WARNING, ('call_menu', 'connect'), f'Call menu: connect {call}: {ex!r}')
        return False


def _route_area(win) -> str:
    """ the audit area for a call search: the open provider, else the first available one ('' none) """
    from gui.route_audit.model import OVERVIEW, SUGGESTIONS
    model = getattr(win, 'model', None)
    if model is None:
        return ''
    area = getattr(model, 'area', OVERVIEW)
    providers = [p['id'] for p in model.providers() if p.get('available')]
    if area in providers:
        return area
    return providers[0] if providers else ('' if area in (OVERVIEW, SUGGESTIONS) else area)


def show_route(owner, call: str):
    """ the route audit with the call as search filter (window.show_call(call) where the audit offers it); the
        window or None """
    call = clean_call(call)
    if not call:
        return None
    try:
        from gui.netmap.open import AUDIT_WIN_KEY
        main = _main(owner)
        manager = getattr(main, 'toplevel_manager', None)
        if manager is None or not hasattr(manager, 'open_window'):
            return None
        manager.open_window(AUDIT_WIN_KEY)
        win = getattr(manager, 'route_audit_win', None)
        if win is None:
            return None
        if callable(getattr(win, 'show_call', None)):
            win.show_call(call)
            return win
        area = _route_area(win)
        if area:
            win.show_area(area, search=call)
        return win
    except Exception as ex:     # noqa: BLE001 - a menu entry never raises
        log_throttled(logger, logging.WARNING, ('call_menu', 'route'), f'Call menu: route of {call}: {ex!r}')
        return None


def show_userdb(owner, call: str):
    call = clean_call(call)
    if not call:
        return
    try:
        from gui.gui_classes.guiCL_row_menu import open_userdb
        open_userdb(_main(owner), call)
    except Exception as ex:     # noqa: BLE001 - a menu entry never raises
        log_throttled(logger, logging.WARNING, ('call_menu', 'userdb'), f'Call menu: user DB {call}: {ex!r}')


def userdb_known(owner, call) -> bool:
    """ P149 (user): 'In User-DB anzeigen' only for a call with an entry (gui/UserDB/userdb_known.py; never waits) """
    call = clean_call(call)
    if not call:
        return False
    try:
        from gui.UserDB.userdb_known import known
        return known(_main(owner), call)
    except Exception:       # noqa: BLE001 - unknown: greyed
        return False


# ------------------------------------------------------------------ menu entries
def _check(actions) -> tuple:
    actions = tuple(actions)
    unknown = [a for a in actions if a not in ACTIONS]
    if unknown:
        raise ValueError(f'call_menu: unknown actions {unknown}')
    return actions


def call_entries(owner, column: str = 'call', actions=ACTIONS, port_column: str = '',
                 transform=call_from_shown) -> list:
    """ RowMenu entries on a column with a call (the row dict decides; an empty call greys the line) """
    actions = _check(actions)

    def call_of(values) -> str:
        value = shown(values.get(column))
        return clean_call(transform(value) if transform is not None and value.strip() else value)

    def port_of(values) -> int:
        return _port(values.get(port_column)) if port_column else -1

    out = []
    for action in actions:
        if action == 'connect':
            out.append(('action', KEYS[action], lambda v: connect_to(owner, call_of(v), port_of(v)), '',
                        lambda v: bool(call_of(v)) and may_connect(owner)))
        elif action == 'route':
            out.append(('action', KEYS[action], lambda v: show_route(owner, call_of(v)), '',
                        lambda v: bool(call_of(v))))
        else:
            out.append(('action', KEYS[action], lambda v: show_userdb(owner, call_of(v)), '',
                        lambda v: userdb_known(owner, call_of(v))))
    return out


def tree_entries(owner, call_of, column: str, actions=ACTIONS, port_of=None) -> list:
    """ the same actions in the form of gui/routing/common.SortableTree.row_menu (NET/ROM GUI, route audit):
        ('action', key, callback(iid), enabled(values)); call_of(iid) -> the call of the row, column: the call column
        for greying; port_of(iid) -> port or -1. That row_menu translates only keys with its prefixes: 'cm_' must be
        one of them (DEV-GUI) """
    actions = _check(actions)
    port_of = port_of or (lambda _iid: -1)

    def has_call(values) -> bool:
        return bool(clean_call(call_from_shown(shown(values.get(column)))))

    out = []
    for action in actions:
        if action == 'connect':
            out.append(('action', KEYS[action], lambda iid: connect_to(owner, call_of(iid), port_of(iid)),
                        lambda v: has_call(v) and may_connect(owner)))
        elif action == 'route':
            out.append(('action', KEYS[action], lambda iid: show_route(owner, call_of(iid)), has_call))
        else:
            out.append(('action', KEYS[action], lambda iid: show_userdb(owner, call_of(iid)),
                        lambda v: has_call(v) and userdb_known(owner, call_from_shown(shown(v.get(column))))))
    return out


def call_items(owner, call, actions=ACTIONS, port: int = -1) -> list:
    """ ObjectMenu entries for one call (None callback: greyed) """
    actions, call = _check(actions), clean_call(call)
    out = []
    for action in actions:
        if action == 'connect':
            ok = bool(call) and may_connect(owner)
            out.append(('action', KEYS[action], (lambda: connect_to(owner, call, port)) if ok else None))
        elif action == 'route':
            out.append(('action', KEYS[action], (lambda: show_route(owner, call)) if call else None))
        else:
            ok = bool(call) and userdb_known(owner, call)
            out.append(('action', KEYS[action], (lambda: show_userdb(owner, call)) if ok else None))
    return out


def _tr(key: str) -> str:
    try:
        from cfg.popt_config import POPT_CFG
        from fnc.str_fnc import get_strTab
        return get_strTab(key, POPT_CFG.get_guiCFG_language(), warning=False)
    except Exception:       # noqa: BLE001 - no config yet: the key
        return key


def call_menu(widget, get_call, owner=None, actions=ACTIONS, tr=None):
    """ the call menu on a widget without rows; returns the ObjectMenu """
    from gui.gui_classes.guiCL_object_menu import ObjectMenu
    owner = widget if owner is None else owner

    def items(_target):
        try:
            call = get_call()
        except Exception:   # noqa: BLE001 - nothing under the mouse
            call = ''
        return call_items(owner, call, actions)
    menu = ObjectMenu(widget, items, tr or _tr)
    mark(widget)
    return menu


def mark(widget):
    """ the table or widget offers the call menu (has_call_menu; a table with RowMenu entries marks itself) """
    try:
        setattr(widget, _MARK, True)
    except Exception:       # noqa: BLE001
        pass
    return widget


def has_call_menu(widget) -> bool:
    if getattr(widget, _MARK, False):
        return True
    try:
        from gui.gui_classes.guiCL_row_menu import menu_of
        menu = menu_of(widget, create=False)
    except Exception:       # noqa: BLE001
        return False
    keys = {e[1] for e in getattr(menu, '_entries', ()) if len(e) > 1}
    return bool(keys & set(KEYS.values()))
