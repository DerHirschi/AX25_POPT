"""
PRIO 101 (N177.4): where the network frames open from outside -
    NET_AREAS                      the three navigation entries of the route audit (id, title key, frame class name)
    available(area)                its query is registered in this core
    open_in_route_audit(root, area, call='')  BBS > FWD-Routen and other jumps: the route audit on that frame,
                                   call marked in it (FwdFrame.mark: a BBS partner)
    show_in_lagebild(owner, call)  'im Lagebild zeigen' (R71 B1, also for DEV-GUI's Pacman button B3): the route
                                   audit on the Lagebild with the surroundings of call; None if it could not open,
                                   never raises. Netz > Netz-Lagebild is the same without a call (B2)
    lagebild_available()           for greying such entries: net.graph is registered in this core
    connect_dialog(root, call, port=-1)  the connect dialog of the main window with call (and its digis) and port
                                   filled in - nothing is sent before the user confirms there (R71, A2/D1)
"""
from cfg.logger_config import logger

NET_LAGEBILD, NET_NETROM, NET_FWD = 'net_lagebild', 'net_netrom', 'net_fwd'
NET_AREAS = ((NET_LAGEBILD, 'nm_nav_lagebild', 'LagebildWinFrame'), (NET_NETROM, 'nm_nav_netrom', 'NetromFrame'),
             (NET_FWD, 'nm_nav_fwd', 'FwdFrame'))
AUDIT_WIN_KEY = 'route_audit'


def frame_class(area: str):
    from gui.netmap import frames
    name = next((cls for aid, _key, cls in NET_AREAS if aid == area), '')
    return getattr(frames, name) if name else None


def available(area: str) -> bool:
    from gui.guiMain.ui_access import has_query
    if area in (NET_LAGEBILD, NET_NETROM):
        return has_query('net.graph')
    if area == NET_FWD:
        return has_query('bbs.fwd_net')
    return False


def _main(owner):
    """ the main window (with toplevel_manager) of owner: itself or one of ui_access.ROOT_ATTRS """
    from gui.guiMain.ui_access import main_of, owner_roots
    main = main_of(owner)
    if main is not None:
        return main
    return next((o for o in owner_roots(owner) if o is not None and hasattr(o, 'toplevel_manager')), None)


def lagebild_available() -> bool:
    try:
        return available(NET_LAGEBILD)
    except Exception:                # noqa: BLE001 - only greys a menu entry
        return False


def show_in_lagebild(owner, call: str = ''):
    """ the route audit on the Lagebild, the surroundings of call (LagebildFrame.mark); None without window """
    try:
        main = _main(owner)
        if main is None:
            return None
        from gui.gui_classes.row_menu_model import call_from_shown
        return open_in_route_audit(main, NET_LAGEBILD, call=call_from_shown(str(call or '')).strip().upper())
    except Exception as ex:         # noqa: BLE001 - a menu entry must never raise
        logger.warning(f'Netz-Lagebild: show {call!r}: {ex}')
        return None


def connect_dialog(root_win, call: str, port: int = -1) -> bool:
    """ the connect dialog prefilled ('CALL DIGI1 DIGI2', the port); False if there is no main window or dialog """
    from gui.guiMain.ui_access import main_of
    call = ' '.join(str(call or '').upper().split())
    main = main_of(root_win) or root_win
    manager = getattr(main, 'toplevel_manager', None)
    if not call or manager is None or not hasattr(manager, 'open_new_conn_win'):
        return False
    try:
        manager.open_new_conn_win()
        win = getattr(manager, 'new_conn_win', None)
        if win is None or not hasattr(win, 'preset_ent'):
            return False
        win.preset_ent(call, port if isinstance(port, int) and port >= 0 else 0)
    except Exception as ex:         # noqa: BLE001 - the dialog must not take the frame down
        logger.warning(f'Netz-Lagebild: connect dialog: {ex}')
        return False
    return True


def open_in_route_audit(root_win, area: str, call: str = ''):
    """ the route audit window on one network frame, call marked there ('' none); the window, None if it could
        not be opened """
    manager = getattr(root_win, 'toplevel_manager', None)
    if manager is None or not hasattr(manager, 'open_window'):
        return None
    manager.open_window(AUDIT_WIN_KEY)
    win = getattr(manager, 'route_audit_win', None)
    if win is None:
        return None
    try:
        win.show_area(area, search=call)
    except Exception as ex:         # noqa: BLE001 - the audit must not take the caller down
        logger.warning(f'Route audit jump {area}: {ex}')
    return win
