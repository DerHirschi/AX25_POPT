"""
PRIO 101 (N177.4): where the network frames open from outside -
    NET_AREAS                      the three navigation entries of the route audit (id, title key, frame class name)
    available(area)                its query is registered in this core (until the core / BBS bring net.graph and
                                   bbs.fwd_net, the old views stay: MH Netplan plot, FwdGraph window)
    open_in_route_audit(root, area)  BBS > FWD-Routen and other jumps: the route audit on that frame
"""
from cfg.logger_config import logger

NET_LAGEBILD, NET_NETROM, NET_FWD = 'net_lagebild', 'net_netrom', 'net_fwd'
NET_AREAS = ((NET_LAGEBILD, 'nm_nav_lagebild', 'LagebildFrame'), (NET_NETROM, 'nm_nav_netrom', 'NetromFrame'),
             (NET_FWD, 'nm_nav_fwd', 'FwdFrame'))
QUERY_OF = {NET_LAGEBILD: 'net.graph', NET_NETROM: 'net.graph', NET_FWD: 'bbs.fwd_net'}
AUDIT_WIN_KEY = 'route_audit'


def frame_class(area: str):
    from gui.netmap import frames
    name = next((cls for aid, _key, cls in NET_AREAS if aid == area), '')
    return getattr(frames, name) if name else None


def available(area: str) -> bool:
    from gui.guiMain.ui_access import has_query
    query = QUERY_OF.get(area)
    return bool(query) and has_query(query)


def open_in_route_audit(root_win, area: str):
    """ the route audit window on one network frame; the window, None if it could not be opened """
    manager = getattr(root_win, 'toplevel_manager', None)
    if manager is None or not hasattr(manager, 'open_window'):
        return None
    manager.open_window(AUDIT_WIN_KEY)
    win = getattr(manager, 'route_audit_win', None)
    if win is None:
        return None
    try:
        win.show_area(area)
    except Exception as ex:         # noqa: BLE001 - the audit must not take the caller down
        logger.warning(f'Route audit jump {area}: {ex}')
    return win
