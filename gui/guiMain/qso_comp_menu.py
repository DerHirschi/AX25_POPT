"""QSO window right-click menu: compression of the channel's connection and User-DB sync (R64, PRIO 92).

Only over the facade (core/ui_port/comp_port.py): conn.comp_state (query) when the menu opens, conn.comp_set
(command with result) when the entry is chosen; both asynchronous (core_query_then / core_call_result), no direct
access to the core. A refusal of the core comes back as a short line in the QSO window of that channel.

    comp_entries(state, tr, switch) -> menu entries (gui/gui_classes/row_menu_model.object_lines), Tk-free
    uds_entries(tr, sync=None)      -> the User-DB sync entry: opens the UserDB sync window of the channel's call
                                       (gui/UserDB/guiUserDBsync.open_sync_window, R65); greyed out without a call
    QsoCompMenu(root_cl, tr).entries(ch_id) -> both, for guiMain_Utilities._qso_menu_entries
"""
from gui.guiMain.ui_access import channel_snap, core_call_result_try, core_query_then

BUSY_STATES = ('ask', 'tx', 'rx')       # switching under way: no second switch


def comp_entries(state, tr, switch) -> list:
    """ state: the answer of conn.comp_state (None: no connection / no COMP); switch(on) sends conn.comp_set """
    if not isinstance(state, dict):
        return [('action', tr('qcomp_no_conn'), None)]
    if state.get('on'):
        return [('action', tr('qcomp_off'), lambda: switch(False))]
    if str(state.get('state', 'off')) in BUSY_STATES:
        return [('action', tr('qcomp_busy'), None)]
    # off, or 'err' (a refused or failed switch, its reason stays in the state): as off
    if not state.get('peer_can'):
        return [('action', tr('qcomp_no_peer'), None)]
    return [('action', tr('qcomp_on'), lambda: switch(True))]


def uds_entries(tr, sync=None) -> list:
    return [('action', tr('qmenu_uds_sync'), sync)]


class QsoCompMenu:
    def __init__(self, root_cl, tr):
        self._root = root_cl
        self._tr = tr

    def _state(self, ch_id):
        """ conn.comp_state now (it is not a slow query: done runs at once); a slow answer is not waited for """
        got = []
        if ch_id:
            core_query_then(self._root, 'conn.comp_state', lambda ok, _err, res: got.append(res if ok else None),
                            ch_id=int(ch_id))
        return got[0] if got else None

    def _notice(self, ch_id, text):
        fnc = getattr(self._root, 'sysMsg_to_qso', None)
        if fnc is not None:
            fnc(text, ch_id)

    def switch(self, ch_id, on: bool):
        def done(ok, err, _res=None):
            if not ok:
                self._notice(ch_id, self._tr('qcomp_refused').format(err or '?'))
        job, why = core_call_result_try(self._root, 'conn.comp_set', done, ch_id=int(ch_id), on=bool(on), family=None)
        if not job:
            done(False, why or 'no connection to the core')

    def entries(self, ch_id) -> list:
        ch_id = int(ch_id or 0)
        return (comp_entries(self._state(ch_id), self._tr, lambda on: self.switch(ch_id, on))
                + uds_entries(self._tr, self._sync(ch_id)))

    def _is_admin(self) -> bool:
        return getattr(getattr(self._root, 'ui_client', None), 'role', '') == 'admin'

    def _sync(self, ch_id):
        """ R65: open the UserDB sync window for the call on the channel; None (greyed) without a call and
            without the role admin of the UI client (as the Tools menu entry, KOORDINATION 25.12.) """
        if not self._is_admin():
            return None
        call = str((channel_snap(self._root, ch_id) or {}).get('to_call', '') or '') if ch_id else ''
        if not call:
            return None

        def open_window():
            if not self._is_admin():
                return
            from gui.UserDB.guiUserDBsync import open_sync_window
            open_sync_window(self._root, call)
        return open_window
