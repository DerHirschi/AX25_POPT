"""
PRIO 87 R4 (sketch SKIZZE_BBS_ROUTEN_AUDIT 5): the jumps between the route audit and the BBS forward window.

open_bbs_fwd(root_win, tab, partner)  opens (or lifts) the BBS window at a forward tab (PRIO 120: the old forward
                                      window is gone, its key opens Operation > Queue), a partner on Operation >
                                      Partner
show_in_route_audit(root_win, call)   opens (or lifts) the route audit on its forward network frame, the
                                      partner marked; without that frame on 'BBS routes', the partner searched

Both go through the main window's toplevel_manager (open_window); nothing here reads the core.
"""
from cfg.logger_config import logger

FWD_WIN_KEY = 'pms_fwq_q'
AUDIT_WIN_KEY = 'route_audit'
AUDIT_AREA = 'bbs_routes'
# PRIO 101 c (GUI-2>BBS-19): the forward network frame of the route audit (gui/netmap/open.NET_FWD) marks the
# partner; a window without it (show_area -> False) gets the area 'BBS routes' with the partner as search text
NET_FWD_AREA = 'net_fwd'


def _manager(root_win):
    return getattr(root_win, 'toplevel_manager', None)


def open_bbs_fwd(root_win, tab: str = '', partner: str = ''):
    """ the forward window at tab ('queue', 'routes', 'statistic'); a partner opens the routes tab on it.
        Returns the window (None if it could not open) """
    manager = _manager(root_win)
    if manager is None or not hasattr(manager, 'open_window'):
        return None
    manager.open_window(FWD_WIN_KEY)
    bbs_win = getattr(manager, 'bbs_win', None)
    win = bbs_win.fwdq() if hasattr(bbs_win, 'fwdq') else None      # the panel of the three forward tabs
    if win is None:
        return None
    if partner and hasattr(win, 'select_partner'):
        if win.select_partner(partner):
            return win
    if tab and hasattr(win, 'select_tab'):
        win.select_tab(tab)
    return win


def show_in_route_audit(root_win, call: str = ''):
    """ the route audit on the forward network frame ('net_fwd', call marked); a window without it answers
        show_area False, then 'BBS routes' filtered to call. Uses RouteAuditWindow.show_area(area, search) when the
        window offers it; else only the area is chosen (model.select, public) and nothing is filtered """
    manager = _manager(root_win)
    if manager is None or not hasattr(manager, 'open_window'):
        return None
    manager.open_window(AUDIT_WIN_KEY)
    win = getattr(manager, 'route_audit_win', None)
    if win is None:
        return None
    try:
        if hasattr(win, 'show_area'):
            if win.show_area(NET_FWD_AREA, search=str(call or '')) is not True:
                win.show_area(AUDIT_AREA, search=str(call or ''))
        elif getattr(win, 'model', None) is not None:
            win.model.select(AUDIT_AREA)
    except Exception as ex:         # the audit must not take the BBS window down
        logger.warning(f'Route audit jump: {ex}')
    return win
